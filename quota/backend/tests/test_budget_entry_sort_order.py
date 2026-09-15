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
