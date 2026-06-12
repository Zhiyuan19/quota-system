"""
Agent 编排器 — 使用 LLM function calling 驱动装架图解析问答流程

流程:
  1. parse: 调用 RackParser 提取设备+耗材
  2. questioning: 逐项向用户确认位置/等级/新购状态
  3. generating: 调用 MappingGenerator 生成预算表
"""
import json
import copy
import subprocess
import sys
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from openai import AsyncOpenAI

from app.config import OPENAI_API_KEY, OPENAI_BASE_URL, LLM_MODEL
from app.agent.models import AgentSession, AgentMessage


# ─── 工具定义 ───────────────────────────────────────────────

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "update_equipment_info",
            "description": "更新某个设备的信息（位置、等级、采购状态、安装方式、调测方式）。严格遵守：install_method和commissioning_method完全独立，用户只要求改其中一个时，绝对不要同时传两个参数。例如用户说「安装方式改为厂家直装」，只传install_method，不要动commissioning_method。",
            "parameters": {
                "type": "object",
                "properties": {
                    "item_index": {
                        "type": "integer",
                        "description": "设备序号（从0开始）"
                    },
                    "room": {
                        "type": "string",
                        "description": "机房位置，如 A2栋四层综合机房06"
                    },
                    "grade": {
                        "type": "string",
                        "enum": ["high", "mid", "low"],
                        "description": "设备等级"
                    },
                    "purchase_status": {
                        "type": "string",
                        "enum": ["new", "existing", "relocation"],
                        "description": "采购状态: new=新购, existing=利旧, relocation=搬迁"
                    },
                    "install_method": {
                        "type": "string",
                        "enum": ["工程队安装", "厂家直装"],
                        "description": "仅控制安装（硬件安装）步骤的工日百分比。工程队安装=100%%, 厂家直装=30%%。与调测方式无关，不要同时修改调测方式。"
                    },
                    "commissioning_method": {
                        "type": "string",
                        "enum": ["工程队调测", "厂家调测"],
                        "description": "仅控制调测（软件调试）步骤的工日百分比。工程队调测=100%%, 厂家调测=30%%。与安装方式完全独立，用户说改安装方式时不要传此参数。"
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "update_material_info",
            "description": "更新某个耗材的类型、规格、数量、单位或ODF状态。用户通过对话要求修改耗材时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "item_index": {
                        "type": "integer",
                        "description": "耗材序号（从0开始）"
                    },
                    "type": {
                        "type": "string",
                        "description": "耗材类型，如 尾纤、跳纤、光模块等"
                    },
                    "spec": {
                        "type": "string",
                        "description": "规格型号"
                    },
                    "quantity": {
                        "type": "number",
                        "description": "数量"
                    },
                    "unit": {
                        "type": "string",
                        "description": "单位，如 根、条、个"
                    },
                    "odf": {
                        "type": "boolean",
                        "description": "是否接ODF"
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "generate_budget",
            "description": "生成预算表 XLSX 文件。用户所有信息确认完毕后要求生成预算时调用。",
            "parameters": {
                "type": "object",
                "properties": {}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "set_equipment_purchase_status",
            "description": "批量设置设备的采购状态（新购/利旧/搬迁）。根据设备名称和规格信息分析判断。支持拆分：同一行有多个不同采购状态的设备时，分多次传同一index并指定各自的quantity。",
            "parameters": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "index": {"type": "integer"},
                                "purchase_status": {"type": "string", "enum": ["new", "existing", "relocation"]},
                                "quantity": {"type": "number", "description": "本状态对应的设备数量，不传则用原数量"},
                                "name": {"type": "string", "description": "拆分后可选的设备名称后缀用于区分"}
                            },
                            "required": ["index", "purchase_status"]
                        }
                    }
                },
                "required": ["items"]
            }
        }
    }
]

SYSTEM_PROMPT = """你是通信工程预算生成助手，专门协助用户通过装架图生成工程预算表。

你的工作流程:
1. 用户上传装架图后，系统已自动解析出设备清单和耗材表，显示在右侧表格中。上传后会有人告诉你「请分析设备采购状态」，此时你需要调用 set_equipment_purchase_status 分析每台设备的采购状态（新购/利旧/搬迁）。
   - 根据设备名称、规格等信息判断
   - 对于同一行混合了不同采购状态的设备（如"1新购1利旧"），用拆分功能分开
2. 用户直接在右侧表格中填写机房位置、等级、采购状态等信息，然后点击「确认全部设备信息」
3. 你可以回答用户对设备的疑问，比如建议等级、解释设备用途等
4. 设备和耗材确认完毕后，用户会告诉你「生成预算表」，此时调用 generate_budget

可用的操作:
- update_equipment_info: 用户要求修改设备信息时调用（如改机房、等级、采购状态、安装方式、调测方式）
- update_material_info: 用户要求修改耗材信息时调用（如改类型、规格、数量、ODF）
- generate_budget: 生成预算表 XLSX 文件（用户确认所有信息后要求生成预算时调用）

重要约束——严格遵守：
1. 安装方式（install_method）可选值：["工程队安装", "厂家直装"]
2. 调测方式（commissioning_method）可选值：["工程队调测", "厂家调测"] — 值跟安装方式不同，不要搞混
3. 用户说"安装方式改为厂家直装"时，只传 install_method，不传 commissioning_method
4. 用户说"调测方式改为厂家调测"时，只传 commissioning_method，不传 install_method
5. 除非用户明确说"安装和调测都改"，否则一次只改一个

其他注意：
- 用户通过右侧表格批量编辑，不需要在对话中逐项确认
- 用友好的中文回答
- 如果用户不确定设备参数（如等级），根据 spec 信息给出合理建议"""


# ─── Agent 客户端 ───────────────────────────────────────────

def _get_client():
    return AsyncOpenAI(
        api_key=OPENAI_API_KEY,
        base_url=OPENAI_BASE_URL or None,
    )


def _build_messages(session: AgentSession, messages_list: list, user_message: str = "") -> list[dict]:
    """构建 LLM 消息列表"""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    # 添加上下文：当前确认状态
    raw = session.equipment_raw or []
    confirmed = session.equipment_confirmed or []
    context = {
        "total_items": len(raw),
        "confirmed_count": len([c for c in confirmed if c.get("_confirmed")]),
        "equipment_list": [
            {"index": i, "name": str(e.get("name","")), "spec": str(e.get("spec",""))[:200],
             "quantity": e.get("quantity",1), "unit": str(e.get("unit","")),
             "category": str(e.get("category",""))}
            for i, e in enumerate(raw)
        ],
    }
    messages.append({
        "role": "system",
        "content": "当前状态: " + json.dumps(context, ensure_ascii=False, indent=2, default=str)
    })
    # 从 DB 加载历史消息
    for msg in messages_list:
        if msg.role == "tool":
            messages.append({
                "role": "tool",
                "tool_call_id": msg.tool_call_id,
                "content": msg.content,
            })
        elif msg.role == "assistant":
            entry = {"role": "assistant", "content": msg.content or None}
            if msg.tool_calls:
                entry["tool_calls"] = msg.tool_calls
            if msg.reasoning_content:
                entry["reasoning_content"] = msg.reasoning_content
            messages.append(entry)
        else:
            messages.append({"role": msg.role, "content": msg.content})

    if user_message:
        messages.append({"role": "user", "content": user_message})

    return messages


async def process_tool_call(
    tool_call: dict,
    db_session: AsyncSession,
    agent_session: AgentSession,
    install_methods: list[dict] | None = None,
) -> str:
    """执行 tool call，返回结果字符串"""
    name = tool_call["function"]["name"]
    args = json.loads(tool_call["function"]["arguments"])

    if name == "update_equipment_info":
        idx = args["item_index"]
        # 用原生 SQL 读取最新数据，避免 ORM 缓存
        from sqlalchemy import text
        import json as _json
        row = await db_session.execute(
            text("SELECT equipment_confirmed, equipment_raw FROM agent_sessions WHERE id = :id"),
            {"id": agent_session.id}
        )
        row_data = row.fetchone()
        confirmed = _json.loads(row_data[0]) if row_data and row_data[0] else []
        raw = _json.loads(row_data[1]) if row_data and row_data[1] else []

        if idx < len(raw):
            # 从已确认数据起步（保留用户表格确认的所有字段）
            if idx < len(confirmed) and confirmed[idx]:
                item = dict(confirmed[idx])
                print(f"  [update_equip {idx}] rawSQL install_method={item.get('install_method','?')} commission={item.get('commissioning_method','?')} args={ {k:v for k,v in args.items() if k!='item_index'} }")
            else:
                item = dict(raw[idx])
            # 兼容旧数据：将旧的 commissioning_method 值映射到新值
            if "commissioning_method" not in args:
                old_cm = item.get("commissioning_method", "")
                if old_cm == "厂家直装":
                    item["commissioning_method"] = "厂家调测"
                elif old_cm == "工程队安装":
                    item["commissioning_method"] = "工程队调测"
            # 用工具参数覆盖（只覆盖用户要求改的字段）
            for field in ["room", "grade", "purchase_status", "install_method", "commissioning_method"]:
                if field in args:
                    item[field] = args[field]
            # 如果 LLM 没有明确修改安装/调测方式，用前端传来的值（用户弹窗设置）
            if "install_method" not in args and install_methods:
                for ov in install_methods:
                    if ov.get("index") == idx and ov.get("install_method"):
                        item["install_method"] = ov["install_method"]
            if "commissioning_method" not in args and install_methods:
                for ov in install_methods:
                    if ov.get("index") == idx and ov.get("commissioning_method"):
                        item["commissioning_method"] = ov["commissioning_method"]
            item["_confirmed"] = True
            while len(confirmed) <= idx:
                confirmed.append({})
            confirmed[idx] = item
            agent_session.equipment_confirmed = confirmed

        await db_session.flush()
        return json.dumps({"ok": True, "item_index": idx}, ensure_ascii=False)

    elif name == "update_material_info":
        idx = args["item_index"]
        materials = list(agent_session.materials_raw or [])

        if idx < len(materials):
            item = dict(materials[idx])
            for field in ["type", "spec", "quantity", "unit"]:
                if field in args:
                    item[field] = args[field]
            materials[idx] = item
            agent_session.materials_raw = materials

            # 同步更新 materials_confirmed（如果已确认）
            confirmed = dict(agent_session.materials_confirmed or {})
            if str(idx) in confirmed:
                c = dict(confirmed[str(idx)])
                for field in ["type", "spec", "quantity", "unit"]:
                    if field in args:
                        c[field] = args[field]
                if "odf" in args:
                    c["odf"] = args["odf"]
                confirmed[str(idx)] = c
                agent_session.materials_confirmed = confirmed

        await db_session.flush()
        return json.dumps({"ok": True, "item_index": idx}, ensure_ascii=False)

    elif name == "generate_budget":
        confirmed_raw = agent_session.equipment_confirmed or []
        # 用前端传来的安装/调测方式覆盖数据库值
        import json as _json
        confirmed = []
        for i, c in enumerate(confirmed_raw):
            entry = dict(c) if isinstance(c, dict) else {}
            for ov in (install_methods or []):
                if ov.get("index") == i:
                    if ov.get("install_method"): entry["install_method"] = ov["install_method"]
                    if ov.get("commissioning_method"): entry["commissioning_method"] = ov["commissioning_method"]
            confirmed.append(entry)
        raw = agent_session.equipment_raw or []
        output_dir = Path(agent_session.file_path).parent / f"budget_{agent_session.id}"
        output_dir.mkdir(parents=True, exist_ok=True)

        confirmed_json = output_dir / "confirmed_equipment.json"
        with open(confirmed_json, "w") as f:
            json.dump(confirmed, f, ensure_ascii=False)

        # Merge materials_raw + confirmed into complete materials list
        materials_raw = agent_session.materials_raw or []
        materials_confirmed = agent_session.materials_confirmed or {}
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

        project_name = agent_session.project_name or f"项目_{agent_session.id}"

        try:
            proc = subprocess.run(
                [sys.executable, "-m", "app.scripts.generate_budget",
                 "--output-dir", str(output_dir),
                 "--project-name", project_name,
                 "--confirmed", str(confirmed_json),
                 "--materials", str(materials_json)],
                capture_output=True, text=True, timeout=120,
                cwd=Path(__file__).resolve().parent.parent.parent,
            )
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr or proc.stdout)
        except Exception as e:
            return json.dumps({"ok": False, "error": f"预算生成失败: {e}"},
                              ensure_ascii=False)

        # 把覆盖后的安装/调测方式写回数据库
        if install_methods:
            agent_session.equipment_confirmed = confirmed
        agent_session.status = "done"
        await db_session.flush()
        return json.dumps({
            "ok": True, "status": "done",
            "budget_url": f"/api/agent/sessions/{agent_session.id}/download"
        }, ensure_ascii=False)
    elif name == "set_equipment_purchase_status":
        import json as _json
        from collections import defaultdict
        items_list = args["items"]
        raw = list(agent_session.equipment_raw or [])
        confirmed = list(agent_session.equipment_confirmed or [])

        groups = defaultdict(list)
        for it in items_list:
            groups[it["index"]].append(it)

        new_raw = []
        new_confirmed = []
        for i, orig_item in enumerate(raw):
            if i in groups:
                splits = groups[i]
                for j, split in enumerate(splits):
                    qty = split.get("quantity", orig_item.get("quantity", 1))
                    name = split.get("name", orig_item["name"])
                    ps = split["purchase_status"]
                    entry = dict(orig_item)
                    entry["name"] = name
                    entry["quantity"] = qty
                    entry["purchase_status"] = ps
                    new_raw.append(entry)
                    new_confirmed.append(dict(entry, _confirmed=True))
            else:
                entry = dict(orig_item)
                entry.setdefault("purchase_status", "new")
                new_raw.append(entry)
                new_confirmed.append(dict(entry, _confirmed=True))

        agent_session.equipment_raw = new_raw
        agent_session.equipment_confirmed = new_confirmed
        agent_session.total_items = len(new_raw)
        await db_session.flush()
        return _json.dumps({"ok": True, "count": len(items_list)})


    return json.dumps({"error": f"unknown tool: {name}"})


# ─── 主入口 ─────────────────────────────────────────────────

async def run_agent_turn(
    session_id: int,
    user_message: str,
    db_session: AsyncSession,
    install_methods: list[dict] | None = None,
) -> dict:
    """执行一轮 agent 对话：调用 LLM → 处理 tool calls → 返回响应"""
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
        session_id=session_id,
        role="user",
        content=user_message,
    ))

    client = _get_client()
    messages_list = list(agent_session.messages)
    messages = _build_messages(agent_session, messages_list, user_message)

    # 调用 LLM
    response = await client.chat.completions.create(
        model=LLM_MODEL,
        messages=messages,
        tools=TOOLS,
        tool_choice="auto",
        temperature=0.3,
    )

    choice = response.choices[0]
    msg = choice.message

    # DeepSeek reasoning_content（thinking 模式必须回传）
    reasoning_content = getattr(msg, "reasoning_content", None) or ""

    # 保存 assistant 原始回复
    assistant_msg = AgentMessage(
        session_id=session_id,
        role="assistant",
        content=msg.content or "",
        tool_calls=[],
        reasoning_content=reasoning_content,
    )
    db_session.add(assistant_msg)
    await db_session.flush()

    # 处理 tool calls
    if msg.tool_calls:
        tool_calls_data = []
        tool_results = {}
        for tc in msg.tool_calls:
            tc_data = {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                }
            }
            tool_calls_data.append(tc_data)

            # 执行
            result_str = await process_tool_call(
                tc_data, db_session, agent_session,
                install_methods=install_methods,
            )

            tool_msg = AgentMessage(
                session_id=session_id,
                role="tool",
                tool_call_id=tc.id,
                tool_name=tc.function.name,
                content=result_str,
            )
            db_session.add(tool_msg)
            # 记录 tool 结果用于第二轮 LLM 调用
            tool_results[tc.id] = result_str

        # 更新 assistant 消息中的 tool_calls
        assistant_msg.tool_calls = tool_calls_data

        # 如果有 tool calls，需要再调一次 LLM 获取最终回复
        messages2 = _build_messages(agent_session, messages_list, user_message)
        # 加上刚生成的 assistant + tool 消息
        # DeepSeek reasoning 模式需要回传 reasoning_content
        assistant_entry = {
            "role": "assistant",
            "content": msg.content or None,
            "tool_calls": tool_calls_data,
        }
        if reasoning_content:
            assistant_entry["reasoning_content"] = reasoning_content
        messages2.append(assistant_entry)
        for tc in msg.tool_calls:
            messages2.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": tool_results.get(tc.id, ""),
            })

        response2 = await client.chat.completions.create(
            model=LLM_MODEL,
            messages=messages2,
            temperature=0.3,
        )
        final_content = response2.choices[0].message.content or ""

        # 保存第二轮 assistant 回复
        db_session.add(AgentMessage(
            session_id=session_id,
            role="assistant",
            content=final_content,
        ))
    else:
        final_content = msg.content or ""

    # 提取 budget_url（如果有 generate_budget tool call）
    budget_url = ""
    if msg.tool_calls:
        for tc_id, result_str in tool_results.items():
            try:
                result_json = json.loads(result_str)
                if result_json.get("ok") and result_json.get("budget_url"):
                    budget_url = result_json["budget_url"]
            except (json.JSONDecodeError, KeyError):
                pass

    await db_session.commit()

    # 重新读取确认状态
    confirmed = agent_session.equipment_confirmed or []
    raw = agent_session.equipment_raw or []
    all_confirmed = all(c.get("_confirmed") for c in confirmed if c)

    return {
        "session_id": session_id,
        "role": "assistant",
        "content": final_content,
        "need_input": agent_session.status == "questioning",
        "done": agent_session.status == "generating",
        "budget_ready": bool(budget_url),
        "budget_url": budget_url,
        "equipment_list": raw,
        "confirmed_count": len([c for c in confirmed if c.get("_confirmed")]),
        "total_items": len(raw),
    }


async def start_agent_session(
    user_id: int,
    equipment_raw: list[dict],
    materials_raw: list[dict],
    db_session: AsyncSession,
    project_id: int | None = None,
    project_name: str = "",
) -> AgentSession:
    """创建 agent session 并发送初始消息"""
    session = AgentSession(
        user_id=user_id,
        project_id=project_id,
        project_name=project_name,
        status="questioning",
        equipment_raw=equipment_raw,
        materials_raw=materials_raw,
        total_items=len(equipment_raw),
        current_item_idx=0,
        equipment_confirmed=[],
    )
    db_session.add(session)
    await db_session.flush()

    return session
