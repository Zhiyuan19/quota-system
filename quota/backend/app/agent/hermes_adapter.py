"""
Hermes Agent 适配器 — 轻量 agent 循环，使用 Hermes registry 注册工具

保持与现有 orchestrator.run_agent_turn() 兼容的接口，
内部使用 Hermes 的工具注册中心 + 自动多轮 tool calling。
"""
import asyncio
import json
import logging
import contextvars
import os
import re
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


class _StreamTruncated(Exception):
    """流式回复被网关中途掐断（没有 finish_reason）。

    openai SDK 遇到静默 EOF 不会抛错，`async for` 直接结束；
    不识别的话会把半截话当最终回复，前端看着就是「说到一半停了」。
    """


def _is_retryable(err: Exception) -> bool:
    """这个错误值不值得重试一次。

    MiniMax 会返 `500 server_error: unknown error (1000)` —— 请求体本身没问题
    （同样的历史、同样带 tools 的非重试请求能过），是它的内部抖动。
    这类 5xx 与 429 都应该退避重试，否则用户看到的就是一屏 InternalServerError。
    """
    if isinstance(err, (_StreamTruncated, openai.APIConnectionError, openai.APITimeoutError)):
        return True
    if isinstance(err, openai.APIStatusError):
        return err.status_code >= 500 or err.status_code == 429
    return False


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

# 上传后的解析流程会调这几个工具；本轮只要跑过其中任一，就说明「在解析」
ANALYSIS_TOOL_NAMES: set[str] = {
    "quota_parse_diagram",
    "quota_infer_rooms",
    "quota_count_boards",
    "quota_check_odf",
    "quota_set_purchase_status",
}

# 判定「解析流程整体完成」必须跑过的四步（purchase_status 由 LLM 语义判断，可能合法跳过）
ANALYSIS_REQUIRED_TOOLS: set[str] = {
    "quota_parse_diagram",
    "quota_infer_rooms",
    "quota_count_boards",
    "quota_check_odf",
}


def analysis_complete(ran_tools: set[str]) -> bool:
    """整段历史里解析四步是否都跑过。

    前端用它决定右侧表格能否解锁：没跑完就保持 parsing、表格只读。
    只看本轮不行 —— LLM 可能把步骤拆到两轮里跑。
    """
    return ANALYSIS_REQUIRED_TOOLS <= {t for t in (ran_tools or set()) if t}


def analysis_ready(ran_tools: set[str], final_content: str) -> bool:
    """能否解锁右侧表格：四步跑齐 **且** 模型真的给出了最终结论。

    只看工具会误判 —— 模型可能四步跑完后继续查表几十轮，最后因迭代上限
    被掐断、final 事件从未发出（2026-11-13 会话 42）。

    2026-12-14：只看「content 非空」同样会误判。MiniMax-M3 会把推理过程**内联**
    在 content 里（有时带  thinking 标签、有时裸文本），于是英文思考过程被当成结论，
    status 提前变 questioning、右侧表格已解锁，而聊天框里还全是 "I'll start by parsing…"。
    必须用 visible_answer() 剥掉推理后再判断。
    """
    return analysis_complete(ran_tools) and bool(visible_answer(final_content))


# 模型内联推理段：<!-- -->、<thinking>…</thinking>，
# 未闭合（被截断）时一直吃到结尾。
_THINK_TAG_RE = re.compile(r"<think(?:ing)?[^>]*>[\s\S]*?(?:</think(?:ing)?>|$)", re.I)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def visible_answer(text: str) -> str:
    """剥离内联推理，返回真正给用户看的结论文本。

    两段依据：
      1. 带标签的推理段整段去掉（含未闭合的截断情况）；
      2. 网关把 reasoning 拼进 content、没有标签时 —— 本项目的提示词与产出都是中文，
         结论必然是中文段落，而推理过程是英文 / JSON 片段。因此按空行分段，
         只保留含中日韩字符的段落；一句中文都没有视为「没给结论」。
    """
    raw = text or ""
    raw = _THINK_TAG_RE.sub("", raw)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw)]
    kept = [p for p in paragraphs if p and _CJK_RE.search(p)]
    if kept:
        return "\n\n".join(kept)
    # 全无中文：可能是纯工具轮（理应为空），也可能是英文提问的回答。
    # 这里返回空串让调用方补中文结论，避免把英文思考当结论解锁表格。
    return ""


# 纯查询类工具：四步都跑完后还连续调用它们，说明模型在「反复核对同一批表」，
# 不会产出结论（2026-11-13 会话 42：跑满 25 轮、90+ 次查表，最终一条结论都没有）。
_QUERY_ONLY_TOOLS: set[str] = {
    "quota_query_sheet", "quota_describe_sheet", "quota_query_mapping",
    "quota_get_session_state", "quota_index_workbook", "quota_search_quota",
    "quota_list_budget",
}

# 解析期真正「只是在查表」的工具（额度只算这些）。
# 注意：quota_get_session_state 虽然也在 _QUERY_ONLY_TOOLS 里（它用于判断"反复核对"），
# 但它是六步校验的一部分，**绝不能**计入查询额度、更不能被额度收起 ——
# 2026-12-14 会话 34 就因为这个：收掉 describe_sheet 后模型继续请求，
# 只拿到 {"error": "Unknown tool: quota_describe_sheet"}，反复重试直到卡死，六步都没跑完。
_PARSE_QUERY_TOOLS: set[str] = {
    "quota_query_sheet", "quota_describe_sheet", "quota_query_mapping",
    "quota_index_workbook", "quota_search_quota", "quota_list_budget",
}

_FINISH_HINT = (
    "【系统收尾指令】图纸解析、机房推断、接口板统计、ODF 识别等步骤已全部完成，"
    "禁止再调用任何工具。请立即输出最终结论，包含：设备与耗材项数、已推断的机房、"
    "接口板统计、接 ODF 光纤与光端对测数量、以及接下来需要用户在右侧表格确认的事项。"
    "不要再查询任何表格。"
)

# 解析还没跑齐时，模型容易陷进「逐表核对」：一张图纸能查 20 次表、逐条改 10 次设备，
# 25 轮预算就这么没了，前端只能停在「解析中」等用户点「继续解析」（2026-12-14 会话 33）。
# 连续纯查表到一定轮数就提醒它回到六步流程 —— 只是提醒，不强制收尾（四步还没齐）。
_PARSE_STEP_HINT = (
    "【系统提醒】解析必须严格按六步推进，不要反复核对同一批表格：\n"
    "1. quota_parse_diagram；2. 分析并设置采购状态（quota_set_purchase_status）；\n"
    "3. quota_infer_rooms；4. quota_count_boards；5. quota_check_odf；6. quota_get_session_state。\n"
    "已经查过的表不要重复查；缺哪一步就直接调那个工具，然后用一句话说明进展。\n"
    "设备机房/板卡数量如需修正，用 quota_update_equipment 逐条改完即可，不要为了核对再查表。"
)

# 额度用尽后收起查询工具时点名告知，避免模型继续请求、只拿到 Unknown tool 然后卡死。
_PARSE_QUERY_OFF_HINT = (
    "【系统提醒】本次解析的查询额度已用完，quota_query_sheet / quota_describe_sheet / "
    "quota_index_workbook / quota_search_quota / quota_list_budget 已关闭，再调用只会得到错误。\n"
    "请直接用已经拿到的解析结果推进剩余六步（缺哪步调哪个工具），"
    "然后用中文给出最终结论（设备/耗材项数、机房、接口板、ODF 对测数量、需要用户在右侧确认的事项）。"
)


def fallback_analysis_summary(session) -> str:
    """模型跑满迭代或拒不下结论时，用已落库的数据给一段确定的收尾结论。

    这段文本同时 emit 给前端、写入 AgentMessage，保证「解析结束 = 一定有结论」，
    前端才有依据把右侧表格解锁。
    """
    eq = list(getattr(session, "equipment_raw", None) or [])
    mats = list(getattr(session, "materials_raw", None) or [])
    confirmed = list(getattr(session, "equipment_confirmed", None) or [])
    rooms = sorted({(e.get("room") or "").strip() for e in (confirmed or eq)
                    if (e.get("room") or "").strip()})
    boards = sum(1 for e in eq if (e.get("board_total") or 0))
    odf = getattr(session, "odf_summary", None) or {}
    try:
        test_qty = round(sum(float(g.get("test_qty", 0) or 0)
                             for g in odf.values()), 2)
    except (AttributeError, TypeError, ValueError):
        test_qty = 0.0
    qty_text = f"{test_qty:.2f}".rstrip("0").rstrip(".")
    if "." not in qty_text:
        qty_text += ".0"          # 8 → 8.0、0 → 0.0，读起来像个数量
    lines = [
        "✅ 图纸解析已完成（已自动收尾，不再逐表复核）。",
        f"· 设备 {len(eq)} 项、耗材 {len(mats)} 项；"
        f"已推断机房 {len(rooms)} 个" + ("：" + "、".join(rooms) if rooms else "（机房待确认）") + "。",
        f"· 接口板统计：{boards} 项设备有板卡数量；"
        f"接 ODF 光纤折算光端对测 {qty_text} 方向·系统。",
        "· 请在右侧「设备信息表 / 耗材信息表」核对后点确认，并设置每台设备的安装方式与调测方式；"
        "完成后告诉我「生成预算表」。",
    ]
    return "\n".join(lines)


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
        "tools.quota.quota_workbook",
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
   - **解析步骤（图纸解析 / 采购状态 / 机房推断 / 接口板统计 / ODF 识别 / 取会话状态）全部完成后，
     必须立即输出一段最终结论并停止调用任何工具**：反复查同一批表不会带来新信息。
     连续多轮只做查询类工具（quota_query_sheet / quota_describe_sheet / quota_query_mapping）时，
     系统会强制收尾并直接给出结论，届时表格才会解锁
   - 用户手动修改过的数据不要覆盖

可用的操作:
- quota_get_session_state: 查询当前设备和耗材表格的最新数据（用户问表格内容时必须先用此工具）
- quota_update_equipment: 用户要求修改设备信息时调用（可改字段：机房 room、等级 grade、采购状态 purchase_status、安装方式 install_method、调测方式 commissioning_method、是否算工程量 include_in_budget、接口板数 board_total）
- quota_update_material: 用户要求修改耗材信息时调用（如改类型、规格、数量、ODF）
- quota_generate_budget: 生成预算表 XLSX 文件（用户确认所有信息后要求生成预算时调用）
- quota_add_budget: 往预算表新增定额行（quota_no + quantity，名称/单位/工日自动补齐，追加到表尾）；
  默认加到表三甲，budget_type=instrument 加到表三丙（按该定额挂的仪表台班展开成多行）
- quota_update_budget: 修改已有预算行的数量、工日、计算说明等
- quota_delete_budget: 删除预算行
- quota_list_budget: 列出当前预算行的全部内容（按表格显示顺序，含序号/数量/工日/计算说明）
- quota_search_quota: 按关键词搜定额库（编号或名称模糊匹配，覆盖第1~5册 + TSY 系列）
- quota_set_temp_policy: 记录「临时部署（预部署）设备」的计列口径（include / exclude）
- quota_query_mapping: 查询设备映射规则（只覆盖已建规则的设备类型）

关于临时部署（预部署）设备（重要）:
- 有些图纸存在「设备先临时装在 A1、正式再装到 A3」的情况。图纸通常单独有一张
  「临时部署设备（机房名）」表，quota_parse_diagram 会把它读成 `temp_deployment`
  （`item_count` / `total_quantity` / `temp_rooms` / `items`），设备侧还会带
  `deploy_phase="temporary"`、`room_temp`、`temp_quantity`（`room` 仍是**正式机房**）。
- **计列口径以清单为准、全量计列**：用户确认后，临时清单里的**每一项**都算一次安装 +
  一次拆除，不要求和设备清单里的名称对得上（对不上的多半是「只在临时机房装」的机种）。
  正式部署照旧按设备清单走，两段互不影响。
- 只要出现 `temp_deployment`，**必须先把 pending_questions 原样转述给用户并等他回答**，
  不得自行假设「临时段算不算」—— 临时安装涉及额外工日与拆除（按安装工日 30%），
  算错会影响整个预算。
- 用户答复后**先调 quota_set_temp_policy** 记录口径（include=计入 / exclude=只计正式），
  再调 quota_generate_budget 重新生成：include 时会按临时清单在临时机房生成安装
  （与正式安装同口径，不含调测）+ 拆除（按安装工日 30%）。
  不需要手工加定额；只有用户特别要求「只加某几项」时才用 quota_add_budget 补。
- **生成后直接看返回值核对**：`temp_policy` 是实际生效口径，`temp_deployment` 是脚本
  打印的临时段明细（如「清单 16 项，共 101 台 → ['A1栋4F综合机房12']」）。
  有这个字段就说明临时段已计列，**不要**再去 quota_query_mapping 里找拆除规则验证 ——
  表三甲里临时机房体现在 K 列计算说明（如「4F综合机房12 14」）与单独的拆除行，
  不一定有独立的机房分段标题行。
- 报告时把「正式机房」「临时机房」「临时台数」分列清楚，别只报一个机房。

关于往预算表加/改定额（重要）:
- 用户说「把 XX 定额加到预算表」「再加 5 条 XX」「这条数量改成 8」时，是要**改左侧在线预览的表格**：
  · 加：先用 quota_search_quota 确认定额编号（不确定就用用户给的关键词搜），再 quota_add_budget，
    数量按用户说的传（没说就 1）；同一编号已在表里时默认累加数量，这是期望行为；
  · 改：先 quota_list_budget 找到对应行，再 quota_update_budget（按 entry_id 或 quota_no + 数量/工日/计算说明）；
  · 删：quota_delete_budget。
- 不要用「回复一段文字 + 让用户自己填」代替调用工具；用户要的是表格里真的多出这一行。
- 调用成功后一句话说明「已加到表尾（第 N 行）」即可。左侧预览会自动刷新；
  只有当用户正在编辑单元格（存在未保存改动）时才提示「保存后点刷新」。

关于查询定额（重要）:
- 用户问「有哪些 XX 定额」「XX 对应哪条定额」「定额库里有没有 XX」时，**必须用 quota_search_quota 直接搜定额库**，
  搜中文关键词即可（如「分路器」「光分配架」「理线器」）。
- 不要用 quota_query_mapping 推断「库里没有」：它查的是设备→定额的映射规则，命中不了很正常，
  映射里没有 ≠ 定额库里没有。
- 一次没搜到就换更短的关键词再搜一次（如「光分路器」→「分路器」），仍没有再下结论。
- 引用定额时给编号 + 名称 + 单位 + 工日，并注明出自哪一册。

关于读懂图纸、按图纸数据回答问题（重要）:
- 涉及「这张图纸里有哪些表」「某类线缆怎么走线」「某个机房某种走线方式的线缆有多少」这类问题时，
  **不要凭印象或只读设备清单回答**，按三步走：
  ① quota_index_workbook：列出所有 sheet 及各自识别到的语义列（机房/机架/设备/线缆类型/
     规格/数量/长度/走线方式/备注），先判断该去哪张表找；
  ② 列对不上时 quota_describe_sheet：看单表真实列名、样例值、分组标题行；
  ③ quota_query_sheet：过滤 + 分组 + 汇总。field 直接写语义名（机房/走线方式/线缆类型/数量/
     长度/机架/设备），工具会在不同版式的表里自动定位列，走线方式还会自动归一
     （走线架上走线→上走线、地板下走线→下走线）。
- 回答这类统计时给出：命中行数、合计/分组结果、用到了哪几张表；样例里带 sheet 名和 Excel 行号，
  方便用户回查。若返回的 unresolved_fields 非空，先 describe 那张表的列名，再换字段名重试。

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
            # 部署阶段：临时部署（预部署）设备先装在 room_temp，正式机房仍是 room
            "deploy_phase": e.get("deploy_phase", "formal"),
            "room_temp": e.get("room_temp", ""),
            "temp_quantity": e.get("temp_quantity"),
            "temp_remark": e.get("temp_remark", ""),
            "_confirmed": False,
        }
        if i < len(confirmed) and confirmed[i]:
            c = confirmed[i]
            entry["room"] = c.get("room", entry["room"])
            for k in ("deploy_phase", "room_temp", "temp_quantity", "temp_remark"):
                if c.get(k):
                    entry[k] = c[k]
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


def _sanitize_tool_pairs(messages: list[dict]) -> list[dict]:
    """丢掉「有 tool_calls 却没有配对 tool 结果」的 assistant 及其孤儿 tool 消息。

    上一轮中途崩溃/被取消时 DB 里会留下半截配对，MiniMax 会直接 400
    （2013 tool call result does not follow tool call），导致整个会话无法继续。
    """
    out: list[dict] = []
    i, n = 0, len(messages)
    while i < n:
        m = messages[i]
        role = m.get("role")
        if role == "assistant" and m.get("tool_calls"):
            need = [tc.get("id") for tc in m["tool_calls"]]
            j = i + 1
            got: list = []
            while j < n and messages[j].get("role") == "tool":
                got.append(messages[j].get("tool_call_id"))
                j += 1
            if got[:len(need)] == need:
                out.append(m)
                out.extend(messages[i + 1:i + 1 + len(need)])
                i = i + 1 + len(need)
            else:
                i = j          # 配对失败：连 assistant 带这批 tool 一起丢
            continue
        if role == "tool":
            i += 1             # 孤儿 tool 消息
            continue
        out.append(m)
        i += 1
    return out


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

    # 本轮调用过哪些工具：用于判断「解析流程是否真的跑完」，前端据此决定表格能否解锁
    tools_used: set[str] = set()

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

    # 历史可能残缺：上一轮中途崩溃/被取消时，DB 里会留下「有 tool_calls 的 assistant
    # 却没有对应 tool 结果」。MiniMax 对这种情况直接 400 (2013 tool call result does not
    # follow tool call)，整段对话就再也发不出去。这里做一次配对清理：
    # assistant.tool_calls 必须紧跟着同序的 tool 消息，否则这条 assistant 与后面的
    # 孤儿 tool 一起丢掉。
    messages = _sanitize_tool_pairs(messages)

    # 提前创建 client（用 per-user LLM 配置）
    client = AsyncOpenAI(api_key=llm_api_key, base_url=llm_base_url or None)

    # 获取 registry 中的工具 schema
    all_tool_names = registry.get_all_tool_names()
    quota_tools = [n for n in all_tool_names if n.startswith("quota_")]

    # 解析阶段的查询工具用「额度制」，不是一刀切：
    # · 简单图纸实测 0 次查询就够 —— 六步工具内部已经把读表封装好了：
    #   parse_diagram 走 RackParser（sheet 别名 + 多机房 + 耗材表选择 + 临时部署），
    #   infer_rooms 读网管名称/功耗表/索引表加权，count_boards 扫槽位板卡列，check_odf 扫布线表。
    #   模型自己 query_sheet 只是「重复核对」，不产生新信息。
    # · 但复杂图纸（多楼栋、搬迁对照、临时部署、结构特殊的表）可能要模型确认一次，
    #   所以留额度：默认 3 次 query_sheet/describe_sheet，用满后收起查询类工具。
    # 反例（会话 34，2026-12-14）：没有额度时 40 轮里 59 次纯查表，六步只跑 6 次，必然耗尽。
    parsing_now = getattr(agent_session, "status", "") == "parsing"
    parse_query_budget = int(os.getenv("AGENT_PARSE_QUERY_BUDGET", "3"))
    parse_query_used = 0
    parse_query_closed = False

    # LLM 意图识别：查询 vs 修改。查询时不发 quota_update_equipment
    intent_prompt = f'判断用户消息是"查询"还是"修改"。只回复一个词。\n\n用户消息: {user_message}'
    try:
        intent_resp = await client.chat.completions.create(
            model=llm_model, temperature=0,
            messages=[{"role": "user", "content": intent_prompt}],
            max_tokens=10,
        )
        intent = intent_resp.choices[0].message.content.strip()
        if "查询" in intent and not parsing_now:
            quota_tools = [n for n in quota_tools if n != "quota_update_equipment"]
            print(f"[DEBUG intent] LLM classified as QUERY, removing quota_update_equipment")
        else:
            print(f"[DEBUG intent] LLM classified as MODIFY, keeping all tools")
    except Exception:
        pass  # 意图识别失败不影响主流程

    tools_schema = registry.get_definitions(set(quota_tools), quiet=True)
    tool_name_set = set(quota_tools)
    # 25 轮曾经不够：模型常把六步解析做成「逐表核对 + 逐条改设备」，
    # 光 quota_query_sheet 就能查 14 次、quota_describe_sheet 6 次、quota_update_equipment 10 次，
    # 一轮解析直接耗尽预算，用户只能点「继续解析」（2026-12-14 会话 33：25 轮用尽后才跑 5 轮收尾）。
    # 现默认 60 轮（可用 AGENT_MAX_ITERATIONS 覆盖）：修复后实测装架图 9 轮 / 53 秒，
    # 83 项复杂设计图 7 轮 / 53 秒，60 轮是给超大图纸留的余量，正常远用不满。
    # ⚠️ 轮次调大必须同步把 nginx 的 proxy_read_timeout 调大（见 nginx.conf），
    # 否则两轮之间思考超过 60 秒无事件，SSE 会被网关掐断，前端照样弹「继续解析」。
    max_iterations = int(os.getenv("AGENT_MAX_ITERATIONS", "60"))
    final_content = ""
    budget_url = ""
    install_methods_updated = False

    # 「继续解析」是另一个请求，四步可能分散在历史里 —— 只看本轮 tools_used
    # 会误判成没跑齐，于是又白跑 25 轮。先把历史工具并进来。
    historical_tools: set[str] = set()
    if getattr(agent_session, "status", "") == "parsing":
        _hist = await db_session.execute(
            select(AgentMessage.tool_name)
            .where(AgentMessage.session_id == session_id,
                   AgentMessage.role == "tool")
            .distinct()
        )
        historical_tools = {r[0] for r in _hist if r[0]}
    query_only_streak = 0
    finish_hint_sent = False
    parse_hint_sent = False

    async def emit(event: str, **fields):
        """流式模式：推 SSE 事件；非流式模式：no-op"""
        if on_event is not None:
            await on_event(sse_event(event, **fields))

    async def call_llm_streaming(client, messages_payload):
        """流式调 LLM：async for chunk 累加 + emit assistant_delta / tool_call。
        完成后返回 (assistant_buf, tool_calls_list, reasoning_content, finish_reason)。

        finish_reason 必须回传：网关（MiniMax 等）在长回复时会中途 EOF，
        SDK 不抛异常、async for 直接结束，若不当成错误就会把半截话当最终回复，
        前端看起来就是「说到一半停了」。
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
        finish_reason = None
        tool_calls_acc: dict[int, dict] = {}
        async for chunk in stream:
            delta = chunk.choices[0].delta if chunk.choices else None
            if chunk.choices and chunk.choices[0].finish_reason:
                finish_reason = chunk.choices[0].finish_reason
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
        return assistant_buf, final_tool_calls, reasoning_buf, finish_reason

    for iteration in range(max_iterations):
        analysis_done = ANALYSIS_REQUIRED_TOOLS <= (tools_used | historical_tools)

        # 查询额度用尽 → 收起查询类工具，把剩下的轮次留给六步和结论。
        # 额度是「兜底查询」用的（复杂图纸确认某张特殊表），不是让模型反复核对。
        if parsing_now and not parse_query_closed and parse_query_used >= parse_query_budget:
            closed = sorted(set(quota_tools) & _PARSE_QUERY_TOOLS)
            if closed:
                quota_tools = [n for n in quota_tools if n not in _PARSE_QUERY_TOOLS]
                tools_schema = registry.get_definitions(set(quota_tools), quiet=True)
                tool_name_set = set(quota_tools)
                parse_query_closed = True
                messages.append({"role": "user", "content": _PARSE_QUERY_OFF_HINT})
                print(f"[解析额度] 查询已用 {parse_query_used} 次，收起查询工具 {closed}")

        # 四步齐了还连续 3 轮只做查询 → 先给模型一次「立即总结」的机会。
        # 不给这次机会就直接掐断，用户会看到模型话说一半就没了。
        if analysis_done and query_only_streak >= 3 and not finish_hint_sent:
            messages.append({"role": "user", "content": _FINISH_HINT})
            finish_hint_sent = True
            print("[解析收尾] 已注入强制总结指令")

        # 四步还没齐就这么连续查表 → 提醒回到六步流程，别把轮次预算耗在重复核对上
        if (not analysis_done and not parse_hint_sent
                and query_only_streak >= 4 and (tools_used & ANALYSIS_TOOL_NAMES)):
            messages.append({"role": "user", "content": _PARSE_STEP_HINT})
            parse_hint_sent = True
            print("[解析提示] 连续查表 4 轮，已提醒按六步执行")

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
                    assistant_buf, final_tool_calls, reasoning_content, finish_reason = \
                        await call_llm_streaming(client, messages)
                    # finish_reason 为空 = 网关中途断开（SDK 不报错的静默 EOF）。
                    # 不识别的话会把半截话当最终回复，前端表现为「说到一半不动了」。
                    if finish_reason is None:
                        raise _StreamTruncated(
                            f"流式中断：未收到 finish_reason（已收到 {len(assistant_buf)} 字）")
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
            except Exception as e:
                if not _is_retryable(e):
                    logger.error(
                        "LLM 400；最近 messages 结构 = %s",
                        [(m.get("role"), m.get("tool_call_id"),
                          len(m.get("tool_calls") or [])) for m in messages[-12:]],
                    )
                    raise
                last_error = e
                logger.warning("API call failed (attempt %d/3): %s", retry + 1, e)
                # 重试会重新生成整段回复，先让前端把已显示的半截内容清掉
                if on_event is not None and retry < 2:
                    await emit("assistant_reset", reason=str(e))
                await asyncio.sleep(2 ** (retry + 1))  # 2s / 4s
        if last_error:
            raise last_error

        # ── 强制收尾（2026-11-13 会话 42）──
        # 症状：四步工具早跑齐了，模型还连续几十次查同一批表，跑满 25 轮
        # 最后一次仍在请求工具 → final 事件从未发出、结论没出来；后端却按
        # 「工具跑齐」把 status 改成 questioning，前端就把表格解锁了。
        round_tools = {tc["function"]["name"] for tc in final_tool_calls}
        # 解析中也要统计：模型常在四步没跑齐时反复查表（会话 33：21 次纯查询），
        # 以前只在 analysis_done 后累计，导致「轮次耗尽但流程没走完」无人干预。
        if round_tools and round_tools <= _QUERY_ONLY_TOOLS:
            query_only_streak += 1
        else:
            query_only_streak = 0

        force_finish = analysis_done and (
            finish_hint_sent                     # 已下过总结指令还要调工具
            or query_only_streak >= 5            # 纯查表连着 5 轮
            or iteration == max_iterations - 1   # 最后一轮，不能再耗
        )
        had_tool_calls = bool(final_tool_calls)
        if force_finish and final_tool_calls:
            print(f"[解析收尾] 忽略 {len(final_tool_calls)} 个工具请求，直接给结论")
            final_tool_calls = []

        # 结论必须真的出现在对话里：模型只给工具调用没给文字，或 force_finish
        # 掐断时只剩半句「让我核实…」，都用已落库数据补一段确定结论，
        # 同时 emit assistant_delta，让前端看见「解析结束 + 结论」。
        # 模型已正常给出结论文本时不追加，避免两段总结叠在一起。
        # 判据同样要剥推理：只剩英文思考/JSON 时算「没结论」，必须补（2026-12-14）。
        visible_buf = visible_answer(assistant_buf)
        needs_summary = (
            (force_finish and (had_tool_calls or not visible_buf))
            or (not final_tool_calls and not visible_buf)
        )
        if needs_summary:
            summary_text = fallback_analysis_summary(agent_session)
            if summary_text not in assistant_buf:
                prefix = "\n\n" if assistant_buf else ""
                await emit("assistant_delta", content=prefix + summary_text)
                assistant_buf = assistant_buf + prefix + summary_text
                visible_buf = visible_answer(assistant_buf)   # 结论已补，必须重算

        # 构造 assistant 消息 entry 推回 messages 列表
        # 流式下个别网关不回 tool_call.id（或分批下发），id 为空会让下一轮的
        # tool 消息对不上 tool_calls，MiniMax 直接报 400 (2013)：
        # 「tool call result does not follow tool call」。这里补一个稳定的合成 id。
        for _i, _tc in enumerate(final_tool_calls):
            if not _tc.get("id"):
                _tc["id"] = f"call_{iteration}_{_i}"
        entry = {"role": "assistant", "content": assistant_buf or None}
        if final_tool_calls:
            entry["tool_calls"] = final_tool_calls
        messages.append(entry)
        if LLM_SUPPORTS_REASONING:
            messages[-1]["reasoning_content"] = reasoning_content

        # 保存 assistant 消息到 DB（含 tool_calls），立即 commit 让前端轮询可见
        # content 只存「给用户看的结论」：内联推理剥掉，原始推理进 reasoning_content，
        # 否则历史会话里会永远躺着一段英文思考（2026-12-14）。
        db_session.add(AgentMessage(
            session_id=session_id, role="assistant",
            content=visible_buf, reasoning_content=reasoning_content,
            tool_calls=final_tool_calls if final_tool_calls else None,
        ))
        await db_session.commit()

        if not final_tool_calls:
            # LLM 没有请求工具 → 这是最终回复
            # 推给前端/作为「有没有结论」依据的必须是剥掉推理后的可见文本
            final_content = visible_buf
            await emit("final", content=final_content, iteration=iteration)
            break

        # 执行 tool calls（直接 await async handler，避免 registry.dispatch 的线程池跨 event loop 问题）
        for tc in final_tool_calls:
            tc_id = tc["id"]
            fn_name = tc["function"]["name"]
            fn_args_str = tc["function"]["arguments"]
            print(f"[DEBUG hermes_adapter] LLM requested tool: {fn_name}({fn_args_str})")
            # 解析期的查询也记额度（只算纯查表，get_session_state 属六步不算）
            if parsing_now and fn_name in _PARSE_QUERY_TOOLS:
                parse_query_used += 1

            # 流式 emit tool_call（先把"调用中"卡片抛给前端）
            await emit("tool_call", id=tc_id, name=fn_name,
                      arguments=fn_args_str, iteration=iteration)

            if fn_name not in tool_name_set:
                # 不要回裸 Unknown tool：模型会以为「参数/名字写错」，反复重试同一个已关闭的工具，
                # 直到轮次耗尽（2026-12-14 现场：describe_sheet 被额度收起后连刷 3 次失败）。
                # 这里给出「已关闭 + 可用工具 + 还缺哪步 + 下一步该干嘛」，让它立刻换道。
                _missing_steps = sorted(ANALYSIS_REQUIRED_TOOLS - (tools_used | historical_tools))
                result_str = json.dumps({
                    "error": f"工具 {fn_name} 当前不可用（解析阶段的查询额度已用完，已关闭）。",
                    "available_tools": sorted(tool_name_set),
                    "missing_steps": _missing_steps,
                    "hint": "不要再请求该工具。缺哪步就调 missing_steps 里的工具，"
                            "然后直接用中文给出最终结论。",
                }, ensure_ascii=False)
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
                    tools_used.add(fn_name)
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

    # ── 解析状态收尾 ──
    # 判断依据是**整段历史**里这些解析工具是否都跑过（不是只看本轮）：
    # LLM 可能把 6 步拆到两轮里跑，只看本轮会永久卡在 parsing。
    # status 是前端「表格能不能解锁」的唯一依据：仍为 parsing 时右侧表格一律只读。
    if agent_session.status == "parsing":
        used_rows = await db_session.execute(
            select(AgentMessage.tool_name)
            .where(AgentMessage.session_id == session_id,
                   AgentMessage.role == "tool")
            .distinct()
        )
        ran = {r[0] for r in used_rows if r[0]}
        # 两个条件缺一不可：四步工具跑齐 **且** 模型真的给出了最终结论。
        # 只看工具会把「模型还在查表 / 跑满迭代被掐断」也当成解析结束，
        # 前端一收 done 就解锁表格，用户看到的就是「表格能改了但结论没出」。
        if analysis_ready(ran, final_content):
            agent_session.status = "questioning"
            print(f"[解析状态] 四步完成且已出结论 → questioning (session={session_id})")
        else:
            print(f"[解析状态] 保持 parsing (session={session_id}): "
                  f"缺工具={sorted(ANALYSIS_REQUIRED_TOOLS - ran)}, "
                  f"结论={'有' if final_content else '无'}")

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
                   session_status=agent_session.status,
                   analysis_tools=len(tools_used & ANALYSIS_TOOL_NAMES) if tools_used else 0,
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
