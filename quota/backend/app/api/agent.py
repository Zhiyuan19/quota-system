"""
Agent 聊天 API — 上传装架图 → 交互式确认 → 生成预算
"""
import asyncio
import datetime
import json
import logging
import traceback
from pathlib import Path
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
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, Border, Side
    from io import BytesIO
    from sqlalchemy import select as sql_select
    from app.models import BudgetEntry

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

    # 读 BudgetEntry
    rows = (await db.execute(
        sql_select(BudgetEntry)
        .where(BudgetEntry.agent_session_id == session_id)
        .order_by(BudgetEntry.budget_type, BudgetEntry.id)
    )).scalars().all()

    # 读 BudgetMaterialEntry + BudgetEquipmentEntry
    from app.models import BudgetMaterialEntry, BudgetEquipmentEntry
    mat_rows = (await db.execute(
        sql_select(BudgetMaterialEntry)
        .where(BudgetMaterialEntry.agent_session_id == session_id)
        .order_by(BudgetMaterialEntry.sort_order, BudgetMaterialEntry.id)
    )).scalars().all()
    eq_rows = (await db.execute(
        sql_select(BudgetEquipmentEntry)
        .where(BudgetEquipmentEntry.agent_session_id == session_id)
        .order_by(BudgetEquipmentEntry.sort_order, BudgetEquipmentEntry.id)
    )).scalars().all()

    # 读 equipment_budget_config
    cfg = session.equipment_budget_config or {}
    if isinstance(cfg, str):
        try:
            import json as _json
            cfg = _json.loads(cfg)
        except (ValueError, TypeError):
            cfg = {}
    if not cfg:
        cfg = {"logistics_rate": 0.0517, "warehouse_rate": 0.0364, "delivery_rate": 0.0263}

    # 如果没有 budget_entries，fallback 到旧文件
    if not rows:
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

    # 生成 xlsx
    # 用预算模板作为基底
    from app.scripts.generate_budget import (
        get_template_path, write_table_4_equipment_v2, _clear_template_project_values,
        write_table_4_material, _normalize_material_category,
    )
    from openpyxl import load_workbook
    template_path = get_template_path()
    if template_path.exists():
        wb = load_workbook(str(template_path), data_only=False)
        # 清空参数表/表五项目值
        for _sn in ["参数表", "表五"]:
            if _sn in wb.sheetnames:
                _clear_template_project_values(wb[_sn], _sn)
    else:
        wb = Workbook()
    construction_rows = [r for r in rows if r.budget_type == "construction"]
    instrument_rows = [r for r in rows if r.budget_type == "instrument"]

    # ── 表四主材 ──（复用模板 sheet，不再删表）
    if mat_rows:
        materials_data = [
            {
                "material_name": r.material_name,
                "material_spec": r.material_spec or "",
                "unit": r.unit or "",
                "quantity": r.quantity or 0,
                "unit_price": r.unit_price or 0,
                "supply_type": r.supply_type or "甲供材料",
                "material_category": _normalize_material_category(r.material_category),
                "remark": r.remark or "",
            }
            for r in mat_rows
        ]
        try:
            write_table_4_material(wb, materials_data, project_name=session.project_name or "")
        except ValueError as e:
            raise HTTPException(500, str(e))

    # ── 表四设备（对齐预算模板五级结构）──
    if eq_rows:
        equipment_data = [
            {
                "equipment_name": r.equipment_name,
                "equipment_spec": r.equipment_spec or "",
                "unit": r.unit or "",
                "quantity": r.quantity or 0,
                "unit_price": r.unit_price or 0,
                "material_code": r.material_code or "",
                "needs_installation": bool(r.needs_installation) if r.needs_installation is not None else True,
                "equipment_category": r.equipment_category or "二",
                "remark": r.remark or "",
            }
            for r in eq_rows
        ]
        write_table_4_equipment_v2(wb, equipment_data, cfg)
    elif "表四设备" in wb.sheetnames:
        # 无设备数据：保留模板空结构
        pass

    _BOLD = Font(bold=True, size=11)
    _CENTER = Alignment(horizontal="center", vertical="center")
    _HEADER_BOTTOM = Border(bottom=Side(style="thin"))

    def _header_row(ws, row_num, headers):
        for ci, h in enumerate(headers, 1):
            c = ws.cell(row=row_num, column=ci, value=h)
            c.font = _BOLD
            c.alignment = _CENTER
            c.border = _HEADER_BOTTOM

    def _data_cell(ws, row_num, col, value):
        c = ws.cell(row=row_num, column=col, value=value)
        return c

    # 表三甲
    if construction_rows:
        if "表三甲" in wb.sheetnames:
            del wb["表三甲"]
        ws = wb.create_sheet("表三甲")
        ws.merge_cells("A1:H1")
        ws["A1"] = "建筑安装工程量预算表（表三）甲"
        ws["A1"].font = Font(bold=True, size=14)
        ws.merge_cells("A2:H2")
        ws["A2"] = f"项目名称: {session.project_name or f'项目_{session_id}'}"

        headers = ["序号", "定额编号", "项目名称", "单位", "数量",
                    "技工(工日)", "普工(工日)", "技工合计", "普工合计"]
        _header_row(ws, 4, headers)
        r = 5
        grand_skilled = 0
        grand_unskilled = 0
        grand_skilled_total = 0
        grand_unskilled_total = 0
        grand_total = 0
        for i, e in enumerate(construction_rows):
            _data_cell(ws, r, 1, i + 1)
            _data_cell(ws, r, 2, e.quota_no)
            _data_cell(ws, r, 3, e.quota_name)
            _data_cell(ws, r, 4, e.unit)
            _data_cell(ws, r, 5, e.quantity)
            _data_cell(ws, r, 6, round(e.skilled_days or 0, 2))
            _data_cell(ws, r, 7, round(e.unskilled_days or 0, 2))
            row_skilled_total = round((e.skilled_days or 0) * (e.quantity or 0), 2)
            row_unskilled_total = round((e.unskilled_days or 0) * (e.quantity or 0), 2)
            _data_cell(ws, r, 8, row_skilled_total)
            _data_cell(ws, r, 9, row_unskilled_total)
            grand_skilled += e.skilled_days or 0
            grand_unskilled += e.unskilled_days or 0
            grand_skilled_total += row_skilled_total
            grand_unskilled_total += row_unskilled_total
            grand_total += e.total_cost or 0
            r += 1
        # 合计行
        _data_cell(ws, r, 1, "合计").font = _BOLD
        _data_cell(ws, r, 6, round(grand_skilled, 2)).font = _BOLD
        _data_cell(ws, r, 7, round(grand_unskilled, 2)).font = _BOLD
        _data_cell(ws, r, 8, round(grand_skilled_total, 2)).font = _BOLD
        _data_cell(ws, r, 9, round(grand_unskilled_total, 2)).font = _BOLD
        _data_cell(ws, r, 8, round(grand_total, 2)).font = _BOLD
        col_widths = {"A": 8, "B": 14, "C": 40, "D": 10, "E": 10,
                      "F": 12, "G": 12, "H": 12, "I": 12}
        for col, w in col_widths.items():
            ws.column_dimensions[col].width = w

    # 表三丙
    if instrument_rows:
        if "表三丙" in wb.sheetnames:
            del wb["表三丙"]
        ws = wb.create_sheet("表三丙")
        ws.merge_cells("A1:G1")
        ws["A1"] = "建筑安装工程仪器仪表使用费预算表（表三）丙"
        ws["A1"].font = Font(bold=True, size=14)
        ws.merge_cells("A2:G2")
        ws["A2"] = f"项目名称: {session.project_name or f'项目_{session_id}'}"

        headers = ["序号", "定额编号", "项目名称", "单位", "数量",
                     "仪表名称", "台班定额", "单价(元)", "台班合计", "合价(元)"]
        _header_row(ws, 4, headers)
        r = 5
        grand_instr = 0
        grand_total = 0
        for i, e in enumerate(instrument_rows):
            _data_cell(ws, r, 1, i + 1)
            _data_cell(ws, r, 2, e.quota_no)
            _data_cell(ws, r, 3, e.quota_name)
            _data_cell(ws, r, 4, e.unit)
            _data_cell(ws, r, 5, e.quantity)
            _data_cell(ws, r, 6, e.machine_name or "")
            _data_cell(ws, r, 7, round(e.machine_qty_per_unit or 0, 4))
            _data_cell(ws, r, 8, round(e.machine_unit_price or 0, 2))
            _data_cell(ws, r, 9, round(e.instrument_cost or 0, 2))
            _data_cell(ws, r, 10, round(e.total_cost or 0, 2))
            grand_instr += e.instrument_cost or 0
            grand_total += e.total_cost or 0
            r += 1
        _data_cell(ws, r, 1, "合计").font = _BOLD
        ws.cell(row=r, column=9).value = round(grand_instr, 2)
        ws.cell(row=r, column=9).font = _BOLD
        ws.cell(row=r, column=10).value = round(grand_total, 2)
        ws.cell(row=r, column=10).font = _BOLD
        for col, w in {"A": 8, "B": 14, "C": 40, "D": 10, "E": 10,
                        "F": 24, "G": 10, "H": 10, "I": 10, "J": 12}.items():
            ws.column_dimensions[col].width = w

    # ── 集成工作量细表 sheet 填充（从 integration_workload_entries 读 DB 行重建）──
    # 无论数据是否为空都调用 fill：空列表会清空数据区，避免残留；填充失败直接
    # re-raise 让下载返回 500（而非静默返回一个缺数据/破损的预算表）。
    if "集成工作量细表" in wb.sheetnames:
        from app.models import IntegrationWorkloadEntry
        from app.scripts.integration_workload import fill_integration_workload_sheet
        _wl_rows = (await db.execute(
            sql_select(IntegrationWorkloadEntry)
            .where(IntegrationWorkloadEntry.agent_session_id == session_id)
            .order_by(IntegrationWorkloadEntry.sort_order, IntegrationWorkloadEntry.id)
        )).scalars().all()
        _wl_payload = [{
            "device_name": r.device_name or "",
            "work_item": r.work_item or "",
            "attr": r.attr or "",
            "unit": r.unit or "",
            "quantity": r.quantity or 0,
            "unit_days": r.unit_days or 0,
            "total_days": r.total_days or 0,
        } for r in _wl_rows]
        try:
            fill_integration_workload_sheet(wb["集成工作量细表"], _wl_payload)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("集成工作量细表填充失败，下载中止")
            raise

    # ── 重排 sheet 顺序与预算模板一致 ──
    # 表三甲/表三丙 在此函数里 del 后 create_sheet 重建，默认被追加到末尾，
    # 破坏模板顺序（表三甲/表三乙/表三丙 应相邻且在表四主材之前）。
    # 保存前按模板 sheetnames 重排 wb._sheets，使下载文件的 sheet 顺序恒等于模板。
    try:
        from openpyxl import load_workbook as _reload
        _tpl = _reload(str(get_template_path()), read_only=True)
        _order = _tpl.sheetnames
        _by_title = {ws.title: ws for ws in wb._sheets}
        wb._sheets = [_by_title[t] for t in _order if t in _by_title]
    except Exception:
        pass  # 重排失败则维持当前顺序，不影响文件生成

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)

    return StreamingResponse(
        bio,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{url_quote('预算表.xlsx')}"},
    )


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
