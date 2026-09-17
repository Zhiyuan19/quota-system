# `user_llm_configs` 唯一约束 — 设计

**日期：** 2026-09-17
**状态：** 已确认，待实施
**来源：** `specs/2026-09-17-llm-test-stored-key-design.md` §「附带发现」—— 修 `/test` 空 key 时，审查发现本次改动**新增了一个 500 暴露面**
**范围：** 后端模型 + `init_db` 迁移 + `PUT /active` + 后端测试。**零前端改动**

---

## 1. 背景

`user_llm_configs` 表**没有 `(user_id, provider)` 唯一约束**（模型定义里也没有 `__table_args__`，全 `/app` 内无任何唯一约束声明）。而下面 4 处都用 `.scalar_one_or_none()` 查"可能是多行"的维度：

| 位置 | 查询维度 | 重复行时的表现 |
|---|---|---|
| `app/api/settings.py:105-110`（`GET /active`） | `user_id + is_active` | 抛 `MultipleResultsFound` ⇒ **500** |
| `app/api/settings.py:183-188`（`PUT /active`） | `user_id + provider` | 同上 ⇒ **500** |
| `app/api/settings.py:253-258`（`/test` 空 key 回退，本次新加） | `user_id + provider` | 同上 ⇒ **500**（**这一处是本次改动新增的** —— 改动前 `/test` 空 key 直接短路、从不查库） |
| `app/agent/hermes_adapter.py:36-41` | `user_id + is_active` | 有 `try/except` 兜底 ⇒ 不 500，但**静默忽略用户配置、回退到 `.env`** |

**重复行怎么来的**：`PUT /active` 靠"先查同 provider 旧记录、命中则复用、否则新建"来维持唯一性，但**没有 DB 级约束** ⇒ 并发两个 `PUT`（双击保存 / 双标签页）会各自 miss、各自插入。`is_active` 的多行同理（两个请求都把别人的 active 置 false、再各自把自己置 true）。

**实际严重度（只读核对生产库，2026-09-17）**：`GROUP BY user_id, provider HAVING COUNT(*) > 1` ⇒ **无重复行**；`user_llm_configs` 共 2 行，均属 `user_id=4`（`minimax` active + `deepseek` 非 active）。⇒ **潜在风险，尚未发生**。

---

## 2. 目标 / 非目标

### 目标

- **G1** 从**数据层**杜绝 `(user_id, provider)` 重复与同一用户多条 `is_active=1`
- **G2** 已有重复数据能被**保守地、可审计地**清理掉（迁移的一部分）
- **G3** 加约束后，并发 `PUT /active` **不能**变成 500（否则比修之前更糟）
- **G4** 4 处查询**一行都不用改**（约束生效后 `scalar_one_or_none()` 即安全）

### 非目标

- ❌ 不改前端
- ❌ 不改 `/test` 的回退逻辑（上一份 spec 刚交付）
- ❌ 不动 `hermes_adapter.py`（它的 `try/except` 兜底在约束生效后不会被触发，保持原样）
- ❌ 不处理别处的同类风险（`api/mappings.py` 的 `source_name + quota_id`、`services/matcher.py:143` 的 `quota_no` —— 后者尤需注意：表三丙**本来就有重复编号**，而那条查询没加 `limit(1)`；对比 `budget_workbook.py:27` 就加了。**另开任务**）

---

## 3. 现状关键事实

| # | 事实 | 依据 |
|---|---|---|
| F1 | `UserLLMConfig` 无 `__table_args__`、无唯一约束；`user_id` 只有 `index=True` | `app/agent/models.py:60-71` |
| F2 | 项目**没有 alembic**，迁移走 `init_db()` 里的手写 `_migrate(conn)`，每次启动都跑 | `app/database.py:42-267` |
| F3 | 该迁移里已有 `CREATE UNIQUE INDEX IF NOT EXISTS` 的先例 | `database.py:60-62`（`ix_users_email`） |
| F4 | 🔴 项目明确警惕"`create_all` 建的新鲜库"与"迁移来的生产库"**定义分叉** | `database.py:131-132` 的注释（`sort_order` 的 `NOT NULL DEFAULT 0` 就是为此写的）⇒ 模型声明与迁移语句**必须两处一致** |
| F5 | `PUT /active` 的插入分支：`existing_same` 为 None 时新建；`ollama` 允许无 key | `settings.py:199-213` |
| F6 | 测试可用"替换模块级 `engine` + `async_session` 到 tmp_path 的独立库"来隔离（避免污染共享 `DATA_DIR`） | `tests/test_budget_entry_sort_order.py:107-119` |
| F7 | 生产库当前无重复（见 §1 末） | 只读 SQL 核对 |

---

## 4. 决策

| # | 决策 | 理由 |
|---|---|---|
| **D1** | 走**加唯一约束**（数据层根治），不是在 4 处查询各自兜底 | 用户裁定。约束生效后那些查询本身就是安全的，总改动量反而更小 |
| **D2** | 同时加 `UNIQUE(user_id, provider)` 与**部分唯一索引** `UNIQUE(user_id) WHERE is_active = 1` | 两个维度都会出现多行（§1），只堵一个没意义 |
| **D3** | 去重策略：同 `(user_id, provider)` 保留 `is_active DESC, updated_at DESC, id ASC` 的第一条；同 user 多条 active 保留 `updated_at DESC, id ASC` 的第一条（其余置 `is_active=0`） | 优先留住"正在生效的、最近的"配置；`id` 兜底保证确定性。**每一组都打印被删/被改的 id**，可审计 |
| **D4** | 迁移里的索引用 `CREATE UNIQUE INDEX IF NOT EXISTS` | 幂等（`_migrate` 每次启动都跑） |
| **D5** | 模型侧用 `UniqueConstraint` + `Index(..., unique=True, sqlite_where=text("is_active = 1"))` | 让 `create_all` 建的新鲜库与迁移后的生产库**定义一致**（F4）。`sqlite_where` 是 SQLAlchemy 的 SQLite 方言参数 |
| **D6** | `PUT /active` 的插入分支 catch `IntegrityError` ⇒ `rollback()` ⇒ 重查后**改走更新分支** | 加约束后并发插入会抛 `IntegrityError`，不处理就是 500，比修之前更糟。重试是幂等的（两个请求想做的事一样） |
| **D7** | 去重只在**检测到重复时**才执行 DELETE | 当前库无重复 ⇒ 删 0 行；且让"常规启动"不产生任何写操作 |

---

## 5. 设计

### 5.1 模型声明（`app/agent/models.py`）

import 行补 `Index, UniqueConstraint, text`：

```python
from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, JSON,
    String, Text, UniqueConstraint, text,
)
```

`UserLLMConfig` 类体开头加：

```python
class UserLLMConfig(Base):
    """用户级 LLM 配置 — 切换 provider 后下次请求立即生效"""
    __tablename__ = "user_llm_configs"
    __table_args__ = (
        # 同一用户同一 provider 只允许一条（并发 PUT 曾会各自插入，见设计 §1）
        UniqueConstraint("user_id", "provider", name="uq_user_llm_configs_user_provider"),
        # 同一用户至多一条 active（部分唯一索引；SQLite 支持）
        Index(
            "uq_user_llm_configs_active",
            "user_id",
            unique=True,
            sqlite_where=text("is_active = 1"),
        ),
    )
```

### 5.2 迁移（`app/database.py` 的 `_migrate` 内）

在函数末尾（现有各表迁移之后）追加：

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

                # 3) 建唯一索引（幂等；必须在 1)/2) 之后，否则有重复时会直接失败）
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_llm_configs_user_provider "
                    "ON user_llm_configs (user_id, provider)"
                ))
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_llm_configs_active "
                    "ON user_llm_configs (user_id) WHERE is_active = 1"
                ))
```

⚠️ **顺序不可颠倒**：索引必须在去重**之后**建；有重复时先建索引会直接抛 `IntegrityError`，导致 `init_db` 失败、服务起不来。

### 5.3 `PUT /active` 的并发处理（`app/api/settings.py`）

`else` 分支（新建）改为：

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
            # 并发：另一个请求刚插入了同 (user_id, provider)。
            # 唯一约束刚拒绝了本条 ⇒ 回滚后改走"更新已有那条"。
            # ⚠️ 上面的 commit 也回滚了"把其它 active 置 false"，
            #    所以这里必须重做那一步。
            await db.rollback()
            row = (await db.execute(
                select(UserLLMConfig).where(
                    UserLLMConfig.user_id == user.id,
                    UserLLMConfig.provider == req.provider,
                )
            )).scalar_one_or_none()
            if row is None:
                raise            # 不是"同 provider 并发"导致的，原样抛出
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

import 行补 `from sqlalchemy.exc import IntegrityError`。

⚠️ 原函数末尾的 `await db.commit()` / `await db.refresh(row)` 保持不变 —— 新分支已经 commit 过了，重复 commit 是空操作，但要确认 `db.refresh(row)` 仍作用于同一个 `row`（**是**：重试分支把 `row` 重新绑定成了库里的那一行）。

---

## 6. 测试设计（新建 `backend/tests/test_user_llm_config_unique.py`）

全部用**独立临时库**（F6 的手法：`monkeypatch.setattr(db, "engine", ...)` + `db.async_session`），避免污染共享 `DATA_DIR`。**不要**在共享库上造重复行。

| 用例 | 断言 |
|---|---|
| **T1** 迁移去重 | 独立库里先造：① 同 `(user_id, provider=openai)` 2 行（一行 `is_active=1`、一行 0）② 同 user 2 行 `is_active=1`（不同 provider）。然后跑 `init_db()` ⇒ 断言：每组只剩 1 条；`is_active=1` 只剩 1 条；**保留的正是 D3 规则该留的那条**（比对 id） |
| **T2** 约束生效（provider 维度） | 插一行，再插同 `(user_id, provider)` ⇒ 期望 `IntegrityError` |
| **T3** 约束生效（active 维度） | 插一行 `is_active=1`，再插另一 provider 且 `is_active=1` ⇒ 期望 `IntegrityError` |
| **T4** 并发插入不 500 | monkeypatch 让第一次 `commit` 抛 `IntegrityError`（模拟"另一个请求刚插入"）⇒ 调 `PUT /active` ⇒ 断言响应 **200**、库里**只有一条**该 provider、`is_active=1` 唯一、且 `base_url/model` 是本次提交的值 |

**T4 的实现（要让 `IntegrityError` 真的发生，不要 mock 掉整条 commit）**：monkeypatch `AsyncSession.commit`，让**第一次**调用时先用另一个 session 插入一条同 `(user_id, provider)` 的记录，再走真实 commit —— 这样本 session 的 commit 会**真的**撞唯一约束：

```python
real_commit = AsyncSession.commit
state = {"first": True}

async def commit_with_race(self):
    if state["first"]:
        state["first"] = False
        async with async_session() as other:      # 模拟"另一个请求先提交了"
            other.add(UserLLMConfig(user_id=USER_ID, provider="openai",
                                    api_key_encrypted="", base_url="", model=""))
            await real_commit(other)
    return await real_commit(self)

monkeypatch.setattr(AsyncSession, "commit", commit_with_race)
```

断言：响应 **200**；库里该 `(user_id, provider)` **只有一条**；该 user 的 `is_active=1` **只有一条**；`base_url` / `model` 是本次提交的值（即重试分支真的改写了那一行）。

> 不要用 `asyncio.gather` 发两个真并发请求来测这条：SQLite 的写锁会把它们串行化，第二个请求多半会走 `existing_same` 正常分支、根本触发不到重试 —— 那样用例"绿了"却没测到东西。

---

## 7. 边界与风险

| 场景 | 处理 |
|---|---|
| 生产库无重复（当前实际） | 去重的两个 `SELECT ... HAVING COUNT(*)>1` 都返回空 ⇒ **零 DELETE、零 UPDATE**；索引 `IF NOT EXISTS` 幂等 |
| 生产库有重复 | 按 D3 保守保留，**打印每一组被删的 id**；索引随之能建起来 |
| `_migrate` 每次启动都跑 | 全部语句幂等（`IF NOT EXISTS` + "仅在有重复时才写"） |
| 索引建失败（理论上只在去重逻辑有 bug 时） | `init_db` 会抛错 ⇒ 启动失败。**这是有意的**：宁可启动失败，也不要带着"看似有约束其实没有"的状态运行 |
| 老库的 `is_active` 存的是 `TRUE`/`FALSE` 字符串？ | 不会：SQLAlchemy 的 `Boolean` 在 SQLite 存 0/1（F1 的列定义），部分索引 `WHERE is_active = 1` 与之一致 |
| 并发 `PUT` 拿到的两条记录 key 不同 | 后到者按 D6 更新已存在那条的 `base_url/model`，key 仅在 `req.api_key` 非空时覆盖（与原语义一致） |
| 🔴 **迁移会删数据** | 逻辑保守 + 打印被删 id。当前库删 0 行。**执行时必须在真实库上核对"删 0 行"** |

---

## 8. 验收

1. 新用例：`cd backend && ./.venv/bin/python -m pytest tests/test_user_llm_config_unique.py -q` → 4 passed
2. 后端全量不回归：`./.venv/bin/python -m pytest tests/ -q`（基线 **251 passed**）
3. **两条反证（都必须亲眼看到 FAILED）**：
   - a. 去掉迁移里的去重块 ⇒ T1 必须 FAILED（索引在有重复的库上建不起来）
   - b. 去掉 `PUT /active` 的 `except IntegrityError` ⇒ T4 必须 FAILED
4. **真实库核对**：重启后端后，`init_db` 的迁移日志中 `user_llm_configs` 段**不应打印任何"删除/置非 active"** ⇒ 证明生产库删 0 行；并只读复查 `sqlite_master` 里两条唯一索引已存在
5. 完成后**必须重启 8000 的常驻 uvicorn**（不带 `--reload`），并确认启动无异常（`/docs` 200）

---

## 9. 未决 / 已知取舍

1. **别处的同类风险未处理**（非目标已列）：`api/mappings.py` 的 `source_name + quota_id`、`services/matcher.py:143` 的 `quota_no`（表三丙本来就有重复编号，该查询没加 `limit(1)`）。
2. **`hermes_adapter.py` 的兜底保留**：约束生效后它的 `try/except` 不会被触发，但留着是合理的防御（DB 损坏等场景），不做"顺手删"。
3. **并发下"后到者胜"**：两个并发 `PUT` 都返回 200，最终库里是后到者的 `base_url/model`（key 只在非空时覆盖）。这是可接受的语义，未做乐观锁。
