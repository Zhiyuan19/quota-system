"""历史消息里 tool_calls / tool 结果的配对清理（防 MiniMax 400）。

真实事故：上一轮中途崩掉时 DB 里会留下「有 tool_calls 的 assistant 但没有 tool 结果」，
MiniMax 直接 400（2013 tool call result does not follow tool call），整个会话再也发不出去。
"""
from app.agent.hermes_adapter import _sanitize_tool_pairs


def _a(*ids):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": i, "type": "function",
                            "function": {"name": "t", "arguments": "{}"}} for i in ids]}


def _t(i):
    return {"role": "tool", "tool_call_id": i, "content": "{}"}


def test_complete_pairs_kept_in_order():
    msgs = [{"role": "user", "content": "hi"}, _a("c1", "c2"), _t("c1"), _t("c2"),
            {"role": "assistant", "content": "done"}]
    out = _sanitize_tool_pairs(msgs)
    assert out == msgs


def test_assistant_without_tool_results_dropped():
    msgs = [{"role": "user", "content": "hi"}, _a("c1"), {"role": "user", "content": "again"}]
    out = _sanitize_tool_pairs(msgs)
    assert all(m["role"] != "assistant" for m in out)
    assert [m["role"] for m in out] == ["user", "user"]


def test_orphan_tool_messages_dropped():
    msgs = [_t("c1"), {"role": "user", "content": "hi"}, _t("c2")]
    out = _sanitize_tool_pairs(msgs)
    assert [m["role"] for m in out] == ["user"]


def test_partially_matched_pair_dropped():
    msgs = [{"role": "user", "content": "hi"}, _a("c1", "c2"), _t("c1"),
            {"role": "assistant", "content": "x"}]
    out = _sanitize_tool_pairs(msgs)
    roles = [m["role"] for m in out]
    assert roles == ["user", "assistant"], roles


def test_extra_tool_messages_trimmed():
    msgs = [{"role": "user", "content": "hi"}, _a("c1"), _t("c1"), _t("c9")]
    out = _sanitize_tool_pairs(msgs)
    assert [m.get("tool_call_id") for m in out if m["role"] == "tool"] == ["c1"]
