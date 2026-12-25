"""解析收尾 / 表格解锁判定回归（2026-11-13 会话 42）。

症状：四步工具早跑齐，模型还连续几十次查同一批表，跑满 25 轮最后一次仍在
请求工具 → final 事件从未发出、结论没出来；后端却按「工具跑齐」把 status
改成 questioning，前端一收 SSE done 就解锁表格。
用户看到的是「表格能改了，但左边解析还没结束、结论没出」。

锁定契约：
1. 解锁 = 四步跑齐 **且** 有最终结论文本，缺一不可；
2. 查询类工具不算解析步骤，反复调用它们要被识别并强制收尾；
3. 兜底结论必须包含设备/耗材/机房/接口板/ODF 对测数量与下一步指引。
"""
from types import SimpleNamespace

import pytest


def _adapter():
    # 延迟 import，避免与 sys.path.insert(app/agent/hermes) 的老测试形成 tools 双包
    import app.agent.hermes_adapter as mod
    return mod


ALL_STEPS = {
    "quota_parse_diagram", "quota_infer_rooms",
    "quota_count_boards", "quota_check_odf",
}


@pytest.mark.parametrize("ran, final, expected", [
    (ALL_STEPS, "✅ 图纸解析已完成", True),
    (ALL_STEPS, "", False),                       # 工具齐了但结论没出 → 不解锁
    (ALL_STEPS, "   ", False),
    (ALL_STEPS - {"quota_check_odf"}, "✅ 完成", False),   # 漏了 ODF → 不解锁
    (set(), "✅ 完成", False),
])
def test_analysis_ready_needs_both_steps_and_conclusion(ran, final, expected):
    assert _adapter().analysis_ready(ran, final) is expected


def test_query_only_tools_do_not_overlap_required_steps():
    mod = _adapter()
    assert mod._QUERY_ONLY_TOOLS & mod.ANALYSIS_REQUIRED_TOOLS == set()
    for name in ("quota_query_sheet", "quota_describe_sheet",
                 "quota_query_mapping", "quota_get_session_state"):
        assert name in mod._QUERY_ONLY_TOOLS


def test_finish_hint_explicitly_forbids_more_tools():
    mod = _adapter()
    assert "禁止再调用任何工具" in mod._FINISH_HINT
    assert "最终结论" in mod._FINISH_HINT


def test_fallback_summary_contains_real_session_numbers():
    mod = _adapter()
    s = SimpleNamespace(
        equipment_raw=[{"room": "A2栋四层综合机房06", "board_total": 4}] * 11,
        materials_raw=[{"type": "单模光纤"}] * 34,
        equipment_confirmed=[],
        odf_summary={"单模光纤\x01lc-sc": {"test_qty": 8.0}},
    )
    text = mod.fallback_analysis_summary(s)
    assert "设备 11 项" in text
    assert "耗材 34 项" in text
    assert "A2栋四层综合机房06" in text
    assert "11 项设备有板卡数量" in text
    assert "8.0 方向·系统" in text
    assert "生成预算表" in text


def test_fallback_summary_handles_empty_session():
    """ODF 汇总为空 / 字段缺失时不能抛异常，仍要给出一段可读结论。"""
    mod = _adapter()
    text = mod.fallback_analysis_summary(SimpleNamespace())
    assert "设备 0 项" in text
    assert "0.0 方向·系统" in text


# ── 2026-12-14：内联推理不能被当成结论 ──
# MiniMax-M3 把推理写进 content（有时带  thinking 标签，有时是裸英文/JSON）。
# 只看「content 非空」会让 status 提前变 questioning ⇒
# 右侧表格已解锁可编辑、聊天框里还在输出 "I'll start by parsing…"。

INLINE_THINKING = (
    '{"ok": true, "sheet_pattern": ".*"}\n\n'
    "I'll start by parsing the design diagram. Parsed: 11 devices, 34 materials.\n"
    "Now checking the workbook for relocation devices before setting purchase status."
)


@pytest.mark.parametrize("content", [
    INLINE_THINKING,                                  # 裸英文推理
    "I'll start by parsing the design diagram.",       # 单段英文
    "<thinking>四步工具跑齐了吗</thinking>",             # 标签里是中文也要剥掉
    "   ",
])
def test_inline_reasoning_is_not_a_conclusion(content):
    mod = _adapter()
    assert mod.visible_answer(content) == ""
    assert mod.analysis_ready(ALL_STEPS, content) is False


def test_conclusion_survives_with_reasoning_prefix():
    """推理 + 结论混排：保留中文结论，丢掉英文思考。"""
    content = INLINE_THINKING + "\n\n✅ 图纸解析已完成：设备 11 项、耗材 34 项。"
    visible = _adapter().visible_answer(content)
    assert "图纸解析已完成" in visible
    assert "I'll start" not in visible
    assert _adapter().analysis_ready(ALL_STEPS, content) is True
