# `user_llm_configs` 唯一约束 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给 `user_llm_configs` 加上 `(user_id, provider)` 唯一约束与"每用户至多一条 active"的部分唯一索引，并让迁移保守清理已有重复数据，从而根治 `MultipleResultsFound ⇒ 500`。

**Architecture:** 模型声明（`__table_args__`）与 `init_db` 的手写迁移**两处一致**（项目已有"新鲜库 vs 迁移库定义分叉"的教训）；迁移先**保守去重**（保留 `is_active` 优先 → `updated_at` 最新 → `id` 最小，并打印被删 id）再建索引；`PUT /active` 的插入分支 catch `IntegrityError` 后回滚重查、改走更新分支，使并发保存不再 500。

**Tech Stack:** FastAPI + SQLAlchemy(async) + SQLite；pytest（`backend/.venv`）。

**Spec:** `quota/docs/superpowers/specs/2026-09-17-user-llm-config-unique-constraint-design.md`

---

## 全局约定（每个 Task 都必须遵守）

🔴 **本仓库绝对禁令**

1. **绝不 `git stash` / `git stash pop`**。`quota/data/quota.db` 被跟踪且常年 `M`，stash 会替换它的 inode，运行中的后端连接池会开始报 `attempt to write a readonly database`（界面表现为"保存修改 500"），只能靠重启后端恢复。
2. **绝不提交 `quota/data/quota.db`**。只按显式文件清单 `git add <path>`，**绝不** `git add -A` / `git add .` / `git commit -a`。
3. **git 根目录是 `/home/clawhelper/telechat-latest`**（不是 `quota/`），所有 `git` 命令路径都带 `quota/` 前缀。

**命令**

```bash
# 后端测试（必须用 backend 的 venv，系统 python3 缺依赖）
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q
```

**反证是硬要求**：每个 Task 都要"改坏实现 → 亲眼看到 FAILED → 还原 → 校验还原干净"。本项目已多次栽在"断言看起来做了其实咬不住"上。

---

## File Structure

| 文件 | 职责 | 动作 |
|---|---|---|
| `quota/backend/app/agent/models.py` | `UserLLMConfig` 加 `__table_args__`（唯一约束 + 部分唯一索引） | **修改** |
| `quota/backend/app/database.py` | `init_db` 的 `_migrate` 末尾加"去重 + 建索引" | **修改** |
| `quota/backend/app/api/settings.py` | `PUT /active` 插入分支处理并发 `IntegrityError` | **修改** |
| `quota/backend/tests/test_user_llm_config_unique.py` | 4 条用例 | **新建** |
| `quota/docs/superpowers/specs/2026-09-17-user-llm-config-unique-constraint-design.md` | 追加执行记录 | **修改** |

**不改动**：前端、`/test` 回退逻辑、`hermes_adapter.py`、任何其它查询。

---

## Task 1: 模型约束 + 迁移去重 + 测试

**Files:**
- Modify: `quota/backend/app/agent/models.py`（import 行 + `UserLLMConfig` 类体）
- Modify: `quota/backend/app/database.py`（`_migrate` 末尾）
- Test: `quota/backend/tests/test_user_llm_config_unique.py`（新建，本 Task 写 T1/T2/T3）

- [ ] **Step 1: 写失败测试**

创建 `quota/backend/tests/test_user_llm_config_unique.py`：

```python
"""`user_llm_configs` 的唯一约束与迁移去重。

设计：`quota/docs/superpowers/specs/2026-09-17-user-llm-config-unique-constraint-design.md`

隔离：本文件**不使用**共享 `DATA_DIR`，而是把 `app.database` 的模块级 `engine` /
`async_session` 换到 `tmp_path` 下的独立库（手法照抄
`tests/test_budget_entry_sort_order.py:107-119`）。原因：迁移去重会 DELETE/UPDATE 数据，
跑在共享库上会污染其它测试文件。
"""
import sqlite3

import pytest


@pytest.fixture()
def isolated_db(monkeypatch, tmp_path):
    """把 app.database 的 engine / async_session 换到 tmp_path 的独立库，返回其 sessionmaker。"""
    import app.models  # noqa: F401  必须：create_all 只建 metadata 已知的表
    import app.database as db
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    new_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/quota.db")
    new_session = async_sessionmaker(new_engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(db, "engine", new_engine)
    monkeypatch.setattr(db, "async_session", new_session)
    return new_session


def _make_legacy_table(db_path):
    """用裸 sqlite3 建一张**没有唯一索引**的 user_llm_configs —— 模拟"加约束之前的老库"。

    为什么不能用 init_db() 建：模型加上 __table_args__ 之后，create_all 会**直接建好**
    唯一索引，重复行根本插不进去，迁移去重就永远测不到了。
    """
    con = sqlite3.connect(str(db_path))
    con.execute(
        "CREATE TABLE user_llm_configs ("
        " id INTEGER PRIMARY KEY,"
        " user_id INTEGER NOT NULL,"
        " provider VARCHAR(64) NOT NULL,"
        " api_key_encrypted TEXT,"
        " base_url VARCHAR(512),"
        " model VARCHAR(128),"
        " is_active BOOLEAN,"
        " updated_at TIMESTAMP"
        ")"
    )
    return con


async def test_migration_dedupes_existing_duplicates(isolated_db, tmp_path):
    """T1：迁把重复行收敛成一条，且保留的是 D3 规则该留的那条。"""
    from sqlalchemy import text

    from app.database import engine, init_db

    con = _make_legacy_table(tmp_path / "quota.db")
    rows = [
        # user 901 / openai：同 provider 两条 ⇒ 该留 active 的那条（id=2）
        (1, 901, "openai", "c", "", "", 0, "2026-01-01 00:00:00"),
        (2, 901, "openai", "c", "", "", 1, "2026-01-02 00:00:00"),
        # user 902 / minimax：同 provider 两条且都 active ⇒ 该留 updated_at 最新的（id=4）
        (3, 902, "minimax", "c", "", "", 1, "2026-03-01 00:00:00"),
        (4, 902, "minimax", "c", "", "", 1, "2026-03-05 00:00:00"),
        # user 903：**不同 provider 但都 active** ⇒ 走"多 active"那条规则，
        #          该留 updated_at 最新的（id=6），另一条被置为非 active
        (5, 903, "openai", "c", "", "", 1, "2026-04-01 00:00:00"),
        (6, 903, "deepseek", "c", "", "", 1, "2026-04-09 00:00:00"),
    ]
    con.executemany(
        "INSERT INTO user_llm_configs (id, user_id, provider, api_key_encrypted,"
        " base_url, model, is_active, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        rows,
    )
    con.commit()
    con.close()

    await init_db()

    async with engine.begin() as conn:
        left = (await conn.execute(text(
            "SELECT id, user_id, provider, is_active FROM user_llm_configs ORDER BY id"
        ))).fetchall()

    assert [tuple(r) for r in left] == [
        (2, 901, "openai", 1),      # 同 provider 去重：active 优先
        (4, 902, "minimax", 1),     # 同 provider 去重：updated_at 最新
        (5, 903, "openai", 0),      # 多 active：被置为非 active
        (6, 903, "deepseek", 1),    # 多 active：保留最新的那条
    ], "迁移去重结果与 D3 规则不符"

    # 索引确实建起来了
    async with engine.begin() as conn:
        idx = (await conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='index' "
            "AND tbl_name='user_llm_configs' AND name LIKE 'uq_%' ORDER BY name"
        ))).fetchall()
    assert [r[0] for r in idx] == [
        "uq_user_llm_configs_active",
        "uq_user_llm_configs_user_provider",
    ]


async def test_unique_constraint_on_user_provider(isolated_db):
    """T2：同一 (user_id, provider) 插第二条 ⇒ IntegrityError。"""
    from sqlalchemy.exc import IntegrityError

    from app.agent.models import UserLLMConfig
    from app.database import init_db

    await init_db()
    async with isolated_db() as db:
        db.add(UserLLMConfig(user_id=911, provider="openai",
                             api_key_encrypted="", base_url="", model=""))
        await db.commit()

        db.add(UserLLMConfig(user_id=911, provider="openai",
                             api_key_encrypted="", base_url="", model=""))
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()


async def test_unique_constraint_on_active(isolated_db):
    """T3：同一 user 插第二条 is_active=1 ⇒ IntegrityError（部分唯一索引生效）。"""
    from sqlalchemy.exc import IntegrityError

    from app.agent.models import UserLLMConfig
    from app.database import init_db

    await init_db()
    async with isolated_db() as db:
        db.add(UserLLMConfig(user_id=912, provider="openai", api_key_encrypted="",
                             base_url="", model="", is_active=True))
        await db.commit()

        db.add(UserLLMConfig(user_id=912, provider="deepseek", api_key_encrypted="",
                             base_url="", model="", is_active=True))
        with pytest.raises(IntegrityError):
            await db.commit()
        await db.rollback()
```

- [ ] **Step 2: 跑测试，确认 T1/T2/T3 全部失败**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_user_llm_config_unique.py -q
```
Expected: **3 failed**
- T1 失败在断言去重结果（此时迁移还没去重，6 行原样保留）
- T2/T3 失败在 `DID NOT RAISE IntegrityError`（此时还没有唯一索引）

- [ ] **Step 3: 加模型约束**

在 `quota/backend/app/agent/models.py` 里，把第 3 行的 import 改成：

```python
from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, JSON,
    String, Text, UniqueConstraint, text,
)
```

并给 `UserLLMConfig` 加 `__table_args__`（紧跟在 `__tablename__` 之后）：

```python
class UserLLMConfig(Base):
    """用户级 LLM 配置 — 切换 provider 后下次请求立即生效"""
    __tablename__ = "user_llm_configs"
    __table_args__ = (
        # 同一用户同一 provider 只允许一条（并发 PUT 曾会各自插入，见设计 §1）
        UniqueConstraint("user_id", "provider", name="uq_user_llm_configs_user_provider"),
        # 同一用户至多一条 active（部分唯一索引，SQLite 支持）
        Index(
            "uq_user_llm_configs_active",
            "user_id",
            unique=True,
            sqlite_where=text("is_active = 1"),
        ),
    )
```

- [ ] **Step 4: 加迁移去重**

在 `quota/backend/app/database.py` 的 `_migrate(conn)` 函数**末尾**（现有各表迁移之后、`_migrate` 函数体结束之前）追加：

```python
            # ── user_llm_configs：去重 + 唯一约束 ──
            if "user_llm_configs" in tables:
                # 1) 同 (user_id, provider) 只保留一行：
                #    is_active 优先 → updated_at 最新 → id 最小（确定性）
                #    仅在有重复时才 DELETE（常规启动零写入）
                dup = conn.execute(text(
                    "SELECT user_id, provider, COUNT(*) FROM user_llm_configs "
                    "GROUP BY user_id, provider HAVING COUNT(*) > 1"
                )).fetchall()
                for user_id, provider, cnt in dup:
                    keep = conn.execute(text(
                        "SELECT id FROM user_llm_configs "
                        "WHERE user_id = :u AND provider = :p "
                        "ORDER BY is_active DESC, updated_at DESC, id ASC LIMIT 1"
                    ), {"u": user_id, "p": provider}).scalar()
                    conn.execute(text(
                        "DELETE FROM user_llm_configs "
                        "WHERE user_id = :u AND provider = :p AND id != :keep"
                    ), {"u": user_id, "p": provider, "keep": keep})
                    print(f"[migration] user_llm_configs 重复行 (user={user_id}, "
                          f"provider={provider}) 共 {cnt} 行，保留 id={keep}，"
                          f"删除 {cnt - 1} 行")

                # 2) 同一用户多条 active：保留 updated_at 最新的一条，其余置 0
                multi = conn.execute(text(
                    "SELECT user_id, COUNT(*) FROM user_llm_configs "
                    "WHERE is_active = 1 GROUP BY user_id HAVING COUNT(*) > 1"
                )).fetchall()
                for user_id, cnt in multi:
                    keep = conn.execute(text(
                        "SELECT id FROM user_llm_configs "
                        "WHERE user_id = :u AND is_active = 1 "
                        "ORDER BY updated_at DESC, id ASC LIMIT 1"
                    ), {"u": user_id}).scalar()
                    conn.execute(text(
                        "UPDATE user_llm_configs SET is_active = 0 "
                        "WHERE user_id = :u AND is_active = 1 AND id != :keep"
                    ), {"u": user_id, "keep": keep})
                    print(f"[migration] user={user_id} 有 {cnt} 条 active，"
                          f"保留 id={keep}，其余置为非 active")

                # 3) 建唯一索引（幂等）
                # ⚠️ 必须在 1)/2) 之后：有重复时先建索引会直接抛 IntegrityError，
                #    导致 init_db 失败、服务起不来。
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_llm_configs_user_provider "
                    "ON user_llm_configs (user_id, provider)"
                ))
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_llm_configs_active "
                    "ON user_llm_configs (user_id) WHERE is_active = 1"
                ))
```

- [ ] **Step 5: 跑测试，确认全绿**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_user_llm_config_unique.py -q
```
Expected: `3 passed`

- [ ] **Step 6: 反证（必须做）**

先备份：`cp app/database.py /tmp/database.bak`

把刚加的去重块 **1) 与 2) 注释掉**（只留 3) 的建索引）：

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_user_llm_config_unique.py::test_migration_dedupes_existing_duplicates -q
```
Expected: **FAILED** —— 有重复行时 `CREATE UNIQUE INDEX` 抛 `IntegrityError`，`init_db()` 直接失败（这正说明"索引必须建在去重之后"）

还原并校验：
```bash
cp /tmp/database.bak /home/clawhelper/telechat-latest/quota/backend/app/database.py
rm -f /tmp/database.bak
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_user_llm_config_unique.py -q
```
Expected: `3 passed`

- [ ] **Step 7: 后端全量不回归**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q
```
Expected: **254 passed**（基线 251 + 本 Task 的 3 条），0 failed。若数字对不上但无 failed，以实际为准并说明。

- [ ] **Step 8: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/agent/models.py quota/backend/app/database.py quota/backend/tests/test_user_llm_config_unique.py
git commit -m "fix(api): user_llm_configs 加唯一约束与部分唯一索引（迁移保守去重；根治重复行导致的 500）"
```

---

## Task 2: `PUT /active` 处理并发 `IntegrityError`

**Files:**
- Modify: `quota/backend/app/api/settings.py`（`set_active_config` 的 `else` 分支 + import）
- Test: `quota/backend/tests/test_user_llm_config_unique.py`（追加 T4）

**背景**：加了唯一约束后，并发 `PUT`（双击保存 / 双标签页）会抛 `IntegrityError`。不处理的话就从"偶发 500"变成"必然 500"，比修之前更糟。

- [ ] **Step 1: 写失败测试**

在 `quota/backend/tests/test_user_llm_config_unique.py` **末尾追加**（不要改动已有 3 条）：

```python
async def test_put_active_survives_concurrent_insert(isolated_db, monkeypatch):
    """T4：并发插入撞唯一约束时，PUT /active 必须 200 且把已存在那条更新掉。

    让 IntegrityError **真的发生**：patch 掉 AsyncSession.commit，第一次调用时先用
    另一个 session 插入一条同 (user_id, provider) 的记录 —— 本 session 的 commit
    随后就会真的撞唯一约束，从而走进重试分支。

    ⚠️ 不要改成"用 asyncio.gather 发两个真并发请求"：SQLite 的写锁会把它们串行化，
    第二个请求多半走 existing_same 正常分支、根本触发不到重试，用例会假绿。
    """
    import httpx
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.agent.models import UserLLMConfig
    from app.database import async_session, engine, init_db
    from app.main import app
    from app.models import User
    from app.services.auth import create_access_token

    await init_db()

    async with async_session() as db:
        user = User(username="settings-unique-t4", hashed_password="", display_name="t4")
        db.add(user)
        await db.commit()
        await db.refresh(user)
        uid = user.id
        token = create_access_token({"sub": str(uid)})

    real_commit = AsyncSession.commit
    state = {"first": True}

    async def commit_with_race(self):
        if state["first"]:
            state["first"] = False
            async with async_session() as other:      # 模拟"另一个请求先提交了"
                other.add(UserLLMConfig(
                    user_id=uid, provider="openai", api_key_encrypted="",
                    base_url="https://raced.example/v1", model="raced-model",
                    is_active=False,
                ))
                await real_commit(other)
        return await real_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", commit_with_race)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.put(
            "/api/settings/llm/active",
            headers={"Authorization": f"Bearer {token}"},
            json={"provider": "openai", "api_key": "sk-t4-plain-key",
                  "base_url": "https://mine.example/v1", "model": "my-model"},
        )

    assert resp.status_code == 200, resp.text

    from sqlalchemy import text
    async with engine.begin() as conn:
        rows = (await conn.execute(text(
            "SELECT id, is_active, base_url, model FROM user_llm_configs "
            "WHERE user_id = :u"
        ), {"u": uid})).fetchall()

    assert len(rows) == 1, f"该用户应只有一条配置，实际 {[tuple(r) for r in rows]}"
    _, is_active, base_url, model = rows[0]
    assert is_active == 1
    assert base_url == "https://mine.example/v1", "重试分支应把已存在那条改成本次提交的值"
    assert model == "my-model"
```

- [ ] **Step 2: 跑测试，确认 T4 失败**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_user_llm_config_unique.py::test_put_active_survives_concurrent_insert -q
```
Expected: **FAILED** —— `assert resp.status_code == 200` 不成立（未处理的 `IntegrityError` 让请求报错）

- [ ] **Step 3: 实现重试**

在 `quota/backend/app/api/settings.py` 顶部 import 区加：

```python
from sqlalchemy.exc import IntegrityError
```

把 `set_active_config` 里的 `else:`（新建）分支整体替换为：

```python
    else:
        # 新建 — 必须有 api_key（除非是 ollama 之类）
        api_key_plain = req.api_key
        if not api_key_plain and req.provider != "ollama":
            raise HTTPException(400, "请填写 API Key")
        row = UserLLMConfig(
            user_id=user.id,
            provider=req.provider,
            api_key_encrypted=encrypt_api_key(api_key_plain) if api_key_plain else "",
            base_url=req.base_url or _PROVIDERS_BY_ID[req.provider]["default_base_url"],
            model=req.model or _PROVIDERS_BY_ID[req.provider]["default_model"],
            is_active=True,
            updated_at=_utcnow(),
        )
        db.add(row)
        try:
            await db.commit()
        except IntegrityError:
            # 并发：另一个请求刚插入了同 (user_id, provider)，唯一约束拒绝了本条。
            # 回滚后改走"更新已存在那条"。
            # ⚠️ 上面那次 commit 也回滚了"把其它 active 置 false"，这里必须重做。
            await db.rollback()
            row = (await db.execute(
                select(UserLLMConfig).where(
                    UserLLMConfig.user_id == user.id,
                    UserLLMConfig.provider == req.provider,
                )
            )).scalar_one_or_none()
            if row is None:
                raise            # 不是"同 provider 并发"造成的，原样抛出
            for other in (await db.execute(
                select(UserLLMConfig).where(
                    UserLLMConfig.user_id == user.id,
                    UserLLMConfig.is_active == True,      # noqa: E712
                    UserLLMConfig.id != row.id,
                )
            )).scalars().all():
                other.is_active = False
            if req.api_key:
                row.api_key_encrypted = encrypt_api_key(req.api_key)
            row.base_url = req.base_url or _PROVIDERS_BY_ID[req.provider]["default_base_url"]
            row.model = req.model or _PROVIDERS_BY_ID[req.provider]["default_model"]
            row.is_active = True
            row.updated_at = _utcnow()
            await db.commit()
```

函数末尾原有的 `await db.commit()` 与 `await db.refresh(row)` **保持不变**（重试分支里 `row` 已被重新绑定为库中那一行，`refresh` 作用在正确的对象上）。

- [ ] **Step 4: 跑测试，确认全绿**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_user_llm_config_unique.py -q
```
Expected: `4 passed`

- [ ] **Step 5: 反证（必须做）**

先备份：`cp app/api/settings.py /tmp/settings-api2.bak`

把 `except IntegrityError:` 整块**删掉**（保留 `try: await db.commit()`）：

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_user_llm_config_unique.py::test_put_active_survives_concurrent_insert -q
```
Expected: **FAILED**

还原并校验：
```bash
cp /tmp/settings-api2.bak /home/clawhelper/telechat-latest/quota/backend/app/api/settings.py
rm -f /tmp/settings-api2.bak
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_user_llm_config_unique.py -q
```
Expected: `4 passed`

- [ ] **Step 6: 后端全量 + 提交**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q
```
Expected: **255 passed**（254 + T4），0 failed

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/settings.py quota/backend/tests/test_user_llm_config_unique.py
git commit -m "fix(api): PUT /active 处理并发 IntegrityError（回滚后重查改走更新，避免加约束后变成必然 500）"
```

---

## Task 3: 生效验证 + 文档收尾

**Files:**
- Modify: `quota/docs/superpowers/specs/2026-09-17-user-llm-config-unique-constraint-design.md`（追加执行记录）

- [ ] **Step 1: 重启 8000 的常驻 uvicorn**

🔴 它**不带 `--reload`**，不重启则迁移与端点改动都不生效。

```bash
PID=$(pgrep -f "uvicorn app.main:app --host 0.0.0.0 --port 8000" | head -1)
echo "old pid=$PID etime=$(ps -o etime= -p $PID)"
kill $PID
sleep 3
cd /home/clawhelper/telechat-latest/quota/backend && nohup ./.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/quota-backend.log 2>&1 & disown
```

- [ ] **Step 2: 核对迁移日志（生产库删 0 行的证据）**

```bash
sleep 8
grep -n "user_llm_configs\|migration" /tmp/quota-backend.log | head -20
```

Expected: **不应出现任何** `[migration] user_llm_configs 重复行 ...` 或 `[migration] user=... 有 N 条 active ...` 的行 —— 那两类日志只在真的删/改数据时才打印。生产库当前无重复 ⇒ 必须一条都没有。

若出现了 ⇒ **停下来**，把打印出来的 id 抄给编排者（说明生产库确实有重复数据，需要人工确认保留哪条）。

- [ ] **Step 3: 只读确认两条唯一索引已存在**

```bash
cd /home/clawhelper/telechat-latest/quota && python3 -c "
import sqlite3
con = sqlite3.connect('file:data/quota.db?mode=ro', uri=True)
for row in con.execute(\"SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='user_llm_configs'\"):
    print(row[0], '|', row[1])
print('rows:', con.execute('SELECT COUNT(*) FROM user_llm_configs').fetchone()[0])
"
```

Expected: 出现 `uq_user_llm_configs_user_provider` 与 `uq_user_llm_configs_active` 两条；`rows` 仍为 **2**（迁移没动数据）。

- [ ] **Step 4: 健康检查**

```bash
curl -s -o /dev/null -w 'docs=%{http_code}\n' http://127.0.0.1:8000/docs
```

Expected: `docs=200`

- [ ] **Step 5: 追加执行记录**

在 `quota/docs/superpowers/specs/2026-09-17-user-llm-config-unique-constraint-design.md` 末尾追加 `## 10. 执行记录`，**逐项写实测结论**（不要写"符合预期"这类无信息量的话）：

1. T1/T2/T3 首跑失败的具体表现（各失败在哪条断言）
2. 实现后 4 条用例的通过数
3. 反证 a（注掉迁移去重）FAILED 的用例名与报错要点
4. 反证 b（删掉 `except IntegrityError`）FAILED 的用例名
5. 后端全量的通过数与基线（251）的对比
6. 重启后迁移日志的实际内容（**明确写出有没有出现删除/置非 active 的日志**）
7. `sqlite_master` 里两条索引的实际 SQL 与 `user_llm_configs` 的实际行数
8. 本计划与实际的偏离（若有）

- [ ] **Step 6: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/docs/superpowers/specs/2026-09-17-user-llm-config-unique-constraint-design.md
git commit -m "docs(spec): user_llm_configs 唯一约束执行记录（含生产库删 0 行的核对结果）"
```

---

## 完成判定

- [ ] `backend/tests/test_user_llm_config_unique.py` **4 条全过**，且两条反证都做过（各自变红过）
- [ ] 后端全量 **255 passed**、0 failed
- [ ] 8000 已重启、`/docs` 200
- [ ] 迁移日志里**没有**任何 `user_llm_configs` 的删除/置非 active 记录（生产库零改动的证据）
- [ ] `sqlite_master` 里两条唯一索引存在，`user_llm_configs` 行数仍为 2
- [ ] spec 执行记录已写、无占位符
- [ ] 每个 Task 各自成一次提交；`git status --porcelain` 中除 `quota/data/quota.db` 外无未提交改动
