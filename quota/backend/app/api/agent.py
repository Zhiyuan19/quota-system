"""
Agent 聊天 API — 上传装架图 → 交互式确认 → 生成预算
"""
import asyncio
import datetime
import json
import logging
import traceback
from pathlib import Path
from typing import Optional
from pydantic import BaseModel

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.config import UPLOAD_DIR

from app.agent.models import AgentSession, AgentMessage
from sqlalchemy.orm import selectinload
from app.agent.schemas import (
    AgentSessionOut, AgentChatRequest, AgentChatResponse,
    ConfirmEquipmentRequest, ConfirmMaterialsRequest,
    InstallMethodRequest,
)
from app.agent.orchestrator import (
    start_agent_session, run_agent_turn,
)
from app.agent.hermes_adapter import run_agent_turn as hermes_run_agent_turn
from app.agent.classifier import initial_classify

router = APIRouter(prefix="/api/agent", tags=["Agent 预算助手"])

logger = logging.getLogger(__name__)


def _to_iso(dt):
    """把 datetime 转成带时区的 ISO 字符串。
    数据库里的旧行可能是 naive UTC（utcnow 写入的），强制补 +00:00 后缀；
    新写入的行本身是 aware UTC，直接 isoformat() 即可。"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.isoformat()


async def _background_analysis(session_id: int, user_id: int, prompt: str):
    """后台分析任务：创建独立 DB session，运行 agent 分析"""
    from app.database import async_session
    async with async_session() as db:
        try:
            await run_agent_turn(session_id, prompt, db)
        except Exception as e:
            print(f"[background_analysis] Error: {e}")
            traceback.print_exc()
        finally:
            await db.close()


@router.post("/sessions", response_model=AgentSessionOut)
async def create_session(
    file: UploadFile = File(...),
    project_id: int = Form(0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """上传装架图，创建 agent 会话"""
    # 保存文件
    file_path = UPLOAD_DIR / f"agent_{user.id}_{file.filename}"
    content = await file.read()
    with open(file_path, "wb") as f:
        f.write(content)

    # 从文件名提取项目名称
    try:
        from app.scripts.generate_budget import extract_project_name
        project_name = extract_project_name(file.filename)
    except Exception:
        project_name = "未命名项目"

    pid = project_id if project_id > 0 else None
    session = await start_agent_session(
        user_id=user.id,
        project_name=project_name,
        equipment_raw=[],
        materials_raw=[],
        db_session=db,
        project_id=pid,
    )
    session.file_path = str(file_path)
    await db.flush()
    await db.commit()

    return _session_to_out(session)


@router.get("/sessions", response_model=list[AgentSessionOut])
async def list_sessions(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """列出用户的 agent 会话"""
    result = await db.execute(
        select(AgentSession).where(AgentSession.user_id == user.id)
        .order_by(AgentSession.created_at.desc()).limit(20)
    )
    return [_session_to_out(s) for s in result.scalars().all()]


@router.get("/sessions/{session_id}", response_model=AgentSessionOut)
async def get_session(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(AgentSession)
        .where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")
    return _session_to_out(session)


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """删除会话"""
    result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")
    await db.delete(session)
    await db.commit()
    return {"ok": True}


@router.post("/sessions/{session_id}/confirm-equipment")
async def confirm_equipment(
    session_id: int,
    req: ConfirmEquipmentRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """批量确认所有设备信息（取代逐项问答）"""
    result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")
    if session.status == "parsing":
        raise HTTPException(400, "装架图解析中，请稍后")

    raw = session.equipment_raw or []
    if len(req.equipment) != len(raw):
        raise HTTPException(400, f"设备数量不匹配：期望 {len(raw)} 项，收到 {len(req.equipment)} 项")

    confirmed = []
    existing_confirmed = session.equipment_confirmed or []
    for i, item in enumerate(req.equipment):
        # 以现有 confirmed 数据为基础（保留安装/调测方式等所有字段）
        if i < len(existing_confirmed) and existing_confirmed[i]:
            entry = dict(existing_confirmed[i])
        else:
            raw_item = raw[i]
            entry = {
                "name": raw_item["name"],
                "spec": raw_item.get("spec", ""),
                "quantity": raw_item.get("quantity", 1),
                "unit": raw_item.get("unit", "台"),
            }
        # 覆盖用户这次提交的字段
        entry["room"] = item.room
        entry["equipment_type"] = item.equipment_type
        entry["grade"] = item.grade
        entry["purchase_status"] = item.purchase_status
        entry["include_in_budget"] = getattr(item, "include_in_budget", True)
        entry["board_total"] = getattr(item, "board_total", None)
        entry["_confirmed"] = True
        confirmed.append(entry)

    session.equipment_confirmed = confirmed
    session.status = "generating"

    # Add chat messages so LLM knows context has changed
    from app.agent.models import AgentMessage
    db.add(AgentMessage(
        session_id=session_id,
        role="assistant",
        content=f"✅ 已收到你通过表格提交的全部 **{len(confirmed)} 项设备** 信息确认。\n\n请继续确认其他表格信息（如耗材表），另外还需在弹窗中设置每台设备的**安装方式和调测方式**。所有信息确认无误后，告诉我「生成预算表」即可。",
    ))
    session.current_item_idx = 0
    await db.commit()
    return {"ok": True, "status": "generating"}


class SyncEditableRequest(BaseModel):
    items: list[dict]


@router.post("/sessions/{session_id}/sync-editable")
async def sync_editable(
    session_id: int,
    req: SyncEditableRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """同步前端表格编辑到后端（不修改状态）"""
    result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    from sqlalchemy.orm.attributes import flag_modified
    raw = session.equipment_raw or []
    confirmed = list(session.equipment_confirmed or [])

    for entry in req.items:
        idx = entry.get("index")
        if idx is None or idx < 0 or idx >= len(raw):
            continue
        if idx < len(confirmed) and confirmed[idx]:
            item = dict(confirmed[idx])
        else:
            item = dict(raw[idx])
        for field in ("room", "equipment_type", "grade", "purchase_status", "include_in_budget", "board_total"):
            if field in entry:
                item[field] = entry[field]
        item["_confirmed"] = True
        while len(confirmed) <= idx:
            confirmed.append({})
        confirmed[idx] = item

    session.equipment_confirmed = confirmed
    flag_modified(session, "equipment_confirmed")
    db.add(session)
    await db.commit()
    return {"ok": True, "count": len(req.items)}


@router.post("/sessions/{session_id}/install-methods")
async def confirm_install_methods(
    session_id: int,
    req: InstallMethodRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """确认安装方式和调测方式（设备确认后二次确认）"""
    result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    confirmed = list(session.equipment_confirmed or [])
    if not confirmed:
        raise HTTPException(400, "请先确认设备清单")

    for item in req.items:
        if 0 <= item.index < len(confirmed):
            confirmed[item.index]["install_method"] = item.install_method
            confirmed[item.index]["commissioning_method"] = item.commissioning_method or "工程队调测"

    from sqlalchemy.orm.attributes import flag_modified
    session.equipment_confirmed = confirmed
    flag_modified(session, "equipment_confirmed")
    db.add(session)
    await db.commit()
    await db.refresh(session)

    # debug: verify save
    print(f"=== install-methods saved (session {session_id}) ===")
    for i, c in enumerate(session.equipment_confirmed or []):
        print(f"  [{i}] {c.get('name','')[:30] or c.get('name',''):30s} install={c.get('install_method','?'):10s}")

    return {"ok": True}


@router.post("/sessions/{session_id}/confirm-materials")
async def confirm_materials(
    session_id: int,
    req: ConfirmMaterialsRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """批量确认耗材的ODF状态"""
    result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    raw = session.materials_raw or []
    confirmed = {}
    for item in req.materials:
        if 0 <= item.index < len(raw):
            confirmed[item.index] = {
                "odf": item.odf,
                "type": item.type,
                "spec": item.spec,
                "quantity": item.quantity,
                "unit": item.unit,
            }

    session.materials_confirmed = confirmed
    session.status = "generating"

    db.add(AgentMessage(
        session_id=session_id,
        role="assistant",
        content=f"✅ 已收到你通过表格提交的全部 **{len(confirmed)} 项耗材** 确认。\n\n你可以继续调整或告诉我「生成预算表」。",
    ))
    await db.commit()
    return {"ok": True, "count": len(confirmed)}


@router.get("/sessions/{session_id}/messages")
async def get_messages(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取会话所有消息"""
    result = await db.execute(
        select(AgentSession)
        .where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
        .options(selectinload(AgentSession.messages))
    )
    session = result.unique().scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    return [
        {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "tool_name": m.tool_name,
            "created_at": _to_iso(m.created_at),
        }
        for m in session.messages
        if m.role in ("user", "assistant", "tool")
    ]


@router.post("/sessions/{session_id}/chat", response_model=AgentChatResponse)
async def chat(
    session_id: int,
    req: AgentChatRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """发送消息给 agent，返回回复"""
    result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    resp = await run_agent_turn(session_id, req.message, db, install_methods=req.install_methods)

    # 重新加载 session 获取最新 confirmed 数据
    await db.refresh(session)
    confirmed_after = session.equipment_confirmed or []

    return AgentChatResponse(
        session_id=resp["session_id"],
        role=resp.get("role", "assistant"),
        content=resp.get("content", ""),
        need_input=True,
        done=False,
        equipment_list=resp.get("equipment_list", []),
        equipment_confirmed=confirmed_after,
        install_methods_updated=resp.get("install_methods_updated", False),
        budget_ready=resp.get("budget_ready", False),
        budget_url=resp.get("budget_url", ""),
    )


@router.post("/sessions/{session_id}/chat/stream")
async def chat_stream(
    session_id: int,
    req: AgentChatRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """流式 chat 端点：返回 SSE，事件类型见 run_agent_turn 注释。
    与 /chat 端点共享同一套 agent 主循环，区别仅在 on_event callback 把每步事件 yield 出去。
    """
    result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    from app.agent.hermes_adapter import sse_event

    async def event_generator():
        # 把每条 SSE 字节块 yield 给 FastAPI → 浏览器 fetch().getReader()
        queue: asyncio.Queue = asyncio.Queue()
        finished = asyncio.Event()

        async def push(payload: bytes):
            await queue.put(payload)

        async def driver():
            try:
                await hermes_run_agent_turn(
                    session_id, req.message, db,
                    install_methods=req.install_methods,
                    on_event=push,
                )
            except Exception as e:
                logger.exception("chat_stream error")
                await queue.put(sse_event("error", message=f"{type(e).__name__}: {e}", code=500))
            finally:
                finished.set()
                await queue.put(None)  # 终止信号

        task = asyncio.create_task(driver())
        try:
            while True:
                chunk = await queue.get()
                if chunk is None:
                    break
                yield chunk
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


class GenerateBudgetRequest(BaseModel):
    install_methods: list[dict] = []  # [{"index": 0, "install_method": "...", "commissioning_method": "..."}]


@router.post("/sessions/{session_id}/generate")
async def generate_budget(
    session_id: int,
    req: GenerateBudgetRequest = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """生成最终预算表"""
    import subprocess
    import sys

    result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    confirmed = session.equipment_confirmed or []
    if not confirmed or not all(c.get("_confirmed") for c in confirmed if c):
        raise HTTPException(400, "还有设备未确认信息")

    # 用前端传入的安装/调测方式覆盖数据库值
    if req and req.install_methods:
        for override in req.install_methods:
            idx = override.get("index")
            if 0 <= idx < len(confirmed):
                if override.get("install_method"):
                    confirmed[idx]["install_method"] = override["install_method"]
                if override.get("commissioning_method"):
                    confirmed[idx]["commissioning_method"] = override["commissioning_method"]

    # debug: 打印最终使用的安装/调测方式
    print(f"=== generate_budget for session {session_id} ===")
    for i, c in enumerate(confirmed):
        print(f"  [{i}] {c.get('name','')[:30]:30s} install={c.get('install_method','?'):10s} commission={c.get('commissioning_method','?')}")

    # 构造临时输入 → 调 generate_budget.py
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "generate_budget.py"
    output_dir = UPLOAD_DIR / f"budget_{session_id}"
    output_dir.mkdir(parents=True, exist_ok=True)

    # 写设备确认数据到临时文件
    confirmed_json = output_dir / "confirmed_equipment.json"
    with open(confirmed_json, "w") as f:
        json.dump(confirmed, f, ensure_ascii=False)

    # 合并耗材原始数据+确认数据为完整耗材清单
    materials_raw = session.materials_raw or []
    materials_confirmed = session.materials_confirmed or {}
    materials_merged = []
    for i, m in enumerate(materials_raw):
        merged = dict(m)
        entry = materials_confirmed.get(str(i), {}) if isinstance(materials_confirmed, dict) else {}
        if entry:
            merged["odf"] = entry.get("odf", False)
            if entry.get("type"):
                merged["type"] = entry["type"]
            if entry.get("spec"):
                merged["spec"] = entry["spec"]
            if entry.get("quantity"):
                merged["quantity"] = entry["quantity"]
            if entry.get("unit"):
                merged["unit"] = entry["unit"]
        materials_merged.append(merged)

    materials_json = output_dir / "materials.json"
    with open(materials_json, "w") as f:
        json.dump(materials_merged, f, ensure_ascii=False)

    # 确定项目名称：优先用已提取的，否则从文件名重新提取
    project_name = session.project_name
    if not project_name and session.file_path:
        try:
            from app.scripts.generate_budget import extract_project_name
            orig_filename = Path(session.file_path).name
            # file_path 格式: agent_{user.id}_{original_filename}
            prefix = f"agent_{session.user_id}_"
            if orig_filename.startswith(prefix):
                orig_filename = orig_filename[len(prefix):]
            project_name = extract_project_name(orig_filename)
        except Exception:
            project_name = ""

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "app.scripts.generate_budget",
             "--output-dir", str(output_dir),
             "--project-name", project_name or f"项目_{session_id}",
             "--confirmed", str(confirmed_json),
             "--materials", str(materials_json)],
            capture_output=True, text=True, timeout=120,
            cwd=Path(__file__).resolve().parent.parent.parent,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr or proc.stdout)
    except Exception as e:
        raise HTTPException(500, f"预算生成失败: {e}")

    session.status = "done"
    await db.commit()

    # ── xlsx → BudgetEntry 写入（DB 单真源）──
    try:
        from app.agent.hermes.tools.quota.quota_budget import _xlsx_to_budget_entries
        await _xlsx_to_budget_entries(
            output_dir / "预算表.xlsx",
            session_id=session_id,
            db=db,
        )
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"xlsx → BudgetEntry 导入失败: {e}")

    # ── 表四主材/表四设备 写入（DB 单真源，与 Hermes 工具路径对齐）──
    try:
        from app.agent.hermes.tools.quota.quota_budget import _seed_material_entries, _seed_equipment_entries
        await _seed_material_entries(session.materials_raw or [], session_id, db)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"materials → BudgetMaterialEntry 导入失败: {e}")

    try:
        await _seed_equipment_entries(session.equipment_confirmed or [], session_id, db)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"equipment → BudgetEquipmentEntry 导入失败: {e}")

    return {
        "session_id": session_id,
        "status": "done",
        "budget_url": f"/api/agent/sessions/{session_id}/download",
        "message": "预算表生成完成！",
    }


@router.get("/sessions/{session_id}/download")
async def download_budget(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """下载预算表 — 从 BudgetEntry 表实时生成 xlsx，包含所有编辑后的数据"""
    from urllib.parse import quote as url_quote
    from fastapi.responses import StreamingResponse
    from io import BytesIO

    from app.services.budget_workbook import build_budget_workbook, has_budget_entries

    # 校验 session 归属
    sess_result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = sess_result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    # 如果没有 budget_entries，fallback 到旧文件
    if not await has_budget_entries(db, session_id):
        output_dir = UPLOAD_DIR / f"budget_{session_id}"
        file_budget = output_dir / "预算表.xlsx"
        if file_budget.exists():
            from fastapi.responses import FileResponse
            return FileResponse(
                str(file_budget),
                filename="预算表.xlsx",
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        raise HTTPException(404, "预算文件未找到，请先生成")

    wb = await build_budget_workbook(db, session)

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)

    return StreamingResponse(
        bio,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{url_quote('预算表.xlsx')}"},
    )


async def _preview_rows_by_sheet(db: AsyncSession, session_id: int) -> dict[str, dict]:
    """**委托**到 ``preview_helpers.rows_by_sheet``（Task 4 把实现搬了过去）。

    保留本包装只因旧 ``/preview/rows`` 端点（Task 5 才删）与既有测试仍引用它。
    """
    from app.api.preview_helpers import rows_by_sheet
    return await rows_by_sheet(db, session_id)


async def _bulk_upsert_sheet(db: AsyncSession, session_id: int, user: User,
                            sheet: str, rows: list) -> None:
    """**委托**到 ``preview_helpers.bulk_replace_sheet``（Task 4 把实现搬了过去）。

    保留本包装只因旧 ``/preview/rows`` 端点（Task 5 才删）与既有测试仍引用它。
    ⚠️ ``bulk_replace_sheet`` **不提交**（它调用的四个 ``replace_*`` 也都不提交）——
    调用方必须自己 ``commit``，否则 ``get_db`` 结束时未提交的事务会被回滚（写库静默失效）。
    ``user`` 参数保留只为不改调用点：会话归属由端点自己校验，``replace_*`` 不校验。
    """
    from app.api.preview_helpers import bulk_replace_sheet, detach_rows
    detach_rows(db, rows)
    await bulk_replace_sheet(db, session_id, sheet, rows)


async def _materialize_workload_prefill(db: AsyncSession, session_id: int, user: User) -> int:
    """plan D3：把集成工作量细表的**当前预填集整体落库**，返回落库行数。

    用户编辑预填行＝用动作声明"这些行有效"，不落库会导致"改了却不生效"。
    复用该表既有的 bulk-upsert 端点（删光重插）；预填集来自
    ``prefill_workload_entries``，与预览里显示的完全同源。
    """
    from app.api.integration_workload import (
        BulkUpsertRequest as WorkloadBulkRequest,
        IntegrationWorkloadBulkItem,
        bulk_upsert_workload,
        prefill_workload_entries,
    )
    entries = await prefill_workload_entries(db, session_id)
    if not entries:
        return 0
    items = [
        IntegrationWorkloadBulkItem(
            sort_order=i,
            device_name=e.get("device_name") or "",
            work_item=e.get("work_item") or "",
            attr=e.get("attr") or "",
            unit=e.get("unit") or "",
            quantity=e.get("quantity") or 0,
            unit_days=e.get("unit_days") or 0,
            total_days=e.get("total_days") or 0,
        )
        for i, e in enumerate(entries)
    ]
    await bulk_upsert_workload(session_id, WorkloadBulkRequest(entries=items), user, db)
    return len(items)


def _only_prefill_errors(errors: list[dict]) -> bool:
    """该批错误是否**只**由「细表预填行」造成（＝可走 D3 落库后重试的唯一情形）。"""
    return bool(errors) and all(
        e.get("reason") == "prefill_row" and e.get("sheet") == "集成工作量细表"
        for e in errors
    )


@router.get("/sessions/{session_id}/preview")
async def preview_budget(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """返回预算表的 Univer snapshot，供前端在线预览（P0 只读）。

    与 /download 共用 build_budget_workbook()（并同样保留文件回退），
    以保证「预览所见 == 下载所得」。
    """
    from app.services.budget_workbook import build_budget_workbook, has_budget_entries
    from app.services.xlsx_to_univer import workbook_to_univer_snapshot

    # 校验 session 归属
    sess_result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = sess_result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    coord_out: dict = {}
    if not await has_budget_entries(db, session_id):
        # 与 download_budget 保持一致：无 DB 数据时回退到磁盘上的文件。
        # 文件回退路径没有坐标台账（无 DB 单真源可写），editable/coord_map 保持空对象。
        file_budget = UPLOAD_DIR / f"budget_{session_id}" / "预算表.xlsx"
        if not file_budget.exists():
            raise HTTPException(404, "该会话尚未生成预算数据")
        from openpyxl import load_workbook
        wb = load_workbook(str(file_budget), data_only=False)
    else:
        wb = await build_budget_workbook(db, session, coord_out=coord_out)

    snapshot = workbook_to_univer_snapshot(
        wb,
        workbook_id=f"quota-budget-{session_id}",
        name=f"{session.project_name or '预算表'}.xlsx",
    )

    return {
        "snapshot": snapshot,
        # 坐标台账：writer 边写边记（T1）。用 .get 兜底 —— writer 中途 raise 时
        # coord_out 里根本没有 "coord_map" 键（坑 #4），预览绝不能因此 500。
        "editable": coord_out.get("editable") or {},
        "coord_map": coord_out.get("coord_map") or {},
        "generated_at": _to_iso(datetime.datetime.now(datetime.timezone.utc)),
    }


# 新行在 plan_row_op 返回列表里的临时 id —— 落库前还没有真实主键，用它占位。
# 不在 preview_rows.py 里定义：占位值是**调用方**的约定（那一层不写库，
# 只要求「新行的 id 与既有 record_id 不冲突」），由调用方持有唯一真相。
_NEW_ROW_KEY = "__new__"


class PreviewRowRequest(BaseModel):
    """行操作入参。三种 op 共用，各取所需字段（spec §6.1）。"""
    op: str                                   # insert / delete / move
    sheet: str
    after_record_id: Optional[int] = None     # insert 用；None = 插到最前
    record_id: Optional[int] = None           # delete / move 用
    direction: Optional[str] = None           # move 用：up / down
    quota_no: Optional[str] = None            # 表三甲/三丙 insert：参照库键
    supply_type: Optional[str] = None         # 表四主材 insert
    work_item: Optional[str] = None           # 集成细表 insert
    attr: Optional[str] = None                # 集成细表 insert


async def _quota_fields_or_400(db: AsyncSession, quota_no: str) -> dict:
    """按定额编号取"自动带出"的字段；找不到 → 400 quota_not_found。"""
    from app.models import QuotaEntry

    row = (await db.execute(
        select(QuotaEntry).where(QuotaEntry.quota_no == quota_no).limit(1)
    )).scalars().first()
    if row is None:
        raise HTTPException(400, detail={"rejected": [
            {"code": "quota_not_found", "quota_no": quota_no}]})
    return {
        "quota_no": row.quota_no,
        "quota_name": row.name,
        "unit": row.unit or "",
        "skilled_days": row.skilled_labor_days or 0,
        "unskilled_days": row.unskilled_labor_days or 0,
    }


async def _resolve_workload_or_400(db: AsyncSession, work_item: str,
                                   attr: str) -> tuple[str, float]:
    """按 work_item + attr 解析出（单位, 单位定额值）。解析不出 → 400 `workload_unresolved`。

    **复用集成细表自己的解析实现**（`integration_workload.resolve_workload_entry`）——
    该表的"属性系数"（新增/利旧搬迁/扩容/现网调测）语义只应有**一处**定义，另写一套必然漂移。
    该实现**不猜**：命中多行且无法消歧时同样视为解析失败（宁可 400 也不静默取第一行）。
    """
    from app.api.integration_workload import resolve_workload_entry

    hit = await resolve_workload_entry(db, work_item, attr)
    if not hit.ok:
        # **透传解析层的 message**：它区分了"无匹配"与"**多命中需消歧**"两种成因。
        # 后者时用固定文案（"解析不出单位工日"）会把用户引向错误方向 —— 看起来像参照库缺数据，
        # 实际是"同名 work_item 跨多个 item_name"。而 `PreviewRowRequest` 没有 `item_name`
        # 可消歧，所以这条 message 是用户唯一能拿到的成因线索。
        raise HTTPException(400, detail={"rejected": [
            {"code": "workload_unresolved", "work_item": work_item,
             "detail": hit.message or f"{work_item}/{attr} 解析不出单位工日"}]})
    return hit.unit or "", hit.unit_days or 0


async def _resolve_new_fields(db: AsyncSession, req: "PreviewRowRequest",
                              grouped: dict) -> dict:
    """解析 `insert` 新行的"自动带出 / 继承"字段（纯提取 M-5：原先内联在端点里的 if/elif 链）。

    非 `insert` 操作返回空 dict（原先由端点的 `if req.op == "insert"` 守卫表达）。
    表三甲/三丙 靠参照库带出；表四主材 靠请求的分段；表四设备 靠**继承锚点行**；
    集成工作量细表 靠**该表自己的 resolve** 解析"单位工日"。
    """
    if req.op != "insert":
        return {}

    if req.sheet in ("表三甲", "表三丙"):
        if not req.quota_no:
            raise HTTPException(400, detail={"rejected": [
                {"code": "missing_quota_no", "sheet": req.sheet}]})
        return await _quota_fields_or_400(db, req.quota_no)

    if req.sheet == "表四主材":
        if not req.supply_type:
            raise HTTPException(400, detail={"rejected": [
                {"code": "missing_supply_type", "sheet": req.sheet}]})
        return {
            "material_name": "", "material_spec": "", "unit": "",
            "supply_type": req.supply_type,
            # 与编辑器新建行一致的默认值（分类默认"其他"）
            "material_category": "其他", "remark": "",
        }

    if req.sheet == "表四设备":
        # 新行必须继承锚点行的大类（spec §7.2）。锚点不存在 → unknown_record；
        # 锚点存在但没大类 → unknown_category（**不猜**，宁可 400）。
        anchor = (grouped[req.sheet].get(req.after_record_id)
                  if req.after_record_id is not None else None)
        if anchor is None and req.after_record_id is not None:
            raise HTTPException(400, detail={"rejected": [
                {"code": "unknown_record", "sheet": req.sheet}]})
        # anchor 是 BudgetEquipmentEntry 映射实例，字段必然存在 —— 直接取即可
        cat = (anchor.equipment_category or "") if anchor else ""
        if not cat:
            raise HTTPException(400, detail={"rejected": [
                {"code": "unknown_category", "sheet": req.sheet,
                 "detail": "锚点行没有大类，无法继承"}]})
        return {
            "equipment_name": "", "equipment_spec": "", "unit": "",
            "material_code": "", "needs_installation": True,
            "category_group": anchor.category_group or "",
            "equipment_category": cat, "remark": "",
        }

    if req.sheet == "集成工作量细表":
        if not req.work_item:
            raise HTTPException(400, detail={"rejected": [
                {"code": "missing_work_item", "sheet": req.sheet}]})
        unit, unit_days = await _resolve_workload_or_400(
            db, req.work_item, req.attr or "")
        return {
            "device_name": "", "work_item": req.work_item,
            "attr": req.attr or "", "unit": unit,
            "unit_days": unit_days, "total_days": 0,
        }

    # 防御性分支：`unknown_sheet` 守卫已保证 `req.sheet` ∈ 五张表（全部有分支），
    # Task 10 落地细表 insert 后此分支**不可达**。保留而不删：将来 `_preview_rows_by_sheet`
    # 新增一张表却忘了在此配分支时，它仍是一处显式 400，而不是静默走空 `new_fields`。
    raise HTTPException(400, detail={"rejected": [
        {"code": "insert_not_supported_yet", "sheet": req.sheet}]})


@router.post("/sessions/{session_id}/preview/rows")
async def preview_row_op(
    session_id: int,
    req: PreviewRowRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """对某张表做行级操作（插入 / 删除 / 调序），返回**重建后的完整快照**。

    为什么不做增量返回：行插入会改变后续行的落行行号（生成器是紧凑落行），
    增量更新必然要求客户端自己算坐标漂移 —— 那正是最容易静默写错行的地方。
    整体替换让坐标漂移对前端完全透明（spec §12 D2）。

    为什么用 record_id 而不是行号定位：行号随重建漂移，而每次保存都会换主键；
    record_id 在当前快照内唯一且明确，且客户端已经持有 coord_map（spec §12 D3）。

    写库一律走 _bulk_upsert_sheet —— 它是显式声明的唯一写入路径（spec §12 D5）。
    """
    from app.api.preview_helpers import new_row_instance
    from app.services.budget_workbook import build_budget_workbook
    from app.services.preview_rows import (
        RowOpError, SEGMENT_FIELD_BY_SHEET, plan_row_op,
    )
    from app.services.xlsx_to_univer import workbook_to_univer_snapshot

    # ── 校验 session 归属（与 preview_budget 同一写法）──
    sess_result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id, AgentSession.user_id == user.id)
    )
    session = sess_result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    grouped = await _preview_rows_by_sheet(db, session_id)
    if req.sheet not in grouped:
        raise HTTPException(400, detail={"rejected": [
            {"code": "unknown_sheet", "sheet": req.sheet}]})

    current = list(grouped[req.sheet].values())

    # ── 构造 plan_row_op 需要的行视图（含分段字段；分段表靠它划定"同段"）──
    plain = [
        {"id": r.id, "sort_order": r.sort_order or 0,
         # 分段字段。`SEGMENT_FIELD_BY_SHEET` 目前只声明了表四主材的 supply_type，
         # 所以 `equipment_category` 现阶段**不会被读到**（为"给表四设备也声明分段"预留）。
         "supply_type": getattr(r, "supply_type", None),
         "equipment_category": getattr(r, "equipment_category", None)}
        for r in current
    ]

    # ── 新行字段：按 sheet 决定（纯提取 M-5，逻辑见 `_resolve_new_fields`）──
    new_fields = await _resolve_new_fields(db, req, grouped)

    # delete / move 都靠 record_id 定位。缺它时不该落到 plan_row_op 里被误报成
    # "记录不存在"（`_find_index(work, None)` → unknown_record），而是明确的参数缺失。
    if req.op in ("delete", "move") and req.record_id is None:
        raise HTTPException(400, detail={"rejected": [
            {"code": "missing_record_id", "sheet": req.sheet}]})

    try:
        planned = plan_row_op(
            plain, req.model_dump(exclude_none=False),
            new_fields=new_fields, new_key=_NEW_ROW_KEY,
            segment_field=SEGMENT_FIELD_BY_SHEET.get(req.sheet),
        )
    except RowOpError as e:
        raise HTTPException(400, detail={"rejected": [
            {"code": e.code, "detail": e.detail}]})

    # ── 把计划后的顺序映射回「要交给 bulk-upsert 的对象列表」──
    # 顺序即落行：_bulk_upsert_sheet 按列表位置重写 sort_order，不读 r.sort_order。
    by_id = {r.id: r for r in current}
    ordered: list = []
    for item in planned:
        if item["id"] == _NEW_ROW_KEY:
            # 新行由 preview_helpers.new_row_instance 按 sheet 造**未保存的 ORM 实例**
            # （不能用 SimpleNamespace）：detach_rows 会对它调 db.expunge()，那要求
            # 参数是映射实例。
            row = new_row_instance(session.id, req.sheet, new_fields)
        else:
            row = by_id[item["id"]]
        ordered.append(row)

    await _bulk_upsert_sheet(db, session_id, user, req.sheet, ordered)
    # _bulk_upsert_sheet 委托到的 bulk_replace_sheet **不提交**（那是"单事务保存"的分工），
    # 故这里必须显式提交 —— 否则 get_db 结束时未提交的事务会被回滚，本端点写库静默失效。
    await db.commit()

    # ── 重建并返回与 GET /preview 同形的响应 ──
    coord_out: dict = {}
    wb = await build_budget_workbook(db, session, coord_out=coord_out)
    snapshot = workbook_to_univer_snapshot(
        wb,
        workbook_id=f"quota-budget-{session_id}",
        name=f"{session.project_name or '预算表'}.xlsx",
    )
    return {
        "snapshot": snapshot,
        "editable": coord_out.get("editable") or {},
        "coord_map": coord_out.get("coord_map") or {},
        "applied": True,
        "generated_at": _to_iso(datetime.datetime.now(datetime.timezone.utc)),
    }


def _session_to_out(s: AgentSession) -> AgentSessionOut:
    confirmed = s.equipment_confirmed or []
    raw = s.equipment_raw or []
    out = AgentSessionOut(
        id=s.id,
        project_id=s.project_id,
        project_name=s.project_name or "",
        status=s.status,
        current_item_idx=s.current_item_idx,
        total_items=s.total_items,
        equipment_raw=raw,
        equipment_confirmed=confirmed,
        materials_raw=s.materials_raw or [],
        materials_confirmed=s.materials_confirmed if isinstance(s.materials_confirmed, dict) else {},
    )
    # 把 datetime 转成带 tz 的 ISO 字符串，避免前端 new Date(...) 误解析
    out.created_at = _to_iso(s.created_at)
    return out
