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


def _friendly_llm_error(e: Exception) -> str:
    """把模型服务的原始报错变成用户能看懂的一句话。

    MiniMax 出错时返回的是 `data: {"type":"error",...,"unknown error (1000)"}` 这种
    JSON 串，直接甩到气泡里既看不懂也不知道该干什么。5xx 已在 hermes_adapter 里
    退避重试过 3 次，走到这里说明重试也没救回来。
    """
    import openai

    if isinstance(e, openai.APIStatusError):
        tip = "模型服务（MiniMax）临时不可用" if e.status_code >= 500 else f"模型请求被拒绝（{e.status_code}）"
        return f"{tip}，已自动重试 3 次仍失败，请稍后重试。"
    if isinstance(e, (openai.APIConnectionError, openai.APITimeoutError)):
        return "连不上模型服务（网络或代理中断），请检查网络后重试。"
    return f"{type(e).__name__}: {e}"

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
    # 上传即进入「解析中」：start_agent_session 默认 questioning 是给「空白对话会话」用的，
    # 上传图纸时若沿用它，一旦解析流没起来（断网/切页/请求失败），会话就永久停在 questioning
    # ⇒ 前端按它解锁表格，用户看到「能改表但没有任何结论」。真正状态由解析流程收尾时改写。
    session.status = "parsing"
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


class MaterialSheetChoice(BaseModel):
    """用户勾选的耗材表 sheet 名；空列表 = 用默认规则（总表优先，无总表则全表汇总）"""
    sheets: list[str] = []


@router.post("/sessions/{session_id}/material-sheets")
async def set_material_sheets(
    session_id: int,
    req: MaterialSheetChoice,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """重选计入预算的耗材表并重新汇总耗材明细。

    同一份图纸常同时存在「总表」「各机房分表」「一分二表」，全部计入会重复计列。
    这里按用户勾选（未勾选则按默认规则）重新解析耗材表，回写 materials_raw；
    因为行序变了，旧的 ODF 确认（按索引存）必须清空。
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
    if not session.file_path or not Path(session.file_path).exists():
        raise HTTPException(400, "会话缺少设计图纸文件")

    from app.scripts.generate_budget import collect_materials

    try:
        bag = collect_materials(session.file_path, req.sheets)
    except Exception as e:
        logger.exception("material-sheets parse error")
        raise HTTPException(500, f"耗材表解析失败: {e}")

    materials_raw = [
        {
            "type": m.get("type", ""),
            "spec": m.get("spec", ""),
            "quantity": m.get("quantity", 1),
            "unit": m.get("unit", ""),
            "room": m.get("room", ""),
            "sheet": m.get("sheet", ""),
        }
        for m in bag["materials"]
    ]

    from sqlalchemy.orm.attributes import flag_modified
    session.materials_raw = materials_raw
    session.material_sheets = bag["candidates"]
    session.material_sheet_choice = bag["sheets"]
    session.materials_confirmed = {}  # 行序变了，旧 ODF 确认失效
    flag_modified(session, "materials_raw")
    flag_modified(session, "material_sheets")
    flag_modified(session, "material_sheet_choice")
    flag_modified(session, "materials_confirmed")

    shown = "、".join(bag["sheets"]) if bag["sheets"] else "（无）"
    db.add(AgentMessage(
        session_id=session_id,
        role="assistant",
        content=f"✅ 已按你选择的耗材表重新汇总：**{len(materials_raw)} 项**耗材（来源：{shown}）。",
    ))
    await db.commit()
    await db.refresh(session)

    out = _session_to_out(session).model_dump()
    out.update({"ok": True, "count": len(materials_raw), "sheets": bag["sheets"]})
    return out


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
            # 工具调用的配对信息：前端重新进入会话时要靠它们把卡片还原出来
            # （流式时 events 只存在内存里，刷新就没了）
            "tool_call_id": m.tool_call_id,
            "tool_calls": m.tool_calls,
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
                await queue.put(sse_event("error", message=_friendly_llm_error(e), code=500))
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

    # 布线表 ODF 汇总（quota_check_odf 已算好）：决定光端对测是 ×0.5 还是 ×1
    odf_json = output_dir / "odf_summary.json"
    with open(odf_json, "w", encoding="utf-8") as f:
        json.dump(session.odf_summary or {}, f, ensure_ascii=False)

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

    # 临时部署清单只能从原图纸读（sheet「临时部署设备（机房）」），
    # 所以 --rack 必须传，否则 --temp-policy include 读不到清单、临时段静默消失
    rack_args = ["--rack", session.file_path] if session.file_path else []

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "app.scripts.generate_budget",
             "--output-dir", str(output_dir),
             "--project-name", project_name or f"项目_{session_id}",
             "--confirmed", str(confirmed_json),
             "--materials", str(materials_json),
             "--odf", str(odf_json),
             # 临时部署计列口径：用户确认过才 include，否则只算正式部署
             "--temp-policy", (session.temp_policy or "exclude"), *rack_args],
            capture_output=True, text=True, timeout=300,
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
        material_sheets=s.material_sheets or [],
        material_sheet_choice=s.material_sheet_choice or [],
        odf_summary=s.odf_summary if isinstance(s.odf_summary, dict) else {},
    )
    # 把 datetime 转成带 tz 的 ISO 字符串，避免前端 new Date(...) 误解析
    out.created_at = _to_iso(s.created_at)
    return out
