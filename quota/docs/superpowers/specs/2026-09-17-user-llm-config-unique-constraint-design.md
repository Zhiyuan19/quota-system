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

---

## 10. 执行记录

### Task 1 — 模型约束 + 迁移去重 + 测试

- 新建 `backend/tests/test_user_llm_config_unique.py`；**3 条用例首跑全失败**（T1 的去重断言不符、T2/T3 `DID NOT RAISE IntegrityError`），实现后 `3 passed`
- 反证：注掉迁移里的去重块 1)/2)（只留建索引）⇒ `test_migration_dedupes_existing_duplicates` **FAILED**，报错来自 `CREATE UNIQUE INDEX` 撞 `UNIQUE constraint failed: user_llm_configs.user_id, user_llm_configs.provider` —— "**索引必须建在去重之后**"这条被用例真咬住了；还原后 md5 与篡改前一致
- 后端全量：**251 → 254 passed**、0 failed
- 隔离核对：真实库 md5/mtime/inode 全程未变

### Task 1 审查后的两处补强

审查结论「有条件批准」，指出两点，均已补：

1. 🔴 **模型侧声明当时没有任何测试守护**：T1/T2/T3 都在 `init_db()` 之后断言，而 `_migrate` 对**新鲜库也会**补建同名索引 ⇒ 把 `__table_args__` 全部删掉，T2/T3 仍然全绿。补 **T5**：只跑 `create_all`、**不跑** `_migrate`，并把新鲜库的索引定义与"老库跑完 `init_db()`"的同名索引**逐字比对**（守护"新鲜库 vs 迁移库定义分叉"）。
   - 反证：删掉模型里 `__table_args__` 的两个 `Index(...)` ⇒ **T5 FAILED 而 T1/T2/T3 全绿**，直接证实了审查的判断
2. **迁移日志按 D3 补齐**：原来只打"保留 id + 删除 N 行"，且 `N` 是 `cnt - 1` **算出来的**（谓词一旦不一致，日志就会说谎）。改为查**实际被删/被改的 id 列表**并使用真实 `rowcount`
   - 实测输出：`[migration] user_llm_configs 重复行 (user=901, provider=openai) 共 2 行，保留 id=2，删除 1 行：id=[1]`；`[migration] user=903 有 2 条 active，保留 id=6，置为非 active 的 1 条：id=[5]`

### 模型侧的一处主动修正（审查之外）

审查发现 `create_all` 建的新鲜库里会同时出现 `sqlite_autoindex_user_llm_configs_1`（`UniqueConstraint` 的隐式索引）与迁移建的 `uq_user_llm_configs_user_provider` ⇒ **同一语义两个索引**。改为 `Index(..., unique=True)`（去掉 `UniqueConstraint`），使"新鲜库"与"迁移库"**同名同义**。实测新库索引集合为 `ix_user_llm_configs_id` / `ix_user_llm_configs_user_id` / `uq_user_llm_configs_active` / `uq_user_llm_configs_user_provider`，**无任何 `sqlite_autoindex_*`**。

> 这是对 §4 D5、§5.1 与计划 Task 1 Step 3 的一处**形式偏离**（语义不变、实现更干净）——那两处仍写着 `UniqueConstraint`，**以本节为准**。

### Task 2 — `PUT /active` 处理并发 `IntegrityError`

- T4 首跑失败形态：`IntegrityError` 从 `client.put()` **直接冒出**（httpx 的 ASGITransport 默认 `raise_app_exceptions=True`），**不是断言失败** —— 这也正面证明了"让 IntegrityError 真的发生"的构造有效
- 实现后本文件 `4 passed`；后端全量 **255 → 256 passed**
- 反证：删掉 `except IntegrityError` 整块 ⇒ T4 **FAILED**（未捕获的 `IntegrityError`）；还原后 md5 一致

### Task 2 审查后的三处收口（本批最关键的部分）

审查结论「需修改」，抓到两个真问题，均已修：

1. 🔴 **`await db.rollback()` 会 expire 本 session 内所有对象（含 `user`）** ⇒ 重试分支访问 `user.id` 触发同步 lazy load、在 async 上下文抛 `MissingGreenlet`。**这是计划代码本身的缺陷** —— 实施者按计划逐字实现后 T4 仍然红，才发现。修法：`try` 之前存 `_uid = user.id`，重试分支改用 `_uid`
2. 🔴 **重试分支"把其它 active 置 false"之后必须 `await db.flush()`**：SQLAlchemy 的 flush 把持久对象按**主键升序**发送，所以"置 0"与紧随其后的"激活 row"若落在**同一次 flush**，谁先落库由 **id** 决定（不是 Python 里的赋值顺序）⇒ 可能先激活、后置非 active ⇒ 撞 `uq_user_llm_configs_active` ⇒ 500。
   - 这一处是**审查者独立发现的**；实施者一度把那段循环误判为"死代码"（因为删掉后 T4 仍绿），审查者用 **≥3 写者交错**证明了它**可达**，只是 T4 咬不住
   - 同时确认 `if row is None: raise` 也**不是**死代码（当 `IntegrityError` 来自 active 部分唯一索引时，同 provider 重查必为 None ⇒ re-raise）
3. **补 T6** 覆盖该交错（commit 钩子注入同 provider 的行 + rollback 钩子注入另一 provider 的 active 行）
   - 反证：删掉 `await db.flush()` ⇒ **T6 FAILED**（`UPDATE ... is_active=1` 撞 `UNIQUE constraint failed: user_llm_configs.user_id`），而 T1–T5 **全绿** ⇒ 只有 T6 能咬住这个 bug
- 收尾后本文件 **6 passed**；后端全量 **257 passed**、0 failed
- 顺手清理：删掉 T4 里未使用的 `IntegrityError` import；修正两条用例都自称 "T4" 的编号冲突（模型侧守护 → T5，新增交错 → T6）

### Task 3 — 生效验证（真实库）

- 重启常驻 uvicorn：旧 pid 89181（已跑 1h05m）⇒ 新 pid 3516；`/docs` **200**
- 🔴 **迁移日志里 `user_llm_configs` 相关一行都没有**（`grep -n "user_llm_configs" /tmp/quota-backend.log` 为空，`[migration]` 也一条没有）⇒ **生产库零改动**，与预期一致（该库无重复行）
- 只读复查 `sqlite_master`：两条唯一索引**已建立**
  - `uq_user_llm_configs_user_provider` = `CREATE UNIQUE INDEX ... ON user_llm_configs (user_id, provider)`
  - `uq_user_llm_configs_active` = `CREATE UNIQUE INDEX ... ON user_llm_configs (user_id) WHERE is_active = 1`
- 数据完全未变：仍 **2 行**（`id=1 / user_id=4 / minimax / is_active=1`、`id=2 / user_id=4 / deepseek / is_active=0`）；`GROUP BY ... HAVING COUNT(*) > 1` 在两个维度上均为空

### 已知残留风险（审查者指出，**未修**）

**重试分支之外的那次 `await db.commit()` 没有 `IntegrityError` 兜底** —— 若请求走 `existing_same`（更新）路径时，另一个请求并发插入了**另一个 provider** 的 active 行并先提交，则这次 commit 会撞部分唯一索引 ⇒ 500。

- **可达性存疑**：审查者尝试演示时被 SQLite 写锁挡住（该路径此前已有 autoflush 产生的 DML，另一连接只能拿到 `database is locked`）⇒ 生产上大概率被串行化，**未被演示**
- 失败形态是 **500、不是脏数据**（部分唯一索引已挡住"两条 active"）
- 另：本兜底只 catch `IntegrityError`；SQLite 并发也可能以 `OperationalError: database is locked` 出现，那同样会 500 —— **这是既有风险，非本次引入**
- 若要收口，最小改法是把那次 commit 也纳入同一个 `except`（或把整个函数体包成有界重试）—— **需另开任务**

### 验收数字（以本节实测为准，§8 的预期值已过期）

| 项 | §8 / 计划预期 | 实际 |
|---|---|---|
| `test_user_llm_config_unique.py` 用例数 | 4 | **6**（T1–T6） |
| 后端全量 | 255 | **257 passed**、0 failed |
| 反证条数 | 2 | **4**（迁移顺序 / 模型侧守护 / `except` 兜底 / `flush`） |
