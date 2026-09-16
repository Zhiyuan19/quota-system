"""E2E 的 fixture：隔离后端 / 隔离前端 / 浏览器 / 登录态 / HTTP 客户端。

隔离原则（本文件最重要的部分）：
  1. **原库零写入** —— 把 quota/data/quota.db 复制到 pytest 的 tmp 目录，
     让隔离后端只写副本。用例可以随便插行删行，跑完 tmp 自动清理。
  2. **隔离靠 DATA_DIR** —— app/config.py 的 DATABASE_URL 由 DATA_DIR 派生
     （config.py:7,22），运行时设 DATABASE_URL **完全无效**。别重蹈覆辙。
  3. **前端也隔离** —— 前端经 vite 代理访问后端，代理 target 由 VITE_API_TARGET
     覆盖（Task 1 加的能力），所以浏览器里跑的是一套独立前后端，
     不会碰到 8000/5173 上的日常实例。

依赖：系统 python3（3.10）有 playwright 1.59 与 pytest 9，但**没有** pytest-playwright
      ⇒ 这里有自己写的 `pw` / `browser` fixture（不是疏漏）。

🔴 E2E 必须跑 dev server（`vite`），**不能**用 `vite preview`：生产构建里
   `import.meta.env.DEV` 为 false ⇒ `window.__univerAPI` 不存在（setup.js 的
   DEV-only 钩子被 DCE 掉），表现为 wait_for_function 超时而非明确报错。
"""
import datetime
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

QUOTA_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = QUOTA_DIR / "backend"
FRONTEND_DIR = QUOTA_DIR / "frontend"
SOURCE_DB = QUOTA_DIR / "data" / "quota.db"

#: 用例统一操作的 session（owner 是 GPDI，见下）
TEMPLATE_SESSION_ID = 13
#: token 里的 username。get_current_user 按 username 查用户（services/auth.py:56-68），
#: 所以不需要密码，也不需要 /auth/login。
LOGIN_USERNAME = "GPDI"
LOGIN_USER_ID = 4


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url: str, timeout: float = 120.0) -> None:
    """等某个 HTTP 端点可用（服务起不来时要失败得明确，而不是让用例超时）。"""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status < 500:
                    return
        except (urllib.error.URLError, OSError) as exc:  # 还没起来
            last = exc
        time.sleep(0.5)
    raise RuntimeError(f"服务未在 {timeout}s 内就绪: {url}（最后错误：{last}）")


@pytest.fixture(scope="session")
def token() -> str:
    """签一个与后端同构的 token（PyJWT 在系统 python3 里，不需要后端 venv）。"""
    import jwt  # 延迟 import：让"没装 PyJWT"报成一条清楚的用例错误

    secret = os.environ.get("JWT_SECRET", "dev-jwt-secret-key")
    payload = {
        "username": LOGIN_USERNAME,
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=2),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


@pytest.fixture(scope="session")
def isolated_data_dir(tmp_path_factory) -> Path:
    """把真实库**复制**一份给隔离后端用；原库从头到尾只读。"""
    assert SOURCE_DB.exists(), f"缺少真实数据源 {SOURCE_DB}"
    data_dir = tmp_path_factory.mktemp("e2e-data")
    shutil.copy2(SOURCE_DB, data_dir / "quota.db")
    return data_dir


@pytest.fixture(scope="session")
def backend_url(isolated_data_dir) -> str:
    port = free_port()
    env = {**os.environ, "DATA_DIR": str(isolated_data_dir)}
    # 明确抹掉：它是无效变量（config.py 不读它），留着只会误导后来人
    env.pop("DATABASE_URL", None)
    proc = subprocess.Popen(
        [str(BACKEND_DIR / ".venv" / "bin" / "python"), "-m", "uvicorn",
         "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND_DIR), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        wait_http(f"{url}/docs")
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="session")
def frontend_url(backend_url) -> str:
    port = free_port()
    env = {**os.environ, "VITE_API_TARGET": backend_url}
    proc = subprocess.Popen(
        ["npx", "vite", "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
        cwd=str(FRONTEND_DIR), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        wait_http(url)
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="session")
def pw():
    """自己起 playwright（没有 pytest-playwright，就没有它的 `playwright` fixture）。"""
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(pw):
    b = pw.chromium.launch()
    yield b
    b.close()


@pytest.fixture
def page(browser, frontend_url, token):
    """已登录的页面：token 通过 init script 在页面脚本执行前写进 localStorage。

    这与"用户先登录再访问"等价（PrivateRoute 只检查 localStorage.token，App.jsx:16）。
    """
    context = browser.new_context(viewport={"width": 1700, "height": 1000})
    context.add_init_script(
        "window.localStorage.setItem('token', %s);"
        "window.localStorage.setItem('user', %s);"
        % (json.dumps(token), json.dumps(json.dumps({"id": LOGIN_USER_ID,
                                                     "username": LOGIN_USERNAME})))
    )
    pg = context.new_page()
    # 收集前端未捕获异常，用例末尾可断言"没有 JS 报错"
    pg.page_errors = []
    pg.on("pageerror", lambda exc: pg.page_errors.append(str(exc)))
    yield pg
    context.close()


@pytest.fixture
def api(pw, backend_url, token):
    """直连隔离后端的 HTTP 客户端（用于读服务端真值 / 清理数据）。"""
    ctx = pw.request.new_context(
        base_url=backend_url,
        extra_http_headers={"Authorization": f"Bearer {token}"},
    )
    yield ctx
    ctx.dispose()
