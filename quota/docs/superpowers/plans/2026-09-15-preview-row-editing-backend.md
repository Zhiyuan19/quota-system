# 在线预览行级编辑 · 计划 1（后端）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让后端支持「在预览坐标下对五张预算表做行级操作（插入 / 删除 / 调序）」并返回重建后的新快照，为前端操作条提供完整能力。

**Architecture:** 行操作**不进 Univer**，而是走「服务端算出新的行列表 → 走既有唯一写入路径 bulk-upsert 落库 → 重新 `build_budget_workbook` → 返回新 `snapshot + coord_map`」。客户端只做「整体替换」，因此坐标漂移对前端完全透明。为此先把 `budget_entries` 的顺序从「靠 `id` 副产物」改为显式 `sort_order`。

**Tech Stack:** Python 3.11 / FastAPI / SQLAlchemy(async) / SQLite / openpyxl / pytest

**设计依据：** `docs/superpowers/specs/2026-09-15-preview-row-editing-design.md`（commit `6a80f84`）

---

## Scope Check（为什么拆成两个计划）

spec §15 分 T0–T5，其中：

| 计划 | 覆盖 | 产出（可独立验证的软件） |
|---|---|---|
**计划 1（本文件）** | T1（数据层）+ T2（行操作端点） | 后端行操作能力 —— 用 pytest + 真实 HTTP 请求即可完整验证 |
**计划 2（另写）** | T0（选区 facade 验证）+ T3（操作条）+ T4（五表打通）+ T5（E2E 入库） | 用户可见的功能 —— 依赖本计划产出的端点契约 |

**为什么拆**：两者可独立交付、独立验证；且计划 2 的 T0 是一个**尚未验证的 Univer facade 能力**，其结果可能反过来影响交互设计 —— 与后端解耦可避免后端工作被前端不确定性阻塞。

---

## File Structure

| 文件 | 动作 | 职责 |
|---|---|---|
`backend/app/models/__init__.py` | Modify (~:271) | `BudgetEntry` 新增 `sort_order` 列 |
`backend/app/database.py` | Modify（`_migrate` 内，~:108 之后） | `budget_entries.sort_order` 的 ALTER + 回填；新增可单测的 `_backfill_budget_entry_sort_order()` |
`backend/app/services/budget_workbook.py` | Modify (:59) | 读序改为 `(budget_type, sort_order, id)` |
`backend/app/api/budget_entries.py` | Modify (:95-111, :202, :318, :415-432) | `BudgetEntryBulkItem` 加 `sort_order`；写库落 `sort_order`；`create_entry` 追加到段尾；`quota-search` 补定额编号匹配 |
`backend/app/api/budget_materials.py` | Modify (:242) | D2：`else i` → `is not None` |
`backend/app/api/budget_equipment.py` | Modify (:221) | D2 同上 |
`backend/app/api/integration_workload.py` | Modify (:264) | D2 同上 |
`backend/app/services/preview_rows.py` | **Create** | 行操作**纯函数**层：校验、定位、算出新行列表、重排序号、分段语义 |
`backend/app/api/agent.py` | Modify（`/preview/save` 之后） | 新增 `POST /sessions/{id}/preview/rows` |
`backend/tests/test_budget_entry_sort_order.py` | **Create** | Task 1/2/3 的测试 |
`backend/tests/test_quota_search_by_no.py` | **Create** | Task 4 的测试 |
`backend/tests/test_preview_rows.py` | **Create** | Task 5 的纯函数测试 |
`backend/tests/test_preview_rows_api.py` | **Create** | Task 6/7/8/9 的端点测试 |

**分解理由**：`preview_rows.py` 与既有的 `preview_edit.py`（`/preview/save` 的校验与写回计划层）**对称** —— 都是「纯逻辑层 + 薄端点」。这样行操作的语义（尤其分段与继承大类）可脱离 HTTP 与 DB 单测，端点只负责鉴权、查参照库、落库、重建。

---

## 已核实的现状事实（写任务时依赖，**不要重新调查**）

| 事实 | 依据 |
|---|---|
`BudgetEntry` 用 `Column(...)` 风格声明 | `app/models/__init__.py:253-272` |
`BudgetEntryBulkItem` **没有** `sort_order` 字段 | `app/api/budget_entries.py:95-111` |
bulk-upsert 构造 `BudgetEntry(...)` 时**不写** `sort_order` | `app/api/budget_entries.py:415-432` |
另三张表的 bulk-upsert 用 `sort_order=ent.sort_order if ent.sort_order else i`（**D2**） | `budget_materials.py:242`、`budget_equipment.py:221`、`integration_workload.py:264` |
`quota-search` 只 `LIKE` `name`（**D1**） | `budget_entries.py:202`，docstring 在 `:192` |
`build_budget_workbook` 读 `budget_entries` 用 `order_by(budget_type, id)` | `services/budget_workbook.py:59` |
项目**没有 alembic 目录**，迁移靠 `init_db()` 内的 `_migrate()` 手写 SQLite DDL | `app/database.py:26-233` |
测试用 `tests/conftest.py` 隔离 `DATA_DIR` 到临时目录 | `tests/conftest.py:9-10` |
测试风格：单次 `asyncio.run` + `await init_db()` + `async_session()` | `tests/test_coord_map.py:69-125` |
`_bulk_upsert_sheet` 是唯一写入路径，内部复用四个 bulk-upsert 端点函数 | `app/api/agent.py:738-792` |

**测试命令（务必用这个）**：
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q
```
基线：**171 passed**（2026-09-15 实测；计划初稿写的 71 是更早的过期值）。系统 `python3` 缺依赖，**不要用**。

---

## Task 1: `BudgetEntry.sort_order` 字段 + 迁移回填

**Files:**
- Modify: `backend/app/models/__init__.py:271-272`
- Modify: `backend/app/database.py`（`_migrate` 的 `if "budget_entries" in tables:` 块内）
- Test: `backend/tests/test_budget_entry_sort_order.py`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_budget_entry_sort_order.py`：

```python
"""budget_entries.sort_order 的迁移回填与读序测试。

为什么需要显式 sort_order：原先表三甲/三丙的顺序靠 id 表达，而 id 是
「每次整表保存按请求顺序重插」的副产物 —— 一旦换写入路径、或想支持
"用户手动指定位置"，顺序就无处存放。本测试钉住两件事：
1) 迁移回填按 (agent_session_id, budget_type) 分组、id 升序、1 起始；
2) 读取顺序以 sort_order 为准（而非 id）。
"""
import asyncio
import sqlite3


def _fresh_conn():
    """建一张只有必要列的 budget_entries，供回填函数直接测试。"""
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE budget_entries ("
        "id INTEGER PRIMARY KEY,"
        "agent_session_id INTEGER,"
        "budget_type VARCHAR(16),"
        "sort_order INTEGER DEFAULT 0"
        ")"
    )
    return conn


def test_backfill_is_one_based_per_group():
    from app.database import _backfill_budget_entry_sort_order

    conn = _fresh_conn()
    rows = [
        (1, 7, "construction"),   # session 7 施工 → 第 1 条
        (2, 7, "instrument"),     # session 7 仪表 → 第 1 条
        (3, 7, "construction"),   # session 7 施工 → 第 2 条
        (4, 8, "construction"),   # session 8 施工 → 第 1 条
        (5, 7, "construction"),   # session 7 施工 → 第 3 条
    ]
    conn.executemany(
        "INSERT INTO budget_entries (id, agent_session_id, budget_type) VALUES (?, ?, ?)",
        rows,
    )
    changed = _backfill_budget_entry_sort_order(conn)
    got = dict(conn.execute("SELECT id, sort_order FROM budget_entries").fetchall())
    assert changed == 5
    assert got == {1: 1, 2: 1, 3: 2, 4: 1, 5: 3}
    conn.close()


def test_backfill_handles_null_session_id():
    """旧数据可能没有 agent_session_id；NULL 必须归为同一组，而不是各自成组。"""
    from app.database import _backfill_budget_entry_sort_order

    conn = _fresh_conn()
    conn.executemany(
        "INSERT INTO budget_entries (id, agent_session_id, budget_type) VALUES (?, ?, ?)",
        [(10, None, "construction"), (11, None, "construction")],
    )
    _backfill_budget_entry_sort_order(conn)
    got = dict(conn.execute("SELECT id, sort_order FROM budget_entries").fetchall())
    assert got == {10: 1, 11: 2}
    conn.close()


def test_migration_creates_column_and_is_idempotent():
    """init_db 跑两次不应报错，且列确实存在。"""
    asyncio.run(_migration_twice())


async def _migration_twice():
    from sqlalchemy import text
    from app.database import engine, init_db

    await init_db()
    await init_db()
    async with engine.begin() as conn:
        cols = [r[1] for r in (await conn.execute(
            text("PRAGMA table_info(budget_entries)")
        )).fetchall()]
    assert "sort_order" in cols
```

- [ ] **Step 1b: 补一个真正跑迁移路径的测试（审查 I2）**

`test_migration_creates_column_and_is_idempotent` 走的是 `create_all`（列本来就存在），所以 `_migrate` 里 `if "sort_order" not in col_names:` **整块被跳过** —— ALTER + 回填那条真实路径**从未被执行**，测试名里的 `is_idempotent` 也没有任何断言支撑。反证：把 `database.py` 里 `if "sort_order" not in col_names:` 那整块（`:130-142`）注释掉，`pytest tests/test_budget_entry_sort_order.py -q` **仍是 `3 passed`**；加上本步的测试后再重复这个反证，会得到 `1 failed, 3 passed`（说明新测试真的走到了迁移路径）。

继续追加到 `test_budget_entry_sort_order.py`：

```python
def test_migrate_on_legacy_db_backfills_and_never_rescrambles(tmp_path, monkeypatch):
    """旧库（无 sort_order）跑真实迁移：加列 + 1 起始回填；再次启动不得冲掉手工顺序。

    为什么必须单独有这条：上面的 `_migration_twice` 走的是 `create_all`（列本来就在），
    `_migrate` 里 `if "sort_order" not in col_names:` 整块被跳过 —— ALTER + 回填那条
    真实路径根本没被执行过。本测试从一个真的没有 sort_order 的旧库出发。
    """
    asyncio.run(_legacy_migrate_once(tmp_path, monkeypatch))


async def _legacy_migrate_once(tmp_path, monkeypatch):
    import sqlite3

    import app.models  # noqa: F401  必须：create_all 只建 metadata 已知的表
    import app.database as db
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    # 隔离到本测试自己的库，避免与共用 DATA_DIR 的其它测试相互影响
    new_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/quota.db")
    monkeypatch.setattr(db, "engine", new_engine)   # init_db 用的是模块级 engine

    c = sqlite3.connect(f"{tmp_path}/quota.db")
    c.execute("CREATE TABLE budget_entries ("
              " id INTEGER PRIMARY KEY, project_id INTEGER, agent_session_id INTEGER,"
              " quota_no VARCHAR(32) NOT NULL, quota_name VARCHAR(512) NOT NULL,"
              " unit VARCHAR(32) NOT NULL, quantity FLOAT DEFAULT 0,"
              " budget_type VARCHAR(16) DEFAULT 'construction')")   # 故意不含 sort_order
    c.executemany(
        "INSERT INTO budget_entries"
        " (id, agent_session_id, quota_no, quota_name, unit, budget_type)"
        " VALUES (?,?,?,?,?,?)",
        [(1, 7, "A", "甲", "项", "construction"),
         (2, 7, "B", "乙", "项", "instrument"),
         (3, 7, "C", "丙", "项", "construction")])
    c.commit()
    c.close()

    await db.init_db()                            # 真实走 ALTER + 回填
    async with new_engine.begin() as conn:
        assert "sort_order" in [r[1] for r in (await conn.execute(
            text("PRAGMA table_info(budget_entries)"))).fetchall()]
        assert (await conn.execute(text(
            "SELECT id, sort_order FROM budget_entries ORDER BY id"))).fetchall() == [(1, 1), (2, 1), (3, 2)]
        await conn.execute(text("UPDATE budget_entries SET sort_order=99 WHERE id=1"))

    await db.init_db()                            # 第二次：列已存在 → 不得回填
    async with new_engine.begin() as conn:
        assert (await conn.execute(text(
            "SELECT sort_order FROM budget_entries WHERE id=1"))).scalar() == 99
```

> `monkeypatch.setattr(db, "engine", ...)` 生效的前提是 `init_db` 里用的是**模块级** `engine`（它是），所以不需要其它改动。
> 该测试因此**不需要** `DROP TABLE` 共享库 —— 它只用自己 `tmp_path` 下的库。

- [ ] **Step 2: 运行测试确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_budget_entry_sort_order.py -q 2>&1 | tail -8
```
Expected: FAIL — `ImportError: cannot import name '_backfill_budget_entry_sort_order'`

- [ ] **Step 3: 模型加字段**

`backend/app/models/__init__.py`，在 `item_match_id`（`:272`）**之前**插入：

```python
    # 显式行顺序（1 起始）。空表/未迁移时回填为按 id 的序号。
    # 为什么不能用 id 表达顺序：整表保存是「删光重插」，id 每次都会换。
    # 「0 = 未设置」的哨兵语义由写入层遵守：Task 6 起 `_bulk_upsert_sheet` 四处都显式写
    # `sort_order=i + 1`，不再依赖任何兜底（实测：只有 BudgetEntryBulkItem 的端点兜底
    # `else i + 1` 可达，另三个 *BulkItem 是 `int = 0`、其 `else i` 是死代码）；
    # 模型这里的 default=0 / server_default 只为兼容尚未升级、不写该列的写入路径，
    # 两个值必须同时存在：default 管 ORM 插入，server_default 管绕过 ORM 的裸 SQL 插入。
    # server_default 用 text("0") 而非 "0"：后者会被 SQLAlchemy 当成字符串字面量、
    # 生成 `DEFAULT '0'`，与迁移 ALTER 的 `DEFAULT 0` 在 PRAGMA table_info 里对不上。
    # 不加 index：没有任何查询按 sort_order 过滤或排序（读序是 (budget_type, sort_order, id)，
    # 单列索引帮不上），而「删光重插」会反复维护它。
    sort_order = Column(Integer, default=0, server_default=text("0"), nullable=False)
```

> 需要 `text`：文件头的导入改成
> `from sqlalchemy import Column, Integer, String, Float, Text, DateTime, ForeignKey, Boolean, text`。
> `nullable=False` + `server_default` 是为了让**迁移库与新鲜库的列定义一致**（见 Step 5）：只有 `nullable=False` 的话，迁移来的库仍允许 NULL，而新鲜库没有 DEFAULT —— 绕过 ORM 的裸 SQL 插入会一边报错一边成功。

- [ ] **Step 4: 加回填函数**

`backend/app/database.py`，在 `init_db()` **之前**新增模块级函数：

```python
def _backfill_budget_entry_sort_order(conn) -> int:
    """按 (agent_session_id, budget_type) 分组、id 升序，把 sort_order 回填成 1 起始序号。

    为什么用相关子查询而不是 UPDATE...FROM：SQLite 的 UPDATE...FROM 需要 3.33+，
    相关子查询在更老版本也成立；这里数据量是单表千行级，代价可接受。
    为什么用 `IS` 而不是 `=`：NULL session_id 归到同一组（`= NULL` 恒为假会把它们各自成组）。

    返回被赋予序号的**全表行数**（本 UPDATE 无 WHERE，故等于表行数；SQLite 下 rowcount 可靠）。
    """
    cur = conn.execute(text(
        "UPDATE budget_entries AS b SET sort_order = ("
        "  SELECT COUNT(*) FROM budget_entries AS x"
        "  WHERE x.agent_session_id IS b.agent_session_id"
        "    AND x.budget_type IS b.budget_type"
        "    AND x.id <= b.id"
        ")"
    ))
    return cur.rowcount or 0
```

> `conn` 是 `run_sync` 提供的**同步** `Connection`，`conn.execute(text(...))` 与既有 `_migrate` 写法一致。

- [ ] **Step 5: 在 `_migrate` 里加 ALTER + 回填**

`backend/app/database.py`，在 `if "budget_entries" in tables:` 块内、机器明细列循环（约 `:102-108`）**之后**追加：

```python
                # budget_entries 增加 sort_order（显式行顺序，1 起始）
                # NOT NULL DEFAULT 0 必须与模型声明一致，否则「迁移来的生产库」与
                # 「create_all 建的新鲜库」列定义分叉（一个允许 NULL、一个没有默认值）。
                if "sort_order" not in col_names:
                    conn.execute(text(
                        "ALTER TABLE budget_entries ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0"
                    ))
                    # 仅在本列刚被加上时回填一次，保证迁移前后视觉顺序不变。
                    # 这个门槛不能去掉、也不能挪到 if 外：_migrate 每次启动都会跑，
                    # 回填函数本身幂等（重复调用结果相同），但它按 id 重排，会冲掉
                    # 用户手工调过的顺序。
                    n = _backfill_budget_entry_sort_order(conn)
                    print(f"[migration] budget_entries 按 id 顺序赋 sort_order，共 {n} 行")
```

> ⚠️ 回填**必须在 `if` 内**。`_migrate` 每次启动都会跑；放在外面会让每次启动都按 id 重排，把用户手工调过的顺序冲掉。
> SQLite 允许带常量默认值的 `NOT NULL` ADD COLUMN —— 此处列刚加上、无历史行受影响，所以能一次到位。
> **不建 `ix_budget_entries_sort_order` 单列索引**：没有任何查询按 `sort_order` 过滤或排序（读序是 `(budget_type, sort_order, id)`，单列索引帮不上），其它三张表的 `sort_order` 也都不带索引，而「删光重插」要反复维护它。**这是实现期的评审结论**（spec §14 已记录）。顺带消掉了「索引写在 `if` 内、列在但索引不在时永不再建」的坑 —— 不再有索引。

- [ ] **Step 6: 运行测试确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_budget_entry_sort_order.py -q 2>&1 | tail -5
```
Expected: `4 passed`（含 Step 1b 的真实迁移测试）

- [ ] **Step 7: 全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `175 passed`（171 + 4）

- [ ] **Step 8: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/models/__init__.py quota/backend/app/database.py quota/backend/tests/test_budget_entry_sort_order.py
git commit -m "feat(model): budget_entries 新增 sort_order 字段与迁移回填"
```

---

## Task 2: 读序改为 `(agent_session_id, budget_type, sort_order, id)`

**Files:**
- Modify: `backend/app/services/budget_workbook.py:59`（工作簿落行顺序）
- Modify: `backend/app/api/budget_entries.py:249`（`GET /by-session/{id}` —— **结构化编辑器在用，必须一起改**，见 Step 3b）
- Modify: `backend/app/api/agent.py:710`（`_preview_rows_by_sheet` 的 budget_entries 读序 —— **同一部署单元内的第三个 reader，必须一起改**：它的 docstring 明写"插入顺序＝查询顺序，且与 `build_budget_workbook` 的读取顺序一致"，否则 `/preview/save` 重建后坐标漂移。原计划把它排到 Task 6，那样 Task 2 与 Task 3 这个部署单元内契约就已违反，故提前到本 Task）
- Test: `backend/tests/test_budget_entry_sort_order.py`（追加）

- [ ] **Step 1: 写失败测试**

在 `test_budget_entry_sort_order.py` 末尾追加：

```python
def test_read_order_follows_sort_order():
    """sort_order 与 id 相反时，落行顺序必须跟 sort_order 走。"""
    asyncio.run(_read_order_follows_sort_order())


async def _read_order_follows_sort_order():
    from sqlalchemy import select
    from app.agent.models import AgentSession
    from app.database import async_session, init_db
    from app.models import BudgetEntry
    from app.services.budget_workbook import build_budget_workbook

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="T2 读序", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)

        # 故意让 sort_order 与插入顺序相反
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="A", quota_name="第一条", unit="项",
                        quantity=1, sort_order=2),
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="B", quota_name="第二条", unit="项",
                        quantity=1, sort_order=1),
        ])
        await db.commit()

        wb = await build_budget_workbook(db, sess, coord_out={})
        # 表三甲数据区首行是 r9，C 列 = 项目名称
        assert wb["表三甲"].cell(row=9, column=3).value == "第二条"
        assert wb["表三甲"].cell(row=10, column=3).value == "第一条"
```

- [ ] **Step 2: 运行确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_budget_entry_sort_order.py -q 2>&1 | tail -8
```
Expected: FAIL —— 首行是「第一条」（现在按 id 排）

- [ ] **Step 3: 改读序（**两处**，必须一起改）**

**3a. `backend/app/services/budget_workbook.py:59`** —— 工作簿的落行顺序：

```python
        .order_by(BudgetEntry.agent_session_id,
                  BudgetEntry.budget_type,
                  BudgetEntry.sort_order,
                  BudgetEntry.id)
```

**3b. `backend/app/api/budget_entries.py:249`**（`GET /by-session/{id}`）—— **同一个原因，别漏**：

```python
    q = select(BudgetEntry).where(
        BudgetEntry.agent_session_id == session_id
    ).order_by(BudgetEntry.agent_session_id,
               BudgetEntry.budget_type,
               BudgetEntry.sort_order,
               BudgetEntry.id)
```

> ⚠️ **为什么 3b 必须一起改**：这个端点被**结构化编辑器**调用（`frontend/src/components/EditableBudgetTable.jsx:21`）。
> 只改工作簿读序的话，Task 2 之后「编辑器里看到的行顺序」与「预览/下载里的行顺序」会**不一致** ——
> 而本功能的整个前提就是**两套界面共用同一套顺序**（迁移期它们并存）。这属于任务级联缺陷，不是可选优化。

> 键里带 `agent_session_id` 是为了让顺序在**跨 session 查询**下也成立：`sort_order` 只在 `(session, budget_type)` 内有意义，不按 session 先分组的话，同一 `budget_type` 下两个 session 的行会按 `sort_order` 交错。
> **注意口径**：读 `budget_entries` 的地方**并非全都按 session 过滤** —— `app/services/budget.py:160` 是按 `project_id` 读的（Project 路径，且不排序），`app/agent/hermes/tools/quota/quota_budget_edit.py:23-26` 是该 session 内 `order_by(id)`。
> 本 Task 只改上面这三处（预览/编辑链路，含 `agent.py:710` 的 `_preview_rows_by_sheet`）；Project 路径与 hermes 路径**不在本计划范围**（hermes 是 vendored 框架，见 Task 3 Step 5 的规则）。

**3c. 在 Step 1 的测试里加一条断言**（不新增测试函数，故不影响计数）：确认端点返回顺序也由 `sort_order` 决定 —— 用与 3a 相同的构造数据（`sort_order` 与 `id` 相反），断言首条是 `sort_order=1` 那条。**必须调用真实端点函数** `app.api.budget_entries.list_entries`（`monkeypatch.setattr` 掉 `_verify_session` 绕过鉴权，`user` 传鸭子类型替身），**不要照抄端点里的 `order_by` 字面量** —— 那是恒真断言：把端点读序回退成 `order_by(BudgetEntry.id)`，照抄版依然通过，对端点零回归保护。

- [ ] **Step 4: 运行确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_budget_entry_sort_order.py -q 2>&1 | tail -5
```
Expected: `5 passed`

- [ ] **Step 5: 全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `176 passed`

> ⚠️ 若有既有测试失败，先看是不是 `test_coord_map.py` 等造数据处没设 `sort_order` —— 那些行 `sort_order` 全为 0，同组内会退化成按 id 排，**结果应与改动前一致**。若确实失败，说明测试依赖了 id 序，在造数据处补 `sort_order=i + 1`（**如实报告，不要改断言绕过**）。

- [ ] **Step 6: 顺手加固新测试的隔离（代码评审 Minor）**

`test_migrate_on_legacy_db_backfills_and_never_rescrambles` 目前只 `monkeypatch` 了 `db.engine`，**没替换 `db.async_session`** —— 属"半隔离"：当前 `init_db` 只用 `engine` 所以干净，但将来 `init_db`（或测试自身）任何经 `async_session` 的写入会**静默落到共享 `DATA_DIR` 库**。

在同一个测试里补一行（`async_sessionmaker` 指向同一个 `new_engine`），或在测试开头断言当前 `DATABASE_URL` 指向 `tmp_path`：

```python
    monkeypatch.setattr(db, "async_session",
                        async_sessionmaker(new_engine, class_=AsyncSession,
                                           expire_on_commit=False))
```

（`async_sessionmaker` / `AsyncSession` 从 `sqlalchemy.ext.asyncio` 导入；顺带把 `new_engine.dispose()` 放进测试收尾。）

> 这一条不新增测试，故不影响本 Task 的计数。

- [ ] **Step 7: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/services/budget_workbook.py quota/backend/app/api/budget_entries.py quota/backend/tests/test_budget_entry_sort_order.py
git commit -m "feat(workbook): budget_entries 读序改为 (agent_session_id, budget_type, sort_order, id) [禁止单独部署]"
```

> ⚠️ **本提交禁止单独部署**。它与 **Task 3 是一个部署单元**：本 Task 把读序切到 `sort_order`，而 `sort_order=0` 是合法的"排最前"值 —— 只要还有写入路径不写该列（见 Task 3 Step 5 的清点表），单独上线本 Task 会立刻表现为"新增的行跑到段首"。commit message 里的 `[禁止单独部署]` 就是这个意思，**请保留**。

---

## Task 3: bulk-upsert 落 `sort_order` + 修 D2（四张表）

**Files:**
- Modify: `backend/app/api/budget_entries.py:95-111, 318, 415-432`
- Modify: `backend/app/api/budget_materials.py:242`
- Modify: `backend/app/api/budget_equipment.py:221`
- Modify: `backend/app/api/integration_workload.py:264`
- Test: `backend/tests/test_budget_entry_sort_order.py`（追加）

> `:318` 是 Step 5（审查 I4）的 `create_entry` 追加序号。**Task 2 与 Task 3 必须同批上线**（理由见 Step 5）。

## Step 0: 收口 Task 2 的两条遗留（代码质量审查提出）

Task 2 的代码质量审查（Approve 但有条件）指出两条须在本 Task 落地时一并解决。**先做这两步，再做 Step 1。**

### 0a. 修正已被 Task 2 改动作废的注释（Important）

`backend/app/models/__init__.py:279` 附近现写「读序是 `(budget_type, sort_order, id)`」—— Task 2 之后真实读序是**四元组** `(agent_session_id, budget_type, sort_order, id)`。

这条注释正是用来解释「为什么 `sort_order` 不加索引」，读序描述错了会误导后来者判断索引需求。**改成四元组**（与 `budget_workbook.py:59`、`budget_entries.py:249`、`agent.py:710` 一致）。

### 0b. 给 `_preview_rows_by_sheet` 补一条顺序断言（Important）

`backend/app/api/agent.py:710` 的读序修复**目前没有任何测试保护** —— 它是三个 reader 里唯一只靠 code review 兜底的：
- 它的 docstring 自述「插入顺序＝查询顺序，且与 `build_budget_workbook` 的读取顺序一致 —— bulk-upsert 是『整表删光重插』，重插顺序决定重建后的落行，**顺序必须对齐，否则坐标漂移**」
- 一旦有人把它改回 `order_by(BudgetEntry.id)`，**全量测试不会变红**，而 `/preview/save` 的写回顺序会与坐标台账漂移（真实功能损坏）

在 `test_budget_entry_sort_order.py` 追加（**新增 1 个测试，计数 +1**）：

```python
def test_preview_rows_by_sheet_follows_sort_order():
    """_preview_rows_by_sheet 的插入顺序＝查询顺序，必须与 build_budget_workbook 同序。

    该函数是 /preview/save 的读路径：它返回的 dict 顺序决定 bulk-upsert 的载荷顺序，
    而载荷顺序决定重插后的落行 —— 与工作簿读序不一致就会坐标漂移。
    """
    asyncio.run(_preview_rows_order())


async def _preview_rows_order():
    from app.agent.models import AgentSession
    from app.api.agent import _preview_rows_by_sheet
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="rows_by_sheet 顺序",
                            file_path="", equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)

        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="A", quota_name="第一条", unit="项",
                        quantity=1, sort_order=2),
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="B", quota_name="第二条", unit="项",
                        quantity=1, sort_order=1),
        ])
        await db.commit()

        grouped = await _preview_rows_by_sheet(db, sess.id)
        order = [r.quota_name for r in grouped["表三甲"].values()]
        assert order == ["第二条", "第一条"], \
            "_preview_rows_by_sheet 的顺序必须跟 sort_order 走"
```

**必须自证**（这是该测试唯一的价值）：临时把 `agent.py` 的读序改回 `order_by(BudgetEntry.budget_type, BudgetEntry.id)`，跑单文件测试 → **必须失败**（失败者是这个新测试）→ 还原并贴 `git diff` 为空作为证据。

### 0c. 订正计划里的期望计数

本 Step 新增 1 个测试，故（这是**当时的预测值**，已被后续实测覆盖，见下方订正）：

| Task | 全量期望（原 → 新，预测） |
|---|---|
| Task 3 | 179 → **180** |
| Task 4 | 180 → **182** |
| Task 5 | 197 → **199** |
| Task 6 | 198 → **200** |
| Task 7 | 200 → **202** |
| Task 8 | 203 → **205** |
| Task 9 | 206 → **208** |
| Task 10 | 210 → **212** |

🔴 **上面整张表已作废**（每个 Task 实际新增的用例数都多于预测）。**实测锚点**：

| 时点 | 全量实测 |
|---|---|
| Task 5 末 | **202** |
| Task 6 末 | **207**（+5） |
| Task 7 末 | **209**（+2） |
| Task 8 末（含 C1 批次） | **229**（+20） |
| Task 9 末 | **236**（+7：表四主材/设备 insert 3 条 + 纯函数层同段正控 1 条 + 审查补测 3 条） |
| Task 10 末（**本计划已完成**） | **241**（+5） |

**Task 8–10 不要沿用上表**：每个 Task 开跑前先记下**当时**的实测数（`./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3`），把期望写成"实测基线 + 本任务实际新增条数"，验收以实测为准。

Task 3 的**单文件**期望同步 `8 → 9`。

> 🔴 **计数已漂移（Task 6 执行后订正）**：Task 5 结束时实测基线是 **202**（不是上表的 197/199），Task 6 结束时是 **207**。
> 原因是各 Task 实际新增的用例数多于预测 —— Task 6 一个 Task 就新增了 **5** 条而非 1 条（四条写入分支各一条 + 一条空载荷边界）。

> 说明：`create_entry`（审查 I1）的 `max+1` 修复**已在本 Task Step 5 的清单里**，无需另加。

- [ ] **Step 1: 写失败测试**

在 `test_budget_entry_sort_order.py` 末尾追加：

```python
def test_d2_falsy_sort_order_removed_everywhere():
    """D2：`if ent.sort_order else i` 会把显式传的 0 当成"没给"。

    这是三个模块共有的写法，用源码断言防止漏改任意一处。
    """
    import inspect
    from app.api import budget_equipment, budget_materials, integration_workload

    for mod in (budget_materials, budget_equipment, integration_workload):
        src = inspect.getsource(mod)
        assert "if ent.sort_order else i" not in src, (
            f"{mod.__name__} 仍在用 falsy 判断 sort_order（D2 未修）"
        )
        assert "is not None" in src, f"{mod.__name__} 未改成 is not None"


def test_bulk_item_accepts_explicit_sort_order():
    """BudgetEntryBulkItem 必须能接收显式 sort_order。"""
    from app.api.budget_entries import BudgetEntryBulkItem

    item = BudgetEntryBulkItem(quota_no="A", quota_name="甲", sort_order=7)
    assert item.sort_order == 7
    # 不传时为 None（由端点兜底成 i + 1）
    assert BudgetEntryBulkItem(quota_no="A", quota_name="甲").sort_order is None
```

- [ ] **Step 2: 运行确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_budget_entry_sort_order.py -q 2>&1 | tail -8
```
Expected: FAIL — 三个模块都还在用 `if ent.sort_order else i`；`BudgetEntryBulkItem` 还没有 `sort_order`

- [ ] **Step 3: 修 D2（三处逐字替换）**

`backend/app/api/budget_materials.py:242`：

```python
        sort_order=ent.sort_order if ent.sort_order else i,
```
改为：
```python
        # 用 is not None 而不是真值判断：sort_order=0 是合法值但 0 为 falsy，
        # 会被误判成"未提供"而静默回落成位置序号 i（D2）。
        sort_order=ent.sort_order if ent.sort_order is not None else i,
```

`backend/app/api/budget_equipment.py:221` 与 `backend/app/api/integration_workload.py:264` 做**同样的替换**。

- [ ] **Step 4: `budget_entries` 支持显式 sort_order**

`backend/app/api/budget_entries.py`，`BudgetEntryBulkItem`（`:95-111`）末尾追加：

```python
    # 显式行顺序（1 起始）；不传则由端点按请求位置兜底
    sort_order: Optional[int] = None
```

同文件 bulk-upsert 构造处（`:409-433`），循环改为带下标：

```python
    # 批量插入新条目
    for i, ent in enumerate(req.entries):
```

并在 `BudgetEntry(...)` 参数里、`budget_type=ent.budget_type,` 之后插入：

```python
            sort_order=ent.sort_order if ent.sort_order is not None else i + 1,
```

> **为什么兜底是 `i + 1` 而不是 `i`**：本设计约定 `sort_order` **从 1 起始**（0 在四张表里是历史默认值）。兜底也必须 1 起始，否则"未传时按顺序"与"显式传 1 起始"两套语义会在同一列里混用。

- [ ] **Step 5: 【审查 I4】给不写 `sort_order` 的写入路径补序号**

**背景**：模型 `default=0` 意味着**任何不显式给 `sort_order`** 的插入都会拿到 0，而 0 是合法的"排最前"值。Task 2 把读序切到 `sort_order` 之后，这类路径新增的行会落在**段首**而不是段尾。

**完整清点**（2026-09-15 实测，`grep -rn "BudgetEntry(" app/`；`class BudgetEntry(Base)` 定义处不计）：

| # | 位置 | 写 `sort_order`? | 先清空该 `(session, budget_type)` 组? | 结论 |
|---|---|---|---|---|
| 1 | `app/api/budget_entries.py:318`（`create_entry`，`POST /by-session/{id}`） | ❌ | ❌ 单行追加，不清空 | **真实 bug —— 本步修** |
| 2 | `app/api/budget_entries.py:415`（bulk-upsert） | ❌（Step 4 补 `i + 1`） | ✅ 先 `delete` 该组全部 | 不算 bug |
| 3 | `app/services/budget.py:99` / `:120`（Project 路径，施工/仪表） | ❌ | ✅ 先删该项目全部 `BudgetEntry` | 不算 bug（整段都是 0，退化成按 id 排，与改动前逐行一致） |
| 4 | `app/agent/hermes/tools/quota/quota_budget.py:224`（`_xlsx_to_budget_entries`） | ❌ | ✅ `delete ... WHERE agent_session_id = :sid`（两个 `budget_type` 都清） | 不算 bug；见下面「vendored 规则」 |
| 5 | `app/agent/hermes/tools/quota/quota_budget_edit.py:111`（`_add_budget`） | ❌ | ❌ 单行追加 | 逻辑上是真实 bug，但**本计划不动它**；见下面「vendored 规则」 |

**先写失败测试**（追加到 `test_budget_entry_sort_order.py`）：

```python
def test_create_entry_appends_to_segment_end():
    asyncio.run(_create_entry_appends_to_segment_end())


async def _create_entry_appends_to_segment_end():
    from types import SimpleNamespace

    from sqlalchemy import select

    import app.models  # noqa: F401
    from app.agent.models import AgentSession
    from app.api.budget_entries import BudgetEntryCreate, create_entry
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="I4 追加", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)

        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="A", quota_name="已有", unit="项", sort_order=1),
        ])
        await db.commit()

        # 端点直调：user 只用到 .id（_verify_session 按 AgentSession.user_id 校验）
        await create_entry(
            session_id=sess.id,
            req=BudgetEntryCreate(quota_no="B", quota_name="新行", unit="项"),
            user=SimpleNamespace(id=1),
            db=db,
        )

        rows = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
            .order_by(BudgetEntry.agent_session_id, BudgetEntry.budget_type,
                      BudgetEntry.sort_order, BudgetEntry.id)
        )).scalars().all()
        assert [r.quota_no for r in rows] == ["A", "B"], "新行必须排在段尾，而不是被 0 顶到段首"
```

Expected（未修之前）：FAIL —— 实测 `assert ['B', 'A'] == ['A', 'B']`（新行 `sort_order=0` 被顶到段首）。

**再修实现**：

`backend/app/api/budget_entries.py`，`create_entry` 里 `row = BudgetEntry(` **之前**插入：

```python
    # 追加到本 (session, budget_type) 段尾。sort_order 只在段内有意义，而模型 default=0
    # 会把不写该列的新行顶到段首（0 是合法的"排最前"值）。
    # 用 max+1 而不是 count+1，两个理由：
    # ① 老数据可能整段都是 0，count+1 会与已有序号撞车；
    # ② 段中间删过行会留下空洞（如只剩 1、5），count+1=3 会把新行插进**段中间**，
    #    而 max+1=6 才是真正的追加（评审补充，比理由 ① 更硬）。
    next_order = (await db.execute(
        select(func.max(BudgetEntry.sort_order)).where(
            BudgetEntry.agent_session_id == session_id,
            BudgetEntry.budget_type == req.budget_type,
        )
    )).scalar() or 0
```

并给该 `BudgetEntry(...)` 追加参数（与 `item_match_id=req.item_match_id,` 同级）：

```python
        sort_order=next_order + 1,
```

再补导入（文件头现为 `from sqlalchemy import select, delete`）：

```python
from sqlalchemy import select, delete, func
```

Expected（修完）：该测试 PASS（已实测：修前 `['B','A']` → 修后 `['A','B']`）。

**vendored 规则 —— `app/agent/hermes/` 下的文件本计划不改**：
- 这两条路径在生产是**活的**，不是死代码：`hermes_adapter.py:92/99` 明确注册了 `tools.quota.quota_budget` 与 `tools.quota.quota_budget_edit`；`app/api/agent.py:601` 直接调用 `quota_budget._xlsx_to_budget_entries`。
- 但 `app/agent/hermes/` 是 **vendored 第三方框架** —— 改它会在下次 vendor 更新时被覆盖。因此 #5（`_add_budget`）**不在本计划安排改动**：它已被注册给 LLM（`hermes_adapter.py:99`），在生产**可被调用**，需要在 **hermes 之外的适配层收口**（例如在 `app/api/agent.py` 侧包一层写入，或弃用该工具改走 `/preview/rows`）。本计划只**记录风险**，决策留给后续。
- #5 只在**混用写入路径**时显形：整段由 hermes 写入时全为 0（退化成按 id 排 = 追加在段尾，正常）；但一旦该段已有 bulk-upsert 写下的 `1..N`，hermes 新增的 0 就会跳到段首。

**部署单元约束**：**Task 2 与 Task 3 必须同批上线**。Task 2 单独上线会立刻表现为"新行跑到段首"—— 所有不写 `sort_order` 的路径（#1、#5）都拿到 0。

- [ ] **Step 6: 运行确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_budget_entry_sort_order.py -q 2>&1 | tail -5
```
Expected: `9 passed`

- [ ] **Step 7: 全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `180 passed`

> ⚠️ 既有端点测试可能依赖"不传 sort_order 时按位置"。现在兜底改成 `i + 1`，**绝对值变了但相对顺序不变** —— 若断言的是绝对值，把测试改成断言**相对顺序**（并在汇报里说明），**不要为了通过而把兜底改回 `i`**。

- [ ] **Step 8: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/budget_entries.py quota/backend/app/api/budget_materials.py quota/backend/app/api/budget_equipment.py quota/backend/app/api/integration_workload.py quota/backend/app/models/__init__.py quota/backend/tests/test_budget_entry_sort_order.py quota/docs/superpowers/plans/2026-09-15-preview-row-editing-backend.md
git commit -m "fix(api): 写入侧落 sort_order (bulk-upsert + create_entry) 并修复 0 值被当作未提供 (D2)"
```

> ⚠️ **实际提交是 7 个文件**（`models/__init__.py` 来自 Step 0a、计划文件本身来自 Step 0c）。
> 上面这行曾写成 5 个文件、message 也未提 `create_entry`/I4 —— **代码质量审查指出这会扩散**：后续 Task 照计划提交会漏文件。已于 2026-09-15 订正为实际内容（提交 `c517e65`）。
```

---

## Task 4: 修复 D1 —— `quota-search` 支持按定额编号搜索

**Files:**
- Modify: `backend/app/api/budget_entries.py:200-205`
- Test: `backend/tests/test_quota_search_by_no.py`

- [ ] **Step 1: 先看真实签名**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && sed -n '178,235p' app/api/budget_entries.py
```

把 `quota_search` 的**确切签名**（参数名、是否有 `user`/`db` 依赖、返回类型）抄下来 —— 下面 Step 1 的测试要按它写。**不要为跑通测试去改被测函数的签名。**

- [ ] **Step 2: 写失败测试**

创建 `backend/tests/test_quota_search_by_no.py`：

```python
"""quota-search 必须同时匹配项目名称与定额编号。

现状（D1）：docstring 写着"匹配项目名称或定额编号"，实现只有 `QuotaEntry.name.like(...)`
—— 用定额编号搜不到。用户很可能按编号检索，故补齐并与 docstring 对齐。
"""
import asyncio


def test_search_matches_quota_no():
    asyncio.run(_search_matches_quota_no())


async def _search_matches_quota_no():
    from app.api.budget_entries import quota_search
    from app.database import async_session, init_db
    from app.models import QuotaEntry

    await init_db()
    async with async_session() as db:
        db.add_all([
            QuotaEntry(book="TSY", quota_no="TSY3-031", name="安装低端局域网交换机",
                       unit="台", skilled_labor_days=1.0, unskilled_labor_days=0.5,
                       index=""),
            QuotaEntry(book="TSY", quota_no="TSY3-999", name="别的项目",
                       unit="台", skilled_labor_days=1.0, unskilled_labor_days=0.5,
                       index=""),
        ])
        await db.commit()

        hits = await quota_search(q="TSY3-031", budget_type="construction",
                                  limit=30, db=db)
        names = [h.quota_name for h in hits]
        assert "安装低端局域网交换机" in names, "按定额编号搜不到（D1 未修复）"
```

> **按 Step 1 抄下来的真实签名调整调用**（参数顺序/名字、是否要传 `user`）。
> 若该端点无法直接调用（例如依赖被 `Depends` 包住且内部自建会话），改用**走 HTTP**的方式：用 `httpx.AsyncClient(app=app)` 打
> `GET /api/agent/budget-entries/quota-search?q=TSY3-031`，并 monkeypatch `app.api.agent.get_current_user`（在 `tests/` 下 grep `get_current_user` 找现成写法）。

- [ ] **Step 3: 运行确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_quota_search_by_no.py -q 2>&1 | tail -8
```
Expected: FAIL —— `按定额编号搜不到（D1 未修复）`

- [ ] **Step 4: 修实现**

`backend/app/api/budget_entries.py:200-205` 附近，把过滤条件改为：

```python
    kw = f"%{q}%"
    cond = or_(QuotaEntry.name.like(kw), QuotaEntry.quota_no.like(kw))
```

并在文件顶部的 sqlalchemy 导入里补 `or_`（若未导入）：

```python
from sqlalchemy import or_, select
```

- [ ] **Step 5: 运行确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_quota_search_by_no.py -q 2>&1 | tail -5
```
Expected: `1 passed`

- [ ] **Step 6: 全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `182 passed`

- [ ] **Step 7: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/budget_entries.py quota/backend/tests/test_quota_search_by_no.py
git commit -m "fix(api): quota-search 同时匹配定额编号, 与 docstring 对齐 (D1)"
```

---

## Task 5: `preview_rows.py` —— 行操作纯函数层

**Files:**
- Create: `backend/app/services/preview_rows.py`
- Test: `backend/tests/test_preview_rows.py`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_preview_rows.py`：

```python
"""行操作纯函数层测试。

这一层不碰 DB、不碰 HTTP，只做「给一串有序行 + 一个操作 → 返回新的有序行列表」。
放在纯函数里的原因：分段语义（表四主材按供应类型分段）与边界行为
（首末行上下移动）都容易写错，必须能脱离 HTTP 单独钉住。
"""
import pytest

from app.services.preview_rows import RowOpError, anchor_index, plan_row_op, resequence


def _rows(*specs):
    """specs: (record_id, sort_order, extra_dict)"""
    return [{"id": rid, "sort_order": so, **extra} for rid, so, extra in specs]


def test_anchor_index_found():
    rows = _rows((10, 1, {}), (11, 2, {}))
    assert anchor_index(rows, 11) == 1


def test_anchor_index_missing_raises():
    rows = _rows((10, 1, {}),)
    with pytest.raises(RowOpError) as e:
        anchor_index(rows, 99)
    assert e.value.code == "unknown_record"


def test_anchor_index_none_means_before_first():
    rows = _rows((10, 1, {}),)
    assert anchor_index(rows, None) == -1


def test_resequence_is_one_based():
    rows = _rows((10, 5, {}), (11, 9, {}), (12, 3, {}))
    resequence(rows)
    assert [r["sort_order"] for r in rows] == [1, 2, 3]


def test_insert_after_anchor():
    rows = _rows((10, 1, {}), (11, 2, {}), (12, 3, {}))
    new = plan_row_op(rows, {"op": "insert", "after_record_id": 10},
                      new_fields={"quota_no": "X"}, new_key="new")
    assert [r["id"] for r in new] == [10, "new", 11, 12]
    assert [r["sort_order"] for r in new] == [1, 2, 3, 4]
    assert new[1]["quota_no"] == "X"


def test_insert_at_head_when_anchor_is_none():
    rows = _rows((10, 1, {}), (11, 2, {}))
    new = plan_row_op(rows, {"op": "insert", "after_record_id": None},
                      new_fields={}, new_key="new")
    assert [r["id"] for r in new] == ["new", 10, 11]


def test_insert_does_not_mutate_input():
    rows = _rows((10, 1, {}),)
    plan_row_op(rows, {"op": "insert", "after_record_id": None},
                new_fields={}, new_key="new")
    assert len(rows) == 1, "plan_row_op 不应修改入参列表"


def test_delete_removes_and_resequences():
    rows = _rows((10, 1, {}), (11, 2, {}), (12, 3, {}))
    new = plan_row_op(rows, {"op": "delete", "record_id": 11})
    assert [r["id"] for r in new] == [10, 12]
    assert [r["sort_order"] for r in new] == [1, 2]


def test_move_up():
    rows = _rows((10, 1, {}), (11, 2, {}), (12, 3, {}))
    new = plan_row_op(rows, {"op": "move", "record_id": 12, "direction": "up"})
    assert [r["id"] for r in new] == [10, 12, 11]


def test_move_down():
    rows = _rows((10, 1, {}), (11, 2, {}), (12, 3, {}))
    new = plan_row_op(rows, {"op": "move", "record_id": 10, "direction": "down"})
    assert [r["id"] for r in new] == [11, 10, 12]


def test_move_at_boundary_is_noop():
    rows = _rows((10, 1, {}), (11, 2, {}))
    assert [r["id"] for r in plan_row_op(
        rows, {"op": "move", "record_id": 10, "direction": "up"})] == [10, 11]
    assert [r["id"] for r in plan_row_op(
        rows, {"op": "move", "record_id": 11, "direction": "down"})] == [10, 11]


def test_move_bad_direction_raises():
    rows = _rows((10, 1, {}),)
    with pytest.raises(RowOpError) as e:
        plan_row_op(rows, {"op": "move", "record_id": 10, "direction": "left"})
    assert e.value.code == "bad_direction"


def test_insert_into_other_segment_goes_to_segment_end():
    """锚点在甲供段、但选了乙供 → 落到乙供段末尾（spec §7.1）。"""
    rows = _rows(
        (10, 1, {"supply_type": "甲供材料"}),
        (11, 2, {"supply_type": "甲供材料"}),
        (12, 3, {"supply_type": "乙供材料"}),
    )
    new = plan_row_op(rows, {"op": "insert", "after_record_id": 10},
                      new_fields={"supply_type": "乙供材料"}, new_key="new",
                      segment_field="supply_type")
    assert [r["id"] for r in new] == [10, 11, 12, "new"]


def test_insert_within_segment_honours_anchor():
    rows = _rows(
        (10, 1, {"supply_type": "甲供材料"}),
        (11, 2, {"supply_type": "甲供材料"}),
        (12, 3, {"supply_type": "乙供材料"}),
    )
    new = plan_row_op(rows, {"op": "insert", "after_record_id": 10},
                      new_fields={"supply_type": "甲供材料"}, new_key="new",
                      segment_field="supply_type")
    assert [r["id"] for r in new] == [10, "new", 11, 12]


def test_insert_into_empty_segment_appends():
    rows = _rows((10, 1, {"supply_type": "甲供材料"}),)
    new = plan_row_op(rows, {"op": "insert", "after_record_id": 10},
                      new_fields={"supply_type": "乙供材料"}, new_key="new",
                      segment_field="supply_type")
    assert [r["id"] for r in new] == [10, "new"]


def test_insert_without_segment_field_raises():
    rows = _rows((10, 1, {}),)
    with pytest.raises(RowOpError) as e:
        plan_row_op(rows, {"op": "insert", "after_record_id": 10},
                    new_fields={}, new_key="new", segment_field="supply_type")
    assert e.value.code == "missing_segment"


def test_unknown_op_raises():
    with pytest.raises(RowOpError) as e:
        plan_row_op([], {"op": "swap"})
    assert e.value.code == "bad_op"
```

- [ ] **Step 2: 运行确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows.py -q 2>&1 | tail -6
```
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.preview_rows'`

- [ ] **Step 3: 实现 `preview_rows.py`**

创建 `backend/app/services/preview_rows.py`：

```python
"""行操作（插入 / 删除 / 调序）的纯逻辑层。

为什么单独成层：与 services/preview_edit.py（/preview/save 的校验与写回计划）对称 ——
把"算出新的行列表"与 HTTP、DB、参照库查询解耦，让分段语义（表四主材按 supply_type
分段）与边界行为（首末行上下移动）可以脱离端点单测。

调用方义务：
- 传进来的 rows 必须是**该 sheet 的全量有序列表**（已按 sort_order, id 排好），
  每项至少含 ``id`` 与 ``sort_order``；表四主材还需含 ``supply_type``。
- ``new_fields`` 由调用方查参照库后给出（本层**不做任何 DB 访问**）。
- 拿到返回值后由调用方落库（本层**不写库**）。

序号约定：``sort_order`` 从 **1** 起始。0 是这些列的历史默认值，
故 0 只可能出现在"尚未重排"的临时行上，不可作为正常序号。
"""

from __future__ import annotations

from typing import Any

# 表四主材按供应类型分段 —— 位置只在同段内有意义（spec §7.1）
SEGMENT_FIELD_BY_SHEET: dict[str, str] = {"表四主材": "supply_type"}

_MOVE_DIRECTIONS = frozenset({"up", "down"})


class RowOpError(Exception):
    """行操作被拒绝。``code`` 会原样出现在 400 响应的 rejected 里。"""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail or code


def anchor_index(rows: list[dict], record_id: int | None) -> int:
    """把 ``after_record_id`` 解析成列表下标。

    ``None`` 表示"插到最前面"，返回 ``-1``。
    找不到则抛 ``unknown_record`` —— 客户端手持陈旧快照时正是这种情况。
    """
    if record_id is None:
        return -1
    return _find_index(rows, record_id)


def _find_index(rows: list[dict], record_id: int) -> int:
    for i, r in enumerate(rows):
        if r["id"] == record_id:
            return i
    raise RowOpError("unknown_record", f"记录 {record_id} 不在本表")


def resequence(rows: list[dict]) -> None:
    """就地把 ``sort_order`` 重排为 1 起始的连续序号（原地修改，不返回）。"""
    for i, r in enumerate(rows, start=1):
        r["sort_order"] = i


def plan_row_op(
    rows: list[dict],
    op: dict[str, Any],
    *,
    new_fields: dict[str, Any] | None = None,
    new_key: Any = None,
    segment_field: str | None = None,
) -> list[dict]:
    """算出操作后的新行列表（返回新列表；不修改入参的列表结构）。

    Args:
        rows: 该 sheet 的全量有序行。
        op: 形如 ``{"op": "insert"|"delete"|"move", ...}``。
        new_fields: insert 时新行的字段（参照库填充结果由调用方给出）。
        new_key: 新行的 ``id`` 占位值 —— 调用方落库后会被真实主键替换，
                 这里只为在返回列表里可定位（测试用）。
        segment_field: 分段字段名（表四主材传 ``"supply_type"``）。给了它，
                       insert 只在**同段内**按锚点定位；跨段时落到目标段末尾。

    Raises:
        RowOpError: ``op`` 未知、锚点/目标记录不存在、move 方向非法、
                    或指定了 segment_field 但 new_fields 缺少该字段。
    """
    kind = op.get("op")
    work = [dict(r) for r in rows]

    if kind == "insert":
        fields = dict(new_fields or {})
        row: dict[str, Any] = {"id": new_key, **fields}
        if segment_field:
            seg = fields.get(segment_field)
            if seg is None:
                raise RowOpError("missing_segment", f"insert 缺少 {segment_field}")
            same = [i for i, r in enumerate(work) if r.get(segment_field) == seg]
            if not same:
                work.append(row)                      # 该段还没有行 → 落到整表末尾
            else:
                idx = anchor_index(work, op.get("after_record_id"))
                if idx >= 0 and work[idx].get(segment_field) == seg:
                    work.insert(idx + 1, row)          # 锚点在同段 → 紧随其后
                else:
                    work.insert(same[-1] + 1, row)     # 跨段/无锚点 → 该段末尾
        else:
            work.insert(anchor_index(work, op.get("after_record_id")) + 1, row)
        resequence(work)
        return work

    if kind == "delete":
        work.pop(_find_index(work, op["record_id"]))
        resequence(work)
        return work

    if kind == "move":
        direction = op.get("direction")
        if direction not in _MOVE_DIRECTIONS:
            raise RowOpError("bad_direction", f"未知方向 {direction!r}")
        i = _find_index(work, op["record_id"])
        j = i - 1 if direction == "up" else i + 1
        if 0 <= j < len(work):                          # 边界：原地不动，不算错误
            work[i], work[j] = work[j], work[i]
        resequence(work)
        return work

    raise RowOpError("bad_op", f"未知操作 {kind!r}")
```

- [ ] **Step 4: 运行确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows.py -q 2>&1 | tail -5
```
Expected: `20 passed`

- [ ] **Step 5: 全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `202 passed`

- [ ] **Step 6: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/services/preview_rows.py quota/backend/tests/test_preview_rows.py
git commit -m "feat(service): preview_rows 行操作纯逻辑层 (插入/删除/调序/分段)"
```

---

## Task 6: 让既有「读 / 写」路径与 `sort_order` 对齐

**Files:**
- Verify: `backend/app/api/agent.py:707-714`（`_preview_rows_by_sheet` 的 budget_entries 读序 —— **已在 Task 2 完成**，本 Task 只需复核它仍是四元组，见 Step 3）
- Modify: `backend/app/api/agent.py:754-833`（`_bulk_upsert_sheet` 四个分支的 `sort_order`）
- Test: `backend/tests/test_preview_rows_api.py`（新建，先放本任务的用例）

**为什么必须做**：`/preview/save` 走的就是这两个函数。若不同步，会出现**两条路径对"顺序"的理解不一致** ——
`build_budget_workbook` 按 `sort_order` 排，而 upsert 传的是**旧值**，于是"读出来什么顺序 → 写回去什么顺序"不再成立，
手工调过的顺序会在下一次保存时被打乱。

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_preview_rows_api.py`，**每个写入分支各一条用例**。

> ⚠️ **本 Step 在执行时被订正（原写法是恒真断言）**：原计划只给表三甲一条用例、并期望它"改前 FAIL"。实测**它改前改后都通过** —— 因为表三甲分支原先**压根没传 `sort_order`**，由端点兜底 `i + 1`（`budget_entries.py:448`），所以用例分不出有无本改动。
>
> 真正的缺陷在另外三个分支：它们传 `sort_order=r.sort_order or 0`，而三个端点都已改成 `is not None` 判断（D2 修复）⇒ **0 与间隔序号被原样接受、永不归一**。
> 所以缺陷复现用例必须落在**表四主材 / 表四设备 / 集成工作量细表**；表三甲那条作为**守卫**保留（守住"显式写死"这个决定），但**不得**当作缺陷复现来汇报。

用例的两条**反退化**要求（缺一条断言仍会恒真）：

1. 输入的 `sort_order` **不是** 1 起始的连续序号（例如 `[5, 0]`）；
2. `sort_order` 的顺序与 `id` 的顺序**相反** —— 否则"按 id 排"与"按 sort_order 排"结果一致，`before == after` 恒真。

> **完整实现以仓库为准**（不在此处内联全文，避免计划与代码漂移 —— 本计划的 Task 5 内嵌代码已发生过一次）：
> `backend/tests/test_preview_rows_api.py`，4 条用例共用一个 helper `_save_and_read_back()`，该 helper 内部就带着上面第 2 条的反退化断言。

- [ ] **Step 2: 运行确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows_api.py -q 2>&1 | tail -6
```

Expected: **`3 failed, 1 passed`** —— 表四主材/表四设备/集成工作量细表三条 FAIL（`sort_order` 仍是 `[0, 5]` 之类的旧值），表三甲那条 PASS（它本来就没有该缺陷）。

> **反证（执行时已做，建议将来改动这一带时重复一次）**：把三个分支改回 `sort_order=r.sort_order or 0` 后重跑，恰好得到 `3 failed, 1 passed` —— 证明这三条**确实能失败**，不是摆设。
> **注意**：`test_preview_save.py` 的 `_fingerprint`（含 `sort_order` 列）只用在"不该写库"的路径上（且含 `id`，而合法保存会换主键），所以它**没有**、也无法覆盖"保存前后顺序"这件事 —— 别指望它替这里兜底。

- [ ] **Step 3: 复核 `_preview_rows_by_sheet` 的 budget_entries 读序（**已在 Task 2 完成，本步只复核**）**

`backend/app/api/agent.py:710` 已经改了（在 Task 2 的修复提交里，与 `budget_workbook.py:59` 同批）：现在就是

```python
        .order_by(BudgetEntry.agent_session_id,
                  BudgetEntry.budget_type,
                  BudgetEntry.sort_order,
                  BudgetEntry.id)
```

> 本步**不要重复改**：原计划把这一处排到 Task 6，但它是 `/preview/save` 重建时的读序来源，与 `build_budget_workbook` 是同一个契约 —— 留在 Task 6 会让 Task 2 与 Task 3 这个部署单元内契约已经被违反（`_preview_rows_by_sheet` 的 docstring 即要求两处顺序对齐，否则坐标漂移）。故提前到 Task 2。

> 键里带 `agent_session_id` 是为了让顺序在**跨 session 查询**下也成立：`sort_order` 只在 `(session, budget_type)` 内有意义，不按 session 先分组的话，同一 `budget_type` 下两个 session 的行会按 `sort_order` 交错。

> 与 Task 2 改的 `budget_workbook.py:59` **必须一致** —— 这两处的顺序决定"读出来什么顺序、就按什么顺序写回去"。

- [ ] **Step 4: 改 `_bulk_upsert_sheet` 的四处 `sort_order`**

四个分支的列表推导都改成 `enumerate`，并按载荷顺序写 1 起始的 `sort_order=i + 1`。

> 四个分支的**性质不同，别混为一谈**：表四主材 / 表四设备 / 集成工作量细表是**真缺陷修复**（原先携带 `r.sort_order or 0`）；表三甲 / 表三丙是**行为等价的显式化**（原先不传、由端点兜底 `i + 1`）。
> 后者仍要做：**四处默认本不自洽** —— 表四主材 / 表四设备 / 集成工作量细表三个 `*BulkItem` 的 `sort_order` 是 `int = 0`（**省略即落 0**，端点里 `... if ent.sort_order is not None else i` 的 `else` 分支因此**是死代码**），而 `BudgetEntryBulkItem` 是 `Optional[int] = None` + 端点兜底 `i + 1`。显式写死才能不依赖各端点各自的默认值。
>
> ⚠️ **本句初稿写错了**（称"另外三个的兜底是 0 基的 `i`"）—— 错在只看了端点的 `else i` 就下结论，**没核实 schema 类型**。实测内省：三个 schema 的 `sort_order` 均为 `int` / `default=0` / `required=False`，**传 `None` 被 Pydantic 拒绝** ⇒ `else i` 不可达；只有 `BudgetEntryBulkItem`（`Optional[int]`）的 `else i + 1` 可达。由 Task 6 的**代码质量审查**抓出（首轮 Not approve 的唯一阻塞项）。

表四主材分支：

```python
        request = bm_api.BulkUpsertRequest(entries=[
            bm_api.BudgetMaterialBulkItem(
                material_name=r.material_name,
                material_spec=r.material_spec or "",
                unit=r.unit or "",
                quantity=r.quantity or 0,
                unit_price=r.unit_price or 0,
                supply_type=r.supply_type or "甲供材料",
                material_category=r.material_category or "其他",
                remark=r.remark or "",
                # 载荷顺序 = 落行顺序，这里显式写死。
                # 不用 r.sort_order：legacy 行是 0，与 1、2、3 混在一列会被排到最前（顺序静默打乱）。
                sort_order=i + 1,
            ) for i, r in enumerate(rows)
        ])
```

表四设备分支：同样把 `for r in rows` → `for i, r in enumerate(rows)`，`sort_order=r.sort_order or 0` → `sort_order=i + 1`。

集成工作量细表分支：同样处理。

表三甲/三丙分支：把 `for r in rows` → `for i, r in enumerate(rows)`，并在 `machine_unit_price=...` 之后**新增**一行：

```python
            sort_order=i + 1,
```

> 这一处**是行为等价的**（改前由端点兜底成同样的 `i + 1`），所以在 Step 1 的用例里**它不会失败** —— 这不是漏测，而是它本来就没有该缺陷。它的价值是消除"四处约定不一致"这个隐患（见上方说明）。

- [ ] **Step 5: 运行确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows_api.py -q 2>&1 | tail -5
```
Expected: **`5 passed`**

- [ ] **Step 6: 全量测试（重点看 `/preview/save` 的既有用例）**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: **`207 passed`**（基线 202 + 本 Task 新增 5 条）

> ⚠️ `test_preview_save.py` 若断言了 `sort_order` 的绝对值，会在这里失败。**正确做法是把断言改成"相对顺序不变"**（这是本次改动的语义：顺序由载荷决定），并在汇报里说明改了哪一条、为什么。**不要**把 `i + 1` 改回 `r.sort_order or 0`。
>
> **实测结果：无需改动**（原计划的这条预警是多余的）。**准确的理由**（原稿曾写成"只用在拒绝路径上"，那是错的）：
> - `_fingerprint` 用在**两处**：拒绝路径的"DB 未变"比对，**以及** `test_preview_save.py:371-373` 处**合法保存成功之后**的比对 —— 但那里比的是**表四设备**，而该次保存动的是**表四主材**（设备表压根没被 `_bulk_upsert_sheet` 碰）。
> - 对被保存的表本身，`test_preview_save.py:358-369` 走的是**逐字段**断言（quantity / material_category / remark / name），**不含 `sort_order`**；`_rows()` 按 `id` 读，天然不感知序号变化。
> - ⚠️ **留给后人的坑**：`MAT_COLS` / `EQ_COLS` / `WL_COLS` **三个列清单里都含 `sort_order`**，所以一旦有人在"合法保存**某表**之后"对**同一张表**做指纹比对，就会因本次归一化而失败。届时正确做法是把断言改成"**相对顺序不变**"。
> - 全量一次性 `207 passed`。

- [ ] **Step 7: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/agent.py quota/backend/tests/test_preview_rows_api.py
git commit -m "fix(agent): _bulk_upsert_sheet 按载荷顺序归一化 sort_order, 读序对齐"
```

**落地记录**：
- 四条分支均已改为 `for i, r in enumerate(rows)` + 显式 `sort_order=i + 1`，仓内已无 `sort_order=r.sort_order or 0`。
- `_bulk_upsert_sheet` 的 docstring 补了**后置条件**（"`sort_order` 一律按 `rows` 的位置重写为 1 起始；`r.sort_order` 被忽略"）—— 为 Task 7-10 的调用方兜底。
- Step 3 复核通过：`_preview_rows_by_sheet` 的 budget_entries 读序已是四元组（Task 2 落地），本 Task 未再改动它。
- 全量 **`207 passed`**（基线 202），无回归。新增用例 **5 条**（不是原计划的 1 条）：3 条缺陷复现（已用"改回旧写法"反证会失败）+ 1 条守卫 + 1 条空载荷边界。
- **两阶段审查**：spec 审查 ✅ 通过（指出 3 处文档不精确，已订正）；代码质量审查首轮 **Not approve** —— 唯一阻塞项是本次新增的一处注释**与代码事实相反**（详见上方 Step 4 的 ⚠️），已订正后**重审 Approve**。
- ✅ **已核销（Task 10，commit `00bea5d`）**：`integration_workload.py` 的 `list_workload` **预填分支**返回 `sort_order=i`（**0 基**），与本项目"1 起始"约定不符。Task 10 已归一为 `sort_order=i + 1`，并补断言 `test_workload_prefill_sort_order_is_one_based`（改前 `[0,1]` 红 → 改后 `[1,2]` 绿）。
  ⚠️ **订正**：本条初稿称"消费方仅 `r.sort_order ?? i` 兜底 ⇒ **无行为影响**"，**不准确**（Task 10 的 spec 审查指出两点）：
  ① `bulk_upsert_workload` 是 **`else i` 兜底**，客户端传来的 `sort_order` 会**原样落库** ⇒ "预填 → 保存"路径的**落库值**会从 `0..N-1` 变成 `1..N`（相对顺序不变、功能无害，但**不是"无影响"**）；
  ② 还有**第二个消费点**：`EditableIntegrationWorkloadTable.jsx::handleAdd` 写死 `sort_order: prev.length`（**0 基**）⇒ 预填改成 `1..N` 后，"新增行"会拿到 `sort_order = N`、与**末条预填行撞号**（改前不撞）。
  📌 **新登记待办（前端）**：把 `handleAdd` 的 `prev.length` 改成"当前行的 `sort_order` 最大值 + 1"（与后端 `create_entry` 的 `max+1` 同思路），否则结构化编辑器里新增的细表行可能排到末条预填行**之前**。**本计划未改**（前端无自动化测试，且该编辑器是将被预览编辑器取代的旧界面）。
- 📌 **留给 Task 7-10 确认的语义问题**（由代码质量审查指出，本轮未引入也未修）：`budget_entries.bulk_upsert` 在**空载荷**下看起来是**按 session 删、不带 `budget_type` 过滤** ⇒ "表三甲空保存"可能连**表三丙**一起清掉。本 Task 的空载荷用例只种了 `construction` 一行，**区分不出"清该表"与"清该 session"**。`/preview/save` 只遍历 `plan` 中的 sheet，全删场景未必产出空 list ⇒ 当前可能不可达，但 **Task 7-10 必须明确其是否为目标语义**，否则会成为一个埋点。
- 未新增未验证项。

---

## Task 7: 端点 `POST /preview/rows` —— insert（表三甲 / 表三丙）

**Files:**
- Modify: `backend/app/api/agent.py`（`preview_budget` 之后）
- Test: `backend/tests/test_preview_rows_api.py`（追加）

- [ ] **Step 1: 写失败测试**

在 `test_preview_rows_api.py` 末尾追加：

```python
def test_insert_construction_row_fills_from_quota():
    asyncio.run(_insert_construction_row_fills_from_quota())


async def _insert_construction_row_fills_from_quota():
    from sqlalchemy import select
    from app.agent.models import AgentSession
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry, QuotaEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="行操作", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)

        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="A", quota_name="甲项", unit="项",
                        quantity=1, sort_order=1),
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="B", quota_name="乙项", unit="项",
                        quantity=1, sort_order=2),
            QuotaEntry(book="TSY", quota_no="TSY3-031", name="安装低端交换机",
                       unit="台", skilled_labor_days=3.5, unskilled_labor_days=1.25,
                       index=""),
        ])
        await db.commit()

        anchor = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.quota_no == "A")
        )).scalars().one()

        user = type("U", (), {"id": 1})()
        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="表三甲",
                                  after_record_id=anchor.id, quota_no="TSY3-031"),
            user=user, db=db,
        )
        assert out["applied"] is True
        assert out["snapshot"]["sheetOrder"], "响应必须带完整 snapshot"
        assert "表三甲" in out["coord_map"]

        rows = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
            .order_by(BudgetEntry.sort_order)
        )).scalars().all()
        assert [r.quota_no for r in rows] == ["A", "TSY3-031", "B"]
        assert [r.sort_order for r in rows] == [1, 2, 3]
        assert rows[1].unit == "台"
        assert rows[1].skilled_days == 3.5
        assert rows[1].unskilled_days == 1.25


def test_insert_at_head_uses_null_anchor():
    asyncio.run(_insert_at_head())


async def _insert_at_head():
    from sqlalchemy import select
    from app.agent.models import AgentSession
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry, QuotaEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="插到最前", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="A", quota_name="甲项", unit="项",
                        quantity=1, sort_order=1),
            QuotaEntry(book="TSY", quota_no="TSY3-031", name="新项",
                       unit="台", skilled_labor_days=1.0, unskilled_labor_days=0.5,
                       index=""),
        ])
        await db.commit()

        await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="表三甲",
                                  after_record_id=None, quota_no="TSY3-031"),
            user=type("U", (), {"id": 1})(), db=db,
        )
        rows = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
            .order_by(BudgetEntry.sort_order)
        )).scalars().all()
        assert [r.quota_no for r in rows] == ["TSY3-031", "A"]
```

- [ ] **Step 2: 运行确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows_api.py -q 2>&1 | tail -6
```
Expected: FAIL — `ImportError: cannot import name 'PreviewRowRequest'`

- [ ] **Step 3: 实现端点**

`backend/app/api/agent.py`，在 `preview_budget`（约 `:889-939`）**之后**追加：

```python
class PreviewRowRequest(BaseModel):
    """行操作入参。三种 op 共用，各取所需字段（spec §6.1）。"""
    op: str                                   # insert / delete / move
    sheet: str
    after_record_id: Optional[int] = None     # insert 用；None = 插到最前
    record_id: Optional[int] = None           # delete / move 用
    direction: Optional[str] = None           # move 用：up / down
    quota_no: Optional[str] = None            # 表三甲/三丙 insert：参照库键
    supply_type: Optional[str] = None         # 表四主材 insert
    work_item: Optional[str] = None           # 集成细表 insert
    attr: Optional[str] = None                # 集成细表 insert


async def _quota_fields_or_400(db: AsyncSession, quota_no: str) -> dict:
    """按定额编号取"自动带出"的字段；找不到 → 400 quota_not_found。"""
    from app.models import QuotaEntry

    row = (await db.execute(
        select(QuotaEntry).where(QuotaEntry.quota_no == quota_no).limit(1)
    )).scalars().first()
    if row is None:
        raise HTTPException(400, detail={"rejected": [
            {"code": "quota_not_found", "quota_no": quota_no}]})
    return {
        "quota_no": row.quota_no,
        "quota_name": row.name,
        "unit": row.unit or "",
        "skilled_days": row.skilled_labor_days or 0,
        "unskilled_days": row.unskilled_labor_days or 0,
    }


@router.post("/sessions/{session_id}/preview/rows")
async def preview_row_op(
    session_id: int,
    req: PreviewRowRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """对某张表做行级操作（插入 / 删除 / 调序），返回**重建后的完整快照**。

    为什么不做增量返回：行插入会改变后续行的落行行号（生成器是紧凑落行），
    增量更新必然要求客户端自己算坐标漂移 —— 那正是最容易静默写错行的地方。
    整体替换让坐标漂移对前端完全透明（spec §12 D2）。

    为什么用 record_id 而不是行号定位：行号随重建漂移，而每次保存都会换主键；
    record_id 在当前快照内唯一且明确，且客户端已经持有 coord_map（spec §12 D3）。

    写库一律走 _bulk_upsert_sheet —— 它是显式声明的唯一写入路径（spec §12 D5）。
    """
    from app.services.preview_rows import (
        RowOpError, SEGMENT_FIELD_BY_SHEET, plan_row_op,
    )

    # ── 校验 session 归属（与 preview_budget 同一写法）──
    sess_result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id, AgentSession.user_id == user.id)
    )
    session = sess_result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    grouped = await _preview_rows_by_sheet(db, session_id)
    if req.sheet not in grouped:
        raise HTTPException(400, detail={"rejected": [
            {"code": "unknown_sheet", "sheet": req.sheet}]})

    current = list(grouped[req.sheet].values())

    # ── 构造 plan_row_op 需要的行视图（含分段/继承字段）──
    plain = [
        {"id": r.id, "sort_order": r.sort_order or 0,
         "supply_type": getattr(r, "supply_type", None),
         "equipment_category": getattr(r, "equipment_category", None)}
        for r in current
    ]

    # ── 新行字段：按 sheet 决定（本任务只做表三甲/三丙）──
    new_fields: dict = {}
    if req.op == "insert":
        if req.sheet in ("表三甲", "表三丙"):
            if not req.quota_no:
                raise HTTPException(400, detail={"rejected": [
                    {"code": "missing_quota_no"}]})
            new_fields = await _quota_fields_or_400(db, req.quota_no)
        else:
            raise HTTPException(400, detail={"rejected": [
                {"code": "insert_not_supported_yet", "sheet": req.sheet}]})

    try:
        planned = plan_row_op(
            plain, req.model_dump(exclude_none=False),
            new_fields=new_fields, new_key=_NEW_ROW_KEY,
            segment_field=SEGMENT_FIELD_BY_SHEET.get(req.sheet),
        )
    except RowOpError as e:
        raise HTTPException(400, detail={"rejected": [
            {"code": e.code, "detail": e.detail}]})

    # ── 把计划后的顺序映射回「要交给 bulk-upsert 的对象列表」──
    by_id = {r.id: r for r in current}
    budget_type = BUDGET_TYPE_BY_SHEET.get(req.sheet)
    ordered: list = []
    for item in planned:
        if item["id"] == _NEW_ROW_KEY:
            # 必须构造**未保存的 ORM 实例**（不是 SimpleNamespace）：
            # _bulk_upsert_sheet 内部会 _detach(rows) 调 db.expunge(r)，而 expunge
            # 只接受**映射实例**（非映射对象抛 UnmappedInstanceError）；对"未落库"
            # 的映射实例则抛 InvalidRequestError —— **不是 no-op**，由 _detach 里的
            # `if r in db` 守卫挡掉。
            # ⚠️ 本段初稿曾写"未保存实例……expunge 是 no-op，安全"——已被 Task 7 审查实测证伪。
            row = _make_new_budget_entry(session_id, budget_type, new_fields)
        else:
            row = by_id[item["id"]]
        # ⚠️ Task 6 之后这行是 **no-op**：`_bulk_upsert_sheet` 的 sort_order 一律按列表
        # **位置**重写为 1 起始，`r.sort_order` 会被忽略。此处它不生效（当前位置恰好
        # 等于计划顺序），落地时删掉或保留均可，但**不要**以为赋值生效。
        row.sort_order = item["sort_order"]
        ordered.append(row)

    await _bulk_upsert_sheet(db, session_id, user, req.sheet, ordered)

    # ── 重建并返回与 GET /preview 同形的响应 ──
    coord_out: dict = {}
    wb = await build_budget_workbook(db, session, coord_out=coord_out)
    snapshot = workbook_to_univer_snapshot(
        wb,
        workbook_id=f"quota-budget-{session_id}",
        name=f"{session.project_name or '预算表'}.xlsx",
    )
    return {
        "snapshot": snapshot,
        "editable": coord_out.get("editable") or {},
        "coord_map": coord_out.get("coord_map") or {},
        "applied": True,
        "generated_at": _to_iso(datetime.datetime.now(datetime.timezone.utc)),
    }
```

同文件顶部（模块级）补两个小常量与一个工厂函数：

```python
# 新行在 plan_row_op 里的临时 id —— 落库前没有真实主键，用它占位
_NEW_ROW_KEY = "__new__"


def _make_new_budget_entry(session_id: int, budget_type: str, fields: dict):
    """构造一个**未保存**的 BudgetEntry，供 _bulk_upsert_sheet 读取属性。

    只填参照库带出的字段；其余走模型默认值（数量为 0，用户随后在格子里填）。
    """
    from app.models import BudgetEntry

    return BudgetEntry(
        agent_session_id=session_id,
        budget_type=budget_type,
        quota_no=fields.get("quota_no", ""),
        quota_name=fields.get("quota_name", ""),
        unit=fields.get("unit", ""),
        quantity=0,
        skilled_days=fields.get("skilled_days", 0),
        unskilled_days=fields.get("unskilled_days", 0),
        machine_name="",
        machine_qty_per_unit=0,
        machine_unit_price=0,
    )
```

> `build_budget_workbook` / `workbook_to_univer_snapshot` / `_to_iso` / `BUDGET_TYPE_BY_SHEET` 的导入方式**照抄 `preview_budget` 与 `preview_save` 里的既有写法**（它们已在同文件被用到），不要重复 import。

- [ ] **Step 4: 运行确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows_api.py -q 2>&1 | tail -6
```
Expected: `7 passed`（**实测值**；开跑前该文件已有 5 条 + 本 Task 新增 2 条）

- [ ] **Step 5: 全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `209 passed`（**实测值**；开跑前实测基线 **207**）

- [ ] **Step 6: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/agent.py quota/backend/tests/test_preview_rows_api.py
git commit -m "feat(api): POST /preview/rows 插入定额行 (表三甲/三丙, 参照库自动带出)"
```

**落地记录**：

- **做了什么**：`agent.py` 新增模块级 `_NEW_ROW_KEY` / `_make_new_budget_entry`、`PreviewRowRequest`、`_quota_fields_or_400`、`@router.post("/sessions/{session_id}/preview/rows")`（`preview_row_op`，插在 `preview_budget` 之后）；`test_preview_rows_api.py` 追加 2 条用例（锚点之后插入并核对带出字段 / `after_record_id=None` 插到最前）。
- **实测计数**：Task 开跑前基线 **207**（用 `-k "not <本任务两条>"` 实测；计划正文的 200/202/205 均已作废）→ 单文件 **`7 passed`** / 全量 **`209 passed`**。新增 **2** 条。
- **偏差 1（必须改，否则功能必坏）**：草稿注释称"未保存实例不在 identity map 里，`expunge` 是 no-op，安全"。**实测 SQLAlchemy 2.0.49 的 `Session.expunge` 对不在本 session 的实例抛 `InvalidRequestError`**（只有非映射对象才抛 `UnmappedInstanceError`）⇒ 不守卫则"插入一行"必然 500。已给 `_detach` 加 `if r in db:` 并把注释改成真实语义。对既有调用方（`/preview/save` 传的全是持久对象）行为不变，且该函数由此变得幂等。
- **偏差 2（必须改）**：草稿用例的定额编号用 `TSY3-031`。`tests/conftest.py` 只按**测试进程**隔离一个临时 `DATA_DIR`，`quota_entries` 在**文件之间共享** ⇒ 与 `test_quota_search_by_no` 种下的同名行叠加，后者的 `[h.quota_no for h in hits] == ["TSY3-031"]` 断言凭空多一条（实测：全量 `1 failed, 208 passed`）。已把两条用例的编号改成全局唯一的 `TSY9-001` / `TSY9-002`，并在用例里写明"编号必须全局唯一"的原因。
- **偏差 3（必须改）**：草稿的锚点查询 `select(BudgetEntry).where(BudgetEntry.quota_no == "A")` 会 `MultipleResultsFound` —— `quota_no="A"` 在本文件内被 **2 条**既有用例使用（`_budget_entries_normalises` / `_empty_rows_clears`；跨文件还有别的用例也用 `A`），同一个临时库不隔离。已补 `agent_session_id == sess.id` 限定。
- **偏差 4**：测试复用文件既有的 `_seed_session(db, name)` helper（`test_preview_rows_api.py:18`），不按草稿手写 `AgentSession(...)`。
- **偏差 5（照办 Task 6 的硬约束）**：**未保留**草稿示例里的 `row.sort_order = item["sort_order"]` —— Task 6 之后 `_bulk_upsert_sheet` 按列表位置重写 `sort_order`，该赋值是 no-op；"顺序即落行"改由注释承载。
- **偏差 6（核实结果）**：`_NEW_ROW_KEY` **不在** `preview_rows.py`（Task 5 那一层的 `new_key` 是参数、默认 `None`），故按草稿在 `agent.py` 模块级定义，并在注释里说明"占位值是调用方的约定"。接口清单里"`_NEW_ROW_KEY` 由 Task 7 定义"与代码一致，无需改动清单。
- **偏差 7**：函数名沿用草稿的 `_make_new_budget_entry`，**未**采用接口清单里 `_make_new_row` 这个名字 —— 那是 Task 9 的改名项，本 Task 不做。
- **偏差 8（无实际偏差，仅记录）**：`BUDGET_TYPE_BY_SHEET` 与两个 workbook 相关符号都按**文件内既有写法**在函数内 import（`app.services.preview_edit` / `app.services.budget_workbook` / `app.services.xlsx_to_univer`），未新增模块级重复定义；`Optional` 是本文件首次使用，已在模块顶补 `from typing import Optional`。
- ⚠️ **`op` 没有白名单守卫 ⇒ `delete` / `move` 事实上已经可用**（**spec 审查用隔离探针实测**：`op="delete"` 返回成功、并**真的从库里删掉了行**）。
  **这不是执行者越界** —— 计划 Step 3 的骨架本身就没有 op 守卫，执行者是照抄并如实登记的。
  ⇒ **Task 8 的性质因此改变：不是"从零实现 delete/move"，而是"给已经生效的路径补测试 + 定契约"**（分段边界、跨段语义）。**在此之前 delete/move 没有任何测试保护。**
- 📌 **登记待办（本 Task 只登记 + 写明判据，不做数据层面的断言）**：
  - **`quota_no` 没有唯一约束**：`models/__init__.py` 的 `QuotaEntry.quota_no` 是
    `Column(String(32), index=True, nullable=False)` —— **index 不是 unique**，仓库里
    也没有建唯一索引的迁移。而多处**都假设它全局唯一**：`_quota_fields_or_400` 的
    `.limit(1)`、`app/scripts/import_quota_data.py`（`quota_no -> quota_id` 建 dict）、
    `app/scripts/generate_budget.py`。⇒ **若参照库里真有重复编号，"按编号插入"会
    静默带出错误的那一条**（取到哪行由查询顺序决定）。
    **判据**：在参照库上跑 `SELECT quota_no, COUNT(*) FROM quota_entries
    GROUP BY quota_no HAVING COUNT(*) > 1`，返回非空即命中。
  - **新行的成本列恒为 0**：`_make_new_budget_entry` 只带出
    `quota_no / quota_name / unit / skilled_days / unskilled_days`，`labor_cost /
    material_cost / machine_cost / instrument_cost / total_cost` 全走模型默认 0；而
    `app/services/budget_workbook.py` 对表三甲是"保留模板表头/占位行/H/I 公式"。
    **待确认（属已知限制的候选）**：新行填了数量后，成本列（H/I 及合计）会不会自更新？
    **判据**：对含新行的表三甲下载 xlsx，检查该行 H/I 是否为公式、且按数量求值后非 0。
- **未验证项**：
  - `表四主材` / `表四设备` / `集成工作量细表` 的 insert → 400 `insert_not_supported_yet`（spec 审查已实测通过）；但这三张表上的 **delete / move** 未测 —— 留 Task 9。
  - 经 FastAPI 路由层的端到端行为（HTTP 状态码、依赖注入、401/404 分支）：本 Task 用例直接调 `preview_row_op(...)`（与草稿一致），**未起 `TestClient`**。
  - `detail={"rejected": [...]}` 的 400 响应体形状只由代码确定，**无用例钉住**（`quota_not_found` / `missing_quota_no` / `unknown_sheet` / `insert_not_supported_yet` 四个拒绝路径均未测，属 Task 10 的拒绝路径范围）。
  - 📌 **Task 6 登记的跨 Task 待办仍未核销**：`budget_entries.bulk_upsert` 在**空载荷**下是否按 `budget_type` 过滤（"表三甲空保存"会不会连表三丙一起清）。本 Task 的调用恒为非空载荷 ⇒ 仍区分不出，**留给后续 Task 明确语义**。
  - 📌 **评审收口补记（Task 7 之后，非 Task 7 当时记录）**：上列"未起 `TestClient` / 400 形状无用例钉住"两条已被本节新增用例部分覆盖 ——`test_preview_rows_api.py` 现含一条 `httpx.ASGITransport(app=app)` + 真 JWT 的 HTTP 契约用例（200 信封键集 + `missing_quota_no` 400 且带 `sheet`），以及 `unknown_record` 的**端点** 400 映射（含"跨 sheet 锚点"变体，断言 DB 一字未动）。上列原文保留为 Task 7 当时的如实记录。

---

## Task 8: 端点扩展 —— `delete` / `move`

**Files:**
- Modify: `backend/app/api/agent.py`（`preview_row_op` 内的分支）
- Test: `backend/tests/test_preview_rows_api.py`（追加）

- [ ] **Step 1: 写失败测试**

在 `test_preview_rows_api.py` 末尾追加：

```python
def test_delete_row():
    asyncio.run(_delete_row())


async def _delete_row():
    from sqlalchemy import select
    from app.agent.models import AgentSession
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="删行", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no=q, quota_name=q, unit="项", quantity=1, sort_order=i)
            for i, q in enumerate(["A", "B", "C"], start=1)
        ])
        await db.commit()
        target = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.quota_no == "B")
        )).scalars().one()

        await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="delete", sheet="表三甲", record_id=target.id),
            user=type("U", (), {"id": 1})(), db=db,
        )
        rows = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
            .order_by(BudgetEntry.sort_order)
        )).scalars().all()
        assert [r.quota_no for r in rows] == ["A", "C"]
        assert [r.sort_order for r in rows] == [1, 2]


def test_move_up():
    asyncio.run(_move("up"))


def test_move_down():
    asyncio.run(_move("down"))


async def _move(direction):
    from sqlalchemy import select
    from app.agent.models import AgentSession
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name=f"移{direction}", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no=q, quota_name=q, unit="项", quantity=1, sort_order=i)
            for i, q in enumerate(["A", "B", "C"], start=1)
        ])
        await db.commit()
        # up → 移动 C；down → 移动 A
        target_no = "C" if direction == "up" else "A"
        target = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.quota_no == target_no)
        )).scalars().one()

        await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="move", sheet="表三甲",
                                  record_id=target.id, direction=direction),
            user=type("U", (), {"id": 1})(), db=db,
        )
        rows = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
            .order_by(BudgetEntry.sort_order)
        )).scalars().all()
        expected = ["A", "C", "B"] if direction == "up" else ["B", "A", "C"]
        assert [r.quota_no for r in rows] == expected
```

- [ ] **Step 2: 运行确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows_api.py -q 2>&1 | tail -8
```
Expected: FAIL —— delete/move 目前会走到 `insert_not_supported_yet` 之外的路径并因 `new_fields` 为空而报错；`plan_row_op` 实际能处理，但端点里 `budget_type` 与 `ordered` 的组装对 delete/move 需同样生效（若已生效则只有断言差异）

🔴 **上述 Expected 已被实测推翻**（执行时订正）：Task 7 的端点**没有 `op` 白名单守卫**，`plan_row_op` 本来就能处理 delete/move，端点原样放行并**真的落库** ⇒ **delete/move 的成功路径用例直接通过**（回归钉住，**不是 TDD 红灯**）。
**实测**（本 Task 新增 11 条用例后、改端点前）：`2 failed, 21 passed` —— 只有两条 `record_id is None` 的用例红，且失败原因是
`AssertionError: assert 'unknown_record' == 'missing_record_id'`（`plan_row_op._find_index(work, None)` 抛的是 `unknown_record`）。
⇒ **本 Task 唯一"先红后绿"的是 `missing_record_id` 那条**（delete / move 各一条），其余 delete/move 用例是**回归钉住**。

- [ ] **Step 3: 改端点 —— insert 专属校验只对 insert 做**

`backend/app/api/agent.py` 的 `preview_row_op` 内，把「新行字段」段落包成只在 insert 时执行（当前实现已经如此），并确认 `delete` / `move` 的 `req.record_id` 缺失时报 400：

在 `try: planned = plan_row_op(...)` **之前**插入：

```python
    if req.op in ("delete", "move") and req.record_id is None:
        raise HTTPException(400, detail={"rejected": [{"code": "missing_record_id"}]})
```

> `plan_row_op` 对 delete/move 天然只用到 `record_id` / `direction`，其余字段无关；`new_fields` 为空即可。

- [ ] **Step 4: 运行确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows_api.py -q 2>&1 | tail -6
```
Expected: `6 passed` —— 🔴 **已作废**。实测（Task 8 新增 11 条用例，开跑前本文件 12 条）：
改端点后**单文件 `23 passed`**。见文末「落地记录」。

- [ ] **Step 5: 全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `208 passed` —— 🔴 **已作废**。实测全量 **`225 passed`**（开跑前实测基线 **214**，本 Task 新增 **11** 条）。

- [ ] **Step 6: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/agent.py quota/backend/tests/test_preview_rows_api.py
git commit -m "feat(api): /preview/rows 支持删除行与上移下移"
```
> message 按实际改动订正为 `fix(api): /preview/rows 的 delete/move 缺 record_id 时返回 400 missing_record_id（+ 契约测试）`
> —— 因为 delete/move 的**成功路径本来就通**（见 Step 2 的订正），实际改动只有那一处 400 守卫 + 测试。

**落地记录**：

- **性质订正（最重要）**：本 Task **不是**"从零实现 delete/move"，而是"**给已经生效的路径补测试 + 定契约 + 补一处缺失的参数校验**"。Task 7 的端点没有 `op` 白名单守卫，`plan_row_op` 本来就能处理 delete/move 且端点会原样放行并真的落库 ⇒ 本 Task 的 delete/move 成功路径用例**直接通过**（回归钉住）。
- **实测**：新增 11 条用例后、改端点前 `**2 failed, 21 passed**`；改端点后 **单文件 `23 passed` / 全量 `225 passed`**（基线 214）。**唯一"先红后绿"**的是 `missing_record_id` 两条（delete / move 各一条）—— 改前落 `unknown_record`。
- **唯一的行为改动**：`agent.py` 的 `preview_row_op` 在 `plan_row_op` **之前**插入
  `if req.op in ("delete", "move") and req.record_id is None: raise HTTPException(400, detail={"rejected": [{"code": "missing_record_id"}]})`。
- **追加覆盖（计划原文之外）**：
  - **A｜表三丙**：`delete` / `move` 各覆盖一次 `sheet="表三丙"`（`budget_type="instrument"`），并断言同 session 的**表三甲段逐字段未动**（复用 `_budget_fingerprint` 按 `budget_type` 过滤）。Task 7「标题写两张表、只测一张」的教训未重犯。
  - **B｜钉住 DB 结果**：每条成功路径除 `quota_no` 顺序外，还断言 ①被删行**确实不在了**（总数 -1 且本 session 再无该 `quota_no`）、②相邻行 `quota_name` / `quantity` 原样（整表删光重插最易写坏）、③`sort_order` 序列连续 —— 并**在注释里写明 ③ 是恒真的**（Task 6 起 `_bulk_upsert_sheet` 硬写 `i + 1`），判别力由 ① ② 承担。**未**断言"原 `record_id` 查不到"：整表删光重插后**主键不可依赖**（隔离库上实测 delete 场景**可能复用**被删行的 id）⇒ 该断言可能**误报**（注释已写明）。
  - **C｜拒绝路径 + DB 未变**：`delete`/`move` 缺 `record_id` → 400 `missing_record_id`；`record_id` 不存在 → 400 `unknown_record`；`direction="sideways"` → 400 `bad_direction`；**每条都用 `_budget_fingerprint` 断言 DB 一字未动**。
    边界：`move up` on 首行 / `move down` on 末行 = **no-op，不是 400**（`plan_row_op` 的 move 分支对越界下标显式不打乱，注释「边界：原地不动，不算错误」）—— 这是**有意契约**，已钉住。⚠️ 但端点**仍会**整表重写，故该用例只能断言"顺序与字段未变"，**不能**断言 DB 一字未动（`_budget_fingerprint` 含 `id`）。
    **主键不可依赖**：隔离库上曾观察到 delete **复用**被删行的 id（`[(1,A),(2,B),(3,C)]` → `[(1,A),(2,C)]`），move 场景则**保持不变** —— 但该现象**依赖 rowid 上界，在共享 `DATA_DIR` 的测试里未必逐位复现**（测试注释已加同样的 hedge）。⇒ 既不能断言"原 `record_id` 查不到"，也不能断言"DB 一字未动"。**注意不要写成"主键必变"**（曾被审查证伪）。
- **D｜跨段 `move` 的契约（只调查+记录，未改行为）**：
  1. `plan_row_op` 里 `segment_field` **只参与 `insert`**（`preview_rows.py:96-108`）；`delete` 与 `move` 的分支**完全不读它**（`:114-128`）。
  2. **在分段表（表四主材）上 `move` 跨段边界时，当前行为是「把行换到另一段」** —— 不是 no-op、也不报错。`move` 只按下标 `work[i] ↔ work[j]` 交换，`supply_type` 跟着行一起走，于是段的**连续性被破坏**。
     实测（纯函数探针，无 DB）：`[1甲,2甲,3乙,4乙]` 上 `move up id=3`（乙段首行）→ `[1甲,3乙,2甲,4乙]`；`move down id=2`（甲段末行）→ 同样得到 `[1甲,3乙,2甲,4乙]`。`delete id=2` → `[1甲,3乙,4乙]`（delete 无此问题：删的就是用户指的那行，其余行字段不动）。`insert`（带 `segment_field`）→ 正确落在同段内。
  3. **判据（Task 9 用，最小可复现）**：
     ```python
     from app.services.preview_rows import plan_row_op
     rows = [dict(id=1, sort_order=1, supply_type='甲供材料'),
             dict(id=2, sort_order=2, supply_type='甲供材料'),
             dict(id=3, sort_order=3, supply_type='乙供材料'),
             dict(id=4, sort_order=4, supply_type='乙供材料')]
     out = plan_row_op(rows, dict(op='move', record_id=3, direction='up'))
     assert [(r['id'], r['supply_type']) for r in out] == \
         [(1, '甲供材料'), (3, '乙供材料'), (2, '甲供材料'), (4, '乙供材料')]  # ← 段被跨越
     ```
     若 Task 9 决定"`move` 也不得跨段"，则该断言应改为"**no-op**"（`[(1,甲),(2,甲),(3,乙),(4,乙)]`）或"抛 `RowOpError`"，届时此断言即为判别断言。
     **本 Task 不改 `plan_row_op` 的分段行为** —— 这是 Task 9 的决策。
     **⚠️ 可达性订正（I1，本次审查实测）**：这**不是**纯函数层的纸面现象 —— 该行为**经
     `/preview/rows` 可达**：实测 `sheet=表四主材, op=move, direction=up` 返回
     **`applied=True`** 且行序被打散（`m1甲, m3乙, m2甲, m4乙`）并真的落库。把它写成
     "纯函数层的契约" 会让人低估紧迫度，**按端点级缺陷对待**（决策仍在 Task 9）。
     纯函数层 characterization 用例：`tests/test_preview_rows.py::test_move_across_segment_boundary_swaps_rows`。
- **未验证项**：跨段 `move` 的**端到端**（经 `/preview/rows` + `_bulk_upsert_sheet` 落库后表四主材的分段是否仍被工作簿渲染视为分段）**未测** —— 按任务要求只做纯函数层调查。`表四设备` / `集成工作量细表` 上的 delete/move 仍未测（计划原文也把它们留在 Task 9）。
- **C1（Critical，代码质量审查新发现，已修）｜空载荷 bulk-upsert 漏 `budget_type` 过滤 ⇒ 跨段静默数据丢失**：
  - **事实**：`budget_entries.py` 的 `bulk_upsert` 原有**两条**删除路径。非空载荷先取
    `entries[0].budget_type` 再按 `(session_id, budget_type)` 删；**空载荷那条只按 `session_id` 删**
    ⇒ 把同一 session 的**另一段**一起删光（表三甲 `construction` / 表三丙 `instrument` **共用**
    `budget_entries` 一张表）。
  - **可达路径**：`POST /preview/rows` 的 `delete` 删掉某段**最后一行** ⇒ `_bulk_upsert_sheet` 的载荷
    变成空列表 ⇒ 走进该分支；对称方向同样成立。修前实测（判禁用例）：`assert [] == ['instrument']`。
    这与本文件 `test_delete_row` 的 `assert len(rows) == len(before) - 1`（"delete 后总数没有 -1"）
    **直接矛盾** —— 那条断言当时没红，是因为它的 session 只有一个段，掩盖了这个缺陷。
  - **修法**：`BulkUpsertRequest` 增加可选 `budget_type`；两条删除路径**统一成一条**（非空载荷仍取
    `entries[0].budget_type`，空载荷取 `req.budget_type`；两者皆无 ⇒ 400 `missing_budget_type`，
    **不猜**）。`agent.py` 的 `_bulk_upsert_sheet` 在表三甲/三丙分支显式带 `budget_type=`；
    前端 `EditableBudgetTable.handleSave` 的请求体顶层补 `budget_type`（同一空载荷的"把本段行全删光
    再保存"路径，**仅静态改动、本仓库无前端测试**）。
    **对既有调用方的影响**：非空载荷行为**完全不变**（仍取 `entries[0].budget_type`）；只有"空载荷"
    从"静默删两段"变成"按指定段删 / 缺参数时 400"。**改前**除 `_bulk_upsert_sheet` 外没有调用方会传空载荷
    而期待成功（本次新增的 `test_empty_bulk_upsert_without_budget_type_400_...` 是**直传空载荷**的用例，
    但它期望的就是 400）。
  - **回归用例**：`tests/test_preview_rows_api.py` 的
    `test_delete_last_row_of_a_segment_keeps_other_segment`、
    `test_delete_last_row_of_other_segment_keeps_first`（各段唯一一行，删一段后断言**剩下的是哪一段**，
    不只断言总数）、`test_empty_bulk_upsert_without_budget_type_400_and_db_untouched`（400 +
    `_budget_fingerprint` 断言 DB 一字未动）。
  - **另外三个 bulk-upsert 端点核查结论（逐个）**：
    | 端点 | 空载荷分支是否存在/分段 | 结论 |
    |---|---|---|
    | `budget_materials.bulk_upsert_materials` | 无独立空载荷分支（单条删除路径，恒按 session 删全表）；表四主材的 `supply_type` 分段**在同一张 sheet 内** | **不适用**：该表与 sheet 一一对应，"整表覆盖"就是该表全部，无"一张表被两张 sheet 分段共用"的情形 |
    | `budget_equipment.bulk_upsert_equipment` | 同上（`equipment_category` 只是行内分组，不构成跨 sheet 分段） | **不适用**（理由同上） |
    | `integration_workload.bulk_upsert_workload` | 同上；唯一额外调用方 `_materialize_workload_prefill` 有 `not rows_by_sheet["集成工作量细表"]` 守卫（表为空时才走） | **不适用**（理由同上） |
    三者若将来出现"另一张 sheet 复用同一张表"的设计，即会把 C1 的缺陷原样复制过去 —— 届时按同一思路
    （显式分段字段 + 缺参数 400）修。
- **I3｜错误 code 清单（本次补齐；区分「端点级」与「纯函数层」两栏）**：

  | 层 | code | 出处 | 触发条件 |
  |---|---|---|---|
  | 端点级 | `unknown_sheet` | `agent.py::preview_row_op` | `req.sheet` 不在五张表内（带 `sheet`） |
  | 端点级 | `missing_quota_no` | 同上 | 表三甲/三丙 `insert` 缺 `quota_no`（带 `sheet`） |
  | 端点级 | `insert_not_supported_yet` | `_resolve_new_fields` 末尾 / `_make_new_row` 末尾（`agent.py`） | **防御性分支，现不可达**（五张表全部支持 `insert`；`unknown_sheet` 守卫已挡掉其它值）。**Task 10 起保留不删**：将来新增一张表却漏配分支时，它仍是一处显式 400（而非静默落空行） |
  | 端点级 | `quota_not_found` | `agent.py::_quota_fields_or_400` | `quota_no` 在参照库查不到（带 `quota_no`） |
  | 端点级 | `missing_record_id` | `preview_row_op` | `delete`/`move` 缺 `record_id`（带 `sheet`，**Task 8 补**） |
  | 端点级 | `missing_budget_type` | `budget_entries.py::bulk_upsert` | 空载荷且未指定 `budget_type`（**Task 8 新增**，见 C1） |
  | 端点级 | `missing_supply_type` | `agent.py::preview_row_op` | 表四主材 `insert` 缺 `supply_type`（带 `sheet`，**Task 9 新增**） |
  | 端点级 | `unknown_category` | 同上 | 表四设备 `insert` 的锚点行无大类、无法继承（带 `sheet` + `detail`，**Task 9 新增**） |
  | 端点级 | `missing_work_item` | `agent.py::_resolve_new_fields` | 集成工作量细表 `insert` 缺 `work_item`（带 `sheet`，**Task 10 新增**） |
  | 端点级 | `workload_unresolved` | `agent.py::_resolve_workload_or_400` | 细表 `insert` 的 `work_item` + `attr` 解析不出单位工日（含多命中无法消歧）（带 `work_item`，**Task 10 新增**） |
  | 纯函数层（`RowOpError.code`，由端点透传为 400 `rejected[0].code`） | `unknown_record` | `preview_rows.py` **＋ 端点直抛**：`preview_row_op` 里表四设备取锚点失败也 raise 同一个 code（`agent.py`） | `delete`/`move` 的 `record_id`、`insert` 的 `after_record_id` 不存在 |
  | 纯函数层 | `bad_direction` | 同上 | `direction` 不是 `up`/`down` |
  | 纯函数层 | `bad_op` | 同上 | `op` 不是 `insert`/`delete`/`move` |
  | 纯函数层 | `missing_segment` | 同上 | 分段表操作未提供 `segment_field`（或行内无该字段） |

  > **分类口径（Task 9 审查 M-2 订正）**：上表按 **code 的归属层** 分栏，而**有 code 跨层**。**订正后一律按 code（去重）计**：
  > **端点级 11 个**（Task 10 由 9 增至 11）—— `agent.py` **10** 个：`unknown_sheet` / `missing_quota_no` / `insert_not_supported_yet` / `quota_not_found` / `missing_record_id` / `missing_supply_type` / `unknown_category` / **`missing_work_item`** / **`workload_unresolved`**（后两个 **Task 10 新增**）/ `unknown_record`（表四设备取锚点失败时由**端点直抛**）；另 1 个在 `budget_entries.py`：`missing_budget_type`。
  > **纯函数层 4 个** —— `unknown_record` / `bad_direction` / `bad_op` / `missing_segment`。
  > **按 code 去重共 14 个**（Task 10 由 12 增至 14；`unknown_record` 两端都有 raise 点）。
  > ⚠️ **不要把 9 + 4 当成"raise 站点数"** —— 同一 code 在同一文件里也可能有多处 raise（例如 `insert_not_supported_yet` 在 `agent.py` 的端点与工厂各有一处）。**站点数 ≠ code 数**，本文档一律按 code 计。

- **M4｜待办（本次不做，登记以免遗忘）：`asyncio.run` 样板收敛**。`tests/test_preview_rows_api.py`
  里 23 对 `def test_x(): asyncio.run(_x())` 是纯机械样板（`pytest.ini` 已设 `asyncio_mode = auto`，
  `tests/test_mailer.py` 就是裸 `async def test_`）。**做法**：删掉同步壳、把 `_x` 原地改名为
  `async def test_x`（docstring 与断言原文照搬），预计减 ~250-300 行；**落地前先跑一次全量**
  确认没有事件循环相关的新红。**本次不动**（纯重构、面大、与 C1 无关）。
  > **时机决定（控制器，Task 9 三轮审查后）**：两轮审查给的建议相反 —— 一轮说"**Task 10 开跑前**做，免得写完再迁"，另一轮说"**优先级最低，放到 Task 10 落地、全量回归稳定后再做**"。
  > **采纳后者**：大范围纯重构紧挨着功能任务会让 Task 10 的 diff 叠在重构之上、难以复核；而 Task 10 新增的用例数有限，事后再迁的返工很小。
  > ⇒ **顺序：Task 10 先落地 → 全量回归稳定 → 再单独做 M4（纯重构、单独一笔、验收 `236 → 236 passed` 且用例数不减）**。
- **本次（C1 批次）实测计数**：`tests/test_preview_rows_api.py` **26 passed**（C1 前基线 23）、
  `tests/test_preview_rows.py` **21 passed**（基线 20）、全量 **229 passed**（基线 225）。

---

## Task 9: 端点扩展 —— 表四主材 / 表四设备 / 集成工作量细表

**Files:**
- Modify: `backend/app/api/agent.py`（`preview_row_op` 的新行字段分支 + 工厂函数）
- Test: `backend/tests/test_preview_rows_api.py`（追加）

- [ ] **Step 1: 先确认真实字段名**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && \
  grep -n "class IntegrationWorkBulkItem\|base_days\|attr_new\|attr_reloc" app/api/integration_workload.py | head -20 && \
  grep -n "def resolve_workload\|async def resolve" app/api/integration_workload.py
```
把 `GET /resolve` 的**确切签名与返回字段**抄下来 —— 集成细表的"自动带出"要复用它，**不要另写一套解析**。

- [ ] **Step 2: 写失败测试**

在 `test_preview_rows_api.py` 末尾追加：

```python
def test_insert_material_row_honours_supply_type():
    """锚点在甲供段、选乙供 → 落到乙供段末尾（spec §7.1）。"""
    asyncio.run(_insert_material_cross_segment())


async def _insert_material_cross_segment():
    from sqlalchemy import select
    from app.agent.models import AgentSession
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetMaterialEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="主材", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        db.add_all([
            BudgetMaterialEntry(agent_session_id=sess.id, material_name="甲1",
                                material_spec="", unit="条", supply_type="甲供材料",
                                material_category="光缆", sort_order=1),
            BudgetMaterialEntry(agent_session_id=sess.id, material_name="甲2",
                                material_spec="", unit="条", supply_type="甲供材料",
                                material_category="光缆", sort_order=2),
            BudgetMaterialEntry(agent_session_id=sess.id, material_name="乙1",
                                material_spec="", unit="条", supply_type="乙供材料",
                                material_category="电缆", sort_order=3),
        ])
        await db.commit()
        anchor = (await db.execute(
            select(BudgetMaterialEntry).where(BudgetMaterialEntry.material_name == "甲1")
        )).scalars().one()

        await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="表四主材",
                                  after_record_id=anchor.id,
                                  supply_type="乙供材料"),
            user=type("U", (), {"id": 1})(), db=db,
        )
        rows = (await db.execute(
            select(BudgetMaterialEntry)
            .where(BudgetMaterialEntry.agent_session_id == sess.id)
            .order_by(BudgetMaterialEntry.sort_order)
        )).scalars().all()
        assert [r.material_name for r in rows] == ["甲1", "甲2", "乙1", ""]


def test_insert_equipment_inherits_anchor_category():
    asyncio.run(_insert_equipment_inherits())


async def _insert_equipment_inherits():
    from sqlalchemy import select
    from app.agent.models import AgentSession
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEquipmentEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="设备", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        db.add_all([
            BudgetEquipmentEntry(agent_session_id=sess.id, equipment_name="二1",
                                 equipment_spec="", unit="台", equipment_category="二",
                                 needs_installation=True, sort_order=1),
            BudgetEquipmentEntry(agent_session_id=sess.id, equipment_name="三1",
                                 equipment_spec="", unit="台", equipment_category="三",
                                 needs_installation=True, sort_order=2),
        ])
        await db.commit()
        anchor = (await db.execute(
            select(BudgetEquipmentEntry)
            .where(BudgetEquipmentEntry.equipment_name == "二1")
        )).scalars().one()

        await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="表四设备",
                                  after_record_id=anchor.id),
            user=type("U", (), {"id": 1})(), db=db,
        )
        rows = (await db.execute(
            select(BudgetEquipmentEntry)
            .where(BudgetEquipmentEntry.agent_session_id == sess.id)
            .order_by(BudgetEquipmentEntry.sort_order)
        )).scalars().all()
        assert [r.equipment_name for r in rows] == ["二1", "", "三1"]
        assert rows[1].equipment_category == "二", "新行必须继承锚点行的大类"


def test_insert_equipment_without_category_anchor_is_400():
    asyncio.run(_insert_equipment_400())


async def _insert_equipment_400():
    from sqlalchemy import select
    from fastapi import HTTPException
    from app.agent.models import AgentSession
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEquipmentEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="无大类", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        db.add(BudgetEquipmentEntry(agent_session_id=sess.id, equipment_name="裸行",
                                    equipment_spec="", unit="台",
                                    equipment_category="", needs_installation=True,
                                    sort_order=1))
        await db.commit()
        anchor = (await db.execute(
            select(BudgetEquipmentEntry)
        )).scalars().one()

        try:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="insert", sheet="表四设备",
                                      after_record_id=anchor.id),
                user=type("U", (), {"id": 1})(), db=db,
            )
            raise AssertionError("应抛 400")
        except HTTPException as e:
            assert e.status_code == 400
```

- [ ] **Step 3: 运行确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows_api.py -q 2>&1 | tail -8
```
Expected: FAIL —— 三张表目前都走到 `insert_not_supported_yet`
实测（Task 9 落地）：**`3 failed, 26 deselected`**，三条均因 `insert_not_supported_yet` —— 与预期一致（真红）。

- [ ] **Step 4: 实现三张表的 insert 分支**

`backend/app/api/agent.py` 的 `preview_row_op` 内，把 `new_fields` 段落扩成：

```python
    new_fields: dict = {}
    if req.op == "insert":
        if req.sheet in ("表三甲", "表三丙"):
            if not req.quota_no:
                raise HTTPException(400, detail={"rejected": [
                    {"code": "missing_quota_no"}]})
            new_fields = await _quota_fields_or_400(db, req.quota_no)

        elif req.sheet == "表四主材":
            if not req.supply_type:
                raise HTTPException(400, detail={"rejected": [
                    {"code": "missing_supply_type"}]})
            new_fields = {
                "material_name": "", "material_spec": "", "unit": "",
                "supply_type": req.supply_type,
                # 与编辑器新建行一致的默认值（EditableMaterialTable 的默认分类）
                "material_category": "其他", "remark": "",
            }

        elif req.sheet == "表四设备":
            # 继承锚点行的大类；锚点无大类 → 400（spec §7.2，不猜）
            anchor = grouped[req.sheet].get(req.after_record_id) \
                if req.after_record_id is not None else None
            if anchor is None and req.after_record_id is not None:
                raise HTTPException(400, detail={"rejected": [
                    {"code": "unknown_record"}]})
            cat = (getattr(anchor, "equipment_category", "") or "") if anchor else ""
            if not cat:
                raise HTTPException(400, detail={"rejected": [
                    {"code": "unknown_category",
                     "detail": "锚点行没有大类，无法继承"}]})
            new_fields = {
                "equipment_name": "", "equipment_spec": "", "unit": "",
                "material_code": "", "needs_installation": True,
                "category_group": getattr(anchor, "category_group", "") or "",
                "equipment_category": cat, "remark": "",
            }

        else:
            raise HTTPException(400, detail={"rejected": [
                {"code": "insert_not_supported_yet", "sheet": req.sheet}]})
```

> 集成工作量细表的 insert **本任务先不做**，留给 Task 10 —— 它需要先复用它自己的 `/resolve` 解析"单位工日"，与前三张表的机制不同，单独一步更清楚。

- [ ] **Step 5: 扩展工厂函数**

把 `_make_new_budget_entry` 泛化为按 sheet 分派：

```python
def _make_new_row(session_id: int, sheet: str, fields: dict):
    """按 sheet 构造**未保存**的 ORM 实例，供 _bulk_upsert_sheet 读取属性。

    为什么必须是 ORM 实例而不是 SimpleNamespace：_bulk_upsert_sheet 会
    _detach(rows) → db.expunge(r)，而 expunge 只接受**映射实例**（非映射对象抛
    UnmappedInstanceError）；对"未落库 / 不在本 session"的实例则抛
    InvalidRequestError —— **不是 no-op**，由 _detach 里的 `if r in db` 守卫挡掉。
    ⚠️ 本段初稿曾写"未保存实例……expunge 是 no-op，安全"——已被 Task 7 审查实测证伪；
    落地代码（`agent.py::_make_new_row`）已按上面的正确口径写。
    """
    from app.models import (
        BudgetEntry, BudgetEquipmentEntry, BudgetMaterialEntry,
    )

    if sheet in ("表三甲", "表三丙"):
        return BudgetEntry(
            agent_session_id=session_id,
            budget_type=BUDGET_TYPE_BY_SHEET[sheet],
            quota_no=fields.get("quota_no", ""),
            quota_name=fields.get("quota_name", ""),
            unit=fields.get("unit", ""),
            quantity=0,
            skilled_days=fields.get("skilled_days", 0),
            unskilled_days=fields.get("unskilled_days", 0),
            machine_name="", machine_qty_per_unit=0, machine_unit_price=0,
        )
    if sheet == "表四主材":
        return BudgetMaterialEntry(
            agent_session_id=session_id,
            material_name=fields.get("material_name", ""),
            material_spec=fields.get("material_spec", ""),
            unit=fields.get("unit", ""),
            quantity=0, unit_price=0,
            supply_type=fields.get("supply_type", "甲供材料"),
            material_category=fields.get("material_category", "其他"),
            remark=fields.get("remark", ""),
        )
    if sheet == "表四设备":
        return BudgetEquipmentEntry(
            agent_session_id=session_id,
            equipment_name=fields.get("equipment_name", ""),
            equipment_spec=fields.get("equipment_spec", ""),
            unit=fields.get("unit", ""),
            quantity=0, unit_price=0,
            material_code=fields.get("material_code", ""),
            needs_installation=fields.get("needs_installation", True),
            category_group=fields.get("category_group", ""),
            equipment_category=fields.get("equipment_category", ""),
            remark=fields.get("remark", ""),
        )
    raise HTTPException(400, detail={"rejected": [
        {"code": "insert_not_supported_yet", "sheet": sheet}]})
```

并把端点里 `row = _make_new_budget_entry(session_id, budget_type, new_fields)` 改为：

```python
            row = _make_new_row(session_id, req.sheet, new_fields)
```

（`budget_type` 变量随之不再需要，删掉那一行。）

- [ ] **Step 6: 运行确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows_api.py -q 2>&1 | tail -6
```
Expected: `29 passed`（🔴 计划原写 `9 passed`，已过期 —— 本 Task 开跑前该文件实测基线 **26**，新增 3 条 ⇒ 29）

- [ ] **Step 7: 全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `233 passed`（🔴 计划原写 `211 passed`，已过期 —— 基线 **229**，本 Task 净新增 4 条：表四主材/设备 insert 3 条 + 纯函数层同段正控 1 条）

- [ ] **Step 8: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/agent.py quota/backend/tests/test_preview_rows_api.py
git commit -m "feat(api): /preview/rows 支持表四主材(分段)与表四设备(继承大类)"
```

**落地记录（Task 9）**：

- **实际改动文件（多于计划）**：除 `agent.py` / `test_preview_rows_api.py` 外，还改了
  `app/services/preview_rows.py`（跨段 `move` 契约）与 `tests/test_preview_rows.py`（characterization
  用例改写 + 同段正控）。两笔提交：代码/测试一笔（`feat`），本计划文档一笔（`docs`）。
- **Step 3 真红（实测）**：把 `agent.py` 用 `git stash` 退回改前、只跑三条新用例 →
  `3 failed, 26 deselected`，三条均因 `insert_not_supported_yet`（真红，非"恒绿"）。
- **三张表 insert 实现摘要**：
  - **表四主材**：缺 `req.supply_type` → 400 `missing_supply_type`；否则
    `new_fields = {material_name:"", material_spec:"", unit:"", supply_type:req.supply_type,
    material_category:"其他", remark:""}`，由 `plan_row_op` 的 `segment_field="supply_type"`
    落到**目标段末尾**。
  - **表四设备**：用锚点行（`grouped[sheet].get(after_record_id)`）**继承** `equipment_category`
    与 `category_group`；`after_record_id` 给了但查不到 → 400 `unknown_record`；锚点无大类
    → 400 `unknown_category`（spec §7.2，不猜）。新行其余字段走空/默认。
  - **其它 sheet（含集成工作量细表）** → 400 `insert_not_supported_yet`。细表 insert 留 Task 10。
  - 工厂函数 `_make_new_budget_entry(session_id, budget_type, fields)` 泛化为
    `_make_new_row(session_id, sheet, fields)`，按 sheet 分派到三张模型；端点里
    `budget_type` 局部变量与 `from app.services.preview_edit import BUDGET_TYPE_BY_SHEET` 一并删除
    （改由 `_make_new_row` 内部按需导入）。
- **与草稿的偏差清单**：
  1. **草稿 docstring 的错误断言已改**：草稿写"未保存实例不在 identity map 里，expunge 是
     no-op，安全"——**已证伪**（SQLAlchemy 2.0 的 `Session.expunge` 对**不在本 session 的实例**
     抛 `InvalidRequestError`，不是 no-op；只有非映射对象才抛 `UnmappedInstanceError`）。
     `_make_new_row` 的 docstring 改为 `_detach` 的口径：**必须是映射实例，且未落库实例靠
     `_detach` 里的 `if r in db` 守卫挡掉**。
  2. **`missing_supply_type` / `unknown_category` 的 rejected 项都带 `sheet`**（草稿只给了
     `unknown_category` 带 `detail`）；与 Task 8 落地记录 I2（端点级拒绝一律带 `sheet`）一致。
  3. **测试种子改用既有 `_seed_session(db, name)`**（草稿手写的 `AgentSession(...)` 不采用）。
  4. **业务键取全局唯一**（`MAT-甲1` / `MAT-甲2` / `MAT-乙1` / `EQ-二1` / `EQ-三1` / `EQ-裸行`），
     且**按业务键查行一律带 `agent_session_id` 限定**（本文件模块 docstring 的硬约定；
     草稿的 `where(material_name == "甲1")` 未限定）。
  5. 断言在草稿的"顺序"之外，补了"新行为空/分段取自请求、既有行一字未动"（判别力更强）。
  6. 新增 400 用例断言**拒绝路径不写库**（DB 只有种子一行）。
- **跨段 `move` 契约（Task 8 遗留，本 Task 决策并实现）**：
  - **决策**：分段表（`segment_field` 非 None）上，若交换对象的**相邻行与本行不同段**，
    则 `move` **原地不动**（no-op、不报错）。
  - **理由**：与 `plan_row_op` 既有的两条约定一致 —— ① `insert` 只在同段内按锚点定位
    （跨段落到段末尾）；② move 越界下标本就是"边界：原地不动，不算错误"。且"上移/下移"的
    语义是**段内调序**，跨段换位会**静默改变该行的业务归属**（甲供↔乙供），违反
    `preview_rows.py` 自己写下的不变量"位置只在同段内有意义"。
  - **实现**：`plan_row_op` 的 move 分支加**一个守卫**（`same_segment = segment_field is None
    or work[i].get(segment_field) == work[j].get(segment_field)`，仅 `same_segment` 时才交换），
    并把该语义写进 `segment_field` 的 docstring。`segment_field is None`（表三甲/三丙）行为
    **完全不变**；`delete` 分支**未改**。改动 ~10 行、逻辑净增 ~5 行。
  - **characterization 用例**：`tests/test_preview_rows.py::test_move_across_segment_boundary_swaps_rows`
    → 改名 **`..._is_noop`**，断言改为原地不动（`[(1,甲),(2,甲),(3,乙),(4,乙)]`），docstring
    写明"这是 Task 9 定的契约：跨段 move = 原地不动；改前是换段"。
  - **新增正控（计划外，理由）**：`test_move_within_segment_still_swaps` —— 守住"新 no-op 守卫
    不吞掉同段调序"。否则把守卫写坏成"分段表一律 no-op"也会让跨段用例通过（现有
    `test_move_up/down` 用的是 `segment_field=None`，覆盖不到分段表同段路径）。
  - **`SEGMENT_FIELD_BY_SHEET` 现状**：`{"表四主材": "supply_type"}` —— **只有**表四主材。
    表四设备**未**加 `equipment_category` 分段（见下）。这是有意的最小面。
- **表四设备跨大类 `move` 的调查结论（只调查，未改代码）**：**渲染不会错乱**。
  - **依据**：`write_table_4_equipment_v2` 先按大类分组、再按**固定顺序 一→二→三→四→五** 写
    （`app/scripts/generate_budget.py:2449-2453` 建 `grouped`，`:2476` 起按 `grouped` 顺序；
    非"一"类在 `:2565-2566` 用 `TABLE4_EQUIPMENT_ROWS.get(cat)` 按**该类内下标** `i` 落行）。
    ⇒ 渲染顺序是"大类优先"，**DB 里跨大类交错只影响同大类内部的相对顺序**，不会把大类段落打散。
  - **推论**：跨大类 `move`（如把大类一的行移到大类二行之间）在 DB 上确实换了位置、`sort_order`
    也重排了，但因 writer 按大类重排，**渲染结果与移动前完全一致 —— 是一次"视觉 no-op"**。
    故**不构成待办**（无需给表四设备加 `segment_field` 来保证渲染正确）。
  - **可选后续（非必须、本 Task 不做）**：若希望"跨大类 move 在 DB 层也保持 no-op"（避免无谓的
    `sort_order` churn），可给表四设备也声明 `segment_field="equipment_category"` —— 但那是
    UX/一致性取舍，不是渲染正确性问题。
- **实测计数**（本 Task 开跑前基线：单文件 26 / 21、全量 229）：
  `tests/test_preview_rows_api.py` **29 passed**（+3）、`tests/test_preview_rows.py` **22 passed**
  （+1）、全量 **233 passed**（+4）。
- **未验证项**：① 跨段 `move` 的**端到端**（经 `/preview/rows` + `_bulk_upsert_sheet` 落库后
  表四主材分段与工作簿渲染），仍未加端点级用例 —— 按任务要求只把 characterization 用例
  从纯函数层改写；② 表四设备跨大类 `move` 的渲染结论是**读码 + 推演**，未跑真实工作簿快照比对；
  ③ 前端（Univer 表格）对 400 `missing_supply_type` / `unknown_category` 的展示未验（本仓库无前端测试）。

**Task 9 的 spec 审查补记（控制器落地）**：
- **F2｜⚠️ 已知产品限制（已钉住当前行为）**：表四设备 `after_record_id=None`（"插到最前"）→ **400 `unknown_category`**（无锚点 ⇒ 无大类可继承）。
  **代价：表四设备目前无法插到整表最前**，即使表里已有带大类的行。
  **不对称**：表四主材的 `after_record_id=None` 是**合法**的（落到该 `supply_type` 段末尾）。
  已由 `test_insert_equipment_at_head_without_anchor_is_400` 钉住；若将来改为"无锚点时继承首行大类"，该用例应当变红。
  **是否改属产品决策，本计划未做。**
- **F3｜补测**：`missing_supply_type` 此前**无用例覆盖**，已补 `test_insert_material_without_supply_type_400_and_db_untouched`（含 DB 一字未动断言）。
- **F1/F4/F5｜已订正**：I3 code 清单补入 `missing_supply_type` / `unknown_category`（端点级 6 → **8**）并修正 `insert_not_supported_yet` 的过期描述；计数表笔误（"三甲/三丙 insert 3 条" → **表四主材/设备**）已改；**计划里两处草稿（Task 7 Step 3 / Task 9 Step 5）残留的"expunge 是 no-op，安全"已改为正确口径**并标注曾被证伪。

---

## Task 10: 集成工作量细表 insert + 拒绝路径与 DB 不变性

**Files:**
- Modify: `backend/app/api/agent.py`
- Test: `backend/tests/test_preview_rows_api.py`（追加）

- [ ] **Step 1: 写失败测试**

在 `test_preview_rows_api.py` 末尾追加：

```python
def test_insert_workload_row_resolves_unit_days():
    asyncio.run(_insert_workload_resolves())


async def _insert_workload_resolves():
    from sqlalchemy import select
    from app.agent.models import AgentSession
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import IntegrationWorkQuota, IntegrationWorkloadEntry

    await init_db()
    async with async_session() as db:
        # 造一条可解析的集成定额（字段名以 integration_work_quota 模型为准）
        db.add(IntegrationWorkQuota(
            stage="实施", category="硬件", item_name="交换机集成",
            grade="", unit="台", work_item="调测交换机",
            base_days=2.5, attr_new=1.0, attr_reloc=0.5,
            attr_expand=None, attr_online=None, rule_notes="", source_doc="",
        ))
        sess = AgentSession(user_id=1, project_name="细表", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        db.add(IntegrationWorkloadEntry(
            agent_session_id=sess.id, sort_order=1, device_name="设备1",
            work_item="已有项", attr="新增", unit="台", quantity=1, unit_days=1.0))
        await db.commit()
        anchor = (await db.execute(
            select(IntegrationWorkloadEntry)
        )).scalars().one()

        await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="集成工作量细表",
                                  after_record_id=anchor.id,
                                  work_item="调测交换机", attr="新增"),
            user=type("U", (), {"id": 1})(), db=db,
        )
        rows = (await db.execute(
            select(IntegrationWorkloadEntry)
            .where(IntegrationWorkloadEntry.agent_session_id == sess.id)
            .order_by(IntegrationWorkloadEntry.sort_order)
        )).scalars().all()
        assert len(rows) == 2
        assert rows[1].work_item == "调测交换机"
        assert rows[1].attr == "新增"
        assert rows[1].unit_days == 2.5, "单位工日应由参照库解析带出"


def test_unknown_record_is_400_and_db_unchanged():
    asyncio.run(_unknown_record_400())


async def _unknown_record_400():
    from sqlalchemy import select
    from fastapi import HTTPException
    from app.agent.models import AgentSession
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="拒绝", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        db.add(BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                           quota_no="A", quota_name="甲", unit="项",
                           quantity=1, sort_order=1))
        await db.commit()

        before = [(r.id, r.quota_no, r.sort_order) for r in (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
        )).scalars().all()]

        try:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="delete", sheet="表三甲", record_id=999999),
                user=type("U", (), {"id": 1})(), db=db,
            )
            raise AssertionError("应抛 400")
        except HTTPException as e:
            assert e.status_code == 400
            assert e.detail["rejected"][0]["code"] == "unknown_record"

        after = [(r.id, r.quota_no, r.sort_order) for r in (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
        )).scalars().all()]
        assert after == before, "拒绝路径绝不能改动 DB"


def test_unknown_quota_no_is_400():
    asyncio.run(_unknown_quota_400())


async def _unknown_quota_400():
    from fastapi import HTTPException
    from app.agent.models import AgentSession
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="无定额", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        try:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="insert", sheet="表三甲",
                                      after_record_id=None, quota_no="NOPE-999"),
                user=type("U", (), {"id": 1})(), db=db,
            )
            raise AssertionError("应抛 400")
        except HTTPException as e:
            assert e.status_code == 400
            assert e.detail["rejected"][0]["code"] == "quota_not_found"


def test_unknown_sheet_is_400():
    asyncio.run(_unknown_sheet_400())


async def _unknown_sheet_400():
    from fastapi import HTTPException
    from app.agent.models import AgentSession
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="无表", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        try:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="delete", sheet="表五", record_id=1),
                user=type("U", (), {"id": 1})(), db=db,
            )
            raise AssertionError("应抛 400")
        except HTTPException as e:
            assert e.status_code == 400
            assert e.detail["rejected"][0]["code"] == "unknown_sheet"
```

- [ ] **Step 2: 运行确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows_api.py -q 2>&1 | tail -8
```
Expected: 集成细表的用例 FAIL（走到 `insert_not_supported_yet`）；三个拒绝用例应已 PASS（若某个 FAIL，说明端点缺对应校验，补上）

- [ ] **Step 3: 实现集成细表 insert**

`backend/app/api/agent.py`，在 `preview_row_op` 的 `new_fields` 分支里、`表四设备` 之后加：

```python
        elif req.sheet == "集成工作量细表":
            if not req.work_item:
                raise HTTPException(400, detail={"rejected": [
                    {"code": "missing_work_item"}]})
            unit, unit_days = await _resolve_workload_or_400(
                db, req.work_item, req.attr or "")
            new_fields = {
                "device_name": "", "work_item": req.work_item,
                "attr": req.attr or "", "unit": unit,
                "unit_days": unit_days, "total_days": 0,
            }
```

并新增解析函数（**复用该表自己的 resolve 逻辑，不要另写一套**；签名按你在本任务 Step 1 抄下来的 `/resolve` 实际实现适配）：

```python
async def _resolve_workload_or_400(db: AsyncSession, work_item: str,
                                   attr: str) -> tuple[str, float]:
    """按 work_item + attr 解析出（单位, 单位定额值）。解析不出 → 400。

    直接复用集成细表自己的解析实现 —— 该表的"属性系数"语义（新增/利旧搬迁/
    扩容/现网调测）只应有**一处**定义，另写一套必然漂移。
    """
    from app.api.integration_workload import resolve_workload_entry

    hit = await resolve_workload_entry(db, work_item, attr)
    if hit is None:
        raise HTTPException(400, detail={"rejected": [
            {"code": "workload_unresolved",
             "detail": f"{work_item}/{attr} 解析不出单位工日"}]})
    return hit["unit"], hit["unit_days"]
```

> ⚠️ `resolve_workload_entry` 是**占位名** —— 请用 Step 1 查到的**真实函数名与返回结构**替换它，并同步调整上面的取值写法。若既有 `/resolve` 端点是内联实现、没有可复用的函数，则**把它抽成一个模块级函数**后再复用（这属于本任务范围内的重构），并在汇报里说明。
> 注意 `/resolve` 返回的可能是**列表**（一条 work_item 对应多条），按实际结构取第一条的 `unit_days`。

然后 `_make_new_row` 里补分支：

```python
    if sheet == "集成工作量细表":
        from app.models import IntegrationWorkloadEntry

        return IntegrationWorkloadEntry(
            agent_session_id=session_id,
            device_name=fields.get("device_name", ""),
            work_item=fields.get("work_item", ""),
            attr=fields.get("attr", ""),
            unit=fields.get("unit", ""),
            quantity=0,
            unit_days=fields.get("unit_days", 0),
            total_days=0,
        )
```

- [ ] **Step 4: 运行确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_preview_rows_api.py -q 2>&1 | tail -6
```
Expected: `37 passed`（🔴 计划原写 `13 passed` 已过期 —— 本 Task 开跑前该文件**实测基线 32**，本 Task 净新增 **5** 条：4 条本 Task 规格 + 1 条跨 Task 待办核销）

- [ ] **Step 5: 全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `241 passed`（🔴 计划原写 `215 passed` 已过期 —— 基线 **236**，本 Task 净新增 5 条）

- [ ] **Step 6: 真实数据端到端验证（**关键验收**）**

用 session 13 的真实数据跑一遍五张表的插入，验证坐标与顺序：

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python - <<'PY'
"""在临时克隆 session 上验证五张表的插入，避免污染 session 13。"""
import asyncio, json, shutil, sqlite3, tempfile, os
# 说明：本脚本只读 session 13、写临时克隆，见 docs/superpowers/specs §10 的数据安全要求
PY
```

> **不要**在本步骤直接改 `data/quota.db` 里的 session 13。**复用**此前项目里已验证的做法：把目标 session 逐行克隆成一个临时 session（`agent_sessions` + 四张子表），只在临时 session 上操作，结束删除并做全字段比对证明原 session `IDENTICAL`。
> 脚本放 `/tmp`，**不要提交**。若你判断这一步成本过高，可退化为**只跑上面的 pytest**，并在汇报里明确写「未做真实数据验证」。

验收判据（若做了真实数据验证）：
- 每张表插入后，`coord_map[sheet]` 的行号**严格递增**、`record_id` 与 DB 记录一一对应
  > ⚠️ **本判据初稿写的是"行号连续"，实测被证伪**：只有**紧凑落行**的表（表三甲 / 表三丙 / 表四主材 / 细表）行号连续；**表四设备按大类分块落行，行号本就有间隔**（实测 `44, 49, 54, …, 133`）⇒ 判据改为"**严格递增**"（Task 10 落地记录已订正）。
- 新行的值确实落在它自己的行号上（**不是相邻行** —— 这是"静默写错行"的直接检验）
- 插入后 `GET /preview` 仍能返回 14+ 张表、无异常

- [ ] **Step 7: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/agent.py quota/backend/tests/test_preview_rows_api.py
git commit -m "feat(api): /preview/rows 支持集成工作量细表 + 拒绝路径与 DB 不变性测试"
```

**落地记录（Task 10）**：

- **实际改动文件**：`backend/app/api/agent.py`、`backend/tests/test_preview_rows_api.py`（计划内）＋ **`backend/app/api/integration_workload.py`**（计划外、但必需：提取解析实现 + 预填序号归一）。两笔提交：代码/测试 `00bea5d`（`feat`），本计划文档一笔（`docs`）。
- **Step 2 真红（实测，未粉饰）**：`pytest tests/test_preview_rows_api.py` → **`2 failed, 35 passed`**：
  - `test_insert_workload_row_resolves_unit_days` → **`HTTPException: 400 {'rejected':[{'code':'insert_not_supported_yet','sheet':'集成工作量细表'}]}`**（`agent.py:1162`）—— 即计划预期的"走到 `insert_not_supported_yet`"，**真红**。
  - `test_workload_prefill_sort_order_is_one_based` → **`assert [0, 1] == [1, 2]`**（跨 Task 待办的红灯）。
  - **三个拒绝用例（`unknown_record` / `quota_not_found` / `unknown_sheet`）改前即 PASS** —— 端点早已有这三处校验，本 Task **未**新增拒绝代码。
- **与草稿的偏差清单**：
  1. **`IntegrationWorkQuota` 真实字段**：`stage/category/item_name/grade/unit/work_item/base_days/attr_new/attr_reloc/attr_expand/attr_online/rule_notes/source_doc`（`app/models/__init__.py:348-365`）—— 与草稿**一致**。
  2. **解析函数的真实名字与返回结构（关键偏差）**：草稿的 `resolve_workload_entry` 是**占位名**，且草稿 `hit["unit"]` 在真实 `/resolve` 里**不存在**（`ResolveOut` 只有 `ok/base_days/coef/unit_days/message`）。做法：把 `/resolve` 端点的内联实现**原样提取**为模块级 `async def resolve_workload_entry(db, work_item, attr, item_name=None) -> ResolveOut`（`integration_workload.py`），`/resolve` 改为薄包装（**唯一实现处**）；并给 `ResolveOut` **增补 `unit: Optional[str]`**（additive；前端 `resolveWorkloadDays` 只读已知键，不受影响）。`_resolve_workload_or_400` 取 `hit.unit` / `hit.unit_days`。
  3. **"取第一条"的语义已被证伪 —— 不取第一条**：草稿写"解析结果可能是列表，取第一条的 `unit_days`"。**真实实现不猜**：`/resolve` 在「同一 `work_item` 命中多行且未传 `item_name`」时显式返回 `ok=False`（message「多个匹配,请传item_name消歧」）。`_resolve_workload_or_400` **照抄该语义** ⇒ **多命中时 400，而非静默取第一行**。**判据**：① 与既有端点公开契约一致（spec §7.2「不猜」）；② `PreviewRowRequest` **没有** `item_name` 字段可消歧 ⇒ 取第一行会把**另一 item_name 的系数**静默写进用户的表，比 400 更糟。测试用全局唯一 `work_item="调测交换机"` 保证唯一命中。
  4. **`missing_work_item` 带 `sheet`** —— ⚠️ **订正**：草稿**没有** `sheet`（草稿写的是 `{"code": "missing_work_item"}`）；实现是**主动补上** `sheet` 以与同层 `missing_quota_no` / `missing_supply_type` 同构。（本条初稿误写"草稿也带"，由 Task 10 的 spec 审查指出。）**`workload_unresolved` 带 `work_item`（不带 `sheet`）** —— 与同层 `quota_not_found`（带 `quota_no`）同构：端点级拒绝携带"定位用业务键"。草稿的 `workload_unresolved` 同样不带 `sheet`，此处**保留该取舍并显式登记**（见 I3 表）。
  5. **测试种子改用既有 `_seed_session(db, name)`**（草稿手写 `AgentSession(...)` 未采用 —— 遵本文件模块 docstring）；业务键全局唯一、查行带 `agent_session_id` 限定。
  6. **"DB 未变"改用 `_sheet_snapshot(db, BudgetEntry, BE_COLS, ...)`**（新增模块级 `BE_COLS` 常量），**不用** `_budget_fingerprint`（任务要求；后者在只有细表行的 session 上恒真）。
  7. **新增第 5 条用例** `test_workload_prefill_sort_order_is_one_based`（核销待办 1 的断言，见下）。
  8. `_make_new_row` 的 `集成工作量细表` 分支字段以模型为准（`device_name/work_item/attr/unit`，`quantity=0`、`total_days=0`）—— 与草稿一致。
  9. `insert_not_supported_yet` 的**两处 raise 均保留**为防御性分支（原 `new_fields` 链末尾 → 提取后落在 `_resolve_new_fields` 末尾；`_make_new_row` 末尾一处）。**未删**，理由见待办 4。

**跨 Task 待办核销（4 条，本 Task 全做）**：

1. ✅ **`list_workload` 预填分支 0 基序号** → 归一为 `sort_order=i + 1`（`integration_workload.py`），断言 `test_workload_prefill_sort_order_is_one_based`（改前 `[0,1]` 红 → 改后 `[1,2]` 绿）。**消费方核查（已订正，详见 Task 6 落地记录的同名条目）**：`r.sort_order ?? i` 只是**显示兜底**；但 `bulk_upsert_workload` 会把客户端值**原样落库**，且 `EditableIntegrationWorkloadTable.jsx::handleAdd` 写死 `sort_order = prev.length`（0 基）⇒ 预填改成 `1..N` 后新增行会与末条预填行**撞号**。顺序仍由 `(sort_order, id)` 决定、**功能无害**，但"无行为影响"的说法**不准确**。commit `00bea5d`。⚠️ **相邻观察（未改，仅登记）**：`agent.py::_materialize_workload_prefill`（D3 落库路径）独立地传 `sort_order=i`（**0 基**）给 `bulk_upsert_workload` ⇒ 落库行的 `sort_order` 是 0 基。读序是 `(sort_order, id)`，**顺序不受影响**，故功能无害；但与本项目"1 起始"约定仍不一致。**它是 Task 6 待办范围之外的另一处**，本 Task 未擅自改（改了会动 D3 落库值、且无测试保护）—— **登记为后续待办**。
2. ✅ **M-5：抽 `_resolve_new_fields`** —— `preview_row_op` 里 `new_fields` 的 if/elif 链**纯提取**为模块级 `async def _resolve_new_fields(db, req, grouped) -> dict`（`agent.py`），端点主体只剩"校验 → `new_fields = await _resolve_new_fields(...)` → plan → ordered → 写库 → 重建"。提取的行：原 `# ── 新行字段：按 sheet 决定 ──` 起到 `insert_not_supported_yet` 的 `else` 分支（原 47 行），连同其全部注释；`req.op == "insert"` 守卫一并移入（非 insert 返回 `{}`）。**零行为变更**（既有 37+22+全量 241 全绿，包含三条拒绝用例与五张表的 insert 成功路径）。
3. ✅ **新 code 入册**：I3 表补入端点级 `missing_work_item`（带 `sheet`）与 `workload_unresolved`（带 `work_item`）。按 **code（去重）口径**更新：端点级 **9 → 11**、按 code 去重 **12 → 14**（纯函数层仍 4）。§9 追踪行同步。
4. ✅ **`insert_not_supported_yet` 现彻底不可达**（五张表全部支持 insert；`unknown_sheet` 守卫已挡掉其它值）。**判断：保留，不删**。理由：它是**防御性分支** —— 将来 `_preview_rows_by_sheet` 新增一张表却忘了在 `_resolve_new_fields` / `_make_new_row` 配分支时，它仍是一处**显式 400**，而不是静默走空 `new_fields` 落一行空数据。I3 表描述已更新为"防御性分支、不可达"。

**代码质量审查补记（Task 10，控制器落地；结论：Approve）**：

- **I-1（已修）｜`workload_unresolved` 丢弃成因文案 ⇒ 报错方向相反**：`_resolve_workload_or_400` 原先丢掉 `hit.message`、固定写"…解析不出单位工日"。而真实成因之一是**同名 `work_item` 跨多个 `item_name`（需消歧）**，用固定文案会把用户引向"参照库缺数据"的错误方向，且 `PreviewRowRequest` 无 `item_name` 可自救。**已改为透传 `hit.message`（带兜底）**。
- **I-2（已补）｜本 Task 新增的两个 code 此前零覆盖**：`missing_work_item` / `workload_unresolved` 在交付时**没有任何测试**；而 Task 10 挑的三条拒绝用例里，唯一**重复**的恰好是 `unknown_record`（Task 8 已覆盖 5 条）。**已补 2 条**，其中 `test_workload_unresolved_multihit_passes_cause_message` 用**多命中**场景，**同时钉住 I-1**（把成因改回固定文案 → 该用例实测 **FAILED**，已反证）。
- **M-3（已加固）**：`test_unknown_quota_no_is_400` / `test_unknown_sheet_is_400` 原先只断言 `code`，已补"**带定位业务键**（`quota_no` / `sheet`）"与"**DB 一字未动**"（先种一行 ⇒ 断言非恒真）。
- **M-4（已扩范围）｜前端待办不止细表一张**：同样的 0 基 `sort_order: prev.length` 写法还在 `EditableEquipmentTable.jsx` 与 `EditableMaterialTable.jsx`（它们读 DB 的 1 基序号）⇒ **撞号问题同源**。前端待办应**统一覆盖三张表**。
- **仍待办（未做）**：**I-3**（把 `/tmp` 的 E2E 收敛成一条默认 skip 的真实数据 pytest —— 这是"五张表真实坐标正确性"唯一的自动化护栏，`表四设备`分块落行是单元测试盲区）；**M4**（`asyncio.run` 样板收敛，现 1823 行/39 用例）；**M-5**（`agent.py` ≈1417 行，`/preview/*` 区段 ≈714 行，建议抽 `app/api/preview.py`，需单独一笔纯重构）；M-1（`ResolveOut.unit` 不外泄）/ M-2（死分支收敛）。

**Step 6 真实数据端到端（已做）** —— 采用**更安全**的等价变体（原库零写入）：

- **做法**：把真实 `quota/data/quota.db` 整文件**复制**到临时 `DATA_DIR`（原库仅被读一次用于复制），在**副本**里用裸 SQL 逐行克隆 session 13（`agent_sessions` + 四张子表）为临时会话，只在临时会话上对五张表各 `insert` 一行，最后删除临时会话。
- **实测输出**（`/tmp/q13_e2e.py`，不提交）：
  - `表三甲: 20 行、行号 9..28`、`表三丙: 15 行、行号 10..24`、`表四主材: 35 行、行号 10..44`、`表四设备: 11 行、行号 44..133`、`集成工作量细表: 1 行、行号 11`；**每张表 `record_id` ↔ DB 一一对应、且渲染值逐行与 DB 对齐**（用 writer 自己声明的 `coord_map[sheet][row]["cols"]` 反查列字母，逐格核对 ⇒ 直接检验"值落在它自己的行号上、不是相邻行"）。
  - `preview_budget` 正常返回 **15 张表**、`coord_map` 含 **5 张数据表**。
  - 结束删除临时会话后，session 13 **全字段（含主键）比对 `IDENTICAL`**（`agent_sessions=1`、`budget_entries=33`、`budget_material_entries=34`、`budget_equipment_entries=10`、`integration_workload_entries=0`）；原库 `sha256` 不变。
- ⚠️ 一处**修正后的事实**：草稿式的"`coord_map` 行号连续"**只对紧凑落行的表成立**。**表四设备** writer 按**大类分块**落行（模板给每个大类固定行块）⇒ 行号本就有间隔（实测 `44,49,54,...,133`）。该表改用"严格递增"判据。
- **未验证项**：渲染对齐用的是**进程内**快照（非 HTTP JSON 往返）；快照 `cellData` 键此时是 int（`_snap_cell` 只处理 str）——脚本已两种键兼容，但这是**脚本层**的兼容，非产品代码问题。

---

## Self-Review（写完后自查，已执行）

**1. Spec coverage（逐条对照 spec §2 目标与 §15 阶段）**

| spec 条目 | 覆盖任务 |
|---|---|
G1 插入一行（用户指定位置） | Task 7/8/9/10 |
G2 关键词检索 + 自动带出（服务端填充） | Task 4（检索接口带定额编号）+ Task 7（`_quota_fields_or_400`）+ Task 10（`_resolve_workload_or_400`） |
G3 删除一行 | Task 8 |
G4 调整顺序（上移/下移） | Task 8 |
G5 覆盖五张表 | Task 7（三甲/三丙）+ Task 9（主材/设备）+ Task 10（细表） |
G6 交互入口在网格外 | **不在本计划**（前端，计划 2） |
G7 E2E 入库 | **不在本计划**（前端，计划 2） |
§5.1 `budget_entries.sort_order` + 迁移 | Task 1 |
§5.2 D2 修复 | Task 3 |
§5.4 D1 修复 | Task 4 |
§6 接口契约（单端点/record_id 定位/服务端流程） | Task 7–10 |
§7 各表插入语义（分段、继承大类） | Task 5（纯函数）+ Task 9（端点） |
§9 错误处理 | Task 10（`unknown_record` / `quota_not_found` / `unknown_sheet` / **`missing_work_item`** / **`workload_unresolved`**）+ Task 9（`unknown_category`）+ **Task 8「落地记录」的 I3 表（完整 code 清单，已随 Task 9 → Task 10 两次更新）**：**按 code 去重共 14 个**（端点级 11 / 纯函数层 4，`unknown_record` 两端都有 raise 点；`insert_not_supported_yet` 现为不可达的防御性分支）—— 详见 I3 表的分类口径注 |
§10.1 测试策略第 1/2/3/4/5/6/7/8/9/11 项 | Task 1/3/4/7/8/9/9/10/6（第 9 项坐标一致性由 Task 6 的对齐测试 + Task 10 Step 6 覆盖） |

**发现的缺口（已在本计划内补上）**：
- spec §5.3 只说"其余三张表无需 schema 变更"，**漏了"读/写路径必须与 sort_order 对齐"** —— 若不对齐，`/preview/save` 会把手工调过的顺序打乱。**读序**已在 **Task 2** 补上（含 `_preview_rows_by_sheet`），**写序**在 **Task 6 Step 4**。
- **「新行拿到 0、排到最前」的窗口期**：模型的 `default=0` 让任何不显式写 `sort_order` 的插入路径都拿到 0，Task 2 切读序后这些路径新增的行会落到段首。已在 **Task 3 Step 5** 补上完整清点（`grep -rn "BudgetEntry(" app/`）、`create_entry`（`:318`）的修复，以及「**Task 2 与 Task 3 必须同批上线**」的部署单元约束；`app/agent/hermes/` 里的 `_add_budget` 是 vendored 框架，只记录风险、本计划不改。
- spec §10.1 第 10 项（溢出不回归）**本计划未覆盖** —— 它需要"往大类五插一行"并验算小计公式，属**跨模块**验证，且 spec §13 已列为已知风险（该路径已在跑）。**留给计划 2 的端到端验收**，此处显式记录为未覆盖。

**2. Placeholder scan**

- Task 4 Step 1 与 Task 10 Step 1 要求"先抄真实签名再写代码" —— 这是**刻意的**，因为那两个函数的签名我未逐字核实（`quota_search` 的依赖参数、`/resolve` 的函数名与返回结构）。
- Task 10 Step 3 的 `resolve_workload_entry` 已**显式标注为占位名**并给出替换要求，不是隐性 TODO。
- 除以上两处，**无 TBD / "类似 Task N" / "加适当错误处理"**。

**3. Type consistency（跨任务符号一致性）**

| 符号 | 定义处 | 使用处 | 一致 |
|---|---|---|---|
`RowOpError.code` | Task 5 | Task 7（`e.code` → 400 rejected） | ✅ |
`plan_row_op(rows, op, *, new_fields, new_key, segment_field)` | Task 5 | Task 7 | ✅ |
`SEGMENT_FIELD_BY_SHEET` | Task 5 | Task 7 | ✅ |
`_NEW_ROW_KEY` | Task 7 | Task 7 | ✅ |
`_make_new_row(session_id, sheet, fields)` | Task 9 | Task 7（Task 9 改名）、Task 10 | ✅ |
`PreviewRowRequest` 字段名 | Task 7 | Task 8/9/10 | ✅ |
`_backfill_budget_entry_sort_order(conn)` | Task 1 | Task 1 | ✅ |
`BudgetEntryBulkItem.sort_order` | Task 3 | Task 6（`sort_order=i + 1`） | ✅ |
1 起始约定 | Task 1（回填）/ Task 3（仅 `BudgetEntryBulkItem` 兜底可达 `i+1`；另三个 `*BulkItem` 是 `int=0`、其 `else i` 为死代码）/ Task 5（`resequence`）/ Task 6（四处显式 `i+1`） | — | ✅ 四处一致（Task 6 起写入侧不再依赖任何兜底） |

---

## 执行交接

**计划已保存到 `docs/superpowers/plans/2026-09-15-preview-row-editing-backend.md`。两种执行方式：**

**1. Subagent-Driven（推荐）** —— 每个任务派一个全新的子代理，任务之间我来审查，迭代快。
> ⚠️ 本项目实测：**单个子代理任务超过约 10 分钟 / 40+ 次工具调用容易 idle timeout**。但**超时通常只截断汇报，工作往往已跑完并提交** —— 超时后固定先 `git log --oneline -5` + `git status --porcelain` 再决定，不要重复派发。
> 建议按 Task 粒度派发（本计划 10 个 Task 天然适合），**不要一次派多个 Task**。

**2. Inline Execution** —— 在本会话内按 `executing-plans` 批量执行，带检查点。

**选哪种？**

> 另：**计划 2（前端）** 需要先做 T0 —— 验证 Univer facade 能否**读取当前选区**（操作条靠它判断"选中行"）。这是计划 2 的第一个任务，也是唯一一个可能反过来影响交互设计的未知数。

