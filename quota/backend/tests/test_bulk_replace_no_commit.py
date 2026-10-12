"""四个 replace_* 内部函数**不提交**事务（spec 2026-10-12 §5.5 的单事务前提）。

怎么断言"没提交"，两件必须分开验证的事：
  1) 函数确实把行写进了**当前事务** —— 用**同一个 session** 读，应看到写入后的行数。
     注意：SQLite 下另一条连接读不到未提交数据，所以这一读绝不能另开 session
     （另开会得到提交前的旧行数，断言 2 永远失败）。
  2) 函数**没有自己 commit** —— `await db.rollback()` 之后**另开一个新 session** 读：
     若内部 commit 过，改动就回滚不掉，行数会是写入后的值；没 commit 过则回到种子行数。

每个表一个用例（四个模块的写入口径不同：BudgetEntry 分 budget_type 段、其余按 session 整表）。
所有用例都把种子 1 行替换成 2 行，好让三件事用行数区分：
  - 函数是 no-op（没写）       → 事务内读到 1（断言 2 失败）
  - 函数写了且不提交（正确）   → 事务内读到 2、回滚后读到 1
  - 函数写了且自己 commit（错）→ 回滚后仍是 2（断言 1 失败）

种下的 user/session/行**故意不清理**：所有断言都按 session_id 过滤，且用户名全库唯一，
不会与其它用例互串。注意 tests/conftest.py 让所有测试文件**共享同一套表**，本文件再加
断言时不要假设库里只有这里种下的数据。
"""
import asyncio

from sqlalchemy import select

from app.agent.models import AgentSession
from app.database import async_session, init_db
from app.models import (
    BudgetEntry,
    BudgetEquipmentEntry,
    BudgetMaterialEntry,
    IntegrationWorkloadEntry,
    User,
)


async def _seed(db):
    user = User(username="t-no-commit", hashed_password="", display_name="x")
    db.add(user)
    await db.commit()
    await db.refresh(user)
    sess = AgentSession(user_id=user.id, project_name="no-commit", file_path="",
                        equipment_confirmed=[])
    db.add(sess)
    await db.commit()
    await db.refresh(sess)
    return sess.id


async def _count(model, session_id):
    """另开一个新 session 读（看的是最近一次 commit 的快照）。"""
    async with async_session() as db:
        rows = (await db.execute(
            select(model).where(model.agent_session_id == session_id)
            .execution_options(populate_existing=True)
        )).scalars().all()
        return len(rows)


async def _count_in(db, model, session_id):
    """用**同一个** session 读（看得到本事务内 flush 出来的、尚未提交的行）。"""
    rows = (await db.execute(
        select(model).where(model.agent_session_id == session_id)
    )).scalars().all()
    return len(rows)


async def _run_all():
    await init_db()

    async with async_session() as db:
        sid = await _seed(db)
        db.add(BudgetMaterialEntry(agent_session_id=sid, material_name="原主材", unit="条",
                                   quantity=1, unit_price=1, supply_type="甲供材料",
                                   material_category="其他", sort_order=1))
        db.add(BudgetEquipmentEntry(agent_session_id=sid, equipment_name="原设备", unit="台",
                                    quantity=1, unit_price=1, equipment_category="一",
                                    sort_order=1))
        db.add(IntegrationWorkloadEntry(agent_session_id=sid, sort_order=1,
                                        work_item="设备安装", attr="新增", unit="台",
                                        quantity=1, unit_days=1.0, total_days=1.0))
        db.add(BudgetEntry(agent_session_id=sid, budget_type="construction", quota_no="T-1",
                           quota_name="原施工项", unit="项", quantity=1,
                           skilled_days=1.0, unskilled_days=0.5, sort_order=1))
        await db.commit()

    # ① 主材
    from app.api.budget_materials import BudgetMaterialBulkItem, replace_materials
    async with async_session() as db:
        await replace_materials(db, sid, [
            BudgetMaterialBulkItem(material_name="新主材A"),
            BudgetMaterialBulkItem(material_name="新主材B"),
        ])
        assert await _count_in(db, BudgetMaterialEntry, sid) == 2, "同一事务内应看得到两行"
        await db.rollback()
    assert await _count(BudgetMaterialEntry, sid) == 1, "replace_materials 不许自己 commit"

    # ② 设备（替换成 2 行，才能把"写了没提交"与"没写"、"写了且提交"区分开）
    from app.api.budget_equipment import BudgetEquipmentBulkItem, replace_equipment
    async with async_session() as db:
        await replace_equipment(db, sid, [
            BudgetEquipmentBulkItem(equipment_name="新设备A"),
            BudgetEquipmentBulkItem(equipment_name="新设备B"),
        ])
        assert await _count_in(db, BudgetEquipmentEntry, sid) == 2, "同一事务内应看得到两行"
        await db.rollback()
    assert await _count(BudgetEquipmentEntry, sid) == 1, "replace_equipment 不许自己 commit"

    # ③ 集成工作量细表
    from app.api.integration_workload import (
        IntegrationWorkloadBulkItem, replace_workload,
    )
    async with async_session() as db:
        await replace_workload(db, sid, [
            IntegrationWorkloadBulkItem(work_item="调测A"),
            IntegrationWorkloadBulkItem(work_item="调测B"),
        ])
        assert await _count_in(db, IntegrationWorkloadEntry, sid) == 2, "同一事务内应看得到两行"
        await db.rollback()
    assert await _count(IntegrationWorkloadEntry, sid) == 1, "replace_workload 不许自己 commit"

    # ④ 表三甲（BudgetEntry，需显式 budget_type）
    from app.api.budget_entries import BudgetEntryBulkItem, replace_entries
    async with async_session() as db:
        await replace_entries(db, sid, [
            BudgetEntryBulkItem(quota_no="T-2", quota_name="新A"),
            BudgetEntryBulkItem(quota_no="T-3", quota_name="新B"),
        ], "construction")
        assert await _count_in(db, BudgetEntry, sid) == 2, "同一事务内应看得到两行"
        await db.rollback()
    assert await _count(BudgetEntry, sid) == 1, "replace_entries 不许自己 commit"


def test_replace_functions_do_not_commit():
    asyncio.run(_run_all())
