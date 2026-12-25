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
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    # 隔离到本测试自己的库，避免与共用 DATA_DIR 的其它测试相互影响
    new_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/quota.db")
    monkeypatch.setattr(db, "engine", new_engine)   # init_db 用的是模块级 engine
    # 只换 engine 属"半隔离"：init_db 当前只用 engine 所以干净，但任何经
    # db.async_session 的写入会静默落到共享 DATA_DIR 库。一并换掉。
    monkeypatch.setattr(db, "async_session",
                        async_sessionmaker(new_engine, class_=AsyncSession,
                                           expire_on_commit=False))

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

    await new_engine.dispose()


def test_read_order_follows_sort_order(monkeypatch):
    """sort_order 与 id 相反时，落行顺序必须跟 sort_order 走。"""
    asyncio.run(_read_order_follows_sort_order(monkeypatch))


async def _read_order_follows_sort_order(monkeypatch):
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

        # ── 同一条断言也要覆盖 GET /by-session/{id}（Task 2 Step 3b）──
        # 结构化编辑器按该端点返回数组的原序渲染；它与工作簿顺序必须一致。
        # 必须调用**真实端点**：照抄端点里的 order_by 字面量等于自证，是恒真断言 ——
        # 把端点读序回退成 order_by(BudgetEntry.id)，照抄版依然通过，抓不到回归。
        from app.api import budget_entries

        async def _noop_verify_session(session_id, user_id, db_):
            return user_id

        monkeypatch.setattr(budget_entries, "_verify_session", _noop_verify_session)
        # user 参数由 Depends(get_current_user) 注入；_verify_session 已置空，
        # 传鸭子类型替身即可（端点只读 user.id，且只传给 _verify_session）。
        user = type("U", (), {"id": 1})()
        listed = await budget_entries.list_entries(sess.id, None, user, db)
        assert [r.quota_name for r in listed] == ["第二条", "第一条"], \
            "GET /by-session 的顺序必须与工作簿一致"


def test_preview_rows_by_sheet_follows_sort_order():
    """`rows_by_sheet` 的插入顺序＝查询顺序，必须与 build_budget_workbook 同序。

    该函数是 /preview/save 的读路径：它返回的 dict 顺序决定 bulk-upsert 的载荷顺序，
    而载荷顺序决定重插后的落行 —— 与工作簿读序不一致就会坐标漂移。
    """
    asyncio.run(_preview_rows_order())


async def _preview_rows_order():
    from app.agent.models import AgentSession
    from app.api.preview_helpers import rows_by_sheet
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

        grouped = await rows_by_sheet(db, sess.id)
        order = [r.quota_name for r in grouped["表三甲"].values()]
        assert order == ["第二条", "第一条"], \
            "rows_by_sheet 的顺序必须跟 sort_order 走"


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


def test_explicit_zero_sort_order_survives_bulk_upsert():
    """显式传 sort_order=0 必须原样落库（D2 的行为级守卫）。

    为什么把 0 放在**第二条**而不是第一条：兜底是 `i + 1`，当 0 在第 0 位时
    `i + 1 == 1`，buggy（把 0 当"没给"→ 回落成 i+1）与 correct 结果相同，抓不到。
    放在第 1 位：correct 落 [1, 0]；buggy 落 [1, 2] —— 可区分。
    """
    asyncio.run(_explicit_zero_survives())


async def _explicit_zero_survives():
    from sqlalchemy import select

    import app.models  # noqa: F401
    from app.agent.models import AgentSession
    from app.api.budget_entries import BulkUpsertRequest, BudgetEntryBulkItem, bulk_upsert
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="D2 行为级", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)

        req = BulkUpsertRequest(entries=[
            # 第 0 条：不传 sort_order → 兜底 i+1 = 1
            BudgetEntryBulkItem(quota_no="A", quota_name="隐式", unit="项",
                                budget_type="construction"),
            # 第 1 条：显式 0 → 必须原样落 0（0 < 1，读序会把它排到前面）
            BudgetEntryBulkItem(quota_no="B", quota_name="显式零", unit="项",
                                budget_type="construction", sort_order=0),
        ])
        await bulk_upsert(session_id=sess.id, req=req,
                          user=type("U", (), {"id": 1})(), db=db)

        rows = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
            .order_by(BudgetEntry.sort_order, BudgetEntry.id)
        )).scalars().all()
        got = {r.quota_no: r.sort_order for r in rows}
        assert got["B"] == 0, "显式 sort_order=0 被当成'未提供'了（D2 回退）"
        assert got["A"] == 1
        assert [r.quota_no for r in rows] == ["B", "A"], "0 应排在 1 之前"


# ── 自动生成预算表：xlsx → BudgetEntry 按定额编号自然排序 ──

def test_quota_no_sort_key_natural_order():
    """册别字母在前，编号按数值：TSY1 → TSY2 → TSY3 → TXL。"""
    from app.scripts.generate_budget import _quota_no_sort_key

    nos = ["TSY3-031", "TSY1-080", "TXL7-028", "TSY2-059", "TSY3-036"]
    assert sorted(nos, key=_quota_no_sort_key) == [
        "TSY1-080", "TSY2-059", "TSY3-031", "TSY3-036", "TXL7-028",
    ]


def test_xlsx_import_sorts_by_quota_no(tmp_path):
    """自动生成链路：xlsx 里乱序的定额导入 DB 后按编号自然排序落库。

    用户之后手动新增的行走 create_entry（追加到段尾），不参与这次排序。
    """
    asyncio.run(_xlsx_import_sorted(tmp_path))


async def _xlsx_import_sorted(tmp_path):
    from openpyxl import Workbook

    import app.models  # noqa: F401
    from app.agent.hermes.tools.quota.quota_budget import _xlsx_to_budget_entries
    from app.agent.models import AgentSession
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    wb = Workbook()
    ws = wb.active
    ws.title = "表三甲"
    ws.append(["序号", "定额编号", "项目名称", "单位", "数量", "技工工日", "普工工日"])
    for no, name in [("TSY3-031", "安装低端交换机"), ("TSY1-080", "放绑软光纤"),
                     ("TXL7-028", "安装光分路器"), ("TSY2-059", "光端对测")]:
        ws.append([1, no, name, "条", 1, 0.5, 0.1])
    xlsx = tmp_path / "b.xlsx"
    wb.save(xlsx)

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="导入排序", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)

        n = await _xlsx_to_budget_entries(xlsx, sess.id, db)
        assert n == 4

        rows = (await db.execute(
            BudgetEntry.__table__.select().where(
                BudgetEntry.agent_session_id == sess.id)
        )).fetchall()
        # 按 sort_order 读应得自然序
        ordered = sorted(rows, key=lambda r: r.sort_order)
        assert [r.quota_no for r in ordered] == [
            "TSY1-080", "TSY2-059", "TSY3-031", "TXL7-028",
        ]
