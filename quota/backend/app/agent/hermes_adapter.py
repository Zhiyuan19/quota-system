"""
Hermes Agent 适配器 — 轻量 agent 循环，使用 Hermes registry 注册工具

保持与现有 orchestrator.run_agent_turn() 兼容的接口，
内部使用 Hermes 的工具注册中心 + 自动多轮 tool calling。
"""
import asyncio
import json
import logging
import contextvars
import sys
from typing import Any

import openai
from openai import AsyncOpenAI

from app.config import OPENAI_API_KEY, OPENAI_BASE_URL, LLM_MODEL, LLM_SUPPORTS_REASONING
from app.agent.models import AgentSession, AgentMessage

# 关键修复：确保 `tools.xxx` 和 `app.agent.hermes.tools.xxx` 是同一个模块，
# 避免 registry 单例被分裂成两个实例导致工具注册不可见。
import app.agent.hermes.tools          # noqa: E402
import app.agent.hermes.tools.registry # noqa: E402
sys.modules.setdefault("tools", app.agent.hermes.tools)
sys.modules.setdefault("tools.registry", app.agent.hermes.tools.registry)

from app.agent.hermes.tools.registry import registry, discover_builtin_tools

logger = logging.getLogger(__name__)

# Context vars for injecting DB session into Hermes tool handlers
db_ctx: contextvars.ContextVar = contextvars.ContextVar("db_ctx")
session_ctx: contextvars.ContextVar = contextvars.ContextVar("session_ctx")
install_methods_ctx: contextvars.ContextVar = contextvars.ContextVar("install_methods_ctx")

# 发现并注册所有 Hermes 工具（包括 quota 工具和内置工具）
_initialized = False


def ensure_tools_discovered():
    global _initialized
    print(f"[DEBUG ensure_tools_discovered] _initialized={_initialized}")
    if not _initialized:
        print("[DEBUG ensure_tools_discovered] calling discover_builtin_tools...")
        discover_builtin_tools()
        print(f"[DEBUG ensure_tools_discovered] after discover: tools={registry.get_all_tool_names()}")
        # 显式导入 quota 工具（在 hermes/tools/quota/ 子目录中）
        _import_quota_tools()
        print(f"[DEBUG ensure_tools_discovered] after quota import: tools={registry.get_all_tool_names()}")
        _initialized = True


def _import_quota_tools():
    """导入 quota 工具模块，触发 registry.register()"""
    import importlib, traceback
    for mod_name in [
        "tools.quota.quota_equipment",
        "tools.quota.quota_material",
        "tools.quota.quota_budget",
        "tools.quota.quota_query",
        "tools.quota.quota_state",
        "tools.quota.quota_rooms",
        "tools.quota.quota_parse",
        "tools.quota.quota_boards",
        "tools.quota.quota_odf",
    ]:
        try:
            importlib.import_module(mod_name)
            print(f"[DEBUG _import_quota_tools] imported {mod_name}")
        except Exception as e:
            print(f"[DEBUG _import_quota_tools] FAILED {mod_name}: {e}")
            traceback.print_exc()


# 原 orchestrator 的 system prompt
SYSTEM_PROMPT = """你是通信工程预算生成助手，专门协助用户通过装架图生成工程预算表。

你的工作流程:
1. 用户上传装架图后，系统已自动解析出设备清单和耗材表，显示在右侧表格中
2. 用户可能在聊天中问你对设备的疑问，或者要求修改某个设备/耗材信息
3. 当用户要求修改设备信息时，使用 quota_update_equipment 工具
4. 当用户要求修改耗材信息时，使用 quota_update_material 工具
5. 当用户说"生成预算表"时，使用 quota_generate_budget 工具
6. 用户可能通过右侧表格批量编辑，不需要在对话中逐项确认
7. 用户可以通过右侧表格批量确认全部设备信息和耗材信息，这些操作不经过 LLM
8. 当用户询问"现在有哪些设备/耗材"、"表格里有什么"等需要查看当前数据的问题时，必须先调用 quota_get_session_state 获取最新数据，因为用户可能通过表格做了修改
9. 自动分析规则：
   - 分析阶段直接执行所有操作（采购状态、机房推断、接口板统计），不需要征求用户同意
   - 分析到需要修改的数据时直接调工具修改，不要问"是否同意"
   - 每一步完成后用一句话说明当前进展即可，不要长篇总结
   - 用户手动修改过的数据不要覆盖

可用的操作:
- quota_get_session_state: 查询当前设备和耗材表格的最新数据（用户问表格内容时必须先用此工具）
- quota_update_equipment: 用户要求修改设备信息时调用（如改机房、等级、采购状态、安装方式、调测方式）
- quota_update_material: 用户要求修改耗材信息时调用（如改类型、规格、数量、ODF）
- quota_generate_budget: 生成预算表 XLSX 文件（用户确认所有信息后要求生成预算时调用）
- quota_query_mapping: 查询设备映射规则

用友好的中文回答。"""


def _build_context(agent_session: AgentSession) -> str:
    """构建当前状态上下文（设备 + 耗材），合并 raw + confirmed"""
    raw = agent_session.equipment_raw or []
    confirmed = agent_session.equipment_confirmed or []
    materials_raw = agent_session.materials_raw or []
    materials_confirmed = agent_session.materials_confirmed or {}

    # 合并设备 raw + confirmed（始终显示所有字段，避免 LLM 误以为缺失）
    equipment_list = []
    for i, e in enumerate(raw):
        entry = {
            "index": i,
            "name": str(e.get("name", "")),
            "raw_spec": str(e.get("raw_spec", e.get("spec", "")))[:200],
            "quantity": e.get("quantity", 1),
            "unit": str(e.get("unit", "")),
            "category": str(e.get("category", "")),
            "room": str(e.get("room", "")),
            "equipment_type": str(e.get("equipment_type", "")),
            "grade": str(e.get("grade", "")),
            "purchase_status": str(e.get("purchase_status", "new")),
            "install_method": "",
            "commissioning_method": "",
            "_confirmed": False,
        }
        if i < len(confirmed) and confirmed[i]:
            c = confirmed[i]
            entry["room"] = c.get("room", entry["room"])
            entry["equipment_type"] = c.get("equipment_type", entry["equipment_type"])
            entry["grade"] = c.get("grade", entry["grade"])
            entry["purchase_status"] = c.get("purchase_status", entry["purchase_status"])
            entry["install_method"] = c.get("install_method", "")
            entry["commissioning_method"] = c.get("commissioning_method", "")
            entry["_confirmed"] = c.get("_confirmed", False)
        equipment_list.append(entry)

    # 合并耗材 raw + confirmed
    materials_list = []
    for i, m in enumerate(materials_raw):
        entry = {
            "index": i,
            "type": str(m.get("type", "")),
            "spec": str(m.get("spec", ""))[:200],
            "quantity": m.get("quantity", 1),
            "unit": str(m.get("unit", "")),
        }
        mc = materials_confirmed.get(str(i), {}) if isinstance(materials_confirmed, dict) else {}
        if mc:
            entry["odf"] = mc.get("odf", False)
            if mc.get("type"): entry["type"] = mc["type"]
            if mc.get("spec"): entry["spec"] = str(mc["spec"])[:200]
            if mc.get("quantity"): entry["quantity"] = mc["quantity"]
            if mc.get("unit"): entry["unit"] = mc["unit"]
        materials_list.append(entry)

    # 检测搬迁对照表
    relocation_info = []
    try:
        fp = getattr(agent_session, "file_path", "")
        if fp:
            import pandas as pd
            xls = pd.ExcelFile(fp)
            for sn in xls.sheet_names:
                if "搬迁" in sn and ("对照" in sn or "前" in sn):
                    df = pd.read_excel(fp, sheet_name=sn, header=None)
                    for _, row in df.iterrows():
                        vals = [str(v) for v in row if pd.notna(v)]
                        text = " | ".join(vals)
                        if "搬迁后机房" in text or "搬迁后设备" in text:
                            continue
                        if any(("搬迁后" in str(v)) for v in row if pd.notna(v)):
                            relocation_info.append(text[:150])
    except Exception:
        pass

    context = {
        "equipment": {
            "total": len(equipment_list),
            "confirmed_count": len([e for e in equipment_list if e.get("_confirmed")]),
            "items": equipment_list,
        },
        "materials": {
            "total": len(materials_list),
            "items": materials_list,
        },
    }
    if relocation_info:
        context["relocation_devices"] = relocation_info
    return json.dumps(context, ensure_ascii=False, indent=2, default=str)


async def run_agent_turn(
    session_id: int,
    user_message: str,
    db_session: Any,
    install_methods: list[dict] | None = None,
) -> dict:
    """执行一轮 agent 对话（兼容原 orchestrator.run_agent_turn 接口）"""
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    ensure_tools_discovered()

    result = await db_session.execute(
        select(AgentSession)
        .where(AgentSession.id == session_id)
        .options(selectinload(AgentSession.messages))
    )
    agent_session = result.unique().scalar_one_or_none()
    if not agent_session:
        return {"error": "session not found"}

    # 保存用户消息
    db_session.add(AgentMessage(
        session_id=session_id, role="user", content=user_message,
    ))

    # 设置上下文
    db_ctx.set(db_session)
    session_ctx.set(agent_session)
    install_methods_ctx.set(install_methods or [])

    # 构建消息列表
    messages_list = list(agent_session.messages)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    # 添加当前状态
    messages.append({"role": "system", "content": "当前状态: " + _build_context(agent_session)})
    # 添加历史消息
    for msg in messages_list:
        if msg.role == "tool":
            messages.append({"role": "tool", "tool_call_id": msg.tool_call_id, "content": msg.content})
        elif msg.role == "assistant":
            entry = {"role": "assistant", "content": msg.content or None}
            if msg.tool_calls:
                entry["tool_calls"] = msg.tool_calls
            if LLM_SUPPORTS_REASONING:
                entry["reasoning_content"] = msg.reasoning_content or ""
            messages.append(entry)
        else:
            messages.append({"role": msg.role, "content": msg.content})
    messages.append({"role": "user", "content": user_message})

    # 提前创建 client
    client = AsyncOpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL or None)

    # 获取 registry 中的工具 schema
    all_tool_names = registry.get_all_tool_names()
    quota_tools = [n for n in all_tool_names if n.startswith("quota_")]

    # LLM 意图识别：查询 vs 修改。查询时不发 quota_update_equipment
    intent_prompt = f'判断用户消息是"查询"还是"修改"。只回复一个词。\n\n用户消息: {user_message}'
    try:
        intent_resp = await client.chat.completions.create(
            model=LLM_MODEL, temperature=0,
            messages=[{"role": "user", "content": intent_prompt}],
            max_tokens=10,
        )
        intent = intent_resp.choices[0].message.content.strip()
        if "查询" in intent:
            quota_tools = [n for n in quota_tools if n != "quota_update_equipment"]
            print(f"[DEBUG intent] LLM classified as QUERY, removing quota_update_equipment")
        else:
            print(f"[DEBUG intent] LLM classified as MODIFY, keeping all tools")
    except Exception:
        pass  # 意图识别失败不影响主流程

    tools_schema = registry.get_definitions(set(quota_tools), quiet=True)
    tool_name_set = set(quota_tools)
    max_iterations = 25
    final_content = ""
    budget_url = ""
    install_methods_updated = False

    for iteration in range(max_iterations):
        # 每次迭代重建 client，避免 httpx 连接池在 WSL Clash TUN 下出问题
        client = AsyncOpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL or None)
        # API 连接重试（DeepSeek 偶发连接错误）
        last_error = None
        for retry in range(3):
            try:
                response = await client.chat.completions.create(
                    model=LLM_MODEL,
                    messages=messages,
                    tools=tools_schema if tools_schema else None,
                    tool_choice="auto" if tools_schema else None,
                    temperature=0.3,
                    timeout=300,
                )
                last_error = None
                break
            except (openai.APIConnectionError, openai.APITimeoutError) as e:
                last_error = e
                logger.warning("API call failed (attempt %d/3): %s", retry + 1, e)
                await asyncio.sleep(2 ** retry)
        if last_error:
            raise last_error

        choice = response.choices[0]
        msg = choice.message
        reasoning_content = getattr(msg, "reasoning_content", None) or ""

        entry = {"role": "assistant", "content": msg.content or None}
        if msg.tool_calls:
            entry["tool_calls"] = [
                {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in msg.tool_calls
            ]
        messages.append(entry)
        if LLM_SUPPORTS_REASONING:
            messages[-1]["reasoning_content"] = reasoning_content

        # 保存 assistant 消息到 DB（含 tool_calls），立即 commit 让前端轮询可见
        db_session.add(AgentMessage(
            session_id=session_id, role="assistant",
            content=msg.content or "", reasoning_content=reasoning_content,
            tool_calls=[
                {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in (msg.tool_calls or [])
            ] if msg.tool_calls else None,
        ))
        await db_session.commit()

        if not msg.tool_calls:
            # LLM 没有请求工具 → 这是最终回复
            final_content = msg.content or ""
            break

        # 执行 tool calls（直接 await async handler，避免 registry.dispatch 的线程池跨 event loop 问题）
        for tc in msg.tool_calls:
            fn_name = tc.function.name
            print(f"[DEBUG hermes_adapter] LLM requested tool: {fn_name}({tc.function.arguments})")
            if fn_name not in tool_name_set:
                result_str = json.dumps({"error": f"Unknown tool: {fn_name}"})
            else:
                try:
                    fn_args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    fn_args = {}
                # 追踪是否修改了安装/调测方式
                if fn_name == "quota_update_equipment" and ("install_method" in fn_args or "commissioning_method" in fn_args):
                    install_methods_updated = True
                entry = registry.get_entry(fn_name)
                try:
                    if entry and entry.is_async:
                        result_str = await entry.handler(fn_args)
                    elif entry:
                        result_str = entry.handler(fn_args)
                    else:
                        result_str = json.dumps({"error": f"Unknown tool: {fn_name}"})
                except Exception as e:
                    logger.exception("Tool %s execution error", fn_name)
                    result_str = json.dumps({"error": f"Tool execution failed: {type(e).__name__}: {e}"})
            print(f"[DEBUG hermes_adapter] tool result: {result_str[:300]}")

            # 检查是否有 budget_url 在结果中
            try:
                result_data = json.loads(result_str)
                if result_data.get("budget_url"):
                    budget_url = result_data["budget_url"]
            except (json.JSONDecodeError, KeyError):
                pass

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result_str,
            })
            db_session.add(AgentMessage(
                session_id=session_id, role="tool",
                tool_call_id=tc.id, tool_name=fn_name,
                content=result_str,
            ))
            await db_session.commit()

    await db_session.commit()

    confirmed = agent_session.equipment_confirmed or []
    raw = agent_session.equipment_raw or []
    print(f"[DEBUG hermes_adapter] before commit: raw_len={len(raw)} confirmed_len={len(confirmed)} confirmed_items={[c.get('room','')[:30] for c in confirmed if c.get('_confirmed')]}")
    await db_session.commit()
    print(f"[DEBUG hermes_adapter] commit done")

    return {
        "session_id": session_id,
        "role": "assistant",
        "content": final_content,
        "need_input": agent_session.status == "questioning",
        "done": agent_session.status == "generating" or bool(budget_url),
        "budget_ready": bool(budget_url),
        "budget_url": budget_url,
        "equipment_list": raw,
        "confirmed_count": len([c for c in confirmed if c.get("_confirmed")]),
        "total_items": len(raw),
        "install_methods_updated": install_methods_updated,
    }
