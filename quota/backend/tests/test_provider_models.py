"""provider_models 的筛选规则与降级行为（纯函数层，**全部离线**）。

设计：`quota/docs/superpowers/specs/2026-09-17-provider-model-list-design.md` §5.2 / §6.1

为什么全部离线：models.dev 在本机可达，但 CI / 离线环境不保证；`_fetch_models_dev`
一律被替换成合成数据，用例才具备确定性。
"""
from datetime import date

from app.services import provider_models as pm

TODAY = date(2026, 9, 17)


def _entry(**over):
    """一条"完全合格"的 models.dev 条目；用例只覆盖自己考的那个字段。"""
    base = {
        "tool_call": True,
        "modalities": {"input": ["text"], "output": ["text"]},
        "release_date": "2026-08-01",
    }
    base.update(over)
    return base


def _patch(monkeypatch, models, key="zhipuai"):
    monkeypatch.setattr(pm, "_fetch_models_dev", lambda: {key: {"models": models}})


def _ids(monkeypatch, models, provider="zhipu", key="zhipuai"):
    _patch(monkeypatch, models, key=key)
    return pm.list_provider_models(provider, today=TODAY).models


def test_c1_requires_tool_call(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-keep": _entry(),
        "glm-drop": _entry(tool_call=False),
    })
    assert got == ["glm-keep"]


def test_c2_requires_text_output(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-keep": _entry(),
        "glm-drop": _entry(modalities={"input": ["text"], "output": ["image"]}),
    })
    assert got == ["glm-keep"]


def test_c3_excludes_deprecated_and_retired(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-keep": _entry(),
        "glm-old": _entry(status="deprecated"),
        "glm-gone": _entry(status="retired"),
    })
    assert got == ["glm-keep"]


def test_c4_excludes_non_chat_and_visual_variants(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-keep": _entry(),
        "glm-embed-x": _entry(),
        "glm-tts-x": _entry(),
        "glm-4.6v": _entry(),          # 视觉变体：数字后跟 v
        "glm-5v-turbo": _entry(),      # 视觉变体
        "glm-vision-x": _entry(),
    })
    assert got == ["glm-keep"]


def test_c4_does_not_swallow_normal_ids(monkeypatch):
    """反例护栏：'v' 只在"数字后跟 v"或 '-vl'/'vision' 时才算视觉标记。

    `deepseek-v4-flash` 的 v 后面是数字 ⇒ 不得被误杀。
    """
    got = _ids(monkeypatch, {"glm-v4-flash": _entry()}, provider="zhipu")
    assert got == ["glm-v4-flash"]


def test_c6_excludes_preview(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-keep": _entry(),
        "glm-5.4-preview": _entry(),
    })
    assert got == ["glm-keep"]


def test_c7_excludes_older_than_one_year(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-new": _entry(release_date="2026-08-01"),
        "glm-old": _entry(release_date="2024-01-01"),
    })
    assert got == ["glm-new"]


def test_c7_month_granularity_is_not_falsely_dropped(monkeypatch):
    """release_date 存在 'YYYY-MM' 粒度，且它可能恰好落在边界上被误杀。

    ⚠️ 为什么必须让 cutoff 落在**月初**：字典序比较是逐字符的。
    `"2026-09" < "2025-09-17"` 在第 4 个字符（6 vs 5）就分出了大小，长度根本没参与比较
    —— 用这种值写出来的用例是**恒真**的（去掉规范化照样绿，实测过，等于没有护栏）。
    只有当年份与月份都相同、且 cutoff 恰好是某月 01 日时，才会出现
    `"2025-10" < "2025-10-01"` 为真（短串更小）的误判 —— 而规范化后两者相等、应当保留。
    """
    today = date(2026, 10, 1)          # ⇒ cutoff = 2025-10-01（365 天前）
    _patch(monkeypatch, {"glm-month": _entry(release_date="2025-10")})
    got = pm.list_provider_models("zhipu", today=today).models
    assert got == ["glm-month"], "月粒度 release_date 被误杀（未规范化）"


def test_c8_caps_at_eight_and_sorts_desc(monkeypatch):
    models = {
        f"glm-{i:02d}": _entry(release_date=f"2026-0{1 + i // 10}-{1 + i % 10:02d}")
        for i in range(12)
    }
    got = _ids(monkeypatch, models)
    assert len(got) == pm.MAX_MODELS == 8
    assert got[0] == "glm-11", f"应按 release_date 倒序，实际首位 {got[0]}"


def test_c5_prefix_filter_keeps_only_own_family(monkeypatch):
    """dashscope 指向 alibaba-cn，而该站点混装了第三方模型。"""
    got = _ids(monkeypatch, {
        "qwen3.8-max": _entry(),
        "deepseek-v4-pro": _entry(),
        "glm-5.3": _entry(),
        "kimi-k3": _entry(),
    }, provider="dashscope", key="alibaba-cn")
    assert got == ["qwen3.8-max"]


def test_unknown_provider_returns_empty_without_fetching(monkeypatch):
    calls = []
    monkeypatch.setattr(pm, "_fetch_models_dev", lambda: calls.append(1) or {})
    assert pm.list_provider_models("custom").models == []
    assert calls == [], "custom 不该触发 models.dev 拉取"


def test_fetch_exception_degrades_to_empty(monkeypatch):
    def boom():
        raise RuntimeError("network down")
    monkeypatch.setattr(pm, "_fetch_models_dev", boom)
    result = pm.list_provider_models("zhipu", today=TODAY)
    assert result.models == []
    assert result.source == "none"


def test_malformed_payload_degrades_to_empty(monkeypatch):
    monkeypatch.setattr(pm, "_fetch_models_dev", lambda: {"zhipuai": {"models": "oops"}})
    assert pm.list_provider_models("zhipu", today=TODAY).models == []
