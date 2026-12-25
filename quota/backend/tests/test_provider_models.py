"""provider_models 的筛选规则与降级行为（纯函数层，**全部离线**）。

设计：`quota/docs/superpowers/specs/2026-09-17-provider-model-list-design.md` §5.2 / §6.1

为什么全部离线：models.dev 在本机可达，但 CI / 离线环境不保证；`_fetch_models_dev`
一律被替换成合成数据，用例才具备确定性。
"""
import httpx
from datetime import date

from app.main import app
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


def test_c4_vl_family_is_excluded(monkeypatch):
    """`-vl` 分支的样本 —— 它是 dashscope 唯一会踩的坑。

    alibaba-cn 上 `qwen*-vl-*` 是个庞大的视觉族。`-vl` 一旦回归，dashscope 的候选
    清单会被视觉模型污染，而**此前 13 条用例一条都不会红**（C4 用例当时只用了 `glm-*`
    样本，实测确认删掉 `-vl` 分支全套仍绿）。
    """
    got = _ids(monkeypatch, {
        "qwen3.6-plus": _entry(),
        "qwen3-vl-72b": _entry(),
        "qwen2.5-vl-instruct": _entry(),
    }, provider="dashscope", key="alibaba-cn")
    assert got == ["qwen3.6-plus"]


def test_c4_image_and_rerank_are_excluded(monkeypatch):
    """`image` / `rerank` 分支的样本（同样是"有 alternates、无样本"的缺口）。"""
    got = _ids(monkeypatch, {
        "glm-keep": _entry(),
        "glm-image-x": _entry(),
        "glm-rerank-x": _entry(),
    })
    assert got == ["glm-keep"]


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


def test_c7_month_granularity_before_cutoff_is_dropped(monkeypatch):
    """钉住「补齐成 **当月 01 日**」这个目标值，而不只是"补齐这件事存在"。

    cutoff = 2025-09-17（月中）时，'2025-09' 必须按 2025-09-01 计算 ⇒ 早于 cutoff、剔除。
    若把补齐改成 `-31`（或任何日数 > 17），它会变成"未过期"而被**错误保留** ——
    而只测"月初 cutoff"的那条用例抓不到这个（补 01 与补 31 都 ≥ cutoff，实测确认）。
    """
    _patch(monkeypatch, {"glm-sep": _entry(release_date="2025-09")})
    got = pm.list_provider_models("zhipu", today=date(2026, 9, 17)).models
    assert got == [], "月粒度应按当月 01 日（保守）计算，'2025-09' 早于 cutoff 应被剔除"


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


def test_malformed_entry_does_not_nuke_the_whole_list(monkeypatch):
    """一条脏 entry 只掉它自己，不能把整份候选清单打没。

    ⚠️ 关键样本是 `"modalities": "text"` —— 它**存在但不是 dict**。
    没有循环内兜底时，`"text".get(...)` 会抛 AttributeError，被最外层兜底吞掉
    ⇒ 整份清单变成 `[]`（实测复现过）。这正是本次补上的实现缺口。
    """
    got = _ids(monkeypatch, {
        "glm-ok": _entry(),
        "glm-bad-not-dict": "oops",
        "glm-bad-modalities": _entry(modalities="text"),
    })
    assert got == ["glm-ok"], "单条脏数据把整份清单打没了"


def test_ollama_url_derivation(monkeypatch):
    """base_url 的 /v1 后缀必须被去掉，否则请求会打到 /v1/api/tags（404）。"""
    seen = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"models": [{"name": "qwen3.5:latest"}]}

    def fake_get(url, **kwargs):
        seen["url"] = url
        return FakeResp()

    monkeypatch.setattr(pm.httpx, "get", fake_get)
    result = pm.list_provider_models("ollama")

    assert seen["url"] == "http://localhost:11434/api/tags", seen
    assert result.models == ["qwen3.5:latest"]
    assert result.source == "ollama_local"


def test_ollama_explicit_base_url_is_respected(monkeypatch):
    seen = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"models": [{"name": "a"}]}

    monkeypatch.setattr(pm.httpx, "get",
                        lambda url, **kw: (seen.update(url=url), FakeResp())[1])
    pm.list_provider_models("ollama", base_url="http://192.168.1.9:11434/v1")

    assert seen["url"] == "http://192.168.1.9:11434/api/tags", seen


def test_ollama_failure_falls_back_to_static_list(monkeypatch):
    def boom(url, **kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr(pm.httpx, "get", boom)
    result = pm.list_provider_models("ollama")

    assert result.models == pm.OLLAMA_FALLBACK_MODELS
    # 单独再断言一次非空：上面那句是拿 SUT 自己的常量自比，把该常量清空后照样绿，
    # 而 spec T10 要求的是"兜底列表**非空**"（用户至少要有东西可选）。
    assert result.models, "兜底列表为空 ⇒ 用户连一个可选项都看不到"
    assert result.source == "ollama_fallback"


def test_ollama_empty_tags_falls_back(monkeypatch):
    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"models": []}

    monkeypatch.setattr(pm.httpx, "get", lambda url, **kw: FakeResp())
    assert pm.list_provider_models("ollama").source == "ollama_fallback"


async def _get(url):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(url)


async def test_endpoint_returns_models(monkeypatch):
    _patch(monkeypatch, {"glm-5.3": _entry()})
    resp = await _get("/api/settings/llm/providers/zhipu/models")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["models"] == ["glm-5.3"]
    assert body["source"] == "models_dev"


async def test_endpoint_unknown_provider_is_404(monkeypatch):
    _patch(monkeypatch, {"glm-5.3": _entry()})
    resp = await _get("/api/settings/llm/providers/nope/models")
    assert resp.status_code == 404


async def test_endpoint_degrades_to_200_not_500(monkeypatch):
    def boom():
        raise RuntimeError("network down")

    monkeypatch.setattr(pm, "_fetch_models_dev", boom)
    resp = await _get("/api/settings/llm/providers/zhipu/models")

    assert resp.status_code == 200, "候选拉不到不该 5xx（spec D8）"
    assert resp.json()["models"] == []


# ─────────────────────────────────────────────
# 厂商实时接口（GET {base_url}/models）
# ─────────────────────────────────────────────

class _FakeResp:
    def __init__(self, payload, status_ok=True):
        self._payload = payload
        self._status_ok = status_ok

    def raise_for_status(self):
        if not self._status_ok:
            raise httpx.HTTPStatusError("401", request=None, response=None)

    def json(self):
        return self._payload


def test_remote_models_hits_vendor_endpoint_with_bearer(monkeypatch):
    """直连厂商 `/models`：URL 拼接正确、带 Bearer、解析 data[].id。"""
    seen = {}

    def fake_get(url, **kwargs):
        seen["url"] = url
        seen["headers"] = kwargs.get("headers") or {}
        return _FakeResp({"data": [{"id": "MiniMax-M3.1-Flash"}, {"id": "MiniMax-M3"}]})

    monkeypatch.setattr(pm.httpx, "get", fake_get)
    result = pm.list_provider_models(
        "minimax", base_url="https://api.minimaxi.com/v1", api_key="sk-live",
    )

    assert seen["url"] == "https://api.minimaxi.com/v1/models", seen
    assert seen["headers"]["Authorization"] == "Bearer sk-live"
    assert result.source == "provider_api"
    assert set(result.models) == {"MiniMax-M3.1-Flash", "MiniMax-M3"}


def test_remote_models_do_not_double_append_models(monkeypatch):
    seen = {}
    monkeypatch.setattr(pm.httpx, "get",
                        lambda url, **kw: (seen.update(url=url), _FakeResp({"data": [{"id": "x"}]}))[1])
    pm.list_provider_models("custom", base_url="https://x.example/v1/models", api_key="k")
    assert seen["url"] == "https://x.example/v1/models"


def test_remote_models_filter_non_chat_and_sort_newest_first(monkeypatch):
    monkeypatch.setattr(pm.httpx, "get", lambda url, **kw: _FakeResp({
        "data": [
            {"id": "MiniMax-M2.7"},
            {"id": "MiniMax-Text-embedding"},
            {"id": "MiniMax-M3"},
            {"id": "speech-tts-01"},
            {"id": "MiniMax-M3-preview"},
            {"id": "MiniMax-M3"},
        ],
    }))
    got = pm.list_provider_models(
        "minimax", base_url="https://api.minimaxi.com/v1", api_key="k",
    ).models
    assert "MiniMax-Text-embedding" not in got
    assert "speech-tts-01" not in got
    assert got[0] == "MiniMax-M3", f"正式版应排最前，实际 {got}"
    assert got[-1] == "MiniMax-M3-preview", f"preview 应垫底，实际 {got}"
    assert len(got) == len(set(got)), "重复 id 应去重"


def test_remote_failure_falls_back_to_models_dev(monkeypatch):
    """厂商接口 401/不可达时回退 models.dev，不把候选清单打空。"""
    monkeypatch.setattr(pm, "_fetch_models_dev",
                        lambda: {"minimax-cn": {"models": {
                            "MiniMax-M3": _entry(release_date="2026-08-01"),
                        }}})
    monkeypatch.setattr(pm.httpx, "get",
                        lambda url, **kw: _FakeResp({}, status_ok=False))
    result = pm.list_provider_models(
        "minimax", base_url="https://api.minimaxi.com/v1", api_key="bad",
        today=TODAY,
    )
    assert result.models == ["MiniMax-M3"]
    assert result.source == "models_dev"


def test_no_api_key_skips_remote_and_uses_models_dev(monkeypatch):
    calls = []
    monkeypatch.setattr(pm.httpx, "get", lambda *a, **kw: calls.append(1))
    monkeypatch.setattr(pm, "_fetch_models_dev",
                        lambda: {"zhipuai": {"models": {
                            "glm-5.3": _entry(release_date="2026-08-01"),
                        }}})
    result = pm.list_provider_models("zhipu", base_url="https://open.bigmodel.cn/api/paas/v4",
                                     today=TODAY)
    assert result.source == "models_dev"
    assert calls == [], "没有 key 就不该请求厂商接口"


async def test_post_provider_models_uses_stored_key(monkeypatch):
    """POST 端点：api_key 传空串 ⇒ 回退用该用户该 provider 的已存 key 调厂商接口。"""
    from app.database import async_session, init_db
    from app.agent.models import UserLLMConfig
    from app.models import User
    from app.services.auth import create_access_token
    from app.services.encryption import encrypt_api_key

    await init_db()
    async with async_session() as db:
        user = User(username="provider-models-live-user", hashed_password="",
                    display_name="live")
        db.add(user)
        await db.commit()
        await db.refresh(user)
        db.add(UserLLMConfig(
            user_id=user.id, provider="minimax",
            api_key_encrypted=encrypt_api_key("sk-stored-live"),
            base_url="https://api.minimaxi.com/v1", model="MiniMax-M3",
            is_active=True,
        ))
        await db.commit()
        token = create_access_token({"sub": str(user.id)})

    seen = {}

    def fake_get(url, **kwargs):
        seen["url"] = url
        seen["auth"] = (kwargs.get("headers") or {}).get("Authorization")
        return _FakeResp({"data": [{"id": "MiniMax-M3.1-Flash"}]})

    monkeypatch.setattr(pm.httpx, "get", fake_get)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/settings/llm/providers/minimax/models",
            headers={"Authorization": f"Bearer {token}"},
            json={"base_url": "", "api_key": ""},
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["models"] == ["MiniMax-M3.1-Flash"]
    assert body["source"] == "provider_api"
    assert seen["url"] == "https://api.minimaxi.com/v1/models", seen
    assert seen["auth"] == "Bearer sk-stored-live", seen
