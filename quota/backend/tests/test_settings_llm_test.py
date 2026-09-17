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
