"""quota_add_budget / quota_update_budget / quota_list_budget 行为守卫。

要解决的问题：预算助手查到定额后，能不能真的往左侧在线表格加一行？
原来 quota_add_budget 要求调用方自己给名称/单位/工日（LLM 通常只给编号+数量），
结果工日 = 0、合计全空；而且 sort_order 没设（默认 0），新行会跳到表格最前面。
"""
import asyncio
import json
from types import SimpleNamespace

import app.models  # noqa: F401


def _run(coro):
    return asyncio.run(coro)


def _patch_quota_lib(monkeypatch, tmp_path):
    """测试环境 DATA_DIR 是空的临时目录 —— 造一个最小定额库给工具查。

    真实库里 TXL7-028 = 机架内安装光分路器（台，技工 0.2）；这里只造需要的那几行。
    """
    import sqlite3

    import app.agent.hermes.tools.quota.quota_budget_edit as mod

    db_path = tmp_path / "quota.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE quota_entries (id INTEGER PRIMARY KEY, quota_no TEXT, "
                 "name TEXT, unit TEXT, skilled_labor_days REAL, unskilled_labor_days REAL)")
    conn.execute("CREATE TABLE quota_machines (id INTEGER PRIMARY KEY, quota_id INTEGER, "
                 "quota_no TEXT, machine_no TEXT, machine_name TEXT, unit_price REAL, "
                 "quantity REAL, unit TEXT, fee_type TEXT)")
    conn.executemany(
        "INSERT INTO quota_entries (quota_no, name, unit, skilled_labor_days, unskilled_labor_days)"
        " VALUES (?,?,?,?,?)",
        [("TXL7-028", "机架（箱）内安装光分路器 安装高度 1.5m 以下", "台", 0.2, 0.0),
         ("TSY1-056", "数据电缆 10 芯以下", "百米条", 0.71, 0.0)],
    )
    conn.executemany(
        "INSERT INTO quota_machines (quota_no, machine_no, machine_name, unit_price, quantity, unit, fee_type)"
        " VALUES (?,?,?,?,?,?,?)",
        [("TXL7-035", "TXY014", "光功率计", 116.0, 0.28, "台班", "仪表费"),
         ("TXL7-035", "TXY006", "稳定光源", 117.0, 0.28, "台班", "仪表费")],
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(mod, "DATA_DIR", tmp_path)



async def _call_with_ctx(tool_fn, args, db, session):
    from app.agent.hermes_adapter import db_ctx, session_ctx

    t1 = db_ctx.set(db)
    t2 = session_ctx.set(session)
    try:
        return json.loads(await tool_fn(args))
    finally:
        session_ctx.reset(t2)
        db_ctx.reset(t1)


async def _with_session(fn):
    from sqlalchemy import delete

    from app.agent.models import AgentSession
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="add budget tool", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        try:
            return await fn(db, sess)
        finally:
            await db.execute(delete(BudgetEntry).where(
                BudgetEntry.agent_session_id == sess.id))
            await db.execute(delete(AgentSession).where(AgentSession.id == sess.id))
            await db.commit()


def test_add_fills_fields_from_library_and_appends(tmp_path, monkeypatch):
    """只给编号 + 数量：名称/单位/技工普工工日自动补，sort_order 追加到表尾。"""
    _patch_quota_lib(monkeypatch, tmp_path)
    _run(_add_fills())


async def _add_fills():
    from app.agent.hermes.tools.quota.quota_budget_edit import _add_budget
    from app.models import BudgetEntry
    from sqlalchemy import select

    async def body(db, sess):
        # 先放两条已有行，占住 sort_order 1、2
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, quota_no="TSY1-056", quota_name="已有1",
                        unit="百米条", quantity=1, sort_order=1),
            BudgetEntry(agent_session_id=sess.id, quota_no="TSY1-080", quota_name="已有2",
                        unit="条", quantity=2, sort_order=2),
        ])
        await db.commit()

        res = await _call_with_ctx(_add_budget, {"quota_no": "TXL7-028", "quantity": 5},
                                   db, SimpleNamespace(id=sess.id))
        assert res["ok"], res
        assert res["seq"] == 3, "新行必须追加到表尾（sort_order 最大+1）"
        assert res["quantity"] == 5
        assert res["quota_name"], "名称应从定额库补齐"
        assert res["unit"] == "台"
        assert res["skilled_days"] and res["skilled_days"] > 0, "工日应从定额库补齐，不能是 0"
        assert res["calc_note"] == "手动添加"

        row = (await db.execute(select(BudgetEntry).where(
            BudgetEntry.id == res["entry_id"]))).scalar_one()
        assert row.sort_order == 3
        assert row.budget_type == "construction"

    await _with_session(body)


def test_add_same_quota_merges_quantity_by_default(tmp_path, monkeypatch):
    _patch_quota_lib(monkeypatch, tmp_path)
    _run(_merge_by_default())


async def _merge_by_default():
    from sqlalchemy import select

    from app.agent.hermes.tools.quota.quota_budget_edit import _add_budget
    from app.models import BudgetEntry

    async def body(db, sess):
        first = await _call_with_ctx(_add_budget, {"quota_no": "TXL7-028", "quantity": 2},
                                     db, SimpleNamespace(id=sess.id))
        second = await _call_with_ctx(
            _add_budget, {"quota_no": "TXL7-028", "quantity": 3, "calc_note": "四层机房06 3"},
            db, SimpleNamespace(id=sess.id))
        assert second["merged"] is True
        assert second["entry_id"] == first["entry_id"]
        assert second["quantity"] == 5
        assert second["calc_note"] == "四层机房06 3"

        rows = (await db.execute(select(BudgetEntry).where(
            BudgetEntry.agent_session_id == sess.id))).scalars().all()
        assert len(rows) == 1

        # merge=false → 强制新增一行
        third = await _call_with_ctx(
            _add_budget, {"quota_no": "TXL7-028", "quantity": 1, "merge": False},
            db, SimpleNamespace(id=sess.id))
        assert third["merged"] is False
        rows = (await db.execute(select(BudgetEntry).where(
            BudgetEntry.agent_session_id == sess.id))).scalars().all()
        assert len(rows) == 2

    await _with_session(body)


def test_add_unknown_quota_requires_name(tmp_path, monkeypatch):
    _patch_quota_lib(monkeypatch, tmp_path)
    _run(_unknown_quota())


async def _unknown_quota():
    from app.agent.hermes.tools.quota.quota_budget_edit import _add_budget

    async def body(db, sess):
        res = await _call_with_ctx(_add_budget, {"quota_no": "XXX-999", "quantity": 1},
                                   db, SimpleNamespace(id=sess.id))
        assert "error" in res and "quota_name" in res["error"]

        # 带了名称就能加（库里没有的临时定额）
        res2 = await _call_with_ctx(
            _add_budget, {"quota_no": "XXX-999", "quota_name": "临时定额", "unit": "项",
                          "quantity": 2},
            db, SimpleNamespace(id=sess.id))
        assert res2["ok"], res2
        assert res2["quota_name"] == "临时定额"

    await _with_session(body)


def test_list_budget_follows_table_order():
    _run(_list_order())


async def _list_order():
    from sqlalchemy import select

    from app.agent.hermes.tools.quota.quota_budget_edit import _list_budget
    from app.models import BudgetEntry

    async def body(db, sess):
        # 故意让 id 顺序与 sort_order 相反
        db.add_all([
            BudgetEntry(agent_session_id=sess.id, quota_no="A", quota_name="后", unit="项",
                        quantity=1, sort_order=2),
            BudgetEntry(agent_session_id=sess.id, quota_no="B", quota_name="先", unit="项",
                        quantity=1, sort_order=1),
        ])
        await db.commit()
        res = await _call_with_ctx(_list_budget, {}, db, SimpleNamespace(id=sess.id))
        assert [i["quota_no"] for i in res["items"]] == ["B", "A"]

    await _with_session(body)


def test_update_budget_can_change_calc_note(tmp_path, monkeypatch):
    _patch_quota_lib(monkeypatch, tmp_path)
    _run(_update_note())


async def _update_note():
    from sqlalchemy import select

    from app.agent.hermes.tools.quota.quota_budget_edit import _add_budget, _update_budget
    from app.models import BudgetEntry

    async def body(db, sess):
        added = await _call_with_ctx(_add_budget, {"quota_no": "TXL7-028", "quantity": 2},
                                     db, SimpleNamespace(id=sess.id))
        res = await _call_with_ctx(
            _update_budget, {"entry_id": added["entry_id"], "quantity": 8,
                             "calc_note": "按图纸 8 台"},
            db, SimpleNamespace(id=sess.id))
        assert res["ok"], res
        row = (await db.execute(select(BudgetEntry).where(
            BudgetEntry.id == added["entry_id"]))).scalar_one()
        assert row.quantity == 8
        assert row.calc_note == "按图纸 8 台"

    await _with_session(body)


def test_add_instrument_expands_machines(tmp_path, monkeypatch):
    """表三丙：按定额挂的仪表台班展开成多行（一条定额 2 个仪表 → 2 行）。"""
    _patch_quota_lib(monkeypatch, tmp_path)
    _run(_instrument_expand())


async def _instrument_expand():
    from sqlalchemy import select

    from app.agent.hermes.tools.quota.quota_budget_edit import _add_budget
    from app.models import BudgetEntry

    async def body(db, sess):
        # 定额库里没有 TXL7-035 的 quota_entries 行也没关系：台班表有就能展开
        res = await _call_with_ctx(
            _add_budget,
            {"quota_no": "TXL7-035", "quantity": 10, "budget_type": "instrument"},
            db, SimpleNamespace(id=sess.id))
        assert res["ok"], res
        assert res["added"] == 2, res
        # 顺序按 machine_no（TXY006 稳定光源 在 TXY014 光功率计 之前），与生成预算时一致
        names = [i["machine_name"] for i in res["items"]]
        assert names == ["稳定光源", "光功率计"]

        rows = (await db.execute(select(BudgetEntry).where(
            BudgetEntry.agent_session_id == sess.id).order_by(BudgetEntry.sort_order)
        )).scalars().all()
        assert len(rows) == 2
        assert {r.budget_type for r in rows} == {"instrument"}
        # 台班合计 = 0.28 台班 × 10 = 2.8；合价 = 2.8 × 117（稳定光源）= 327.6
        first = rows[0]
        assert first.machine_qty_per_unit == 0.28
        assert abs(first.instrument_cost - 2.8) < 1e-6
        assert abs(first.total_cost - 327.6) < 1e-6
        assert [r.sort_order for r in rows] == [1, 2]

        # 再加同一条 → 默认合并数量，不新增行
        again = await _call_with_ctx(
            _add_budget, {"quota_no": "TXL7-035", "quantity": 5, "budget_type": "instrument"},
            db, SimpleNamespace(id=sess.id))
        assert again["added"] == 2
        assert all(i["merged"] for i in again["items"])
        rows = (await db.execute(select(BudgetEntry).where(
            BudgetEntry.agent_session_id == sess.id))).scalars().all()
        assert len(rows) == 2
        assert rows[0].quantity in (10.0, 15.0)

    await _with_session(body)


def test_add_instrument_without_machines_is_rejected(tmp_path, monkeypatch):
    """没有仪表台班的定额加不进表三丙，提示改用表三甲。"""
    _patch_quota_lib(monkeypatch, tmp_path)
    _run(_instrument_rejected())


async def _instrument_rejected():
    from app.agent.hermes.tools.quota.quota_budget_edit import _add_budget

    async def body(db, sess):
        res = await _call_with_ctx(
            _add_budget, {"quota_no": "TSY1-056", "quantity": 1, "budget_type": "instrument"},
            db, SimpleNamespace(id=sess.id))
        assert "error" in res and "没有挂仪表台班" in res["error"]

    await _with_session(body)
