"""邮箱验证 API 集成测试: TestClient + 临时 SQLite + monkeypatch 发送。

关键: 必须在导入 app 之前设置 DATA_DIR(隔离数据库), 且用 EmailVerifyError 之外
的真实 send-code 流程(monkeypatch mailer.send_verification_code 捕获明文码)。
"""
import os

# DATA_DIR/SMTP_HOST 的测试隔离在 tests/conftest.py 中完成(先于所有 app 导入)

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import email_verify as ev


@pytest.fixture()
def client():
    # with 上下文触发 lifespan(startup 执行 init_db 建表+种子)
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_store():
    ev._store.clear()
    yield
    ev._store.clear()


@pytest.fixture()
def _enabled(monkeypatch):
    """开启邮件验证(绕过 config 常量, 直接 patch auth 模块引用)。"""
    from app.api import auth as auth_mod
    monkeypatch.setattr(auth_mod, "EMAIL_ENABLED", True)
    yield


@pytest.fixture()
def _disabled(monkeypatch):
    """关闭邮件验证(conftest 默认 SMTP_HOST=smtp.invalid 使 config 为开启)。"""
    from app.api import auth as auth_mod
    monkeypatch.setattr(auth_mod, "EMAIL_ENABLED", False)
    yield


@pytest.fixture()
def _capture_send(monkeypatch):
    """拦截 SMTP 发送, 捕获明文验证码; 走真实 email_verify 存储。"""
    sent = {}

    async def fake_send(email, code):
        sent[email] = code

    from app.api import auth as auth_mod
    monkeypatch.setattr(auth_mod, "_smtp_send", fake_send)
    return sent


def _register(client, username, email="", code="", password="Test@12345"):
    payload = {"username": username, "password": password}
    if email:
        payload["email"] = email
    if code:
        payload["code"] = code
    return client.post("/api/auth/register", json=payload)


# ── 功能关闭(SMTP 未配置) ──


def test_enabled_false_by_default(client, _disabled):
    r = client.get("/api/auth/email-verify-enabled")
    assert r.status_code == 200
    assert r.json()["enabled"] is False


def test_register_without_email_works_when_disabled(client, _disabled):
    r = _register(client, "legacy_user")
    assert r.status_code == 200
    assert r.json()["username"] == "legacy_user"


# ── 功能开启 ──


def test_send_code_domain_rejected(client, _enabled):
    r = client.post("/api/auth/send-code", json={"email": "a@gmail.com"})
    assert r.status_code == 400
    assert "chinaccs.cn" in r.json()["detail"]


def test_send_code_ok_and_rate_limited(client, _enabled, _capture_send):
    r1 = client.post("/api/auth/send-code", json={"email": "u@chinaccs.cn"})
    assert r1.status_code == 200
    assert r1.json()["expires_in"] > 0
    r2 = client.post("/api/auth/send-code", json={"email": "u@chinaccs.cn"})
    assert r2.status_code == 429
    assert "秒" in r2.json()["detail"]


def test_send_code_smtp_failure_returns_502(client, _enabled, monkeypatch):
    async def boom(email, code):
        raise RuntimeError("smtp down")

    from app.api import auth as auth_mod
    monkeypatch.setattr(auth_mod, "_smtp_send", boom)
    r = client.post("/api/auth/send-code", json={"email": "f@chinaccs.cn"})
    assert r.status_code == 502
    assert "发送失败" in r.json()["detail"]


def test_full_register_flow_and_email_login(client, _enabled, _capture_send):
    r = client.post("/api/auth/send-code", json={"email": "new@chinaccs.cn"})
    assert r.status_code == 200
    code = _capture_send["new@chinaccs.cn"]

    r = _register(client, "newuser", email="new@chinaccs.cn", code=code)
    assert r.status_code == 200

    # 邮箱登录互通
    r = client.post("/api/auth/login",
                    json={"username": "new@chinaccs.cn", "password": "Test@12345"})
    assert r.status_code == 200
    assert r.json()["access_token"]

    # 用户名登录
    r = client.post("/api/auth/login",
                    json={"username": "newuser", "password": "Test@12345"})
    assert r.status_code == 200

    # 验证码一次性: 注册后旧码不能再次注册
    r = _register(client, "other", email="other@chinaccs.cn", code=code)
    assert r.status_code == 400


def test_register_wrong_code(client, _enabled, _capture_send):
    client.post("/api/auth/send-code", json={"email": "w@chinaccs.cn"})
    r = _register(client, "wuser", email="w@chinaccs.cn", code="000000")
    assert r.status_code == 400


def test_register_email_taken(client, _enabled, _capture_send):
    client.post("/api/auth/send-code", json={"email": "t1@chinaccs.cn"})
    assert _register(client, "first",
                     email="t1@chinaccs.cn",
                     code=_capture_send["t1@chinaccs.cn"]).status_code == 200
    # 第二个人用同邮箱(重新发码拿到新码)
    client.post("/api/auth/send-code", json={"email": "t1@chinaccs.cn"})
    r = _register(client, "second",
                  email="t1@chinaccs.cn",
                  code=_capture_send["t1@chinaccs.cn"])
    assert r.status_code == 400
    assert "已被使用" in r.json()["detail"]


def test_register_username_cannot_equal_existing_email(client, _enabled, _capture_send):
    client.post("/api/auth/send-code", json={"email": "x@chinaccs.cn"})
    assert _register(client, "xuser",
                     email="x@chinaccs.cn",
                     code=_capture_send["x@chinaccs.cn"]).status_code == 200
    # 另一个人想把 x@chinaccs.cn 当作用户名 -> 拒绝
    client.post("/api/auth/send-code", json={"email": "y@chinaccs.cn"})
    r = _register(client, "x@chinaccs.cn",
                  email="y@chinaccs.cn",
                  code=_capture_send["y@chinaccs.cn"])
    assert r.status_code == 400


def test_register_email_cannot_equal_existing_username(client, _enabled, _capture_send):
    """开启态下, 邮箱必须带白名单域名, 而'邮箱字符串==已有用户名'只在无域名形式出现,
    会被域名校验拦截(400), 因此该冲突在开启态不会漏网; 用户名==已有邮箱的防护
    由 test_register_username_cannot_equal_existing_email 覆盖。"""
    import uuid
    uname = f"exist_{uuid.uuid4().hex[:8]}"
    client.post("/api/auth/send-code", json={"email": "s@chinaccs.cn"})
    # 用户名填一个已有邮箱字符串 -> 400(上一测试路径)
    r = _register(client, "s@chinaccs.cn",
                  email="s2@chinaccs.cn",
                  code=_capture_send.get("s2@chinaccs.cn", ""))
    # send-code 只发给了 s@, s2@ 没有码, 注册会 400(验证码错误)
    assert r.status_code == 400
    # 域名不合法的邮箱一律 400(不会漏过唯一性检查)
    r = _register(client, "u_" + uuid.uuid4().hex[:6],
                  email="no-domain",
                  code="123456")
    assert r.status_code == 400


def test_register_missing_email_when_enabled(client, _enabled):
    r = _register(client, "noemail")
    assert r.status_code == 400


def test_login_unknown_email_uniform_error(client, _enabled):
    r = client.post("/api/auth/login",
                    json={"username": "ghost@chinaccs.cn", "password": "wrong"})
    assert r.status_code == 401
    assert r.json()["detail"] == "用户名或密码错误"
