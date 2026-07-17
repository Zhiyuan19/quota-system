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

from app.config import LLM_SUPPORTS_REASONING
from app.config import OPENAI_API_KEY as _ENV_OPENAI_API_KEY
from app.config import OPENAI_BASE_URL as _ENV_OPENAI_BASE_URL
from app.config import LLM_MODEL as _ENV_LLM_MODEL
from app.agent.models import AgentSession, AgentMessage, UserLLMConfig
from app.services.encryption import decrypt_api_key


def sse_event(event: str, **fields) -> bytes:
    """SSE event 序列化（ensure_ascii=False 保中文不被 \\uXXXX 转义）"""
    return f"event: {event}\ndata: {json.dumps(fields, ensure_ascii=False)}\n\n".encode("utf-8")


async def _resolve_llm_config(db_session, user_id: int) -> tuple[str, str, str]:
    """从 UserLLMConfig 表读当前用户的激活配置（解密 api_key）。
    若没有 → fallback 到 .env 的 OPENAI_API_KEY / OPENAI_BASE_URL / LLM_MODEL。
    """
    try:
        from sqlalchemy import select
        row = (await db_session.execute(
            select(UserLLMConfig).where(
                UserLLMConfig.user_id == user_id,
                UserLLMConfig.is_active == True,
            )
        )).scalar_one_or_none()
        if row:
            plain_key = decrypt_api_key(row.api_key_encrypted or "")
            return (
                plain_key or _ENV_OPENAI_API_KEY,
                row.base_url or _ENV_OPENAI_BASE_URL,
                row.model or _ENV_LLM_MODEL,
            )
    except Exception as e:
        logger.warning("resolve_llm_config failed, fallback to .env: %s", e)
    return (_ENV_OPENAI_API_KEY, _ENV_OPENAI_BASE_URL, _ENV_LLM_MODEL)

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
        "tools.quota.quota_budget_edit",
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
- quota_update_equipment: 用户要求修改设备信息时调用（可改字段：机房 room、等级 grade、采购状态 purchase_status、安装方式 install_method、调测方式 commissioning_method、是否算工程量 include_in_budget、接口板数 board_total）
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
            "include_in_budget": bool(e.get("include_in_budget", True)),
            "board_total": e.get("board_total"),  # 可能为 None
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
            if "include_in_budget" in c:
                entry["include_in_budget"] = bool(c["include_in_budget"])
            if "board_total" in c:
                entry["board_total"] = c["board_total"]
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
    on_event=None,
) -> dict | None:
    """执行一轮 agent 对话（兼容原 orchestrator.run_agent_turn 接口）

    - on_event=None（默认）：保持旧行为，返回 dict 给调用者。
    - on_event=async callback：流式模式，每条 SSE event 通过
        `await on_event(bytes_payload)` 推给前端；本函数返回 None。
        LLM 调用改用 stream=True，按 token / 工具事件实时推送。
    """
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

    # 解析用户级 LLM 配置（DB 里 is_active=true 的那条；fallback 到 .env）
    llm_api_key, llm_base_url, llm_model = await _resolve_llm_config(
        db_session, agent_session.user_id,
    )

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
    # 历史 tool_call_id 重新编号 — 避免 MiniMax/DeepSeek 等 provider
    # 对当次响应外历史 tool_call_id 的 "not found" 校验
    new_id_counter = 0
    # 1) 第一遍：按出现顺序给每个历史 tool_call 分配新 id 并建映射
    id_remap: dict[str, str] = {}
    for msg in messages_list:
        if msg.role == "assistant" and msg.tool_calls:
            for tc in msg.tool_calls:
                old_id = tc.get("id", "") if isinstance(tc, dict) else ""
                if old_id and old_id not in id_remap:
                    id_remap[old_id] = f"call_local_{new_id_counter}"
                    new_id_counter += 1
        elif msg.role == "tool" and msg.tool_call_id and msg.tool_call_id not in id_remap:
            id_remap[msg.tool_call_id] = f"call_local_{new_id_counter}"
            new_id_counter += 1

    # 2) 第二遍：按 messages_list 顺序重建 messages，统一用新 id
    for msg in messages_list:
        if msg.role == "tool":
            new_id = id_remap.get(msg.tool_call_id, msg.tool_call_id)
            messages.append({"role": "tool", "tool_call_id": new_id, "content": msg.content})
        elif msg.role == "assistant":
            entry = {"role": "assistant", "content": msg.content or None}
            if msg.tool_calls:
                new_tool_calls = []
                for tc in msg.tool_calls:
                    old_id = tc.get("id", "") if isinstance(tc, dict) else ""
                    new_tc_id = id_remap.get(old_id, old_id) if old_id else f"call_local_{new_id_counter}"
                    if not old_id:
                        new_id_counter += 1
                    new_tool_calls.append({**tc, "id": new_tc_id})
                entry["tool_calls"] = new_tool_calls
            if LLM_SUPPORTS_REASONING:
                entry["reasoning_content"] = msg.reasoning_content or ""
            messages.append(entry)
        else:
            messages.append({"role": msg.role, "content": msg.content})
    messages.append({"role": "user", "content": user_message})

    # 提前创建 client（用 per-user LLM 配置）
    client = AsyncOpenAI(api_key=llm_api_key, base_url=llm_base_url or None)

    # 获取 registry 中的工具 schema
    all_tool_names = registry.get_all_tool_names()
    quota_tools = [n for n in all_tool_names if n.startswith("quota_")]

    # LLM 意图识别：查询 vs 修改。查询时不发 quota_update_equipment
    intent_prompt = f'判断用户消息是"查询"还是"修改"。只回复一个词。\n\n用户消息: {user_message}'
    try:
        intent_resp = await client.chat.completions.create(
            model=llm_model, temperature=0,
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

    async def emit(event: str, **fields):
        """流式模式：推 SSE 事件；非流式模式：no-op"""
        if on_event is not None:
            await on_event(sse_event(event, **fields))

    async def call_llm_streaming(client, messages_payload):
        """流式调 LLM：async for chunk 累加 + emit assistant_delta / tool_call。
        完成后返回 (assistant_buf, tool_calls_list, reasoning_content)。
        """
        stream = await client.chat.completions.create(
            model=llm_model,
            messages=messages_payload,
            tools=tools_schema if tools_schema else None,
            tool_choice="auto" if tools_schema else None,
            temperature=0.3,
            timeout=300,
            stream=True,
        )
        assistant_buf = ""
        reasoning_buf = ""
        tool_calls_acc: dict[int, dict] = {}
        async for chunk in stream:
            delta = chunk.choices[0].delta if chunk.choices else None
            if delta is None:
                continue
            content_chunk = getattr(delta, "content", None)
            if content_chunk:
                assistant_buf += content_chunk
                await emit("assistant_delta", content=content_chunk)
            reasoning_chunk = getattr(delta, "reasoning_content", None)
            if reasoning_chunk and LLM_SUPPORTS_REASONING:
                reasoning_buf += reasoning_chunk
                await emit("reasoning_delta", content=reasoning_chunk)
            if delta.tool_calls:
                for tc in delta.tool_calls:
                    slot = tool_calls_acc.setdefault(tc.index, {"id": "", "name": "", "args": ""})
                    if tc.id:
                        slot["id"] = tc.id
                    if tc.function and tc.function.name:
                        slot["name"] = tc.function.name
                    if tc.function and tc.function.arguments:
                        slot["args"] += tc.function.arguments
        final_tool_calls = [
            {"id": v["id"], "type": "function", "function": {"name": v["name"], "arguments": v["args"]}}
            for v in tool_calls_acc.values()
        ]
        return assistant_buf, final_tool_calls, reasoning_buf

    for iteration in range(max_iterations):
        # 每次迭代重建 client，避免 httpx 连接池在 WSL Clash TUN 下出问题
        client = AsyncOpenAI(api_key=llm_api_key, base_url=llm_base_url or None)
        # API 连接重试（DeepSeek / MiniMax 偶发连接错误）
        last_error = None
        assistant_buf = ""
        final_tool_calls: list[dict] = []
        reasoning_content = ""

        for retry in range(3):
            try:
                if on_event is not None:
                    await emit("iteration_start", iteration=iteration)
                    # 流式模式
                    assistant_buf, final_tool_calls, reasoning_content = await call_llm_streaming(
                        client, messages,
                    )
                else:
                    # 旧路径：一次性 await 完整响应
                    response = await client.chat.completions.create(
                        model=llm_model,
                        messages=messages,
                        tools=tools_schema if tools_schema else None,
                        tool_choice="auto" if tools_schema else None,
                        temperature=0.3,
                        timeout=300,
                    )
                    msg = response.choices[0].message
                    assistant_buf = msg.content or ""
                    reasoning_content = getattr(msg, "reasoning_content", None) or ""
                    final_tool_calls = [
                        {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                        for tc in (msg.tool_calls or [])
                    ]
                last_error = None
                break
            except (openai.APIConnectionError, openai.APITimeoutError) as e:
                last_error = e
                logger.warning("API call failed (attempt %d/3): %s", retry + 1, e)
                await asyncio.sleep(2 ** retry)
        if last_error:
            raise last_error

        # 构造 assistant 消息 entry 推回 messages 列表
        entry = {"role": "assistant", "content": assistant_buf or None}
        if final_tool_calls:
            entry["tool_calls"] = final_tool_calls
        messages.append(entry)
        if LLM_SUPPORTS_REASONING:
            messages[-1]["reasoning_content"] = reasoning_content

        # 保存 assistant 消息到 DB（含 tool_calls），立即 commit 让前端轮询可见
        db_session.add(AgentMessage(
            session_id=session_id, role="assistant",
            content=assistant_buf, reasoning_content=reasoning_content,
            tool_calls=final_tool_calls if final_tool_calls else None,
        ))
        await db_session.commit()

        if not final_tool_calls:
            # LLM 没有请求工具 → 这是最终回复
            final_content = assistant_buf
            await emit("final", content=final_content, iteration=iteration)
            break

        # 执行 tool calls（直接 await async handler，避免 registry.dispatch 的线程池跨 event loop 问题）
        for tc in final_tool_calls:
            tc_id = tc["id"]
            fn_name = tc["function"]["name"]
            fn_args_str = tc["function"]["arguments"]
            print(f"[DEBUG hermes_adapter] LLM requested tool: {fn_name}({fn_args_str})")

            # 流式 emit tool_call（先把"调用中"卡片抛给前端）
            await emit("tool_call", id=tc_id, name=fn_name,
                      arguments=fn_args_str, iteration=iteration)

            if fn_name not in tool_name_set:
                result_str = json.dumps({"error": f"Unknown tool: {fn_name}"})
                ok = False
            else:
                try:
                    fn_args = json.loads(fn_args_str)
                except json.JSONDecodeError:
                    fn_args = {}
                # 追踪是否修改了安装/调测方式
                if fn_name == "quota_update_equipment" and ("install_method" in fn_args or "commissioning_method" in fn_args):
                    install_methods_updated = True
                reg_entry = registry.get_entry(fn_name)
                try:
                    if reg_entry and reg_entry.is_async:
                        result_str = await reg_entry.handler(fn_args)
                    elif reg_entry:
                        result_str = reg_entry.handler(fn_args)
                    else:
                        result_str = json.dumps({"error": f"Unknown tool: {fn_name}"})
                    ok = True
                except Exception as e:
                    logger.exception("Tool %s execution error", fn_name)
                    result_str = json.dumps({"error": f"Tool execution failed: {type(e).__name__}: {e}"})
                    ok = False
            print(f"[DEBUG hermes_adapter] tool result: {result_str[:300]}")

            # emit tool_result（带预览摘要）
            preview = result_str if len(result_str) <= 500 else result_str[:500] + f"... ({len(result_str)} chars)"
            await emit("tool_result", tool_call_id=tc_id, name=fn_name,
                      ok=ok, preview=preview, length=len(result_str))

            # 检查是否有 budget_url 在结果中
            try:
                result_data = json.loads(result_str)
                if result_data.get("budget_url"):
                    budget_url = result_data["budget_url"]
            except (json.JSONDecodeError, KeyError):
                pass

            messages.append({
                "role": "tool",
                "tool_call_id": tc_id,
                "content": result_str,
            })
            db_session.add(AgentMessage(
                session_id=session_id, role="tool",
                tool_call_id=tc_id, tool_name=fn_name,
                content=result_str,
            ))
            await db_session.commit()

        await emit("iteration_end", iteration=iteration, tool_calls_count=len(final_tool_calls))

    await db_session.commit()

    confirmed = agent_session.equipment_confirmed or []
    raw = agent_session.equipment_raw or []
    print(f"[DEBUG hermes_adapter] before commit: raw_len={len(raw)} confirmed_len={len(confirmed)} confirmed_items={[c.get('room','')[:30] for c in confirmed if c.get('_confirmed')]}")
    await db_session.commit()
    print(f"[DEBUG hermes_adapter] commit done")

    # 流式模式：推 meta + done 收尾，返回 None
    if on_event is not None:
        await emit("meta",
                   budget_ready=bool(budget_url),
                   budget_url=budget_url,
                   install_methods_updated=install_methods_updated,
                   equipment_list=raw)
        await emit("done")
        return None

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
