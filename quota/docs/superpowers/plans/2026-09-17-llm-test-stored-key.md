# `/test` 空 key 回退取已存 key Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 `POST /settings/llm/test` 在收到空 `api_key` 时回退使用该用户该 provider 的已存 key，修掉"不改 API Key 直接点「测试连接」必然失败"这个既有缺陷。

**Architecture:** 纯后端逻辑改动（`test_config` 里插入一段"回退取库"），加上**分层测试**：后端回退逻辑由 pytest 直接断言（monkeypatch `AsyncOpenAI`，无网络依赖）；前端"未改动时传空串"的契约由 e2e 用 `page.route` 拦截请求、断言请求体来守护。零 schema 改动、零前端改动。

**Tech Stack:** FastAPI + SQLAlchemy(async) + pytest（`backend/.venv`）；e2e 用系统 python3 + Playwright（`quota/e2e/`）。

**Spec:** `quota/docs/superpowers/specs/2026-09-17-llm-test-stored-key-design.md`

---

## 全局约定（每个 Task 都必须遵守）

🔴 **本仓库绝对禁令**

1. **绝不 `git stash` / `git stash pop`**。`quota/data/quota.db` 被跟踪且常年 `M`，stash 会替换它的 inode，运行中的后端连接池会开始报 `attempt to write a readonly database`（界面表现为"保存修改 500"），只能靠重启后端恢复。需要临时还原工作区时，用 `git diff > /tmp/xxx.patch` 或只操作明确列出的文件。
2. **绝不提交 `quota/data/quota.db`**。只按显式文件清单 `git add <path>`，**绝不** `git add -A` / `git add .` / `git commit -a`。
3. **git 根目录是 `/home/clawhelper/telechat-latest`**（不是 `quota/`），所有 `git` 命令的路径都带 `quota/` 前缀。

**命令**

```bash
# 后端测试（必须用 backend 的 venv，系统 python3 缺依赖）
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q

# e2e（用系统 python3，不是 backend/.venv）
cd /home/clawhelper/telechat-latest/quota/e2e && python3 -m pytest test_settings_page.py -q
```

**反证是本计划的硬要求**：每个 Task 都要"改坏实现 → 亲眼看到 FAILED → 还原 → `git diff` 校验还原干净"。本项目已多次栽在"断言看起来做了其实咬不住"上。

---

## File Structure

| 文件 | 职责 | 动作 |
|---|---|---|
| `quota/backend/app/api/settings.py` | `test_config` 加"空 key 回退取已存 key" | **修改**（约 10 行） |
| `quota/backend/tests/test_settings_llm_test.py` | 后端回退逻辑的 3 条用例 | **新建** |
| `quota/e2e/test_settings_page.py` | T8 从"断言界面文案"改为"拦截请求断言请求体" | **修改** |
| `quota/docs/superpowers/specs/2026-09-16-settings-page-redesign-design.md` | §10.3 由"已知缺陷"改为"已修复" | **修改** |

**不改动**：任何 schema、任何前端源码、`PUT /active`、`AppLayout`、模板文件。

---

## Task 1: 后端回退逻辑 + pytest

**Files:**
- Modify: `quota/backend/app/api/settings.py`（`test_config`，约 `:231-266`）
- Test: `quota/backend/tests/test_settings_llm_test.py`（新建）

**背景**：`test_config` 现在在 `not req.api_key and req.provider != "ollama"` 时直接返回「缺少 API Key」（`settings.py:247-248`）。掩码不可逆，所以前端"未改动"时只能传空串 ⇒ 这条短路把正常操作变成了必然失败。

- [ ] **Step 1: 写失败测试**

创建 `quota/backend/tests/test_settings_llm_test.py`：

```python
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
```

- [ ] **Step 2: 跑测试，确认 T1 失败**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_settings_llm_test.py -q
```
Expected: `1 failed, 2 passed` —— T1 失败在 `assert resp.json()["ok"] is True`（当前实现直接返回 `ok:false`「缺少 API Key」）。T2/T3 现在就应通过（它们描述的是现有行为）。

- [ ] **Step 3: 实现回退**

在 `quota/backend/app/api/settings.py` 的 `test_config` 里，把这两行：

```python
    if not req.api_key and req.provider != "ollama":
        return LLMTestResponse(ok=False, message="缺少 API Key")
```

替换为：

```python
    # 前端在"用户没改 Key"时只能传空串（掩码不可逆，见 _mask_key）⇒ 回退取该用户
    # **该 provider** 的已存 key。与 PUT /active 的"空 = 保留旧值"语义保持一致。
    # 注意：必须按 req.provider 取，不能取"当前 active 配置" —— 用户可能已经在表单里
    # 切到了另一个 provider（尚未保存），拿旧 provider 的 key 去测新 provider 是错的。
    api_key = req.api_key
    if not api_key and req.provider != "ollama":
        row = (await db.execute(
            select(UserLLMConfig).where(
                UserLLMConfig.user_id == user.id,
                UserLLMConfig.provider == req.provider,
            )
        )).scalar_one_or_none()
        if row and row.api_key_encrypted:
            api_key = decrypt_api_key(row.api_key_encrypted)

    if not api_key and req.provider != "ollama":
        return LLMTestResponse(ok=False, message="缺少 API Key")
```

再把下游构造 client 的那一行：

```python
        client = AsyncOpenAI(api_key=req.api_key or "ollama", base_url=base_url)
```

改为：

```python
        client = AsyncOpenAI(api_key=api_key or "ollama", base_url=base_url)
```

⚠️ **顺序**：「缺少 API Key」的判断必须在回退**之后**。

- [ ] **Step 4: 跑测试，确认全绿**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_settings_llm_test.py -q
```
Expected: `3 passed`

- [ ] **Step 5: 反证（必须做）**

先备份：`cp app/api/settings.py /tmp/settings-api.bak`

把刚加的回退块**注掉**（或把 `if not api_key and req.provider != "ollama"` 那段挪到回退**之前**）：

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_settings_llm_test.py -q
```
Expected: **T1 FAILED**（回到"缺少 API Key"）

还原并校验：

```bash
cp /tmp/settings-api.bak /home/clawhelper/telechat-latest/quota/backend/app/api/settings.py
rm -f /tmp/settings-api.bak
cd /home/clawhelper/telechat-latest && git --no-pager diff --stat -- quota/backend/app/api/settings.py
```
Expected: 还原后 `git diff --stat` **仍有输出** —— 那正是**实现版**相对 HEAD 的改动（备份是在"实现完成、开始反证"之前做的，所以还原后剩下的就是实现版本身）；再重跑一次测试应为 `3 passed`

- [ ] **Step 6: 后端全量不回归**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q
```
Expected: 全部通过（改动前基线约 243 passed；本 Task 新增 3 条 ⇒ 数字应为 `243 + 3`，以实际为准，但**不允许有 failed**）

- [ ] **Step 7: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/settings.py quota/backend/tests/test_settings_llm_test.py
git commit -m "fix(api): /settings/llm/test 空 key 时回退取该 provider 的已存 key（修「不改 Key 点测试必然失败」）"
```

提交后用 `git show --stat HEAD` 确认只有这 2 个文件。

---

## Task 2: e2e T8 改写为"断言请求体"

**Files:**
- Modify: `quota/e2e/test_settings_page.py`（T8 整个函数 + 顶部 import）

**背景**：Task 1 修好之后，"前端传空串"与"前端把掩码当明文传"在**连接层面完全不可区分**（同 base_url、同网络结果）⇒ 继续断言界面文案的话，T8 在"掩码当明文"的回归下照样通过，是假断言。改为拦截请求、直接断言请求体。

- [ ] **Step 1: 补 `import json`**

在 `quota/e2e/test_settings_page.py` 顶部的 `import re` 之后加一行：

```python
import json
import re
```

（保持字母序：`json` 在 `re` 之前，最终为 `import json` / `import re` / 空行 / `import pytest`。）

- [ ] **Step 2: 替换 T8**

把文件末尾的 `test_masked_key_is_sent_as_empty` 整个函数替换为：

```python
def test_key_unchanged_sends_empty_string(page, frontend_url, api, providers):
    """T8：key 未改动时，前端提交的请求体里 `api_key` 必须是**空串**。

    为什么断言请求体而不是界面结果：后端已支持"空 key ⇒ 回退取已存 key"
    （`backend/app/api/settings.py` 的 `test_config`）⇒ "前端传空串"与"前端把掩码
    当明文传"在**连接层面完全不可区分**（同 base_url、同网络结果），靠界面文案断言
    不出这个契约。后端侧的回退逻辑由 `backend/tests/test_settings_llm_test.py` 守护。
    """
    target = next(p for p in providers if p["id"] == "openai")
    resp = api.put(
        "/api/settings/llm/active",
        data={
            "provider": "openai",
            "base_url": target["default_base_url"],
            "model": target["default_model"],
            "api_key": "sk-e2e-fake-key-for-mask-test",
        },
    )
    assert resp.ok, resp.text

    open_settings(page, frontend_url)
    key_value = page.locator("#api_key").input_value()
    assert "***" in key_value, f"Key 字段应显示掩码，实际 {key_value!r}"

    captured = {}

    def capture(route):
        captured["body"] = route.request.post_data
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"ok": True, "message": "stub"}),
        )

    page.route("**/api/settings/llm/test", capture)
    page.get_by_role("button", name=TEST_BUTTON).click()
    page.wait_for_selector(".settings-page__chip--ok", timeout=10000)

    assert "body" in captured, "没有拦截到 /test 请求"
    payload = json.loads(captured["body"])
    assert payload["api_key"] == "", (
        f'未改动 Key 时应传空串（后端据此回退取已存 key），实际 {payload["api_key"]!r}'
        " —— 若非空，说明掩码被当成了明文提交"
    )
    assert payload["provider"] == "openai"
```

- [ ] **Step 3: 跑全量 e2e，确认 8 条全过**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/e2e && python3 -m pytest test_settings_page.py -q
```
Expected: `8 passed`

- [ ] **Step 4: 反证（必须做）**

把 `quota/frontend/src/pages/SettingsPage.jsx` 里的 `isKeyUnchanged` 改成恒 `false`：

```bash
cd /home/clawhelper/telechat-latest/quota && cp frontend/src/pages/SettingsPage.jsx /tmp/sp3.bak && sed -i '/^  const isKeyUnchanged = useCallback((value) => ($/,/^  ), \[activeConfig\]);$/c\  const isKeyUnchanged = useCallback(() => false, []);' frontend/src/pages/SettingsPage.jsx && grep -n "isKeyUnchanged = " frontend/src/pages/SettingsPage.jsx
```

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/e2e && python3 -m pytest test_settings_page.py::test_key_unchanged_sends_empty_string -q
```
Expected: **FAILED**（`api_key` 非空 —— 前端把掩码当明文传了）

还原并校验：

```bash
cp /tmp/sp3.bak /home/clawhelper/telechat-latest/quota/frontend/src/pages/SettingsPage.jsx
rm -f /tmp/sp3.bak
cd /home/clawhelper/telechat-latest && git --no-pager diff --stat -- quota/frontend/src/pages/SettingsPage.jsx
```
Expected: **无输出**（还原干净）

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/e2e/test_settings_page.py
git commit -m "test(e2e): T8 改为拦截请求断言 api_key 请求体（后端回退后界面文案已无法区分前端契约）"
```

---

## Task 3: 生效验证 + 文档收尾

**Files:**
- Modify: `quota/docs/superpowers/specs/2026-09-16-settings-page-redesign-design.md`（§10.3）
- Modify: `quota/docs/superpowers/specs/2026-09-17-llm-test-stored-key-design.md`（追加执行记录）

- [ ] **Step 1: 重启 8000 的常驻 uvicorn（必须做）**

🔴 它**不带 `--reload`**，不重启则改动的端点行为对用户不可见（本项目踩过这个坑：新端点上线后前端一直报 404）。

```bash
ps -eo pid,etime,cmd | grep "[u]vicorn"
kill <上面看到的那个 pid>
cd /home/clawhelper/telechat-latest/quota/backend && nohup ./.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/quota-backend.log 2>&1 & disown
```

验证路由已生效（**空 body 的 POST** ⇒ 422，比真发请求安全）：

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8000/api/settings/llm/test
```
Expected: `422`

- [ ] **Step 2: 在真实环境验证修复真的生效**

用 `GPDI`（`user_id=4`）的 token 验证。**全是只读操作**（`GET /active` + `POST /test`），`/test` 不写库 ⇒ 不需要恢复配置，也不会碰到真实数据。

```bash
# 1) 签一个 GPDI 的 token（与 quota/e2e/conftest.py 的 token fixture 同构：
#    get_current_user 按 username 查用户，不需要密码）
TOKEN=$(cd /home/clawhelper/telechat-latest/quota && python3 -c "
import jwt, datetime, os
secret = os.environ.get('JWT_SECRET', 'dev-jwt-secret-key')
print(jwt.encode({'username': 'GPDI', 'exp': datetime.datetime.utcnow() + datetime.timedelta(hours=1)}, secret, algorithm='HS256'))
")

# 2) 该账号当前激活的 provider（第 3 步必须用它 —— 用别的会走「无记录」分支，看起来像没修好）
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/settings/llm/active

# 3) 空 key 提交测试（把 PROVIDER 换成上一步返回的 provider）
PROVIDER=minimax
curl -s -X POST http://127.0.0.1:8000/api/settings/llm/test \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d "{\"provider\":\"$PROVIDER\",\"api_key\":\"\",\"base_url\":\"\",\"model\":\"\"}"
```

Expected: 响应里**不是**「缺少 API Key」，而是真实的连接结果或鉴权/网络错误（说明回退取到了已存 key，并且真的把请求发出去了）。

⚠️ 若返回 **401** ⇒ 后端实际使用的 `JWT_SECRET` 与默认值不同，去 `quota/backend/.env` 或进程环境里取真值再签。**不要**为此修改后端配置。
⚠️ 若第 2 步显示该账号 `provider` 为**空串**（从未配置过）⇒ 它没有已存 key，本步无法验证。此时**跳过**，并在执行记录里写明"真实环境无已存配置，未做端到端验证；回退逻辑由 pytest T1 覆盖"。

- [ ] **Step 3: 更新 spec §10.3**

在 `quota/docs/superpowers/specs/2026-09-16-settings-page-redesign-design.md` 的 §10 第 3 条，把标题从

```
3. **「key 未改动」时点测试连接必然失败**（既有缺陷，本轮不修）。
```

改为：

```
3. **「key 未改动」时点测试连接必然失败** —— ✅ **已于 2026-09-17 修复**，见
   `specs/2026-09-17-llm-test-stored-key-design.md`（`/test` 现在会回退取该 provider 的已存 key）。
   下面保留当时的诊断记录，供追溯：
```

（其余诊断文字保留不动。）

- [ ] **Step 4: 追加执行记录**

在 `quota/docs/superpowers/specs/2026-09-17-llm-test-stored-key-design.md` 末尾追加 `## 10. 执行记录`，**逐项写实测结论**（不要写"符合预期"这类无信息量的话）：

1. 后端 3 条用例的结果（总数 / 通过数）
2. 后端全量测试的通过数，与改动前基线对比
3. 反证 a（注掉回退块）FAILED 的用例名
4. 反证 b（`isKeyUnchanged` 恒 false）FAILED 的用例名
5. e2e 全量 8 条的结果
6. 8000 重启后的路由验证结果（HTTP 码）
7. Step 2 用了哪种账号方式验证、实际响应内容
8. 本计划与实际的偏离（若有）

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/docs/superpowers/specs/2026-09-16-settings-page-redesign-design.md quota/docs/superpowers/specs/2026-09-17-llm-test-stored-key-design.md
git commit -m "docs(spec): /test 空 key 回退已修复（前置 spec §10.3 标记完成 + 本设计执行记录）"
```

---

## 完成判定

- [ ] `backend/tests/test_settings_llm_test.py` 3 条全过，且**反证 a 已做**（T1 变红过）
- [ ] 后端全量测试无 failed
- [ ] `quota/e2e/test_settings_page.py` 8 条全过，且**反证 b 已做**（T8 变红过）
- [ ] 8000 已重启，`POST /api/settings/llm/test` 空 body 返回 422
- [ ] 真实环境验证过"空 key 提交 ⇒ 不再返回「缺少 API Key」"
- [ ] 两份 spec 已更新，执行记录无占位符
- [ ] 每个 Task 各自成一次提交；`git status --porcelain` 中除 `quota/data/quota.db` 外无未提交改动
