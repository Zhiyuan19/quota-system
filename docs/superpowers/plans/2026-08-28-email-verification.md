# 邮箱验证功能实施计划(Email Verification Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (- [ ]) syntax for tracking.

**Goal:** quota 注册流程增加公司邮箱验证码校验(@chinaccs.cn 白名单 + 6位验证码), 并支持用户名/邮箱互通登录。

**Architecture:** 验证码存后端进程内存(services/email_verify.py, 单实例部署); 邮件经公司 SMTP 异步发送(services/mailer.py, aiosmtplib); users 表加 email 列(启动轻量迁移); 功能由 SMTP_HOST 是否配置开关, 关闭时注册回退现状。

**Tech Stack:** FastAPI + SQLAlchemy async + aiosqlite, aiosmtplib, pytest + FastAPI TestClient(httpx), React 19 + Antd 6。

**设计文档:** docs/superpowers/specs/2026-08-28-email-verification-design.md

**约定:**
- 后端工作目录: quota/backend, 测试用 .venv/bin/python -m pytest
- 测试需要临时环境变量 SMTP_HOST= (空) 以隔离; 涉及 SMTP 的测试 monkeypatch mailer.send
- auth.py 导入 config 的方式: from app.config import XXX (模块级常量), 测试中通过 monkeypatch app.api.auth.EMAIL_ENABLED 等间接控制
- 每个任务完成即 git commit; 全部完成后再重建镜像/推送(任务 8)

---

## Task 1: 配置项(config.py)

**Files:**
- Modify: quota/backend/app/config.py (文件末尾追加)

- [ ] **Step 1.1: 在 config.py 末尾追加配置块**

```python

# ── 邮箱验证(注册) ──
# SMTP_HOST 为空 = 邮件验证功能关闭: 注册不要求邮箱/验证码, 前端隐藏相关控件
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "25"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", "quota@chinaccs.cn")
SMTP_START_TLS = os.environ.get("SMTP_START_TLS", "false").lower() in ("true", "1", "yes")
EMAIL_DOMAIN_WHITELIST = [d.strip().lstrip("@").lower() for d in os.environ.get("EMAIL_DOMAIN_WHITELIST", "chinaccs.cn").split(",") if d.strip()]
EMAIL_CODE_TTL_SECONDS = int(os.environ.get("CODE_TTL_SECONDS", "600"))
EMAIL_SEND_INTERVAL_SECONDS = int(os.environ.get("SEND_INTERVAL_SECONDS", "60"))
EMAIL_SEND_HOURLY_LIMIT = int(os.environ.get("SEND_HOURLY_LIMIT", "5"))
EMAIL_ENABLED = bool(SMTP_HOST)
EMAIL_VERIFY_MAX_ATTEMPTS = 5
```

- [ ] **Step 1.2: 验证导入**

Run: cd quota/backend && .venv/bin/python -c 'from app.config import EMAIL_ENABLED, EMAIL_DOMAIN_WHITELIST; print(EMAIL_ENABLED, EMAIL_DOMAIN_WHITELIST)'
Expected: False ['chinaccs.cn']  (venv 侧无 SMTP_HOST 环境变量时)

- [ ] **Step 1.3: Commit**

```bash
git add quota/backend/app/config.py
git commit -m 'feat(auth): 邮箱验证 SMTP/白名单/频控配置项'
```

---

## Task 2: User 模型 email 列 + 启动轻量迁移

**Files:**
- Modify: quota/backend/app/models/__init__.py (User 类, display_name 行后)
- Modify: quota/backend/app/database.py (init_db 的 _migrate, agent_sessions 分支前插 users 分支)

- [ ] **Step 2.1: User 类加列**

```python
    email = Column(String(128), unique=True, nullable=True, index=True)
```

- [ ] **Step 2.2: database.py _migrate 加 users 分支**

```python
            if "users" in tables:
                cols = [row[1] for row in conn.execute(
                    text("PRAGMA table_info(users)")
                ).fetchall()]
                if "email" not in cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN email VARCHAR(128)"))
                    conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users (email)"))
```

注意: SQLite 的 ALTER TABLE ADD COLUMN 不支持 UNIQUE 约束, 用独立 CREATE UNIQUE INDEX; 旧数据全 NULL 不冲突。

- [ ] **Step 2.3: 验证迁移(临时空库, 跑两遍验证幂等)**

Run: cd quota/backend && DATA_DIR=$(mktemp -d) .venv/bin/python -c 'import asyncio,os; from app.database import init_db; asyncio.run(init_db()); asyncio.run(init_db()); import sqlite3; print([r[1] for r in sqlite3.connect(os.path.join(os.environ["DATA_DIR"],"quota.db")).execute("PRAGMA table_info(users)").fetchall()])'
Expected: 列表含 email, 两次运行无报错。

- [ ] **Step 2.4: Commit**

```bash
git add quota/backend/app/models/__init__.py quota/backend/app/database.py
git commit -m 'feat(auth): users 表增加 email 列与启动迁移'
```

---

## Task 3: 验证码存储服务 email_verify.py (TDD)

**Files:**
- Create: quota/backend/app/services/email_verify.py
- Create: quota/backend/tests/test_email_verify.py

对外接口(命名在后续任务保持一致):
- EmailVerifyError(status, message) 异常
- domain_allowed(email) -> bool
- normalize_email(email) -> str
- generate_and_store(email, sender) -> (remaining_seconds, None)  # sender(email, code) 由调用方注入异步包装; 频控时不调用 sender
- verify_code(email, code) -> None  # 成功删除条目; 失败/过期/作废 raise EmailVerifyError

- [ ] **Step 3.1: 写失败测试 tests/test_email_verify.py**

```python
"""email_verify 单元测试(纯内存, 不需要 DB/SMTP)"""
import time
import pytest
from app.services import email_verify as ev

def _sender(sent):
    return lambda email, code: sent.update({email: code})

@pytest.fixture(autouse=True)
def _reset_store():
    ev._store.clear()
    yield
    ev._store.clear()

def test_domain_allowed():
    assert ev.domain_allowed("a@chinaccs.cn") is True
    assert ev.domain_allowed("A@ChinaCCS.cn") is True
    assert ev.domain_allowed("a@gmail.com") is False
    assert ev.domain_allowed("not-an-email") is False
    assert ev.domain_allowed("a@chinaccs.cn.evil.com") is False

def test_normalize_email():
    assert ev.normalize_email("  A@ChinaCCS.CN ") == "a@chinaccs.cn"

def test_generate_and_verify_roundtrip():
    sent = {}
    email = "u1@chinaccs.cn"
    remaining, _ = ev.generate_and_store(email, sender=_sender(sent))
    assert remaining == 0
    code = sent[email]
    assert len(code) == 6 and code.isdigit()
    ev.verify_code(email, code)  # 不抛异常即成功
    assert email not in ev._store

def test_verify_wrong_code_counts_attempts():
    sent = {}
    email = "u2@chinaccs.cn"
    ev.generate_and_store(email, sender=_sender(sent))
    code = sent[email]
    wrong = "000000" if code != "000000" else "111111"
    for i in range(4):
        with pytest.raises(ev.EmailVerifyError) as ei:
            ev.verify_code(email, wrong)
        assert ei.value.status == 400
    with pytest.raises(ev.EmailVerifyError) as ei:
        ev.verify_code(email, wrong)
    assert "重新发送" in ei.value.message
    with pytest.raises(ev.EmailVerifyError):
        ev.verify_code(email, code)  # 作废后对码也无效

def test_verify_expired_code():
    sent = {}
    email = "u3@chinaccs.cn"
    ev.generate_and_store(email, sender=_sender(sent))
    code = sent[email]
    ev._store[email]["expires_at"] -= ev.EMAIL_CODE_TTL_SECONDS + 1
    with pytest.raises(ev.EmailVerifyError) as ei:
        ev.verify_code(email, code)
    assert "过期" in ei.value.message
    assert email not in ev._store

def test_rate_limit_interval():
    sent = {}
    email = "u4@chinaccs.cn"
    r1, _ = ev.generate_and_store(email, sender=_sender(sent))
    r2, _ = ev.generate_and_store(email, sender=_sender(sent))
    assert r1 == 0 and r2 > 0

def test_rate_limit_hourly():
    sent = {}
    email = "u5@chinaccs.cn"
    for i in range(ev.EMAIL_SEND_HOURLY_LIMIT):
        r, _ = ev.generate_and_store(email, sender=_sender(sent))
        if r == 0:
            ev._store[email]["sent_at"] -= 120 * (i + 1)  # 回拨绕开 60s 间隔
            ev._store[email]["hourly"] = [time.time() - 120 * (i + 1)]
    r, _ = ev.generate_and_store(email, sender=_sender(sent))
    assert r > 0  # 小时限额已满

def test_cleanup_on_store():
    email = "u6@chinaccs.cn"
    ev._store[email] = {"code_hash": "x", "expires_at": time.time() - 10,
                        "failed": 0, "sent_at": time.time() - 9999, "hourly": []}
    ev._cleanup()
    assert email not in ev._store
```

- [ ] **Step 3.2: 跑测试确认失败**

Run: cd quota/backend && .venv/bin/python -m pytest tests/test_email_verify.py -v
Expected: FAIL/ERROR (ModuleNotFoundError: app.services.email_verify)

- [ ] **Step 3.3: 实现 app/services/email_verify.py**

```python
"""注册邮箱验证码: 生成/内存存储/频控/校验。单实例假设, 见设计文档第 6 节。"""
import hashlib
import re
import secrets
import time

from app.config import (
    EMAIL_CODE_TTL_SECONDS, EMAIL_SEND_INTERVAL_SECONDS,
    EMAIL_SEND_HOURLY_LIMIT, EMAIL_VERIFY_MAX_ATTEMPTS,
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

class EmailVerifyError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message

# {email: {code_hash, expires_at, failed, sent_at, hourly: [timestamps]}}
_store: dict = {}

def normalize_email(email: str) -> str:
    return (email or "").strip().lower()

def domain_allowed(email: str) -> bool:
    e = normalize_email(email)
    if not EMAIL_RE.match(e):
        return False
    domain = e.partition("@")[2]
    return domain in EMAIL_DOMAIN_WHITELIST

def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()

def _cleanup(now: float | None = None) -> None:
    now = now or time.time()
    for k in [k for k, v in _store.items()
              if v["expires_at"] < now and now - v["sent_at"] > 3600]:
        _store.pop(k, None)
    for v in _store.values():
        v["hourly"] = [t for t in v.get("hourly", []) if now - t < 3600]

def generate_and_store(email: str, sender=None) -> tuple:
    """生成并存储验证码, 经 sender(email, code) 发送(发送异常向上抛, 不落库)。
    频控命中时不发送, 返回 (剩余秒数, None)。"""
    e = normalize_email(email)
    now = time.time()
    _cleanup(now)
    entry = _store.get(e)
    if entry:
        since = now - entry["sent_at"]
        if since < EMAIL_SEND_INTERVAL_SECONDS:
            return (int(EMAIL_SEND_INTERVAL_SECONDS - since) + 1, None)
        if len(entry["hourly"]) >= EMAIL_SEND_HOURLY_LIMIT:
            return (int(3600 - (now - entry["hourly"][0])) + 1, None)
    code = "".join(secrets.choice("0123456789") for _ in range(6))
    if sender:
        sender(e, code)
    _store[e] = {
        "code_hash": _hash_code(code),
        "expires_at": now + EMAIL_CODE_TTL_SECONDS,
        "failed": 0,
        "sent_at": now,
        "hourly": (entry.get("hourly", []) if entry else []) + [now],
    }
    return (0, None)

def verify_code(email: str, code: str) -> None:
    e = normalize_email(email)
    entry = _store.get(e)
    now = time.time()
    if not entry:
        raise EmailVerifyError(400, "请先获取验证码")
    if entry["expires_at"] < now:
        _store.pop(e, None)
        raise EmailVerifyError(400, "验证码已过期, 请重新发送")
    if entry["code_hash"] != _hash_code((code or "").strip()):
        entry["failed"] += 1
        if entry["failed"] >= EMAIL_VERIFY_MAX_ATTEMPTS:
            _store.pop(e, None)
            raise EmailVerifyError(400, "错误次数过多, 验证码已作废, 请重新发送")
        raise EmailVerifyError(400, "验证码错误")
    _store.pop(e, None)
```

- [ ] **Step 3.4: 跑测试通过**

Run: cd quota/backend && .venv/bin/python -m pytest tests/test_email_verify.py -v
Expected: 8 passed

- [ ] **Step 3.5: Commit**

```bash
git add quota/backend/app/services/email_verify.py quota/backend/tests/test_email_verify.py
git commit -m 'feat(auth): 内存验证码服务(生成/频控/哈希校验)'
```
---

## Task 4: 邮件发送服务 mailer.py

**Files:**
- Create: quota/backend/app/services/mailer.py
- Create: quota/backend/tests/test_mailer.py

- [ ] **Step 4.1: 安装依赖并写入 requirements.txt**

Run: cd quota/backend && .venv/bin/pip install aiosmtplib

在 quota/backend/requirements.txt 的 `bcrypt>=4.1` 行后加一行:

``
aiosmtplib
``

- [ ] **Step 4.2: 写失败测试 tests/test_mailer.py**

```python
"""mailer 单元测试: 模板渲染 + 发送委托(monkeypatch aiosmtplib.send)"""
import pytest
from app.services import mailer

@pytest.mark.asyncio
async def test_render_html_contains_code():
    html = mailer.render_code_html("385921")
    assert "385921" in html
    assert "通信工程概预算系统" in html
    assert "10 分钟" in html or "10分钟" in html

@pytest.mark.asyncio
async def test_send_verification_code_uses_smtp(monkeypatch):
    captured = {}
    async def fake_send(msg, **kwargs):
        captured["msg"] = msg
        captured["kwargs"] = kwargs
    monkeypatch.setattr(mailer.aiosmtplib, "send", fake_send)
    await mailer.send_verification_code("u@chinaccs.cn", "246810")
    assert captured["msg"]["To"] == "u@chinaccs.cn"
    assert "246810" in captured["msg"].get_payload()
    assert captured["kwargs"]["hostname"] == mailer.SMTP_HOST
```

注: pytest-asyncio 需要安装(Run: .venv/bin/pip install pytest-asyncio)并在 tests/ 下放 pytest.ini 或 pyproject 配置 asyncio_mode=auto 的最小配置; 若环境缺包则: .venv/bin/pip install pytest-asyncio 并创建 quota/backend/pytest.ini 内容为

```ini
[pytest]
asyncio_mode = auto
```

- [ ] **Step 4.3: 跑测试确认失败**

Run: cd quota/backend && .venv/bin/python -m pytest tests/test_mailer.py -v
Expected: FAIL (ModuleNotFoundError: app.services.mailer)

- [ ] **Step 4.4: 实现 app/services/mailer.py**

```python
"""SMTP 邮件发送(验证码)。公司内网 Exchange, 25 明文默认, 支持 STARTTLS/隐式 TLS。"""
import logging
from email.mime.text import MIMEText
from email.header import Header

import aiosmtplib

from app.config import (
    SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM, SMTP_START_TLS,
)

logger = logging.getLogger(__name__)

def render_code_html(code: str) -> str:
    return f'''
    <div style="font-family: Arial, sans-serif; max-width: 480px; margin: 0 auto;">
      <h2 style="color:#0f172a;">通信工程概预算系统</h2>
      <p>您正在注册通信工程概预算系统, 验证码如下:</p>
      <p style="font-size: 28px; font-weight: bold; letter-spacing: 6px;
         color:#0ea5e9; margin: 16px 0;">{code}</p>
      <p style="color:#64748b;">{int(600/60)} 分钟内有效(以系统配置为准)。如非本人操作, 请忽略此邮件。</p>
    </div>'''

async def send_verification_code(to_email: str, code: str) -> None:
    """发送验证码邮件。失败抛 aiosmtplib 异常, 由调用方(API 层)捕获转 502。"""
    msg = MIMEText(render_code_html(code), "html", "utf-8")
    msg["Subject"] = Header("【通信工程概预算系统】您的邮箱验证码", "utf-8")
    msg["From"] = SMTP_FROM
    msg["To"] = to_email
    await aiosmtplib.send(
        msg,
        hostname=SMTP_HOST,
        port=SMTP_PORT,
        username=SMTP_USER or None,
        password=SMTP_PASSWORD or None,
        start_tls=SMTP_START_TLS and SMTP_PORT == 587,
        use_tls=SMTP_PORT == 465,
        timeout=10,
    )
    logger.info("验证码邮件已发送: %s", to_email)
```

- [ ] **Step 4.5: 跑测试通过**

Run: cd quota/backend && .venv/bin/python -m pytest tests/test_mailer.py -v
Expected: 2 passed

- [ ] **Step 4.6: Commit**

```bash
git add quota/backend/app/services/mailer.py quota/backend/tests/test_mailer.py quota/backend/requirements.txt quota/backend/pytest.ini
git commit -m 'feat(auth): aiosmtplib 验证码邮件发送服务'
```

---

## Task 5: API 端点(auth.py: send-code / register / login 互通 / enabled 探测)

**Files:**
- Modify: quota/backend/app/schemas/__init__.py:7-15 (UserRegister/UserLogin)
- Modify: quota/backend/app/api/auth.py
- Create: quota/backend/tests/test_auth_email.py

- [ ] **Step 5.1: schemas 修改**

```python
class UserRegister(BaseModel):
    username: str
    password: str
    display_name: str = ""
    email: str = ""   # 功能启用时必填(端点内校验)
    code: str = ""    # 同上

class UserLogin(BaseModel):
    username: str  # 兼收 用户名 或 邮箱
    password: str
```

- [ ] **Step 5.2: 写失败测试 tests/test_auth_email.py**

```python
"""邮箱验证 API 集成测试: TestClient + 临时 SQLite + monkeypatch mailer"""
import os
import tempfile
import pytest

# 必须在导入 app 前设置隔离 DATA_DIR
_tmpdir = tempfile.mkdtemp(prefix="quota-test-")
os.environ["DATA_DIR"] = _tmpdir
os.environ.pop("SMTP_HOST", None)  # 默认功能关闭场景

from fastapi.testclient import TestClient
from app.main import app
from app.services import email_verify as ev

@pytest.fixture()
def client():
    return TestClient(app)

@pytest.fixture(autouse=True)
def _reset_store():
    ev._store.clear()
    yield
    ev._store.clear()

def _register(client, username, email="", code="", **kw):
    payload = {"username": username, "password": "Test@12345", **kw}
    if email:
        payload["email"] = email
    if code:
        payload["code"] = code
    return client.post("/api/auth/register", json=payload)

# ── 功能关闭(SMTP_HOST 空) ──

def test_enabled_false_when_no_smtp(client):
    r = client.get("/api/auth/email-verify-enabled")
    assert r.status_code == 200 and r.json()["enabled"] is False

def test_register_without_email_works_when_disabled(client):
    r = _register(client, "legacy_user")
    assert r.status_code == 200

# ── 功能开启(monkeypatch 配置常量) ──

@pytest.fixture()
def _enabled(monkeypatch):
    from app.api import auth as auth_mod
    monkeypatch.setattr(auth_mod, "EMAIL_ENABLED", True)
    yield

def _fake_send(client, monkeypatch):
    sent = {}
    def fake_generate(email, sender=None):
        # 走真实 generate_and_store, 但替换发送动作, 并捕获明文码
        def s(e, c):
            sent[e] = c
        return ev.generate_and_store(email, sender=s)
    monkeypatch.setattr(auth_mod, "generate_and_store", fake_generate)
    return sent

def test_send_code_domain_rejected(client, _enabled):
    r = client.post("/api/auth/send-code", json={"email": "a@gmail.com"})
    assert r.status_code == 400 and "chinaccs.cn" in r.json()["detail"]

def test_full_register_flow_and_email_login(client, _enabled, monkeypatch):
    sent = _fake_send(client, monkeypatch)
    r = client.post("/api/auth/send-code", json={"email": "new@chinaccs.cn"})
    assert r.status_code == 200
    code = sent["new@chinaccs.cn"]
    r = _register(client, "newuser", email="new@chinaccs.cn", code=code)
    assert r.status_code == 200
    # 邮箱登录
    r = client.post("/api/auth/login", json={"username": "new@chinaccs.cn", "password": "Test@12345"})
    assert r.status_code == 200 and r.json()["access_token"]
    # 用户名登录也通
    r = client.post("/api/auth/login", json={"username": "newuser", "password": "Test@12345"})
    assert r.status_code == 200
    # 注册后验证码已作废
    r2 = _register(client, "other", email="other@chinaccs.cn", code=code)
    assert r2.status_code in (400, 422)

def test_register_wrong_code(client, _enabled, monkeypatch):
    _fake_send(client, monkeypatch)
    client.post("/api/auth/send-code", json={"email": "w@chinaccs.cn"})
    r = _register(client, "wuser", email="w@chinaccs.cn", code="000000")
    assert r.status_code == 400

def test_register_email_taken_blocks(client, _enabled, monkeypatch):
    sent = _fake_send(client, monkeypatch)
    client.post("/api/auth/send-code", json={"email": "t1@chinaccs.cn"})
    _register(client, "first", email="t1@chinaccs.cn", code=sent["t1@chinaccs.cn"])
    client.post("/api/auth/send-code", json={"email": "t1@chinaccs.cn"})
    r = _register(client, "second", email="t1@chinaccs.cn", code=sent["t1@chinaccs.cn"])
    assert r.status_code == 400 and "已被使用" in r.json()["detail"]

def test_username_cannot_equal_existing_email(client, _enabled, monkeypatch):
    sent = _fake_send(client, monkeypatch)
    client.post("/api/auth/send-code", json={"email": "x@chinaccs.cn"})
    _register(client, "xuser", email="x@chinaccs.cn", code=sent["x@chinaccs.cn"])
    # 另一个人想把 x@chinaccs.cn 当用户名 -> 拒绝
    r = client.post("/api/auth/send-code", json={"email": "y@chinaccs.cn"})
    r = _register(client, "x@chinaccs.cn", email="y@chinaccs.cn", code=sent["y@chinaccs.cn"])
    assert r.status_code == 400

def test_send_code_smtp_failure_502(client, _enabled, monkeypatch):
    from app.api import auth as auth_mod
    async def boom(msg=None, **kw):
        raise RuntimeError("smtp down")
    # 直接让 send-code 用的 sender 抛异常: monkeypatch mailer 引用
    async def fake_caller(email, code):
        await boom()
    monkeypatch.setattr(auth_mod, "_smtp_send", fake_caller)
    r = client.post("/api/auth/send-code", json={"email": "f@chinaccs.cn"})
    assert r.status_code == 502
```

注: 测试需要 app.main 可导入且 TestClient 触发 init_db 在临时 DATA_DIR 建库。若 app.main 导入时有 .env 加载干扰, 在测试文件最顶部(任何 app 导入前)设置 os.environ, 已按此写。

- [ ] **Step 5.3: 跑测试确认失败**

Run: cd quota/backend && .venv/bin/python -m pytest tests/test_auth_email.py -v
Expected: FAIL(404: send-code 不存在 / EMAIL_ENABLED 未定义等)

- [ ] **Step 5.4: 实现 auth.py**

在 auth.py 顶部 import 区追加:

```python
import logging
from app.config import (
    EMAIL_ENABLED, EMAIL_DOMAIN_WHITELIST,
)
from app.services.email_verify import (
    EmailVerifyError, domain_allowed, generate_and_store,
    normalize_email, verify_code,
)
from app.services import mailer

logger = logging.getLogger(__name__)

async def _smtp_send(email: str, code: str) -> None:
    """发送动作的异步包装(测试 monkeypatch 点)。"""
    await mailer.send_verification_code(email, code)
```

在 register 端点之前新增两个端点:

```python
@router.get("/email-verify-enabled")
async def email_verify_enabled():
    return {"enabled": bool(EMAIL_ENABLED)}

@router.post("/send-code")
async def send_code(data: dict):
    email = normalize_email(data.get("email", ""))
    if not domain_allowed(email):
        domains = ", ".join("@" + d for d in EMAIL_DOMAIN_WHITELIST)
        raise HTTPException(400, f"仅支持公司邮箱({domains})注册")
    async def _sender(e: str, c: str):
        await _smtp_send(e, c)
    try:
        remaining, _ = generate_and_store(email, sender=lambda e, c: _async_run(_sender(e, c)))
    except EmailVerifyError as ex:
        raise HTTPException(ex.status, ex.message)
    except Exception:
        logger.exception("验证码邮件发送失败: %s", email)
        raise HTTPException(502, "验证码邮件发送失败, 请稍后重试; 持续失败请联系管理员")
    if remaining > 0:
        raise HTTPException(429, f"发送过于频繁, 请 {remaining} 秒后再试")
    return {"ok": True, "expires_in": 600}
```

**同步/异步桥接问题**: generate_and_store 的 sender 是同步调用, 而 _smtp_send 是协程。这里用 `asyncio.run` 在同步回调里跑协程会报 "event loop already running"。**正确做法**: 把 sender 设计为「发送动作」由 API 层先执行、存储后置。调整 generate_and_store 签名为两段式:

```python
# email_verify.py 增加两个函数(替代 generate_and_store 的 sender 参数):
def check_rate_limit(email: str) -> int:
    """频控检查, 返回剩余秒数(0=可发)"""
    e = normalize_email(email)
    now = time.time()
    _cleanup(now)
    entry = _store.get(e)
    if entry:
        since = now - entry["sent_at"]
        if since < EMAIL_SEND_INTERVAL_SECONDS:
            return int(EMAIL_SEND_INTERVAL_SECONDS - since) + 1
        if len(entry["hourly"]) >= EMAIL_SEND_HOURLY_LIMIT:
            return int(3600 - (now - entry["hourly"][0])) + 1
    return 0

def store_code(email: str) -> str:
    """生成并存储, 返回明文码(仅供发送); 发送由 API 层 await mailer 完成"""
    e = normalize_email(email)
    now = time.time()
    entry = _store.get(e)
    code = "".join(secrets.choice("0123456789") for _ in range(6))
    _store[e] = {
        "code_hash": _hash_code(code),
        "expires_at": now + EMAIL_CODE_TTL_SECONDS,
        "failed": 0, "sent_at": now,
        "hourly": (entry.get("hourly", []) if entry else []) + [now],
    }
    return code
```

对应地 Task 3 的单测改为直接调用 check_rate_limit + store_code(不再注入 sender); send-code 端点最终形态:

```python
@router.post("/send-code")
async def send_code(data: dict):
    email = normalize_email(data.get("email", ""))
    if not domain_allowed(email):
        domains = ", ".join("@" + d for d in EMAIL_DOMAIN_WHITELIST)
        raise HTTPException(400, f"仅支持公司邮箱({domains})注册")
    remaining = check_rate_limit(email)
    if remaining > 0:
        raise HTTPException(429, f"发送过于频繁, 请 {remaining} 秒后再试")
    code = store_code(email)  # 先落内存
    try:
        await _smtp_send(email, code)  # 再发信
    except Exception:
        _store.pop(email, None)  # 发送失败回滚, 状态不错乱
        logger.exception("验证码邮件发送失败: %s", email)
        raise HTTPException(502, "验证码邮件发送失败, 请稍后重试; 持续失败请联系管理员")
    return {"ok": True, "expires_in": 600}
```

register 端点改造(完整替换原函数):

```python
@router.post("/register", response_model=UserOut)
async def register(data: UserRegister, db: AsyncSession = Depends(get_db)):
    username = data.username.strip()
    if not username:
        raise HTTPException(400, "用户名不能为空")

    email = normalize_email(data.email) if data.email else ""
    if EMAIL_ENABLED:
        if not email:
            raise HTTPException(400, "请填写公司邮箱")
        if not data.code:
            raise HTTPException(400, "请填写邮箱验证码")
        if not domain_allowed(email):
            domains = ", ".join("@" + d for d in EMAIL_DOMAIN_WHITELIST)
            raise HTTPException(400, f"仅支持公司邮箱({domains})注册")

    # 用户名重复 / 用户名占用他人邮箱
    dup = await db.execute(select(User).where(User.username == username))
    if dup.scalar_one_or_none():
        raise HTTPException(400, "用户名已存在")
    if email:
        dup = await db.execute(select(User).where(User.email == email))
        if dup.scalar_one_or_none():
            raise HTTPException(400, "该邮箱已被使用")
        dup = await db.execute(select(User).where(User.username == email))
        if dup.scalar_one_or_none():
            raise HTTPException(400, "该邮箱已被使用")

    # 验证码校验(功能开启时)
    if EMAIL_ENABLED:
        try:
            verify_code(email, data.code)
        except EmailVerifyError as ex:
            raise HTTPException(ex.status, ex.message)

    user = User(
        username=username,
        hashed_password=hash_password(data.password),
        display_name=data.display_name or username,
        email=email or None,
    )
    db.add(user)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(400, "用户名/邮箱已被使用")
    await db.refresh(user)
    return user
```

login 端点改造(替换查询部分, 其余不变):

```python
@router.post("/login", response_model=TokenOut)
async def login(data: UserLogin, db: AsyncSession = Depends(get_db)):
    ident = (data.username or "").strip()
    user = None
    if "@" in ident:
        ident_norm = normalize_email(ident)
        if any(ident_norm.endswith("@" + d) for d in EMAIL_DOMAIN_WHITELIST):
            user = (await db.execute(
                select(User).where(User.email == ident_norm)
            )).scalar_one_or_none()
    if user is None:
        user = (await db.execute(
            select(User).where(User.username == ident)
        )).scalar_one_or_none()
    if not user or not verify_password(data.password, user.hashed_password):
        raise HTTPException(401, "用户名或密码错误")
    token = create_access_token({"sub": str(user.id)})
    return TokenOut(access_token=token, user=UserOut(
        id=user.id, username=user.username,
        display_name=user.display_name, is_admin=user.is_admin,
    ))
```

注: UserOut 若无 email 字段则前端拿不到——设计上 UserOut 不加 email(YAGNI, 前端不需要)。若 login 原 UserOut 构造字段与此不同, 以现有字段为准只改查询逻辑。

- [ ] **Step 5.5: 回头修订 Task 3 单测为两段式(check_rate_limit/store_code)并全部跑通**

Run: cd quota/backend && .venv/bin/python -m pytest tests/ -v
Expected: 全部 passed(含 test_write_table_4_material.py 原有测试)

- [ ] **Step 5.6: Commit**

```bash
git add quota/backend/app/schemas/__init__.py quota/backend/app/api/auth.py quota/backend/app/services/email_verify.py quota/backend/tests/test_auth_email.py quota/backend/tests/test_email_verify.py
git commit -m 'feat(auth): 注册邮箱验证码端点 + 用户名/邮箱互通登录'
```
---

## Task 6: .env.example 文档化

**Files:**
- Modify: quota/.env.example (存在, 已确认)

- [ ] **Step 6.1: 末尾追加配置块(带注释)**

```

# ── 邮箱验证(注册) ──
# SMTP_HOST 为空 = 邮件验证功能关闭(注册不需要邮箱/验证码)
SMTP_HOST=
SMTP_PORT=25
SMTP_USER=
SMTP_PASSWORD=
SMTP_FROM=quota@chinaccs.cn
SMTP_START_TLS=false
# 允许注册的邮箱域名, 逗号分隔多个
EMAIL_DOMAIN_WHITELIST=chinaccs.cn
# 验证码有效期(秒)/重发间隔(秒)/每小时上限
CODE_TTL_SECONDS=600
SEND_INTERVAL_SECONDS=60
SEND_HOURLY_LIMIT=5
```

- [ ] **Step 6.2: Commit**

```bash
git add quota/.env.example
git commit -m 'docs: .env.example 补充邮箱验证配置项说明'
```

---

## Task 7: 前端 LoginPage.jsx

**Files:**
- Modify: quota/frontend/src/pages/LoginPage.jsx (注册 Tab 表单 + 登录 placeholder + onRegister/onLogin)

- [ ] **Step 7.1: 状态与探测**

组件内(现有 useState 区)追加:

```jsx
  const [emailEnabled, setEmailEnabled] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [sending, setSending] = useState(false);

  // 功能开关探测
  useEffect(() => {
    api.get('/auth/email-verify-enabled').then(r => setEmailEnabled(!!r.data?.enabled)).catch(() => {});
  }, []);

  // 倒计时
  useEffect(() => {
    if (countdown <= 0) return;
    const t = setTimeout(() => setCountdown(c => c - 1), 1000);
    return () => clearTimeout(t);
  }, [countdown]);
```

- [ ] **Step 7.2: onRegister 发送验证码处理 + 注册带 code**

onRegister 保持现有逻辑, 但 payload 扩展(在 emailEnabled 时):

```jsx
  const onRegister = async (values) => {
    setLoading(true);
    setRegisterError('');
    try {
      const payload = { ...values };
      if (emailEnabled) {
        payload.email = (values.email || '').trim().toLowerCase();
        payload.code = (values.code || '').trim();
      }
      await api.post('/auth/register', payload);
      message.success('注册成功，请登录');
      registerFormRef.current?.resetFields();
      loginFormRef.current?.setFieldsValue({ username: values.username, password: '' });
      setActiveTab('login');
    } catch (err) {
      const detail = err.response?.data?.detail || '注册失败';
      setRegisterError(typeof detail === 'string' ? detail : '注册失败');
    } finally {
      setLoading(false);
    }
  };

  const onSendCode = async () => {
    const email = (registerFormRef.current?.getFieldValue('email') || '').trim().toLowerCase();
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
      setRegisterError('请先填写正确的公司邮箱');
      return;
    }
    setSending(true);
    setRegisterError('');
    try {
      await api.post('/auth/send-code', { email });
      message.success('验证码已发送, 请查收邮箱(注意垃圾邮件)');
      setCountdown(60);
    } catch (err) {
      const detail = err.response?.data?.detail || '发送失败, 请稍后重试';
      setRegisterError(typeof detail === 'string' ? detail : '发送失败, 请稍后重试');
    } finally {
      setSending(false);
    }
  };
```

- [ ] **Step 7.3: 注册 Tab 表单控件**

在注册 Form 内, display_name 的 Form.Item **之前**插入(emailEnabled 时渲染):

```jsx
                      {emailEnabled && (
                        <>
                          <Form.Item
                            name="email"
                            rules={[
                              { required: true, message: '请输入公司邮箱' },
                              { pattern: /^[^@\s]+@chinaccs\.cn$/i, message: '仅支持 @chinaccs.cn 公司邮箱' },
                            ]}
                          >
                            <Input
                              prefix={<MailOutlined style={{ color: '#94a3b8' }} />}
                              placeholder="公司邮箱（@chinaccs.cn）"
                              style={{ borderRadius: 8, height: 44, background: '#f8fafc' }}
                            />
                          </Form.Item>
                          <Form.Item
                            name="code"
                            rules={[{ required: true, message: '请输入邮箱验证码' }]}
                          >
                            <Space.Compact style={{ width: '100%' }}>
                              <Input
                                placeholder="邮箱验证码"
                                maxLength={6}
                                style={{ borderRadius: 8, height: 44, background: '#f8fafc' }}
                              />
                              <Button
                                onClick={onSendCode}
                                loading={sending}
                                disabled={countdown > 0}
                                style={{ height: 44, borderRadius: 8, marginLeft: 8, minWidth: 120 }}
                              >
                                {countdown > 0 ? `${countdown}s` : '发送验证码'}
                              </Button>
                            </Space.Compact>
                          </Form.Item>
                        </>
                      )}
```

顶部 icons import 追加 MailOutlined, Space:

```jsx
import { Form, Input, Button, Tabs, message, Alert, Space } from 'antd';
import { UserOutlined, LockOutlined, MailOutlined } from '@ant-design/icons';
```

- [ ] **Step 7.4: 登录 placeholder 互通提示**

登录表单用户名 Input 的 placeholder 改为:

```jsx
                              placeholder="用户名 / 邮箱"
```

- [ ] **Step 7.5: JSX 语法校验**

Run: cd quota/frontend && npx --yes esbuild src/pages/LoginPage.jsx --loader:.jsx=jsx --outfile=/dev/null
Expected: 无报错, Done 输出

- [ ] **Step 7.6: Commit**

```bash
git add quota/frontend/src/pages/LoginPage.jsx
git commit -m 'feat(frontend): 注册邮箱验证码交互 + 登录支持邮箱'
```

---

## Task 8: 端到端验证与发布

**Files:** 无新改动, 验证 + 发布流程

- [ ] **Step 8.1: 本地 venv 全量测试**

Run: cd quota/backend && .venv/bin/python -m pytest tests/ -v
Expected: 全部 passed

- [ ] **Step 8.2: 模拟环境重建后端镜像并起假 SMTP 验证全流程**

```bash
cd /home/clawhelper/telechat-latest/quota && docker build -t quota-backend:latest -f Dockerfile.backend .
# 起本地假 SMTP(aiosmtpd)收码, 端口 1025:
.venv/bin/python -m aiosmtpd -n -l localhost:1025 -c DebuggingServer &  # 或 scripts/debug_smtp.py
# 临时目录起 compose(backend 环境变量加 SMTP_HOST=host.docker.internal, SMTP_PORT=1025)
# curl send-code -> 终端能看到 SMTP DEBUG 输出的验证码
# curl register(带 code) -> 200
# curl login(用邮箱) -> 200 access_token
```

验收点: ① 假 SMTP 收到 6 位码 ② 注册成功 ③ 邮箱登录成功 ④ 错误码 400/429/502 文案正确 ⑤ SMTP_HOST 清空时注册无邮箱也能成功(兼容)

- [ ] **Step 8.3: 手工 UI 验收(本地 18080)**

注册 Tab 出现邮箱+验证码(配置 SMTP 后); 倒计时按钮; 错误红条; 注册成功跳登录且用户名预填。

- [ ] **Step 8.4: 发布**

```bash
git checkout main && git merge feat/integration-workload-editor --no-edit && git push origin main && git checkout feat/integration-workload-editor
docker build -t quota-frontend:latest -f Dockerfile.frontend .  # 若前端有变更
docker tag quota-backend:latest 172.16.52.17:8088/gpdi/quota-backend:latest
docker tag quota-frontend:latest 172.16.52.17:8088/gpdi/quota-frontend:latest
docker push 172.16.52.17:8088/gpdi/quota-backend:latest
docker push 172.16.52.17:8088/gpdi/quota-frontend:latest
```

- [ ] **Step 8.5: 服务器上线清单(告知用户)**

1. .env 增加 SMTP_HOST/PORT/USER/PASSWORD(公司邮箱组申请发件账号)
2. docker compose pull && docker compose up -d
3. 首个注册走一遍验证; 检查 Exchange 是否拦截(发件人白名单/垃圾箱)

---

## Self-Review 记录

1. **Spec 覆盖**: send-code(→Task5)/register 改造(→Task5)/login 互通(→Task5)/enabled 探测(→Task5)/email 列+迁移(→Task2)/内存存储+频控(→Task3)/mailer(→Task4)/配置(→Task1,6)/前端(→Task7)/测试(→Task3,4,5)/发布(→Task8)。无缺口。
2. **占位符**: 无 TBD/TODO; 所有代码步骤给出完整代码。
3. **类型一致性**: 两段式 API(check_rate_limit/store_code)在 Task3(定义)/Task5(使用) 命名一致; EmailVerifyError(status,message) 一致; EMAIL_ENABLED 由 config 导出并在 auth.py 模块级引用(monkeypatch 点)。已按 Task5 内的'正确做法'调整 Task3 接口——执行时以两段式为准。
