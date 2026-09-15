"""行操作与「读/写顺序对齐」的测试。

本文件先放 Task 6 的对齐用例，Task 7-10 继续往里加。

不变量：`_bulk_upsert_sheet` 是 `/preview/save` 的唯一写入路径，它必须把行按
**载荷顺序**（即读出来的顺序）重写成 1 起始的连续 `sort_order`，且不得改变顺序。
四条分支各自独立、只改一条不算改完 —— 所以下面每个分支各钉一条用例。

⚠️ **判别断言是「`orders == [1, 2]`」这一条，不是 `after == before`。**
改前的写法（`sort_order=r.sort_order or 0`）会把读序原样写回，所以
`after == before` **在改前也成立**（顺序本来就没被动过，被动的只是序号值）。
它守住的是另一件事：归一化**不得**改变顺序（即 `i + 1` 必须按载荷顺序给）。
删掉 `orders` 断言会让本文件四条用例**全部退化成恒真** —— 别删。
"""
import asyncio


async def _seed_session(db, name: str):
    from app.agent.models import AgentSession

    sess = AgentSession(user_id=1, project_name=name, file_path="",
                        equipment_confirmed=[])
    db.add(sess)
    await db.commit()
    await db.refresh(sess)
    return sess


async def _save_and_read_back(model, name_attr, sheet, build_rows, project):
    """建 legacy 行 → 走 `_bulk_upsert_sheet` 保存 → 读回。

    输入刻意做两件事，否则断言会退化：
    ① `sort_order` **不是** 1 起始的连续序号（改前传旧值、改后归一，结果才可分）；
    ② `sort_order` 的顺序与 `id` 的顺序**相反**（否则"按 id 排"与"按 sort_order 排"
      结果一致，`before == after` 恒真，抓不到任何顺序回归）。

    返回 `(before, after, orders)`。**判别旧/新代码的是 `orders`**（见模块 docstring）。
    """
    from sqlalchemy import select

    import app.models  # noqa: F401  必须：init_db 的 create_all 只建 metadata 已知的表
    from app.api.agent import _bulk_upsert_sheet
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, project)
        db.add_all(build_rows(sess.id))
        await db.commit()

        by_order = (await db.execute(
            select(model).where(model.agent_session_id == sess.id)
            .order_by(model.sort_order, model.id)
        )).scalars().all()
        before = [getattr(r, name_attr) for r in by_order]

        by_id = (await db.execute(
            select(model).where(model.agent_session_id == sess.id)
            .order_by(model.id)
        )).scalars().all()
        assert before != [getattr(r, name_attr) for r in by_id], \
            "用例自身退化：id 顺序与 sort_order 顺序相同，`before == after` 会恒真"

        user = type("U", (), {"id": 1})()
        await _bulk_upsert_sheet(db, sess.id, user, sheet, list(by_order))

        after_rows = (await db.execute(
            select(model).where(model.agent_session_id == sess.id)
            .order_by(model.sort_order, model.id)
        )).scalars().all()
        after = [getattr(r, name_attr) for r in after_rows]
        return before, after, [r.sort_order for r in after_rows]


def test_materials_save_normalises_sort_order_to_payload_order():
    """表四主材分支：保存后 sort_order 必须是 1 起始的连续序号。

    改前该分支传 `sort_order=r.sort_order or 0`，而端点用 `is not None` 判断
    （D2），所以 0 与间隔序号会被原样接受、永不归一。
    """
    asyncio.run(_materials_normalises())


async def _materials_normalises():
    from app.models import BudgetMaterialEntry as M

    def build(sid):
        # 先插的那条反而是"排后面"的：id 顺序 = [甲, 乙]，读序 = [乙, 甲]
        return [
            M(agent_session_id=sid, material_name="甲", unit="m", quantity=1,
              unit_price=1, supply_type="甲供材料", material_category="其他",
              remark="", sort_order=5),
            M(agent_session_id=sid, material_name="乙", unit="m", quantity=1,
              unit_price=1, supply_type="甲供材料", material_category="其他",
              remark="", sort_order=0),
        ]

    before, after, orders = await _save_and_read_back(
        M, "material_name", "表四主材", build, "主材对齐")

    assert before == ["乙", "甲"]
    assert after == before, "保存不得改变行顺序（必须跟着读序，而不是 id）"
    # ↓ 判别断言：旧代码（携带旧值）下 `after == before` 也成立，只有这条会 FAIL
    assert orders == [1, 2], (
        "保存后 sort_order 必须归一为 1 起始的连续序号；"
        "留下 0 或间隔会让后续插入/调序的'位置'无定义"
    )


def test_equipment_save_normalises_sort_order_to_payload_order():
    """表四设备分支：同上。独立分支，必须单独钉。"""
    asyncio.run(_equipment_normalises())


async def _equipment_normalises():
    from app.models import BudgetEquipmentEntry as M

    def build(sid):
        return [
            M(agent_session_id=sid, equipment_name="甲", equipment_spec="", unit="台",
              quantity=1, unit_price=1, material_code="", needs_installation=True,
              category_group="", equipment_category="", remark="", sort_order=5),
            M(agent_session_id=sid, equipment_name="乙", equipment_spec="", unit="台",
              quantity=1, unit_price=1, material_code="", needs_installation=True,
              category_group="", equipment_category="", remark="", sort_order=0),
        ]

    before, after, orders = await _save_and_read_back(
        M, "equipment_name", "表四设备", build, "设备对齐")

    assert before == ["乙", "甲"]
    assert after == before, "保存不得改变行顺序（必须跟着读序，而不是 id）"
    # ↓ 判别断言：旧代码（携带旧值）下 `after == before` 也成立，只有这条会 FAIL
    assert orders == [1, 2], "保存后 sort_order 必须归一为 1 起始的连续序号"


def test_workload_save_normalises_sort_order_to_payload_order():
    """集成工作量细表分支：同上。独立分支，必须单独钉。"""
    asyncio.run(_workload_normalises())


async def _workload_normalises():
    from app.models import IntegrationWorkloadEntry as M

    def build(sid):
        return [
            M(agent_session_id=sid, device_name="甲", work_item="", attr="",
              unit="人日", quantity=1, unit_days=1, total_days=1, sort_order=5),
            M(agent_session_id=sid, device_name="乙", work_item="", attr="",
              unit="人日", quantity=1, unit_days=1, total_days=1, sort_order=0),
        ]

    before, after, orders = await _save_and_read_back(
        M, "device_name", "集成工作量细表", build, "细表对齐")

    assert before == ["乙", "甲"]
    assert after == before, "保存不得改变行顺序（必须跟着读序，而不是 id）"
    # ↓ 判别断言：旧代码（携带旧值）下 `after == before` 也成立，只有这条会 FAIL
    assert orders == [1, 2], "保存后 sort_order 必须归一为 1 起始的连续序号"


def test_budget_entries_save_normalises_sort_order_to_payload_order():
    """表三甲/三丙分支：保存后同样要归一为 1 起始、且顺序不变。

    注意这条**不是**缺陷复现：该分支原先压根没传 `sort_order`，由端点兜底 `i + 1`
    （`budget_entries.py:448`），改前改后都是 `[1, 2]`。它的作用是**守住**"显式写死"
    这个决定，防止将来有人改回携带旧值。真正的缺陷复现是上面三条。
    """
    asyncio.run(_budget_entries_normalises())


async def _budget_entries_normalises():
    from app.models import BudgetEntry as M

    def build(sid):
        return [
            M(agent_session_id=sid, budget_type="construction", quota_no="A",
              quota_name="甲", unit="项", quantity=1, sort_order=5),
            M(agent_session_id=sid, budget_type="construction", quota_no="B",
              quota_name="乙", unit="项", quantity=1, sort_order=0),
        ]

    before, after, orders = await _save_and_read_back(
        M, "quota_name", "表三甲", build, "三甲对齐")

    assert before == ["乙", "甲"]
    assert after == before, "保存不得改变行顺序（必须跟着读序，而不是 id）"
    # ↓ 判别断言：旧代码（携带旧值）下 `after == before` 也成立，只有这条会 FAIL
    assert orders == [1, 2], "保存后 sort_order 必须归一为 1 起始的连续序号"


def test_bulk_upsert_with_empty_rows_clears_the_sheet():
    """空载荷 = 把该表删空，是 `/preview/save` 的合法操作，也是"按位置归一化"的边界。

    这条**不是**缺陷复现（`enumerate([])` 空转、端点在空载荷下删光不插），钉的是
    边界语义：不得抛异常，且确实清空（而不是悄悄保留旧行）。
    """
    asyncio.run(_empty_rows_clears())


async def _empty_rows_clears():
    from sqlalchemy import func, select

    import app.models  # noqa: F401
    from app.api.agent import _bulk_upsert_sheet
    from app.database import async_session, init_db
    from app.models import BudgetEntry as M

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "空载荷")
        db.add_all([
            M(agent_session_id=sess.id, budget_type="construction", quota_no="A",
              quota_name="甲", unit="项", quantity=1, sort_order=1),
        ])
        await db.commit()

        # 先钉住"调用前确实有 1 行"：否则"种子压根没插进去"也会让下面 left == 0 为真（弱退化）
        pre = (await db.execute(
            select(func.count()).select_from(M)
            .where(M.agent_session_id == sess.id)
        )).scalar()
        assert pre == 1, "用例自身退化：种子行没插进去，left == 0 会恒真"

        user = type("U", (), {"id": 1})()
        await _bulk_upsert_sheet(db, sess.id, user, "表三甲", [])

        left = (await db.execute(
            select(func.count()).select_from(M)
            .where(M.agent_session_id == sess.id)
        )).scalar()
        assert left == 0, "空载荷应把该表清空（既不抛异常，也不保留旧行）"


def test_insert_construction_row_fills_from_quota():
    """表三甲插入：新行落在锚点之后，字段由参照库带出，序号重排为 1 起始。"""
    asyncio.run(_insert_construction_row_fills_from_quota())


async def _insert_construction_row_fills_from_quota():
    from sqlalchemy import select

    import app.models  # noqa: F401
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry, QuotaEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "行操作")

        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="A", quota_name="甲项", unit="项",
                        quantity=1, sort_order=1),
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="B", quota_name="乙项", unit="项",
                        quantity=1, sort_order=2),
            QuotaEntry(book="TSY", quota_no="TSY9-001", name="安装低端交换机",
                       unit="台", skilled_labor_days=3.5, unskilled_labor_days=1.25,
                       index=""),
        ])
        await db.commit()

        # 必须按 session 限定：本文件其余用例也插了 quota_no="A"（同一个临时
        # DATA_DIR，库不隔离），只按 quota_no 查会 MultipleResultsFound。
        anchor = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id,
                                      BudgetEntry.quota_no == "A")
        )).scalars().one()

        user = type("U", (), {"id": 1})()
        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="表三甲",
                                  after_record_id=anchor.id, quota_no="TSY9-001"),
            user=user, db=db,
        )
        assert out["applied"] is True
        assert out["snapshot"]["sheetOrder"], "响应必须带完整 snapshot"
        assert "表三甲" in out["coord_map"]

        rows = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
            .order_by(BudgetEntry.sort_order)
        )).scalars().all()
        assert [r.quota_no for r in rows] == ["A", "TSY9-001", "B"]
        assert [r.sort_order for r in rows] == [1, 2, 3]
        assert rows[1].unit == "台"
        assert rows[1].skilled_days == 3.5
        assert rows[1].unskilled_days == 1.25


def test_insert_at_head_uses_null_anchor():
    """``after_record_id=None`` = 插到最前（非分段表），原首行被顶到第 2 位。"""
    asyncio.run(_insert_at_head())


async def _insert_at_head():
    from sqlalchemy import select

    import app.models  # noqa: F401
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry, QuotaEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "插到最前")

        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="A", quota_name="甲项", unit="项",
                        quantity=1, sort_order=1),
            # quota_entries 在整个测试进程里共享（同一个临时 DATA_DIR，库不隔离），
            # 所以编号必须**全局唯一**：同名会让 `_quota_fields_or_400` 取到哪一行成为
            # 偶然，也会让 test_quota_search_by_no 的"只命中一条"断言凭空多出一条。
            QuotaEntry(book="TSY", quota_no="TSY9-002", name="新项",
                       unit="台", skilled_labor_days=1.0, unskilled_labor_days=0.5,
                       index=""),
        ])
        await db.commit()

        await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="表三甲",
                                  after_record_id=None, quota_no="TSY9-002"),
            user=type("U", (), {"id": 1})(), db=db,
        )
        rows = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
            .order_by(BudgetEntry.sort_order)
        )).scalars().all()
        assert [r.quota_no for r in rows] == ["TSY9-002", "A"]
