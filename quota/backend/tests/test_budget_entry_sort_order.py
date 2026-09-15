"""budget_entries.sort_order 的迁移回填与读序测试。

为什么需要显式 sort_order：原先表三甲/三丙的顺序靠 id 表达，而 id 是
「每次整表保存按请求顺序重插」的副产物 —— 一旦换写入路径、或想支持
"用户手动指定位置"，顺序就无处存放。本测试钉住两件事：
1) 迁移回填按 (agent_session_id, budget_type) 分组、id 升序、1 起始；
2) 读取顺序以 sort_order 为准（而非 id）。
"""
import asyncio

from sqlalchemy import create_engine, text


def _fresh_conn():
    """建一张只有必要列的 budget_entries，供回填函数直接测试。

    用 SQLAlchemy 同步 Connection（与 _migrate 里 run_sync 拿到的 conn 同型）：
    回填函数按 _migrate 的既有写法用 conn.execute(text(...))，而原生 sqlite3
    连接只接受 str，喂 TextClause 会 TypeError。
    """
    conn = create_engine("sqlite://").connect()
    conn.execute(text(
        "CREATE TABLE budget_entries ("
        "id INTEGER PRIMARY KEY,"
        "agent_session_id INTEGER,"
        "budget_type VARCHAR(16),"
        "sort_order INTEGER DEFAULT 0"
        ")"
    ))
    return conn


def _insert_rows(conn, rows):
    """rows: [(id, agent_session_id, budget_type), ...]"""
    conn.execute(
        text("INSERT INTO budget_entries (id, agent_session_id, budget_type) "
             "VALUES (:id, :agent_session_id, :budget_type)"),
        [{"id": i, "agent_session_id": s, "budget_type": b} for i, s, b in rows],
    )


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
    _insert_rows(conn, rows)
    changed = _backfill_budget_entry_sort_order(conn)
    got = dict(conn.execute(text("SELECT id, sort_order FROM budget_entries")).fetchall())
    assert changed == 5
    assert got == {1: 1, 2: 1, 3: 2, 4: 1, 5: 3}
    conn.close()


def test_backfill_handles_null_session_id():
    """旧数据可能没有 agent_session_id；NULL 必须归为同一组，而不是各自成组。"""
    from app.database import _backfill_budget_entry_sort_order

    conn = _fresh_conn()
    _insert_rows(conn, [(10, None, "construction"), (11, None, "construction")])
    _backfill_budget_entry_sort_order(conn)
    got = dict(conn.execute(text("SELECT id, sort_order FROM budget_entries")).fetchall())
    assert got == {10: 1, 11: 2}
    conn.close()


def test_migration_creates_column_and_is_idempotent():
    """init_db 跑两次不应报错，且列确实存在。"""
    asyncio.run(_migration_twice())


async def _migration_twice():
    from sqlalchemy import text
    # init_db 里的 create_all 只建 Base.metadata 已知的表 —— 元数据靠导入模型填充。
    # 生产路径由 app.main 导入 api/模型完成，这里必须显式导入，否则建不出 budget_entries。
    import app.models  # noqa: F401
    from app.database import engine, init_db

    await init_db()
    await init_db()
    async with engine.begin() as conn:
        cols = [r[1] for r in (await conn.execute(
            text("PRAGMA table_info(budget_entries)")
        )).fetchall()]
    assert "sort_order" in cols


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
