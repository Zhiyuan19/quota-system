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

**测试隔离约定（本文件必读）**：`tests/conftest.py` 只在**进程**级隔离一个临时
`DATA_DIR`（`os.environ.setdefault` 在 conftest 导入时执行一次）⇒ 本文件与其余测试
文件**共享**同一套表（`quota_entries` 尤其）。因此：
- 往 `quota_entries` 种子数据时**编号必须全局唯一** —— 同名会让他文件"只命中一条"
  的断言凭空多出一条，也会让 `_quota_fields_or_400` 的 `.limit(1)` 取到哪行为偶然。
- 按业务键（如 `quota_no`）查 `budget_entries` 时**必须**用 `agent_session_id` 限定，
  否则本文件内部就会 `MultipleResultsFound`（多条用例都用了 `quota_no="A"`）。
"""
import asyncio

import pytest


async def _seed_session(db, name: str):
    from app.agent.models import AgentSession

    sess = AgentSession(user_id=1, project_name=name, file_path="",
                        equipment_confirmed=[])
    db.add(sess)
    await db.commit()
    await db.refresh(sess)
    return sess


async def _budget_fingerprint(db, session_id):
    """某 session 的 BudgetEntry 全行指纹（"DB 未变"必须整行比，不能只看行数）。"""
    from sqlalchemy import select

    from app.models import BudgetEntry

    rows = (await db.execute(
        select(BudgetEntry).where(BudgetEntry.agent_session_id == session_id)
        .order_by(BudgetEntry.id)
    )).scalars().all()
    return [(r.id, r.budget_type, r.quota_no, r.quota_name, r.unit, r.quantity,
             r.skilled_days, r.unskilled_days, r.sort_order) for r in rows]


async def _sheet_snapshot(db, model, cols, session_id):
    """按**被操作的那张表**取全字段快照 —— 用于"DB 未动"断言。

    为什么不能一律用 `_budget_fingerprint`：它只查 `BudgetEntry`，而在只有主材/设备行
    的 session 上会得到 `[]`，与 `before` 比较**恒真**、零判别力（Task 9 审查 I-1）。
    """
    from sqlalchemy import select

    rows = (await db.execute(
        select(model).where(model.agent_session_id == session_id)
        .order_by(model.sort_order, model.id)
    )).scalars().all()
    return [tuple(getattr(r, c) for c in cols) for r in rows]


# 主材/设备全字段列清单（供 `_sheet_snapshot` 用）
MAT_COLS = ("material_name", "unit", "quantity", "supply_type",
            "material_category", "remark", "sort_order")
EQ_COLS = ("equipment_name", "unit", "quantity", "equipment_category",
           "category_group", "sort_order")
# 表三甲/三丙（BudgetEntry）列清单。Task 10 起"DB 未变"断言一律走 `_sheet_snapshot`
# （按被操作的表取快照），不再用只覆盖 BudgetEntry 的 `_budget_fingerprint`。
BE_COLS = ("quota_no", "quota_name", "unit", "quantity", "skilled_days",
           "unskilled_days", "budget_type", "sort_order")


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

        # 按 session 限定：quota_no="A" 被本文件多条用例共用（见模块 docstring）。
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
        # ⚠️ **冒烟检查、非判别断言**（本文件所有用例同理）：`applied` 在端点里**硬编码
        # True**、`snapshot.sheetOrder` 恒非空 ⇒ 两条都不会因行为错误而红。它们只证明
        # "响应信封没散架"。判别力在下面的 DB 回查。
        assert out["applied"] is True
        assert out["snapshot"]["sheetOrder"], "响应必须带完整 snapshot"
        assert "表三甲" in out["coord_map"]

        rows = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
            .order_by(BudgetEntry.sort_order)
        )).scalars().all()
        assert [r.quota_no for r in rows] == ["A", "TSY9-001", "B"]
        # ↑ 位置正误由 quota_no 顺序承担。下面的 [1,2,3] 在 Task 6 之后**恒真**
        #（`_bulk_upsert_sheet` 硬写 `i + 1`），零判别力，保留只为钉住"序列连续"。
        assert [r.sort_order for r in rows] == [1, 2, 3]
        assert rows[1].unit == "台"
        assert rows[1].skilled_days == 3.5
        assert rows[1].unskilled_days == 1.25
        # ↓ 真正有判别力的断言：新行是「空的，等用户填」，且既有行一字未动
        #（整表删光重插最容易把别的行写坏）。
        assert rows[1].quantity == 0, "新行必须是空的，数量等用户填"
        assert rows[1].budget_type == "construction"
        assert (rows[0].quota_name, rows[0].quantity) == ("甲项", 1), \
            "插行不得改动既有行 A"
        assert (rows[2].quota_name, rows[2].quantity) == ("乙项", 1), \
            "插行不得改动既有行 B"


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
            # 编号必须全局唯一（见模块 docstring）。
            QuotaEntry(book="TSY", quota_no="TSY9-002", name="新项",
                       unit="台", skilled_labor_days=1.0, unskilled_labor_days=0.5,
                       index=""),
        ])
        await db.commit()

        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="表三甲",
                                  after_record_id=None, quota_no="TSY9-002"),
            user=type("U", (), {"id": 1})(), db=db,
        )
        assert out["applied"] is True
        assert out["snapshot"]["sheetOrder"], "响应必须带完整 snapshot"
        assert "表三甲" in out["coord_map"]
        rows = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
            .order_by(BudgetEntry.sort_order)
        )).scalars().all()
        assert [r.quota_no for r in rows] == ["TSY9-002", "A"]


def test_insert_instrument_row_fills_from_quota():
    """表三丙（``budget_type="instrument"``）插入：新行落在本段、顺序正确、不碰表三甲。

    Task 7 的标题是"表三甲 / 表三丙"，但原先两条新用例的 `sheet` 都是表三甲 ——
    `instrument` 这条分支**从未被执行过**。这条补上。
    """
    asyncio.run(_insert_instrument_row())


async def _insert_instrument_row():
    from sqlalchemy import select

    import app.models  # noqa: F401
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry, QuotaEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "三丙插入")
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="CONS-1", quota_name="施工甲", unit="项",
                        quantity=7, sort_order=1),
            BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                        quota_no="INST-1", quota_name="仪表甲", unit="台",
                        quantity=1, sort_order=1),
            BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                        quota_no="INST-2", quota_name="仪表乙", unit="台",
                        quantity=1, sort_order=2),
            # 编号必须全局唯一（见模块 docstring）。
            QuotaEntry(book="TSY", quota_no="TSY9-003", name="装仪表",
                       unit="台", skilled_labor_days=2.0, unskilled_labor_days=0.75,
                       index=""),
        ])
        await db.commit()

        cons_before = await _budget_fingerprint(db, sess.id)
        anchor = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id,
                                      BudgetEntry.quota_no == "INST-1")
        )).scalars().one()

        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="表三丙",
                                  after_record_id=anchor.id, quota_no="TSY9-003"),
            user=type("U", (), {"id": 1})(), db=db,
        )
        assert out["applied"] is True
        assert "表三丙" in out["coord_map"]

        inst = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id,
                                      BudgetEntry.budget_type == "instrument")
            .order_by(BudgetEntry.sort_order, BudgetEntry.id)
        )).scalars().all()
        assert [r.quota_no for r in inst] == ["INST-1", "TSY9-003", "INST-2"]
        # ↑ 位置正误由 quota_no 顺序承担。下面的 [1,2,3] 在 Task 6 之后**恒真**
        #（`_bulk_upsert_sheet` 硬写 `i + 1`），零判别力，保留只为钉住"序列连续"。
        assert [r.sort_order for r in inst] == [1, 2, 3]
        assert all(r.budget_type == "instrument" for r in inst), \
            "表三丙的新行必须落在 instrument 段"
        assert (inst[1].unit, inst[1].skilled_days, inst[1].unskilled_days) == \
            ("台", 2.0, 0.75)

        # 表三甲段（同 session）必须逐字段未动：插表三丙不得重排/污染 construction。
        cons_after = [row for row in await _budget_fingerprint(db, sess.id)
                      if row[1] == "construction"]
        assert cons_after == [row for row in cons_before if row[1] == "construction"], \
            "插表三丙污染了表三甲段"


def test_insert_with_unknown_anchor_400_and_db_untouched():
    """`after_record_id` 指向不存在的 id → 400 unknown_record，且 DB 一字未动。

    纯函数层测过 `unknown_record`，但**端点把 RowOpError 映射成 400** 这条链没测。
    """
    asyncio.run(_insert_with_unknown_anchor())


async def _insert_with_unknown_anchor():
    import app.models  # noqa: F401
    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry, QuotaEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "未知锚点")
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="UA-1", quota_name="甲", unit="项",
                        quantity=1, sort_order=1),
            QuotaEntry(book="TSY", quota_no="TSY9-004", name="锚点缺失用",
                       unit="台", skilled_labor_days=1.0, unskilled_labor_days=0.5,
                       index=""),
        ])
        await db.commit()
        before = await _budget_fingerprint(db, sess.id)

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="insert", sheet="表三甲",
                                      after_record_id=99999999, quota_no="TSY9-004"),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "unknown_record"
        # 最重要的一条：拒绝路径绝不能写库。
        assert await _budget_fingerprint(db, sess.id) == before, \
            "被 400 拒绝的 insert 却改了 DB"


def test_insert_with_cross_sheet_anchor_400_unknown_record():
    """拿**另一张 sheet** 的行 id 当锚点 → 同样 400 unknown_record（抓"坐标串表"回归）。"""
    asyncio.run(_cross_sheet_anchor())


async def _cross_sheet_anchor():
    from sqlalchemy import select

    import app.models  # noqa: F401
    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry, QuotaEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "跨表锚点")
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="XS-C", quota_name="施工", unit="项",
                        quantity=1, sort_order=1),
            BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                        quota_no="XS-I", quota_name="仪表", unit="台",
                        quantity=1, sort_order=1),
            QuotaEntry(book="TSY", quota_no="TSY9-007", name="跨表用",
                       unit="台", skilled_labor_days=1.0, unskilled_labor_days=0.5,
                       index=""),
        ])
        await db.commit()

        cons_row = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id,
                                      BudgetEntry.quota_no == "XS-C")
        )).scalars().one()
        before = await _budget_fingerprint(db, sess.id)

        # 用表三甲行的 id 去插表三丙：该 id 不在表三丙的行集合里 ⇒ unknown_record
        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="insert", sheet="表三丙",
                                      after_record_id=cons_row.id, quota_no="TSY9-007"),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "unknown_record"
        assert await _budget_fingerprint(db, sess.id) == before, \
            "串表的锚点被接受并写库了"


def test_insert_into_empty_sheet():
    """空表插入：该 session 表三甲 0 行，`after_record_id=None` → 插 1 行、序号 1。

    这是用户"生成后补一行"的第一次操作，路径最需保护。
    """
    asyncio.run(_insert_into_empty_sheet())


async def _insert_into_empty_sheet():
    from sqlalchemy import func, select

    import app.models  # noqa: F401
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry, QuotaEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "空表插入")
        db.add(QuotaEntry(book="TSY", quota_no="TSY9-005", name="空表补行", unit="台",
                          skilled_labor_days=1.0, unskilled_labor_days=0.5, index=""))
        await db.commit()

        # 前置：确认该 session 表三甲确实是 0 行，否则下面 len == 1 会退化。
        pre = (await db.execute(
            select(func.count()).select_from(BudgetEntry)
            .where(BudgetEntry.agent_session_id == sess.id,
                   BudgetEntry.budget_type == "construction")
        )).scalar()
        assert pre == 0, "用例自身退化：表三甲不是空的"

        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="表三甲",
                                  after_record_id=None, quota_no="TSY9-005"),
            user=type("U", (), {"id": 1})(), db=db,
        )
        assert out["applied"] is True

        rows = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
            .order_by(BudgetEntry.sort_order)
        )).scalars().all()
        assert len(rows) == 1, "空表插入应恰好落 1 行"
        assert rows[0].quota_no == "TSY9-005"
        assert rows[0].sort_order == 1
        assert rows[0].budget_type == "construction"


# ── HTTP 契约（真实 ASGI 路由 / 依赖注入 / Pydantic / 响应信封）───────────────
# 上面全部用例都**直接调** `preview_row_op(...)`，绕过了 FastAPI 路由层 —— 路径/
# 方法、依赖注入、请求体校验、响应信封一概未验。这里照抄 tests/test_preview_save.py
# 的 httpx.ASGITransport(app=app) + 真 JWT 写法补一条。
API = "/api/agent"


def test_preview_rows_http_contract():
    asyncio.run(_preview_rows_http_contract())


async def _preview_rows_http_contract():
    import httpx
    from sqlalchemy import select

    import app.models  # noqa: F401
    from app.agent.models import AgentSession
    from app.database import async_session, init_db
    from app.main import app
    from app.models import BudgetEntry, QuotaEntry, User
    from app.services.auth import create_access_token

    await init_db()
    transport = httpx.ASGITransport(app=app)
    async with async_session() as db:
        user = User(username="rows-http-user", hashed_password="", display_name="rows")
        db.add(user)
        await db.commit()
        await db.refresh(user)

        sess = AgentSession(user_id=user.id, project_name="rows HTTP 契约",
                            file_path="", equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="HTTP-1", quota_name="HTTP 甲", unit="项",
                        quantity=1, sort_order=1),
            QuotaEntry(book="TSY", quota_no="TSY9-006", name="HTTP 带出", unit="台",
                       skilled_labor_days=1.0, unskilled_labor_days=0.5, index=""),
        ])
        await db.commit()
        anchor = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id,
                                      BudgetEntry.quota_no == "HTTP-1")
        )).scalars().one()
        sid, anchor_id = sess.id, anchor.id
        token = create_access_token({"sub": str(user.id)})

    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            f"{API}/sessions/{sid}/preview/rows", headers=headers,
            json={"op": "insert", "sheet": "表三甲",
                  "after_record_id": anchor_id, "quota_no": "TSY9-006"})
        body = r.json()
        assert r.status_code == 200, body
        assert set(body) == {"snapshot", "editable", "coord_map", "applied",
                             "generated_at"}
        assert body["applied"] is True
        assert "表三甲" in body["coord_map"]

        # 400 走同一条真实路由：缺 quota_no → missing_quota_no（并带 sheet，见 M2）。
        r = await client.post(
            f"{API}/sessions/{sid}/preview/rows", headers=headers,
            json={"op": "insert", "sheet": "表三甲",
                  "after_record_id": anchor_id, "quota_no": None})
        assert r.status_code == 400, r.json()
        assert r.json()["detail"]["rejected"][0]["code"] == "missing_quota_no"
        assert r.json()["detail"]["rejected"][0]["sheet"] == "表三甲"

        # ── delete / move 也走真实路由（Task 8 补：此前 HTTP 契约只覆盖 insert）──
        # ⚠️ 取 id 必须从**响应里的 coord_map** 现取，不能复用上面缓存的 `anchor_id` ——
        # 每次行操作都是整表删光重插、主键不可依赖（可能被复用）。这也正是客户端应
        # 遵循的用法：定位用**当前快照**里的 record_id。
        # ⚠️ `body` 是上面 **insert** 的响应，中间还夹了一次 400 调用。今天成立是因为
        # 那次 400（缺 quota_no）**不碰 DB** ⇒ 行集合未变；但这是顺序敏感的隐式依赖 ——
        # 若将来往中间再插一个会改行的调用，这里必须就地重取（再发一次 insert/GET）。
        ids = [e["record_id"] for e in body["coord_map"]["表三甲"].values()]
        assert len(ids) == 2, body["coord_map"]["表三甲"]

        r = await client.post(
            f"{API}/sessions/{sid}/preview/rows", headers=headers,
            json={"op": "delete", "sheet": "表三甲", "record_id": ids[0]})
        assert r.status_code == 200, r.json()
        assert r.json()["applied"] is True
        left = [e["record_id"] for e in r.json()["coord_map"]["表三甲"].values()]
        assert len(left) == 1, r.json()["coord_map"]["表三甲"]
        # ↓ 只剩 1 行 != 删对了行。`coord_map` 只带 `record_id` / `cols`、不带业务键
        # ⇒ 必须回查 DB 才知道**剩的是哪一行**（删错行同样是 1 行）。
        async with async_session() as db:
            rest = (await db.execute(
                select(BudgetEntry).where(BudgetEntry.agent_session_id == sid)
            )).scalars().all()
        assert [x.quota_no for x in rest] == ["TSY9-006"], \
            f"delete 删错了行（应为插入的那行留下 HTTP-1 之外的那条），实际剩 {rest}"

        # 单行上的 move 是 no-op（有意契约），但**必须**经路由返回 200。
        r = await client.post(
            f"{API}/sessions/{sid}/preview/rows", headers=headers,
            json={"op": "move", "sheet": "表三甲",
                  "record_id": left[0], "direction": "up"})
        assert r.status_code == 200, r.json()

        # 缺 record_id → missing_record_id（Task 8 新增的守卫，同样走真实路由）。
        r = await client.post(
            f"{API}/sessions/{sid}/preview/rows", headers=headers,
            json={"op": "delete", "sheet": "表三甲", "record_id": None})
        assert r.status_code == 400, r.json()
        assert r.json()["detail"]["rejected"][0]["code"] == "missing_record_id"
        # I2（同层其它端点级拒绝都带 `sheet`）：这条也补上，
        # 否则前端拿到 missing_record_id 无法知道是哪个 sheet 的操作。
        assert r.json()["detail"]["rejected"][0]["sheet"] == "表三甲"


# ── Task 8：`delete` / `move` ─────────────────────────────────────────────
# ⚠️ 执行记录（**别当成 TDD 红灯**）：计划 Task 8 Step 2 预期"这些用例改前会失败"，
# **实测不成立**。Task 7 的端点**没有 `op` 白名单守卫**，`plan_row_op` 本来就能处理
# delete/move，端点原样放行并真的落库（Task 7 节末 ⚠️ 已登记）。因此下面的
# delete/move **成功路径**用例是**回归钉住**（此前它们毫无测试保护），不是"先红后绿"。
# 唯一真正需要新代码的是 `record_id is None` 的两条 —— 改前会落到
# `plan_row_op._find_index(work, None)` 抛 `unknown_record`，而不是 `missing_record_id`。


async def _seed_abc(db, name, budget_type="construction"):
    """种三条 A/B/C 行（sort_order 1/2/3、quantity 1/2/3），返回 (sess, {no: row})。

    复用 `_seed_session`（见模块 docstring：本文件共享一套表）；后续按业务键查行一律
    再带 `agent_session_id` 限定，否则与同文件的其它 `quota_no="A"` 用例撞车。
    """
    from sqlalchemy import select

    from app.models import BudgetEntry

    sess = await _seed_session(db, name)
    db.add_all([
        BudgetEntry(agent_session_id=sess.id, budget_type=budget_type,
                    quota_no=no, quota_name=f"{no}名", unit="项",
                    quantity=i, sort_order=i)
        for i, no in enumerate(("A", "B", "C"), start=1)
    ])
    await db.commit()
    rows = (await db.execute(
        select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
        .order_by(BudgetEntry.sort_order)
    )).scalars().all()
    assert [(r.quota_no, r.quantity) for r in rows] == [("A", 1), ("B", 2), ("C", 3)], \
        "用例自身退化：种子行不是按 A/B/C 落库"
    return sess, {r.quota_no: r for r in rows}


async def _budget_rows(db, sess_id):
    """该 session 的 BudgetEntry 全行，按读序（sort_order, id）。"""
    from sqlalchemy import select

    from app.models import BudgetEntry

    return (await db.execute(
        select(BudgetEntry).where(BudgetEntry.agent_session_id == sess_id)
        .order_by(BudgetEntry.sort_order, BudgetEntry.id)
    )).scalars().all()


def test_delete_row():
    asyncio.run(_delete_row())


async def _delete_row():
    import app.models  # noqa: F401

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        sess, by_no = await _seed_abc(db, "删行")
        before = await _budget_fingerprint(db, sess.id)

        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="delete", sheet="表三甲",
                                  record_id=by_no["B"].id),
            user=type("U", (), {"id": 1})(), db=db,
        )
        assert out["applied"] is True
        assert out["snapshot"]["sheetOrder"], "响应必须带完整 snapshot"
        assert "表三甲" in out["coord_map"]

        rows = await _budget_rows(db, sess.id)
        # ↓ 判别断言 #1：位置/顺序
        assert [r.quota_no for r in rows] == ["A", "C"]
        # ↓ 判别断言 #2：被删的行**确实不在了** —— 总数 -1，且本 session 下再无 B。
        # （**不**断言"原 record_id 查不到"：`_bulk_upsert_sheet` 是整表删光重插，
        #  主键会重新分配、SQLite 还可能复用最小 rowid ⇒ 那条恒真/甚至误报，零判别力。）
        assert len(rows) == len(before) - 1, "delete 后总数没有 -1"
        assert "B" not in {r.quota_no for r in rows}, "被删的行还在库里"
        # ↓ 排序序列连续且 1 起始。Task 6 之后 `_bulk_upsert_sheet` 硬写 `i + 1`，
        # 所以这条**恒真、零判别力**（保留只为钉住"序列连续"这个后置条件）。
        assert [r.sort_order for r in rows] == [1, 2]
        # ↓ 判别断言 #3：相邻行除 sort_order 外的字段必须原样（整表删光重插最容易写坏）
        assert [(r.quota_no, r.quota_name, r.quantity) for r in rows] == \
            [("A", "A名", 1), ("C", "C名", 3)], "删行写坏了相邻行的字段"


def test_delete_row_instrument():
    """`delete` 在**表三丙**（`budget_type="instrument"`）上生效，且不碰表三甲段。

    Task 7 的教训（标题写两张表、用例只测一张）不得重犯 —— 见本文件
    `test_insert_instrument_row_fills_from_quota` 的 docstring。
    """
    asyncio.run(_delete_row_instrument())


async def _delete_row_instrument():
    from sqlalchemy import select

    import app.models  # noqa: F401

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "三丙删行")
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="CONS-1", quota_name="施工甲", unit="项",
                        quantity=7, sort_order=1),
            BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                        quota_no="INST-1", quota_name="仪表甲", unit="台",
                        quantity=1, sort_order=1),
            BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                        quota_no="INST-2", quota_name="仪表乙", unit="台",
                        quantity=2, sort_order=2),
            BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                        quota_no="INST-3", quota_name="仪表丙", unit="台",
                        quantity=3, sort_order=3),
        ])
        await db.commit()
        before = await _budget_fingerprint(db, sess.id)
        inst2 = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id,
                                      BudgetEntry.quota_no == "INST-2")
        )).scalars().one()

        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="delete", sheet="表三丙", record_id=inst2.id),
            user=type("U", (), {"id": 1})(), db=db,
        )
        assert out["applied"] is True

        inst = [r for r in await _budget_rows(db, sess.id)
                if r.budget_type == "instrument"]
        assert [r.quota_no for r in inst] == ["INST-1", "INST-3"]
        assert [r.sort_order for r in inst] == [1, 2]      # 恒真，见上一条用例说明
        # 注：此处曾有一条 `assert all(r.budget_type == "instrument" for r in inst)` ——
        # 上面的列表推导**已按该字段过滤**，属纯重言式（零判别力），已删。
        # "没串段"由下面表三甲段的逐字段比对承担。
        assert [(r.quota_no, r.quantity) for r in inst] == [("INST-1", 1), ("INST-3", 3)], \
            "删表三丙写坏了同段相邻行"

        # 表三甲段（同 session）必须逐字段未动。
        cons_after = [row for row in await _budget_fingerprint(db, sess.id)
                      if row[1] == "construction"]
        assert cons_after == [row for row in before if row[1] == "construction"], \
            "删表三丙污染了表三甲段"


def test_move_up():
    asyncio.run(_move("up"))


def test_move_down():
    asyncio.run(_move("down"))


async def _move(direction):
    import app.models  # noqa: F401

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        sess, by_no = await _seed_abc(db, f"移{direction}")
        # up → 移动 C；down → 移动 A（计划 Task 8 的构造）
        target_no = "C" if direction == "up" else "A"

        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="move", sheet="表三甲",
                                  record_id=by_no[target_no].id,
                                  direction=direction),
            user=type("U", (), {"id": 1})(), db=db,
        )
        assert out["applied"] is True
        assert out["snapshot"]["sheetOrder"], "响应必须带完整 snapshot"

        rows = await _budget_rows(db, sess.id)
        expected = ["A", "C", "B"] if direction == "up" else ["B", "A", "C"]
        # ↓ 判别断言 #1：顺序
        assert [r.quota_no for r in rows] == expected
        assert len(rows) == 3, "调序不得增删行"
        # ↓ 排序序列连续且 1 起始 —— **恒真、零判别力**（见 _delete_row 的说明）。
        assert [r.sort_order for r in rows] == [1, 2, 3]
        # ↓ 判别断言 #2：调序只换位置，**字段必须跟着行一起走**（不得串行/写坏）
        assert {r.quota_no: r.quantity for r in rows} == {"A": 1, "B": 2, "C": 3}, \
            "调序把行的字段写坏了（数量没有跟着行走）"


def test_move_instrument():
    """`move` 在**表三丙**上生效，且不碰表三甲段（同 `test_delete_row_instrument`）。"""
    asyncio.run(_move_instrument())


async def _move_instrument():
    from sqlalchemy import select

    import app.models  # noqa: F401

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "三丙移行")
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                        quota_no="CONS-1", quota_name="施工甲", unit="项",
                        quantity=7, sort_order=1),
            BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                        quota_no="INST-1", quota_name="仪表甲", unit="台",
                        quantity=1, sort_order=1),
            BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                        quota_no="INST-2", quota_name="仪表乙", unit="台",
                        quantity=2, sort_order=2),
            BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                        quota_no="INST-3", quota_name="仪表丙", unit="台",
                        quantity=3, sort_order=3),
        ])
        await db.commit()
        before = await _budget_fingerprint(db, sess.id)
        inst1 = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id,
                                      BudgetEntry.quota_no == "INST-1")
        )).scalars().one()

        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="move", sheet="表三丙",
                                  record_id=inst1.id, direction="down"),
            user=type("U", (), {"id": 1})(), db=db,
        )
        assert out["applied"] is True

        inst = [r for r in await _budget_rows(db, sess.id)
                if r.budget_type == "instrument"]
        assert [r.quota_no for r in inst] == ["INST-2", "INST-1", "INST-3"]
        assert {r.quota_no: r.quantity for r in inst} == \
            {"INST-1": 1, "INST-2": 2, "INST-3": 3}

        cons_after = [row for row in await _budget_fingerprint(db, sess.id)
                      if row[1] == "construction"]
        assert cons_after == [row for row in before if row[1] == "construction"], \
            "调表三丙污染了表三甲段"


def test_delete_without_record_id_400():
    """`op="delete"` 且 `record_id is None` → 400 `missing_record_id`，且 DB 一字未动。

    **这是本 Task 唯一确定的新行为**：改前该请求会落到
    `plan_row_op._find_index(work, None)` → 遍历无果后抛 `unknown_record`
    （不是 `missing_record_id`），也就是把"参数缺失"误报成"记录不存在"。
    """
    asyncio.run(_delete_without_record_id())


async def _delete_without_record_id():
    import app.models  # noqa: F401

    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        sess, _ = await _seed_abc(db, "删行缺 id")
        before = await _budget_fingerprint(db, sess.id)

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="delete", sheet="表三甲", record_id=None),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "missing_record_id"
        assert await _budget_fingerprint(db, sess.id) == before, \
            "被 400 拒绝的 delete 却改了 DB"


def test_move_without_record_id_400():
    """`op="move"` 且 `record_id is None` → 400 `missing_record_id`，且 DB 一字未动。"""
    asyncio.run(_move_without_record_id())


async def _move_without_record_id():
    import app.models  # noqa: F401

    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        sess, _ = await _seed_abc(db, "移行缺 id")
        before = await _budget_fingerprint(db, sess.id)

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="move", sheet="表三甲",
                                      record_id=None, direction="up"),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "missing_record_id"
        assert await _budget_fingerprint(db, sess.id) == before, \
            "被 400 拒绝的 move 却改了 DB"


def test_delete_unknown_record_400_and_db_untouched():
    """`delete` 的 `record_id` 指向不存在的 id → 400 `unknown_record`，且 DB 一字未动。

    code 由 `plan_row_op._find_index` 决定（`preview_rows.py`），实为 `unknown_record`。
    """
    asyncio.run(_delete_unknown_record())


async def _delete_unknown_record():
    import app.models  # noqa: F401

    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        sess, _ = await _seed_abc(db, "删行未知")
        before = await _budget_fingerprint(db, sess.id)

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="delete", sheet="表三甲",
                                      record_id=99999999),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "unknown_record"
        assert await _budget_fingerprint(db, sess.id) == before, \
            "被 400 拒绝的 delete 却改了 DB"


def test_move_unknown_record_400_and_db_untouched():
    """`move` 的 `record_id` 不存在 → 400 `unknown_record`，且 DB 一字未动。"""
    asyncio.run(_move_unknown_record())


async def _move_unknown_record():
    import app.models  # noqa: F401

    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        sess, _ = await _seed_abc(db, "移行未知")
        before = await _budget_fingerprint(db, sess.id)

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="move", sheet="表三甲",
                                      record_id=99999999, direction="up"),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "unknown_record"
        assert await _budget_fingerprint(db, sess.id) == before, \
            "被 400 拒绝的 move 却改了 DB"


def test_move_bad_direction_400_and_db_untouched():
    """`direction` 非法（例 `"sideways"`）→ 400 `bad_direction`，且 DB 一字未动。

    code 由 `plan_row_op`（`preview_rows.py` 的 `_MOVE_DIRECTIONS`）决定。
    """
    asyncio.run(_move_bad_direction())


async def _move_bad_direction():
    import app.models  # noqa: F401

    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        sess, by_no = await _seed_abc(db, "移行坏方向")
        before = await _budget_fingerprint(db, sess.id)

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="move", sheet="表三甲",
                                      record_id=by_no["B"].id,
                                      direction="sideways"),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "bad_direction"
        assert await _budget_fingerprint(db, sess.id) == before, \
            "被 400 拒绝的 move 却改了 DB"


def test_move_beyond_edge_is_noop():
    """边界：首行 `up` / 末行 `down` → **no-op，不是 400**（有意契约）。

    `plan_row_op` 的 move 分支对越界下标**显式不打乱**并注「边界：原地不动，不算错误」
    —— 用户点第一行的"上移"不该报错。这里把该契约钉住。
    ⚠️ 但端点**仍会**走 `_bulk_upsert_sheet`（整表删光重插）⇒ **主键不可依赖**：
    在某一时刻的隔离库上曾实测 delete 场景**可能复用**被删行的 id
    （`[(1,A),(2,B),(3,C)]` → `[(1,A),(2,C)]`）—— 这依赖 rowid 上界，在共享 `DATA_DIR`
    里未必逐位复现，**因此不可依赖**（结论不变），
    在 move 场景则**保持不变** —— 所以既不能断言"原 record_id 查不到"，也不能断言
    "DB 一字未动"（`_budget_fingerprint` 含 id）。只能断言**顺序与字段未变** ——
    那才是 no-op 的可观测语义。
    """
    asyncio.run(_move_beyond_edge())


async def _move_beyond_edge():
    from sqlalchemy import select

    import app.models  # noqa: F401

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess, _ = await _seed_abc(db, "移行越界")
        user = type("U", (), {"id": 1})()

        for target_no, direction in (("A", "up"), ("C", "down")):
            # 每次操作后主键**不可依赖**（整表重写、可能被复用），必须重新查（见 docstring）
            target = (await db.execute(
                select(BudgetEntry).where(
                    BudgetEntry.agent_session_id == sess.id,
                    BudgetEntry.quota_no == target_no)
            )).scalars().one()
            out = await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="move", sheet="表三甲",
                                      record_id=target.id, direction=direction),
                user=user, db=db,
            )
            assert out["applied"] is True, \
                f"{target_no} 的 {direction} 被当成错误拒绝了（应是有意 no-op）"
            rows = await _budget_rows(db, sess.id)
            assert [r.quota_no for r in rows] == ["A", "B", "C"], \
                f"越界 {direction} 不该改变顺序"
            assert {r.quota_no: r.quantity for r in rows} == \
                {"A": 1, "B": 2, "C": 3}, f"越界 {direction} 写坏了字段"


# ── C1（Critical）：空载荷 bulk-upsert 漏 `budget_type` 过滤 → 静默删掉另一段 ──────
# 表三甲（construction）与表三丙（instrument）**共用一张** `budget_entries` 表，
# 靠 `budget_type` 分段。空载荷时无法从 `entries` 推断分段 ⇒ 修前只按 session 删，
# 把同 session 的**另一段**一起删光。可达路径：`/preview/rows` 的 delete 删掉某段
# **最后一行** ⇒ 该段载荷变空。


async def _seed_two_segments(db, name):
    """一个 session、两条**不同段**的行（各段唯一一行），返回 (sess, {budget_type: row})。

    `quota_no` 取本文件唯一的值（模块 docstring：种子业务键必须全局唯一）。
    """
    from sqlalchemy import select

    from app.models import BudgetEntry

    sess = await _seed_session(db, name)
    db.add_all([
        BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                    quota_no="C1甲", quota_name="甲段唯一行", unit="项",
                    quantity=1, sort_order=1),
        BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                    quota_no="C1丙", quota_name="丙段唯一行", unit="台",
                    quantity=1, sort_order=1),
    ])
    await db.commit()
    rows = (await db.execute(
        select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
    )).scalars().all()
    assert len(rows) == 2, "用例自身退化：两段种子行没插进去"
    return sess, {r.budget_type: r for r in rows}


def test_delete_last_row_of_a_segment_keeps_other_segment():
    asyncio.run(_delete_last_row_of_a_segment("表三甲"))


def test_delete_last_row_of_other_segment_keeps_first():
    """对称方向：删表三丙的唯一一行 ⇒ 表三甲段必须还在。"""
    asyncio.run(_delete_last_row_of_a_segment("表三丙"))


async def _delete_last_row_of_a_segment(sheet):
    import app.models  # noqa: F401

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db

    doomed = {"表三甲": "construction", "表三丙": "instrument"}[sheet]
    survivor = "instrument" if doomed == "construction" else "construction"

    await init_db()
    async with async_session() as db:
        sess, by_type = await _seed_two_segments(db, f"删末行{sheet}")
        # delete 掉该段的**唯一**一行 ⇒ 该段载荷变成空列表（C1 的入口）
        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="delete", sheet=sheet,
                                  record_id=by_type[doomed].id),
            user=type("U", (), {"id": 1})(), db=db,
        )
        # ⚠️ 冒烟检查、非判别断言（`applied` 在端点里硬编码 True）——
        # 判别力在下面的 DB 回查。
        assert out["applied"] is True

        left = await _budget_rows(db, sess.id)
        # ↓ 判别断言：不只总数，还要断言**剩的是哪一段**
        assert [r.budget_type for r in left] == [survivor], (
            f"删 {sheet} 的最后一行把同 session 的 {survivor} 段一并删了"
            "（空载荷分支漏了 budget_type 过滤）")
        assert [r.quota_no for r in left] == \
            [{"construction": "C1甲", "instrument": "C1丙"}[survivor]], \
            "剩下的行不是另一段那一行"


def test_empty_bulk_upsert_without_budget_type_400_and_db_untouched():
    """空载荷 + 未指定分段 ⇒ 400 `missing_budget_type`，且 DB 一字未动。

    空载荷无法从 `entries` 推断分段，宁可拒绝也不能猜 —— 猜错就是静默删掉另一段。
    """
    asyncio.run(_empty_bulk_upsert_without_budget_type())


async def _empty_bulk_upsert_without_budget_type():
    import app.models  # noqa: F401
    from fastapi import HTTPException

    from app.api.budget_entries import BulkUpsertRequest, bulk_upsert
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        sess, _ = await _seed_two_segments(db, "空载荷缺分段")
        before = await _budget_fingerprint(db, sess.id)

        with pytest.raises(HTTPException) as e:
            await bulk_upsert(
                session_id=sess.id,
                req=BulkUpsertRequest(entries=[], budget_type=None),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "missing_budget_type"
        assert await _budget_fingerprint(db, sess.id) == before, \
            "被 400 拒绝的空载荷却改了 DB"


# ── Task 9：表四主材（分段）/ 表四设备（继承大类）的 insert ─────────────────────
# 三张表此前都走 `insert_not_supported_yet`（400）。本 Task 补上主材/设备两条分支；
# 细表的 insert 留 Task 10。业务键取全局唯一（模块 docstring），查行带 session 限定。


def test_insert_material_row_honours_supply_type():
    """锚点在甲供段、选乙供 → 落到乙供段末尾（spec §7.1）。"""
    asyncio.run(_insert_material_cross_segment())


async def _insert_material_cross_segment():
    from sqlalchemy import select

    import app.models  # noqa: F401
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetMaterialEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "主材插行")
        db.add_all([
            BudgetMaterialEntry(agent_session_id=sess.id, material_name="MAT-甲1",
                                material_spec="", unit="条", supply_type="甲供材料",
                                material_category="光缆", sort_order=1),
            BudgetMaterialEntry(agent_session_id=sess.id, material_name="MAT-甲2",
                                material_spec="", unit="条", supply_type="甲供材料",
                                material_category="光缆", sort_order=2),
            BudgetMaterialEntry(agent_session_id=sess.id, material_name="MAT-乙1",
                                material_spec="", unit="条", supply_type="乙供材料",
                                material_category="电缆", sort_order=3),
        ])
        await db.commit()
        # 按业务键查行必须带 agent_session_id 限定（见模块 docstring）。
        anchor = (await db.execute(
            select(BudgetMaterialEntry)
            .where(BudgetMaterialEntry.agent_session_id == sess.id,
                   BudgetMaterialEntry.material_name == "MAT-甲1")
        )).scalars().one()

        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="表四主材",
                                  after_record_id=anchor.id,
                                  supply_type="乙供材料"),
            user=type("U", (), {"id": 1})(), db=db,
        )
        assert out["applied"] is True
        assert out["snapshot"]["sheetOrder"], "响应必须带完整 snapshot"
        assert "表四主材" in out["coord_map"]

        rows = (await db.execute(
            select(BudgetMaterialEntry)
            .where(BudgetMaterialEntry.agent_session_id == sess.id)
            .order_by(BudgetMaterialEntry.sort_order)
        )).scalars().all()
        # ↓ 判别断言：新行（`material_name=""`）落到**乙供段末尾**，而不是锚点之后。
        assert [r.material_name for r in rows] == \
            ["MAT-甲1", "MAT-甲2", "MAT-乙1", ""]
        # ↓ 新行是"空的、等用户填"，分段取自请求；既有行一字未动。
        assert rows[3].supply_type == "乙供材料"
        assert rows[3].quantity == 0
        assert [r.supply_type for r in rows[:3]] == \
            ["甲供材料", "甲供材料", "乙供材料"]


def test_insert_equipment_inherits_anchor_category():
    """新行必须继承锚点行的大类。"""
    asyncio.run(_insert_equipment_inherits())


async def _insert_equipment_inherits():
    from sqlalchemy import select

    import app.models  # noqa: F401
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEquipmentEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "设备插行")
        db.add_all([
            BudgetEquipmentEntry(agent_session_id=sess.id, equipment_name="EQ-二1",
                                 equipment_spec="", unit="台", equipment_category="二",
                                 needs_installation=True, sort_order=1),
            BudgetEquipmentEntry(agent_session_id=sess.id, equipment_name="EQ-三1",
                                 equipment_spec="", unit="台", equipment_category="三",
                                 needs_installation=True, sort_order=2),
        ])
        await db.commit()
        anchor = (await db.execute(
            select(BudgetEquipmentEntry)
            .where(BudgetEquipmentEntry.agent_session_id == sess.id,
                   BudgetEquipmentEntry.equipment_name == "EQ-二1")
        )).scalars().one()

        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="表四设备",
                                  after_record_id=anchor.id),
            user=type("U", (), {"id": 1})(), db=db,
        )
        assert out["applied"] is True
        assert "表四设备" in out["coord_map"]

        rows = (await db.execute(
            select(BudgetEquipmentEntry)
            .where(BudgetEquipmentEntry.agent_session_id == sess.id)
            .order_by(BudgetEquipmentEntry.sort_order)
        )).scalars().all()
        assert [r.equipment_name for r in rows] == ["EQ-二1", "", "EQ-三1"]
        assert rows[1].equipment_category == "二", "新行必须继承锚点行的大类"


def test_insert_equipment_without_category_anchor_is_400():
    """锚点无大类 → 400（不猜）。"""
    asyncio.run(_insert_equipment_400())


async def _insert_equipment_400():
    from sqlalchemy import select

    import app.models  # noqa: F401
    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEquipmentEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "设备无大类")
        db.add(BudgetEquipmentEntry(agent_session_id=sess.id,
                                    equipment_name="EQ-裸行",
                                    equipment_spec="", unit="台",
                                    equipment_category="", needs_installation=True,
                                    sort_order=1))
        await db.commit()
        anchor = (await db.execute(
            select(BudgetEquipmentEntry)
            .where(BudgetEquipmentEntry.agent_session_id == sess.id,
                   BudgetEquipmentEntry.equipment_name == "EQ-裸行")
        )).scalars().one()

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="insert", sheet="表四设备",
                                      after_record_id=anchor.id),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "unknown_category"
        # 拒绝路径绝不能写库（只有种子那一行）。
        left = (await db.execute(
            select(BudgetEquipmentEntry)
            .where(BudgetEquipmentEntry.agent_session_id == sess.id)
        )).scalars().all()
        assert [r.equipment_name for r in left] == ["EQ-裸行"], \
            "被 400 拒绝的 insert 却改了 DB"


# ── Task 9 审查补：两个端点级拒绝路径的覆盖 + 一处已知限制 ────────────────────

def test_insert_material_without_supply_type_400_and_db_untouched():
    """表四主材 `insert` 缺 `supply_type` → 400 `missing_supply_type`，且 DB 一字未动。

    Task 9 新增的三个端点级 code 里，只有这条此前**没有任何用例覆盖**
    （另两个已由 `test_insert_equipment_without_category_anchor_is_400` 与
    正常路径用例钉住）。
    """
    asyncio.run(_insert_material_without_supply_type())


async def _insert_material_without_supply_type():
    from fastapi import HTTPException
    from sqlalchemy import select

    import app.models  # noqa: F401
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetMaterialEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "主材缺分段")
        db.add(BudgetMaterialEntry(
            agent_session_id=sess.id, material_name="MAT-甲", material_spec="",
            unit="条", quantity=1, unit_price=0, supply_type="甲供材料",
            material_category="光缆", remark="", sort_order=1))
        await db.commit()
        anchor = (await db.execute(
            select(BudgetMaterialEntry).where(
                BudgetMaterialEntry.agent_session_id == sess.id,
                BudgetMaterialEntry.material_name == "MAT-甲")
        )).scalars().one()

        # ⚠️ 必须按**被操作的那张表**取快照：`_budget_fingerprint` 只查 `BudgetEntry`，
        # 而本 session 里全是主材行 ⇒ 用它比对会 `[] == []` **恒真**、零判别力（审查 I-1）。
        before = await _sheet_snapshot(db, BudgetMaterialEntry, MAT_COLS, sess.id)
        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="insert", sheet="表四主材",
                                      after_record_id=anchor.id),   # 刻意不给 supply_type
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "missing_supply_type"
        assert e.value.detail["rejected"][0]["sheet"] == "表四主材"
        # 下面这条**不是**恒真：右侧写死了种子行，被写坏/被多插一行都会红。
        assert await _sheet_snapshot(db, BudgetMaterialEntry, MAT_COLS, sess.id) == before == [
            ("MAT-甲", "条", 1, "甲供材料", "光缆", "", 1)], \
            "被 400 拒绝的 insert 却改了 DB（或种子行被写坏）"


def test_insert_equipment_at_head_without_anchor_is_400():
    """⚠️ 钉住当前行为（**已知限制**，不是缺陷复现）。表四设备"插到最前"被 400 拒。

    表四设备的新行必须**继承锚点行的大类**；而 `after_record_id=None`（"插到最前"）
    没有锚点 ⇒ 无可继承的大类 ⇒ 按 spec §7.2「不猜」返回 400 `unknown_category`。
    **代价**：表四设备目前**无法插到整表最前**（即使表里已有带大类的行）。
    **不对称**：同为分段表的表四主材，`after_record_id=None` 是**合法**的（落到该
    `supply_type` 段末尾）。两表行为不对称属**已知产品行为**；若要改成"无锚点时继承
    首行大类"，须先做产品决策 —— 那时这条用例应当变红，正是它的作用。
    """
    asyncio.run(_insert_equipment_at_head())


async def _insert_equipment_at_head():
    from fastapi import HTTPException

    import app.models  # noqa: F401
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEquipmentEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "设备插到最前")
        db.add(BudgetEquipmentEntry(
            agent_session_id=sess.id, equipment_name="EQ-二1", equipment_spec="",
            unit="台", quantity=1, unit_price=0, material_code="",
            needs_installation=True, category_group="", equipment_category="二",
            remark="", sort_order=1))
        await db.commit()

        # ⚠️ 同主材那条：必须按被操作的表取快照。`_budget_fingerprint` 只查
        # `BudgetEntry`，在只有设备行的 session 上会 `[] == []` 恒真（审查 I-1）。
        before = await _sheet_snapshot(db, BudgetEquipmentEntry, EQ_COLS, sess.id)
        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="insert", sheet="表四设备",
                                      after_record_id=None),      # "插到最前"
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "unknown_category"
        # 右侧写死了种子行 ⇒ 非恒真（被多插一行或被写坏都会红）。
        assert await _sheet_snapshot(db, BudgetEquipmentEntry, EQ_COLS, sess.id) == before == [
            ("EQ-二1", "台", 1, "二", "", 1)], \
            "被 400 拒绝的 insert 却改了 DB（或种子行被写坏）"


def test_insert_equipment_unknown_anchor_400_and_db_untouched():
    """表四设备的**端点级** `unknown_record`：锚点 id 不在本表 ⇒ 400。

    与既有 `unknown_record` 用例的区别：那条走**纯函数层**（`plan_row_op._find_index`
    在表三丙上抛）；这条是 `preview_row_op` **自己在端点里 raise** 的分支
    （`grouped[sheet].get(after_record_id)` 取不到锚点），此前无覆盖（审查 I-2）。
    """
    asyncio.run(_insert_equipment_unknown_anchor())


async def _insert_equipment_unknown_anchor():
    from fastapi import HTTPException

    import app.models  # noqa: F401
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEquipmentEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "设备锚点不存在")
        db.add(BudgetEquipmentEntry(
            agent_session_id=sess.id, equipment_name="EQ-唯一", equipment_spec="",
            unit="台", quantity=1, unit_price=0, material_code="",
            needs_installation=True, category_group="", equipment_category="一",
            remark="", sort_order=1))
        await db.commit()

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="insert", sheet="表四设备",
                                      after_record_id=99999999),   # 不存在的锚点
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        rejected = e.value.detail["rejected"][0]
        assert rejected["code"] == "unknown_record"
        # ⚠️ 钉住"这是**端点直抛**的分支"：纯函数层透传的 `unknown_record` 带 `detail`、
        # **不带** `sheet`；端点直抛的带 `sheet`、**不带** `detail`。只断言 code 无法区分两层
        #（若两条守卫同时被删，纯函数层会抛出**同名** code，用例仍绿）—— 审查 I-2 加固。
        assert rejected["sheet"] == "表四设备"
        assert "detail" not in rejected

        assert await _sheet_snapshot(db, BudgetEquipmentEntry, EQ_COLS, sess.id) == [
            ("EQ-唯一", "台", 1, "一", "", 1)], \
            "被 400 拒绝的 insert 却改了 DB（或种子行被写坏）"


# ── Task 10：集成工作量细表 insert + 拒绝路径与 DB 不变性 ───────────────────────
# 细表新行的"单位工日"必须由**该表自己的**参照库解析带出（属性系数语义只应有一处定义）。
# 业务键取全局唯一（模块 docstring），查行一律带 agent_session_id 限定。


def test_insert_workload_row_resolves_unit_days():
    """在锚点行之后插入细表新行，`unit` / `unit_days` 由集成定额库解析带出。"""
    asyncio.run(_insert_workload_resolves())


async def _insert_workload_resolves():
    from sqlalchemy import select

    import app.models  # noqa: F401
    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import IntegrationWorkQuota, IntegrationWorkloadEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "细表插行")
        db.add_all([
            # 可解析的集成定额：新增系数 1.0 × 基准 2.5 ⇒ 单位工日 2.5。
            # work_item 取全局唯一值（本文件及其它测试文件均无同名行 ⇒ /resolve 唯一命中）。
            IntegrationWorkQuota(stage="实施", category="硬件设备类",
                                 item_name="交换机集成", grade="", unit="台",
                                 work_item="调测交换机", base_days=2.5,
                                 attr_new=1.0, rule_notes="", source_doc=""),
            IntegrationWorkloadEntry(agent_session_id=sess.id, sort_order=1,
                                     device_name="设备1", work_item="已有项",
                                     attr="新增", unit="台", quantity=1,
                                     unit_days=1.0, total_days=1.0),
        ])
        await db.commit()
        anchor = (await db.execute(
            select(IntegrationWorkloadEntry)
            .where(IntegrationWorkloadEntry.agent_session_id == sess.id)
        )).scalars().one()

        out = await preview_row_op(
            session_id=sess.id,
            req=PreviewRowRequest(op="insert", sheet="集成工作量细表",
                                  after_record_id=anchor.id,
                                  work_item="调测交换机", attr="新增"),
            user=type("U", (), {"id": 1})(), db=db,
        )
        assert out["applied"] is True
        assert out["snapshot"]["sheetOrder"], "响应必须带完整 snapshot"
        assert "集成工作量细表" in out["coord_map"]

        rows = (await db.execute(
            select(IntegrationWorkloadEntry)
            .where(IntegrationWorkloadEntry.agent_session_id == sess.id)
            .order_by(IntegrationWorkloadEntry.sort_order)
        )).scalars().all()
        assert len(rows) == 2
        # ↓ 序列连续（Task 6 起 `_bulk_upsert_sheet` 硬写 `i + 1`，恒真，保留只为钉住后置条件）
        assert [r.sort_order for r in rows] == [1, 2]
        # ↓ 判别断言：新行的业务字段
        assert rows[1].work_item == "调测交换机"
        assert rows[1].attr == "新增"
        assert rows[1].unit == "台", "单位也应由参照库带出"
        assert rows[1].unit_days == 2.5, "单位工日应由参照库解析带出"
        assert rows[1].quantity == 0, "新行必须是空的，数量等用户填"
        # ↓ 既有锚点行一字未动（整表删光重插最易写坏）
        assert (rows[0].device_name, rows[0].unit_days) == ("设备1", 1.0), \
            "插行不得改动既有行"


def test_unknown_record_is_400_and_db_unchanged():
    """`delete` 的 `record_id` 不存在 → 400 `unknown_record`，且 DB 一字未动。"""
    asyncio.run(_unknown_record_400())


async def _unknown_record_400():
    import app.models  # noqa: F401
    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "未知记录")
        db.add(BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                           quota_no="UR-1", quota_name="甲", unit="项",
                           quantity=1, sort_order=1))
        await db.commit()

        # 复用 `_sheet_snapshot`（按被操作的表取全字段快照）：`_budget_fingerprint` 只查
        # `BudgetEntry`，在只有细表行的 session 上会 `[] == []` **恒真**、零判别力（Task 9 审查 I-1）。
        before = await _sheet_snapshot(db, BudgetEntry, BE_COLS, sess.id)
        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="delete", sheet="表三甲",
                                      record_id=99999999),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        assert e.value.detail["rejected"][0]["code"] == "unknown_record"
        # 右侧写死了种子行 ⇒ 非恒真（被多插一行或被写坏都会红）。
        assert await _sheet_snapshot(db, BudgetEntry, BE_COLS, sess.id) == before == [
            ("UR-1", "甲", "项", 1, 0, 0, "construction", 1)], \
            "被 400 拒绝的 delete 却改了 DB（或种子行被写坏）"


def test_unknown_quota_no_is_400():
    """表三甲 `insert` 的 `quota_no` 在参照库查不到 → 400 `quota_not_found`。"""
    asyncio.run(_unknown_quota_400())


async def _unknown_quota_400():
    import app.models  # noqa: F401
    from fastapi import HTTPException
    from sqlalchemy import select

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "无定额")
        # 种一行 ⇒ "DB 未动"才不是 `[] == []` 的恒真断言。
        db.add(BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                           quota_no="UQ-1", quota_name="甲", unit="项",
                           quantity=1, sort_order=1))
        await db.commit()
        before = await _sheet_snapshot(db, BudgetEntry, BE_COLS, sess.id)

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="insert", sheet="表三甲",
                                      after_record_id=None, quota_no="NOPE-999"),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        rejected = e.value.detail["rejected"][0]
        assert rejected["code"] == "quota_not_found"
        assert rejected["quota_no"] == "NOPE-999", "端点级拒绝应带定位用业务键"
        assert await _sheet_snapshot(db, BudgetEntry, BE_COLS, sess.id) == before, \
            "被 400 拒绝的 insert 却改了 DB"
        assert (await db.execute(select(BudgetEntry).where(
            BudgetEntry.agent_session_id == sess.id))).scalars().all() != []


def test_unknown_sheet_is_400():
    """`sheet` 不在五张表内 → 400 `unknown_sheet`。"""
    asyncio.run(_unknown_sheet_400())


async def _unknown_sheet_400():
    import app.models  # noqa: F401
    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "无此表")
        db.add(BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                           quota_no="US-1", quota_name="甲", unit="项",
                           quantity=1, sort_order=1))
        await db.commit()
        before = await _sheet_snapshot(db, BudgetEntry, BE_COLS, sess.id)

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="delete", sheet="表五", record_id=1),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        rejected = e.value.detail["rejected"][0]
        assert rejected["code"] == "unknown_sheet"
        assert rejected["sheet"] == "表五"
        assert await _sheet_snapshot(db, BudgetEntry, BE_COLS, sess.id) == before, \
            "被 400 拒绝的 delete 却改了 DB"


def test_missing_work_item_is_400():
    """细表 `insert` 缺 `work_item` → 400 `missing_work_item`。

    ⚠️ Task 10 **新增的 code 之一**，交付时**零测试覆盖**（代码质量审查 I-2 指出：
    该 Task 挑的三条拒绝用例里唯一重复的恰好是 `unknown_record`，而两个**新 code** 反而没测）。
    """
    asyncio.run(_missing_work_item_400())


async def _missing_work_item_400():
    import app.models  # noqa: F401
    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "细表缺工项")
        db.add(BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                           quota_no="MW-1", quota_name="甲", unit="项",
                           quantity=1, sort_order=1))
        await db.commit()
        before = await _sheet_snapshot(db, BudgetEntry, BE_COLS, sess.id)

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="insert", sheet="集成工作量细表",
                                      after_record_id=None),   # 刻意不给 work_item
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        rejected = e.value.detail["rejected"][0]
        assert rejected["code"] == "missing_work_item"
        assert rejected["sheet"] == "集成工作量细表"
        assert await _sheet_snapshot(db, BudgetEntry, BE_COLS, sess.id) == before, \
            "被 400 拒绝的 insert 却改了 DB"


def test_workload_unresolved_multihit_passes_cause_message():
    """细表 `insert` 的 `work_item` **多命中**（同名跨 item_name）→ 400 `workload_unresolved`，
    且 `detail` 必须是**解析层透传的成因**，不是那句会误导的固定文案。

    ⚠️ 这条**同时钉住两件事**：
    ① Task 10 的**第二个新 code**（`workload_unresolved`）此前零覆盖（审查 I-2）；
    ② 审查 I-1 的修复 —— 修前 `_resolve_workload_or_400` 丢弃 `hit.message`、用固定文案
       "…解析不出单位工日"，把"需要消歧"说成了"参照库缺数据"。**本用例在修前会红**
       （断言 `"消歧" in detail` 不成立），这正是它的判别力所在。
    """
    asyncio.run(_workload_unresolved_multihit())


async def _workload_unresolved_multihit():
    import app.models  # noqa: F401
    from fastapi import HTTPException

    from app.api.agent import PreviewRowRequest, preview_row_op
    from app.database import async_session, init_db
    from app.models import BudgetEntry, IntegrationWorkQuota

    await init_db()
    async with async_session() as db:
        sess = await _seed_session(db, "细表多命中")
        db.add(BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                           quota_no="WU-1", quota_name="甲", unit="项",
                           quantity=1, sort_order=1))
        # 同名 work_item 跨两个 item_name ⇒ 解析层 `ok=False`（它**不猜**）
        common = dict(stage="实施", category="硬件", work_item="歧义集成项",
                      grade="", unit="台", base_days=1.0, attr_new=1.0,
                      attr_reloc=0.5, attr_expand=None, attr_online=None,
                      rule_notes="", source_doc="")
        db.add_all([
            IntegrationWorkQuota(item_name="歧义A", **common),
            IntegrationWorkQuota(item_name="歧义B", **common),
        ])
        await db.commit()
        before = await _sheet_snapshot(db, BudgetEntry, BE_COLS, sess.id)

        with pytest.raises(HTTPException) as e:
            await preview_row_op(
                session_id=sess.id,
                req=PreviewRowRequest(op="insert", sheet="集成工作量细表",
                                      after_record_id=None,
                                      work_item="歧义集成项", attr="新增"),
                user=type("U", (), {"id": 1})(), db=db,
            )
        assert e.value.status_code == 400
        rejected = e.value.detail["rejected"][0]
        assert rejected["code"] == "workload_unresolved"
        assert rejected["work_item"] == "歧义集成项"
        assert "消歧" in rejected["detail"], \
            "必须透传解析层的成因（'多命中需消歧'），否则用户会被引向'参照库缺数据'的错误方向"
        assert await _sheet_snapshot(db, BudgetEntry, BE_COLS, sess.id) == before, \
            "被 400 拒绝的 insert 却改了 DB"


# ── 跨 Task 待办核销（Task 6 登记 / Task 8 复核）：`list_workload` 预填分支 0 基序号 ──


def test_workload_prefill_sort_order_is_one_based():
    """`list_workload` 的**无录入预填分支**此前返回 0 基 `sort_order=i`，与本项目
    "1 起始"约定不符（该分支只在内存拼装、不落库）。本用例把它钉成 1 起始。"""
    asyncio.run(_workload_prefill_one_based())


async def _workload_prefill_one_based():
    import app.models  # noqa: F401
    from app.agent.models import AgentSession
    from app.api.integration_workload import list_workload
    from app.database import async_session, init_db

    await init_db()
    async with async_session() as db:
        # 该 session 没有任何细表 DB 行 ⇒ 走内存预填分支（`prefill_workload_entries`）。
        # equipment_type 取未映射值（optical_module）⇒ 不需要任何集成定额种子行也能出预填行。
        sess = AgentSession(
            user_id=1, project_name="预填序号", file_path="",
            equipment_confirmed=[
                {"name": "预填A", "equipment_type": "optical_module",
                 "include_in_budget": True, "quantity": 1, "unit": "个"},
                {"name": "预填B", "equipment_type": "optical_module",
                 "include_in_budget": True, "quantity": 1, "unit": "个"},
            ])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)

        out = await list_workload(sess.id, type("U", (), {"id": 1})(), db)
        # 前置：确实走了预填分支且顺序＝设备顺序（否则下面的序号断言退化）
        assert [r.device_name for r in out] == ["预填A", "预填B"], \
            "用例自身退化：预填分支未产出 2 行"
        assert [r.sort_order for r in out] == [1, 2], \
            "预填分支的 sort_order 必须 1 起始（此前是 0 基 i）"
