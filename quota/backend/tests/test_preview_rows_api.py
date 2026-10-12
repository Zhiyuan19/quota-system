"""行操作与「读/写顺序对齐」的测试。

不变量：`bulk_replace_sheet` 是「整表重写」的唯一写入路径，它必须把行按
**载荷顺序**（即读出来的顺序）重写成 1 起始的连续 `sort_order`，且不得改变顺序。
四条分支各自独立、只改一条不算改完 —— 所以下面每个分支各钉一条用例。

⚠️ **判别断言是「`orders == [1, 2]`」这一条，不是 `after == before`。**
改前的写法（`sort_order=r.sort_order or 0`）会把读序原样写回，所以
`after == before` **在改前也成立**（顺序本来就没被动过，被动的只是序号值）。
它守住的是另一件事：归一化**不得**改变顺序（即 `i + 1` 必须按载荷顺序给）。
删掉 `orders` 断言会让本文件四条用例**全部退化成恒真** —— 别删。

**测试隔离约定（本文件必读）**：`tests/conftest.py` 只在**进程**级隔离一个临时
`DATA_DIR`（`os.environ.setdefault` 在 conftest 导入时执行一次）⇒ 本文件与其余测试
文件**共享**同一套表。因此：
- 往 `quota_entries` 种子数据时**编号必须全局唯一** —— 同名会让他文件"只命中一条"
  的断言凭空多出一条。
- 按业务键（如 `quota_no`）查 `budget_entries` 时**必须**用 `agent_session_id` 限定，
  否则本文件内部就会 `MultipleResultsFound`。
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


async def _save_and_read_back(model, name_attr, sheet, build_rows, project):
    """建 legacy 行 → 走 `bulk_replace_sheet`（含 detach，与端点同一写入路径）保存 → 读回。

    输入刻意做两件事，否则断言会退化：
    ① `sort_order` **不是** 1 起始的连续序号（改前传旧值、改后归一，结果才可分）；
    ② `sort_order` 的顺序与 `id` 的顺序**相反**（否则"按 id 排"与"按 sort_order 排"
      结果一致，`before == after` 恒真，抓不到任何顺序回归）。

    返回 `(before, after, orders)`。**判别旧/新代码的是 `orders`**（见模块 docstring）。
    """
    from sqlalchemy import select

    import app.models  # noqa: F401  必须：init_db 的 create_all 只建 metadata 已知的表
    from app.api.preview_helpers import bulk_replace_sheet, detach_rows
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

        # 与端点同一写入路径：先 detach 即将被删的 ORM 对象，再整表重写（不提交）。
        detach_rows(db, list(by_order))
        await bulk_replace_sheet(db, sess.id, sheet, list(by_order))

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
    """空载荷 = 把该表删空，是整表重写的合法操作，也是"按位置归一化"的边界。

    这条**不是**缺陷复现（`enumerate([])` 空转、端点在空载荷下删光不插），钉的是
    边界语义：不得抛异常，且确实清空（而不是悄悄保留旧行）。
    """
    asyncio.run(_empty_rows_clears())


async def _empty_rows_clears():
    from sqlalchemy import func, select

    import app.models  # noqa: F401
    from app.api.preview_helpers import bulk_replace_sheet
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

        await bulk_replace_sheet(db, sess.id, "表三甲", [])

        left = (await db.execute(
            select(func.count()).select_from(M)
            .where(M.agent_session_id == sess.id)
        )).scalar()
        assert left == 0, "空载荷应把该表清空（既不抛异常，也不保留旧行）"


# ── C1（Critical）：空载荷 bulk-upsert 漏 `budget_type` 过滤 → 静默删掉另一段 ──────
# 表三甲（construction）与表三丙（instrument）**共用一张** `budget_entries` 表，
# 靠 `budget_type` 分段。空载荷时无法从 `entries` 推断分段 ⇒ 修前只按 session 删，
# 把同 session 的**另一段**一起删光。可达路径：把某段**最后一行**删掉 ⇒ 该段载荷变空。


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


async def _budget_rows(db, sess_id):
    """该 session 的 BudgetEntry 全行，按读序（sort_order, id）。"""
    from sqlalchemy import select

    from app.models import BudgetEntry

    return (await db.execute(
        select(BudgetEntry).where(BudgetEntry.agent_session_id == sess_id)
        .order_by(BudgetEntry.sort_order, BudgetEntry.id)
    )).scalars().all()


def test_delete_last_row_of_a_segment_keeps_other_segment():
    asyncio.run(_delete_last_row_of_a_segment("表三甲"))


def test_delete_last_row_of_other_segment_keeps_first():
    """对称方向：删表三丙的唯一一行 ⇒ 表三甲段必须还在。"""
    asyncio.run(_delete_last_row_of_a_segment("表三丙"))


async def _delete_last_row_of_a_segment(sheet):
    import app.models  # noqa: F401

    from app.api.preview_helpers import bulk_replace_sheet
    from app.database import async_session, init_db

    doomed = {"表三甲": "construction", "表三丙": "instrument"}[sheet]
    survivor = "instrument" if doomed == "construction" else "construction"

    await init_db()
    async with async_session() as db:
        sess, _by_type = await _seed_two_segments(db, f"删末行{sheet}")
        # 该段只剩唯一一行、而这行被删 ⇒ 提交里该表是**空载荷**（C1 的入口）。
        # 新契约下"删行"由客户端提交"该表最终行清单"表达：末行缺席 = 空载荷。
        await bulk_replace_sheet(db, sess.id, sheet, [])
        await db.commit()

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


# ── `list_workload` 预填分支的 0 基序号 ────────────────────────────────────────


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
