"""解析流程「整体完成」的判定：表格解锁只看它。

背景（2026-11-12 用户反馈）：南方基地这种大图纸，耗材几步跑得快，右侧表格
在解析还没收尾时就能编辑，用户改到一半数据又变了。

规则：四步解析工具（parse / infer_rooms / count_boards / check_odf）在**整段历史**
里都跑过，才算解析完成；只看本轮不行 —— LLM 可能把步骤拆到两轮。
"""
from app.agent.hermes_adapter import (
    ANALYSIS_REQUIRED_TOOLS,
    ANALYSIS_TOOL_NAMES,
    analysis_complete,
)


def test_only_parse_is_not_complete():
    """只跑了 parse：耗材已经出来了，但不能解锁——机房/接口板/ODF 还没算。"""
    assert analysis_complete({"quota_parse_diagram"}) is False


def test_parse_plus_one_step_not_complete():
    """parse + 机房：仍缺接口板和 ODF。"""
    assert analysis_complete({"quota_parse_diagram", "quota_infer_rooms"}) is False


def test_all_four_steps_complete():
    assert analysis_complete(ANALYSIS_REQUIRED_TOOLS) is True


def test_purchase_status_not_required():
    """采购状态是语义判断，LLM 可能合法跳过，不该卡住解锁。"""
    assert "quota_set_purchase_status" not in ANALYSIS_REQUIRED_TOOLS
    full = ANALYSIS_REQUIRED_TOOLS | {"quota_set_purchase_status"}
    assert analysis_complete(full) is True


def test_unrelated_tools_do_not_count():
    """查图纸（quota_query_sheet）之类的工具跑再多也不算解析完成。"""
    assert analysis_complete({
        "quota_query_sheet", "quota_index_workbook", "quota_list_budget",
        "quota_search_quota",
    }) is False


def test_empty_or_none():
    assert analysis_complete(set()) is False
    assert analysis_complete(None) is False


def test_analysis_tool_names_superset():
    """ANALYSIS_TOOL_NAMES 是"这一轮在不在解析"的宽口径，必须包含必需四步。"""
    assert ANALYSIS_REQUIRED_TOOLS <= ANALYSIS_TOOL_NAMES
