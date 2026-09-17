"""`POST /settings/llm/test` 的空 key 回退逻辑。

设计：`quota/docs/superpowers/specs/2026-09-17-llm-test-stored-key-design.md`

为什么要这些用例：前端在"用户没改 Key"时只能传空串（掩码不可逆），端点必须回退到
**该用户该 provider 的已存 key**；否则"只改模型、不动 Key、然后测连通性"永远失败。

测试隔离约定（同 `test_preview_rows_api.py`）：`tests/conftest.py` 只在**进程**级隔离
一个 `DATA_DIR`，所有测试文件**共享**同一套表 ⇒ 本文件的 `User.username` 必须全局唯一。

网络：`AsyncOpenAI` 一律被 monkeypatch 成记录参数的假实现 ⇒ **不发任何真实请求**。
"""
import httpx
import pytest

from app.main import app

API = "/api/settings/llm/test"
STORED_PLAIN = "sk-stored-plain-123456"


@pytest.fixture()
def fake_openai(monkeypatch):
    """把 settings 模块里的 AsyncOpenAI 换成假实现，记录每次构造的 kwargs。"""
    from app.api import settings as settings_mod

    created = []

    class FakeCompletions:
        async def create(self, **kwargs):  # noqa: ARG002
            message = type("M", (), {"content": "ok"})()
            choice = type("C", (), {"message": message})()
            return type("R", (), {"choices": [choice]})()

    class FakeChat:
        completions = FakeCompletions()

    class FakeClient:
        def __init__(self, **kwargs):
            created.append(kwargs)
            self.chat = FakeChat()

    monkeypatch.setattr(settings_mod, "AsyncOpenAI", FakeClient)
    return created


async def _seed_user(db, username, stored_key):
    """建用户 +（可选）该 provider 的一条已存配置，返回 token。

    stored_key=None → 不建配置记录；stored_key="" → 建记录但密文为空。
    """
    from app.agent.models import UserLLMConfig
    from app.models import User
    from app.services.auth import create_access_token
    from app.services.encryption import encrypt_api_key

    user = User(username=username, hashed_password="", display_name=username)
    db.add(user)
    await db.commit()
    await db.refresh(user)

    if stored_key is not None:
        db.add(UserLLMConfig(
            user_id=user.id,
            provider="openai",
            api_key_encrypted=encrypt_api_key(stored_key) if stored_key else "",
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            is_active=True,
        ))
        await db.commit()

    return create_access_token({"sub": str(user.id)})


async def _post_test(token, payload=None):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(
            API,
            headers={"Authorization": f"Bearer {token}"},
            json=payload or {"provider": "openai", "api_key": "",
                             "base_url": "", "model": ""},
        )


async def test_empty_key_falls_back_to_stored_key(fake_openai):
    """T1：提交空 key ⇒ 把**解密后的明文**交给 client（不是空串、不是密文）。"""
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        token = await _seed_user(db, "settings-test-user-1", STORED_PLAIN)

    resp = await _post_test(token)

    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert len(fake_openai) == 1, "应该恰好构造一次 client"
    assert fake_openai[0]["api_key"] == STORED_PLAIN, (
        f'应把解密后的明文交给 client，实际 {fake_openai[0]["api_key"]!r}'
    )


async def test_empty_key_without_record_returns_missing_key(fake_openai):
    """T2：库里没有该 provider 的记录 ⇒ 回「缺少 API Key」，且**不构造 client**。"""
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        token = await _seed_user(db, "settings-test-user-2", None)

    resp = await _post_test(token)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is False
    assert body["message"] == "缺少 API Key"
    assert fake_openai == [], "没有 key 就不该构造 client、不该发请求"


async def test_empty_key_with_empty_cipher_returns_missing_key(fake_openai):
    """T3：有记录但密文为空 ⇒ 同样回「缺少 API Key」。"""
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        token = await _seed_user(db, "settings-test-user-3", "")

    resp = await _post_test(token)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is False
    assert body["message"] == "缺少 API Key"
    assert fake_openai == []


# ─────────────────────────────────────────────
# 边界守护（追加用例，见设计 §4 D2、§7 边界表）
# ─────────────────────────────────────────────

ACTIVE_OTHER_PLAIN = "sk-minimax-active-000001"
OTHER_PROVIDER_PLAIN = "sk-openai-fallback-000002"


async def _seed_user_with_rows(db, username, rows):
    """建用户 + **任意多条** LLM 配置，返回 token。

    为什么需要它：`_seed_user` 只能建"openai / 单条 / is_active=True"，
    表达不了 D2 的"active 与非 active 分属不同 provider"，也塞不进坏密文。

    rows: list[dict]，每个 dict 的键：
      - provider:  必填
      - plain:     明文 key（自动加密）；省略或 None ⇒ 密文空串
      - cipher:    直接写入 `api_key_encrypted` 的原始字符串（构造坏密文用），优先于 plain
      - base_url / model / is_active: 可选，后者默认 False
    """
    from app.agent.models import UserLLMConfig
    from app.models import User
    from app.services.auth import create_access_token
    from app.services.encryption import encrypt_api_key

    user = User(username=username, hashed_password="", display_name=username)
    db.add(user)
    await db.commit()
    await db.refresh(user)

    for spec in rows:
        if "cipher" in spec:
            cipher = spec["cipher"]
        elif spec.get("plain"):
            cipher = encrypt_api_key(spec["plain"])
        else:
            cipher = ""
        db.add(UserLLMConfig(
            user_id=user.id,
            provider=spec["provider"],
            api_key_encrypted=cipher,
            base_url=spec.get("base_url", ""),
            model=spec.get("model", ""),
            is_active=spec.get("is_active", False),
        ))
    await db.commit()

    return create_access_token({"sub": str(user.id)})


async def test_empty_key_uses_submitted_provider_not_active_one(fake_openai):
    """D2：回退源是 `(user_id, req.provider)`，**不是**"当前 active 配置"。

    种子：active 的是 minimax（key=K1），另有一条**非 active** 的 openai（key=K2）。
    提交 `provider="openai", api_key=""` ⇒ 必须拿 K2。
    若把回退实现成"取当前 active 配置"，会拿到 K1 ⇒ 本用例 FAILED ——
    这正是现有 3 条守护不到的（它们的种子都是单行且 is_active=True）。

    同时覆盖 §7 最后一行「用户切到未保存的新 provider」的姊妹场景：切到**已存过的
    另一个** provider 时，取的应当是该 provider 自己的 key。
    """
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        token = await _seed_user_with_rows(db, "settings-test-user-d2-active-other", [
            {"provider": "minimax", "plain": ACTIVE_OTHER_PLAIN, "is_active": True},
            {"provider": "openai", "plain": OTHER_PROVIDER_PLAIN, "is_active": False},
        ])

    resp = await _post_test(token, {"provider": "openai", "api_key": "",
                                    "base_url": "", "model": ""})

    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert len(fake_openai) == 1, "应该恰好构造一次 client"
    got = fake_openai[0]["api_key"]
    assert got == OTHER_PROVIDER_PLAIN, (
        f'应按 req.provider="openai" 取该 provider 的已存 key，实际 {got!r}'
        f'（若为 {ACTIVE_OTHER_PLAIN!r}，说明错取了 active 的 minimax 配置）'
    )


async def test_ollama_uses_placeholder_and_ignores_stored_key(fake_openai):
    """§7「ollama 维持不需要 key，不查库」：拿到的是占位符 `"ollama"`。

    该用户库里另有一条 openai 的 key —— 它绝不该被塞给 ollama 的 client。
    """
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        token = await _seed_user_with_rows(db, "settings-test-user-ollama", [
            {"provider": "openai", "plain": OTHER_PROVIDER_PLAIN, "is_active": True},
        ])

    resp = await _post_test(token, {"provider": "ollama", "api_key": "",
                                    "base_url": "", "model": ""})

    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert len(fake_openai) == 1, "应该恰好构造一次 client"
    got = fake_openai[0]["api_key"]
    assert got == "ollama", (
        f'ollama 应拿占位符 "ollama"，实际 {got!r}'
        "（若拿到库里 openai 的 key，说明 ollama 也去查库了）"
    )


async def test_nonempty_key_skips_stored_key(fake_openai):
    """§7「提交了非空 key ⇒ 完全不查库」：库里的 K1 不该顶掉用户本次输入。

    注：仅凭 client 拿到的 key 无法区分"查了库但没用"与"没查库"，本用例守护的是
    **可观察的**契约 —— 提交非空 key 时，用户输入优先。
    """
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        token = await _seed_user_with_rows(db, "settings-test-user-fresh-key", [
            {"provider": "openai", "plain": OTHER_PROVIDER_PLAIN, "is_active": True},
        ])

    resp = await _post_test(token, {"provider": "openai", "api_key": "sk-fresh-input",
                                    "base_url": "", "model": ""})

    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert len(fake_openai) == 1, "应该恰好构造一次 client"
    got = fake_openai[0]["api_key"]
    assert got == "sk-fresh-input", (
        f'提交非空 key 时应原样用用户输入，实际 {got!r}'
        f'（若为 {OTHER_PROVIDER_PLAIN!r}，说明已存 key 顶掉了本次输入）'
    )


async def test_corrupted_cipher_returns_missing_key_not_500(fake_openai):
    """§7「密文损坏 / Fernet 密钥换过」：`decrypt_api_key` 吞异常返回空串
    （`app/services/encryption.py:30-37`）⇒ 走「缺少 API Key」，**不是 500**。"""
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        # 绕过 encrypt_api_key，直接塞一段非 Fernet token 的字符串
        token = await _seed_user_with_rows(db, "settings-test-user-bad-cipher", [
            {"provider": "openai", "cipher": "not-a-fernet-token", "is_active": True},
        ])

    resp = await _post_test(token, {"provider": "openai", "api_key": "",
                                    "base_url": "", "model": ""})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is False
    assert body["message"] == "缺少 API Key"
    assert fake_openai == [], "解密不出 key 就不该构造 client"
