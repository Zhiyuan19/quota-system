"""POST /preview/save（新载荷=按行提交）端到端：写库、原子性、陈旧快照保护。

沿用 tests/test_preview_save.py 的写法：httpx ASGITransport + 真 JWT，全部在**一次**
asyncio.run 里跑完（多次 asyncio.run 会换事件循环却复用同一个 engine）。

**测试隔离约定（与 tests/test_preview_rows_api.py 同）**：conftest 只在**进程**级隔离一个
临时 DATA_DIR ⇒ 本文件与其余测试文件**共享**同一套表（`quota_entries` /
`integration_work_quota` 尤其）。故本文件往这两张表种子数据时一律用全局唯一前缀 "Q4API"。
"""
import asyncio
import contextlib
from unittest import mock

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.models import AgentSession
from app.database import async_session, init_db
from app.main import app
from app.models import (
    BudgetEntry,
    BudgetEquipmentEntry,
    BudgetMaterialEntry,
    IntegrationWorkloadEntry,
    IntegrationWorkQuota,
    QuotaEntry,
    User,
)
from app.services.auth import create_access_token

API = "/api/agent"

# 全局唯一种子（见模块 docstring）：定额号 / 集成内容
Q_OK = "Q4API-031"           # 可解析：名称/单位/工日由它带出
Q_BAD = "Q4API-NOPE"         # 库里没有 → quota_not_found
W_OK = "调测集成项Q4API"       # 可解析：base_days 2.5 × 新增 1.0 → 单位工日 2.5
W_BAD = "不存在集成项Q4API"    # 库里没有 → workload_unresolved
# 同名 work_item 跨两个 item_name（多命中）→ resolve_workload_entry 不猜 ⇒ workload_unresolved，
# message 为"多个匹配,请传item_name消歧"（见 integration_workload.py:353）。
W_MULTI = "歧义集成项Q4API"
Q_NAME = "安装低端局域网交换机"
Q_UNIT = "台"
Q_SKILLED = 1.0
Q_UNSKILLED = 0.5
W_UNIT = "台"
W_UNIT_DAYS = 2.5

# 逐字段指纹用的列清单（"DB 未变"必须整行比对，不能只看返回码）
ENTRY_COLS = ("id", "budget_type", "quota_no", "quota_name", "unit", "quantity",
              "skilled_days", "unskilled_days", "sort_order", "machine_name",
              "machine_qty_per_unit", "machine_unit_price")
EQ_COLS = ("id", "equipment_name", "equipment_spec", "unit", "quantity", "unit_price",
           "material_code", "needs_installation", "category_group", "equipment_category",
           "remark", "sort_order")
WL_COLS = ("id", "device_name", "work_item", "attr", "unit", "quantity", "unit_days",
           "total_days", "sort_order")


async def _rows(model, session_id, **filters):
    """按 (sort_order, id) 读该 session 的记录。

    必须 ``populate_existing``：端点用自己的 session 改库（整表删光重插），本 session
    的 identity map 里可能还留着旧主键的对象；不强制刷新就会读到过时值。
    """
    async with async_session() as db:
        q = select(model).where(model.agent_session_id == session_id)
        for key, value in filters.items():
            q = q.where(getattr(model, key) == value)
        q = q.order_by(model.sort_order, model.id).execution_options(populate_existing=True)
        return (await db.execute(q)).scalars().all()


def _fp(rows, cols):
    """全列指纹（用于断言"DB 一字未动"）。"""
    return [tuple(getattr(r, c) for c in cols) for r in rows]


async def _fp_of(model, session_id, cols, **filters):
    return _fp(await _rows(model, session_id, **filters), cols)


@contextlib.contextmanager
def _count_commits(counter: list):
    """包住 ``AsyncSession.commit``：每次提交往 ``counter`` 追加一次，退出即还原。

    用途：``plan D4`` 要求"一次保存 = 一次 commit"。判别"逐表 commit"无法从返回码/DB
    终态看出（拒绝都发生在写库之前），只能数 commit 次数。

    必须用 ``with`` 收口：conftest 只在**进程**级隔离 DATA_DIR ⇒ 本文件与其余测试文件
    共享同一套表与 ``async_sessionmaker``；patch 若不还原会污染同进程其它用例的 session。
    """
    real = AsyncSession.commit

    async def _counting(session):
        counter.append(session)
        return await real(session)

    with mock.patch.object(AsyncSession, "commit", _counting):
        yield counter


async def _run_all():
    out = {}
    await init_db()
    transport = httpx.ASGITransport(app=app)

    async with async_session() as db:
        user = User(username="t4-commit-api", hashed_password="", display_name="t4")
        other = User(username="t4-commit-api-other", hashed_password="", display_name="o")
        db.add_all([user, other])
        await db.commit()
        await db.refresh(user)
        await db.refresh(other)

        # 全局唯一种子：定额 + 集成定额
        db.add_all([
            QuotaEntry(book="TSY", quota_no=Q_OK, name=Q_NAME, unit=Q_UNIT,
                       skilled_labor_days=Q_SKILLED, unskilled_labor_days=Q_UNSKILLED,
                       index=""),
            IntegrationWorkQuota(stage="实施", category="硬件设备类", item_name="核心路由器Q4API",
                                 grade="", unit=W_UNIT, work_item=W_OK, base_days=2.5,
                                 attr_new=1.0, rule_notes="", source_doc=""),
            # 多命中种子：同一个 work_item（W_MULTI）跨两个 item_name ⇒ 解析层无法唯一确定。
            IntegrationWorkQuota(stage="实施", category="硬件设备类", item_name="歧义AQ4API",
                                 grade="", unit=W_UNIT, work_item=W_MULTI, base_days=1.0,
                                 attr_new=1.0, rule_notes="", source_doc=""),
            IntegrationWorkQuota(stage="实施", category="硬件设备类", item_name="歧义BQ4API",
                                 grade="", unit=W_UNIT, work_item=W_MULTI, base_days=1.0,
                                 attr_new=1.0, rule_notes="", source_doc=""),
        ])
        await db.commit()

        async def mk(name, *, construction=0, instrument=0, equipment=(), materials=(),
                     workloads=(), owner=None):
            """建一个 session + 行；返回 ``(sess_id, {"c": [...], "i": [...], ...})``。

            每个 session 至少一条 BudgetEntry —— 端点靠 ``has_budget_entries`` 判定
            404（只建设备/主材的 session 会 404）。
            """
            sess = AgentSession(user_id=(owner or user).id, project_name=name,
                                file_path="", equipment_confirmed=[])
            db.add(sess)
            await db.commit()
            await db.refresh(sess)
            made = {"c": [], "i": [], "e": [], "m": [], "w": []}
            for k in range(construction):
                made["c"].append(BudgetEntry(
                    agent_session_id=sess.id, budget_type="construction",
                    quota_no=f"C-{sess.id}-{k}", quota_name=f"施工{k}", unit="项",
                    quantity=1, skilled_days=1.0, unskilled_days=0.0, sort_order=k + 1))
            for k in range(instrument):
                made["i"].append(BudgetEntry(
                    agent_session_id=sess.id, budget_type="instrument",
                    quota_no=f"I-{sess.id}-{k}", quota_name=f"仪表{k}", unit="台",
                    quantity=1, sort_order=k + 1))
            for k, cat in enumerate(equipment):
                made["e"].append(BudgetEquipmentEntry(
                    agent_session_id=sess.id, equipment_name=f"设备{sess.id}-{k}",
                    unit="台", quantity=1, unit_price=1, equipment_category=cat,
                    sort_order=k + 1))
            for k, seg in enumerate(materials):
                made["m"].append(BudgetMaterialEntry(
                    agent_session_id=sess.id, material_name=f"主材{sess.id}-{k}",
                    unit="条", quantity=1, unit_price=1, supply_type=seg,
                    sort_order=k + 1))
            for k, (wi, attr) in enumerate(workloads):
                made["w"].append(IntegrationWorkloadEntry(
                    agent_session_id=sess.id, device_name=f"细表{sess.id}-{k}",
                    work_item=wi, attr=attr, unit="台", quantity=1, unit_days=1.0,
                    total_days=1.0, sort_order=k + 1))
            rows = made["c"] + made["i"] + made["e"] + made["m"] + made["w"]
            db.add_all(rows)
            await db.commit()
            for r in rows:
                await db.refresh(r)
            return sess.id, made

        s1, r1 = await mk("改格插行删行", construction=2, instrument=1,
                          equipment=("二",), materials=("甲供材料",))
        s2, r2 = await mk("陈旧快照", construction=2)
        s3a, r3a = await mk("原子性-计划层", construction=1, instrument=1, equipment=("二",))
        s3b, r3b = await mk("原子性-解析层", construction=1, instrument=1)
        s4, r4 = await mk("设备大类", construction=1, equipment=("一", "二", "三"))
        s5a, r5a = await mk("定额解析失败", construction=1)
        s5b, r5b = await mk("细表解析失败", construction=1)
        s5c, r5c = await mk("细表无attr", construction=1)   # resolve 里 attr 键可能缺席
        s6, r6 = await mk("细表预填", construction=1)
        s7, r7 = await mk("多表同批", construction=1, equipment=("二", "二"))
        s8, r8 = await mk("主材重排", construction=1, materials=("甲供材料", "乙供材料"))
        s9, r9 = await mk("cells 覆盖解析", construction=1)
        s10, _ = await mk("他人会话", construction=1, owner=other)
        s11, r11 = await mk("提交计数-同批成功", construction=1, instrument=1)
        s12, r12 = await mk("提交计数-同批被拒", construction=1, instrument=1, equipment=("二",))
        # 初版被删用例的接替会话（见 ⑮⑯⑰）。
        s13, r13 = await mk("表三丙新行", construction=1, instrument=1)
        s14, _ = await mk("细表多命中", construction=1)
        # 表三甲 0 行，但 session 有 instrument 行 ⇒ 仍过 has_budget_entries 的 404 守卫。
        s15, _ = await mk("空表补行", construction=0, instrument=1)
        # ⑱ 畸形载荷（非 dict 的 sheets / 非对象 body）：两段都有行 ⇒ DB 指纹能覆盖两张分段。
        s16, _ = await mk("畸形载荷", construction=1, instrument=1)
        # ⑲ rows:[] 清空表三甲：两段都要有行，才能断言"另一分段原样"。
        s17, r17 = await mk("清空表三甲", construction=2, instrument=2)

        out["ids"] = {
            "s1": s1, "s2": s2, "s3a": s3a, "s3b": s3b, "s4": s4, "s5a": s5a,
            "s5b": s5b, "s5c": s5c, "s6": s6, "s7": s7, "s8": s8, "s9": s9, "s10": s10,
            "s11": s11, "s12": s12,
            "c1": r1["c"][0].id, "c1b": r1["c"][1].id,
            "c2": r2["c"][0].id, "c2b": r2["c"][1].id,
            "c3a": r3a["c"][0].id, "i3a": r3a["i"][0].id, "e3a": r3a["e"][0].id,
            "c3b": r3b["c"][0].id, "i3b": r3b["i"][0].id,
            "e4_0": r4["e"][0].id, "e4_1": r4["e"][1].id, "e4_2": r4["e"][2].id,
            "c5a": r5a["c"][0].id, "c5b": r5b["c"][0].id, "c5c": r5c["c"][0].id,
            "c6": r6["c"][0].id,
            "c7": r7["c"][0].id, "e7_0": r7["e"][0].id, "e7_1": r7["e"][1].id,
            "c8": r8["c"][0].id, "m8_0": r8["m"][0].id, "m8_1": r8["m"][1].id,
            "c9": r9["c"][0].id,
            "c11": r11["c"][0].id, "i11": r11["i"][0].id,
            "i12": r12["i"][0].id, "e12": r12["e"][0].id,
            "s13": s13, "i13": r13["i"][0].id,
            "s14": s14,
            "s15": s15,
            "s16": s16,
            "s17": s17, "c17_0": r17["c"][0].id, "c17_1": r17["c"][1].id,
        }
        out["token"] = create_access_token({"sub": str(user.id)})
        out["other_token"] = create_access_token({"sub": str(other.id)})

    hdrs = {"Authorization": f"Bearer {out['token']}"}
    other_hdrs = {"Authorization": f"Bearer {out['other_token']}"}
    ids = out["ids"]

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        async def save(sid, sheets, headers=hdrs):
            return await client.post(f"{API}/sessions/{sid}/preview/save",
                                     json={"sheets": sheets}, headers=headers)

        async def post_raw(sid, body, headers=hdrs):
            return await client.post(f"{API}/sessions/{sid}/preview/save",
                                     json=body, headers=headers)

        async def post_content(sid, raw: bytes, headers=hdrs):
            """直接投递**原始字节**（绕过 httpx 的 json 编码）—— 用于 body 非对象 / 非法 JSON。"""
            return await client.post(f"{API}/sessions/{sid}/preview/save",
                                     content=raw,
                                     headers={**headers, "content-type": "application/json"})

        # ── ① 改格 + 插新行 + 删除（表三甲），一次提交 ──────────────────────
        r = await save(ids["s1"], {"表三甲": {
            "baseline": [ids["c1"], ids["c1b"]],
            "rows": [{"record_id": ids["c1"], "cells": {"E": 7.5}},
                     {"record_id": None, "quota_no": Q_OK, "cells": {}}],
        }})
        body = r.json()
        cons = await _rows(BudgetEntry, ids["s1"], budget_type="construction")
        out["s1"] = {
            "status": r.status_code, "applied": body.get("applied"),
            "rejected": body.get("rejected"),
            "rows": [{"id": x.id, "quota_no": x.quota_no, "quota_name": x.quota_name,
                      "unit": x.unit, "quantity": x.quantity,
                      "skilled_days": x.skilled_days, "unskilled_days": x.unskilled_days,
                      "sort_order": x.sort_order} for x in cons],
            "deleted_id_present": any(x.id == ids["c1b"] for x in cons),
            "instrument_rows": len(await _rows(BudgetEntry, ids["s1"],
                                               budget_type="instrument")),
            "snapshot_sheets": bool(body.get("snapshot", {}).get("sheets")),
            "coord_map_keys": set((body.get("coord_map") or {})),
        }

        # ── ①b 旧载荷 / 空载荷 → 400（新端点只认 sheets）────────────────────
        r_old = await post_raw(ids["s1"], {"changes": [
            {"sheet": "表三甲", "row": 1, "col": "E", "value": 1}]})
        out["old_payload"] = {"status": r_old.status_code,
                              "rejected": r_old.json().get("rejected")}
        r_empty = await post_raw(ids["s1"], {"sheets": {}})
        out["empty_sheets"] = {"status": r_empty.status_code,
                               "rejected": r_empty.json().get("rejected")}

        # ── ② 陈旧快照：baseline 与库不一致 → 400 且 DB 零变化 ────────────────
        before = await _fp_of(BudgetEntry, ids["s2"], ENTRY_COLS)
        r = await save(ids["s2"], {"表三甲": {
            "baseline": [ids["c2"], 999999],
            "rows": [{"record_id": ids["c2"], "cells": {}}],
        }})
        out["s2"] = {"status": r.status_code, "rejected": r.json().get("rejected"),
                     "db_unchanged": (await _fp_of(BudgetEntry, ids["s2"],
                                                   ENTRY_COLS)) == before}

        # ── ③a 原子性（计划层拒绝）：表三丙合法 + 表四设备新行在最前 ──────────
        before_i = await _fp_of(BudgetEntry, ids["s3a"], ENTRY_COLS, budget_type="instrument")
        before_eq = await _fp_of(BudgetEquipmentEntry, ids["s3a"], EQ_COLS)
        r = await save(ids["s3a"], {
            "表三丙": {"baseline": [ids["i3a"]],
                       "rows": [{"record_id": ids["i3a"], "cells": {"E": 5}}]},
            "表四设备": {"baseline": [ids["e3a"]],
                          "rows": [{"record_id": None, "cells": {"B": "漂在前的设备"}},
                                   {"record_id": ids["e3a"], "cells": {}}]},
        })
        out["s3a"] = {
            "status": r.status_code, "rejected": r.json().get("rejected"),
            "inst_unchanged": (await _fp_of(BudgetEntry, ids["s3a"], ENTRY_COLS,
                                            budget_type="instrument")) == before_i,
            "eq_unchanged": (await _fp_of(BudgetEquipmentEntry, ids["s3a"],
                                          EQ_COLS)) == before_eq,
        }

        # ── ③b 原子性（解析层拒绝）：表三丙合法 + 表三甲新行定额不存在 ────────
        before_i = await _fp_of(BudgetEntry, ids["s3b"], ENTRY_COLS, budget_type="instrument")
        before_c = await _fp_of(BudgetEntry, ids["s3b"], ENTRY_COLS, budget_type="construction")
        r = await save(ids["s3b"], {
            "表三丙": {"baseline": [ids["i3b"]],
                       "rows": [{"record_id": ids["i3b"], "cells": {"E": 5}}]},
            "表三甲": {"baseline": [ids["c3b"]],
                       "rows": [{"record_id": ids["c3b"], "cells": {}},
                                {"record_id": None, "quota_no": Q_BAD, "cells": {}}]},
        })
        out["s3b"] = {
            "status": r.status_code, "rejected": r.json().get("rejected"),
            "inst_unchanged": (await _fp_of(BudgetEntry, ids["s3b"], ENTRY_COLS,
                                            budget_type="instrument")) == before_i,
            "cons_unchanged": (await _fp_of(BudgetEntry, ids["s3b"], ENTRY_COLS,
                                            budget_type="construction")) == before_c,
        }

        # ── ④a 表四设备：新行写在既有行下方 → 继承上方大类 ───────────────────
        r = await save(ids["s4"], {"表四设备": {
            "baseline": [ids["e4_0"], ids["e4_1"], ids["e4_2"]],
            "rows": [{"record_id": ids["e4_0"], "cells": {}},
                     {"record_id": ids["e4_1"], "cells": {}},
                     {"record_id": None, "cells": {"B": "新设备Q4API", "E": 2}},
                     {"record_id": ids["e4_2"], "cells": {}}],
        }})
        body = r.json()
        eqs = await _rows(BudgetEquipmentEntry, ids["s4"])
        out["s4a"] = {
            "status": r.status_code, "applied": body.get("applied"),
            "rejected": body.get("rejected"),
            "rows": [{"name": x.equipment_name, "category": x.equipment_category,
                      "quantity": x.quantity, "sort_order": x.sort_order} for x in eqs],
        }
        # ── ④b 反过来：新行在最前 → 400 unknown_category 且 DB 不变 ─────────
        cur_ids = [x.id for x in await _rows(BudgetEquipmentEntry, ids["s4"])]
        before = await _fp_of(BudgetEquipmentEntry, ids["s4"], EQ_COLS)
        r = await save(ids["s4"], {"表四设备": {
            "baseline": list(cur_ids),
            "rows": [{"record_id": None, "cells": {"B": "漂在前的设备"}}]
                    + [{"record_id": i, "cells": {}} for i in cur_ids],
        }})
        out["s4b"] = {"status": r.status_code, "rejected": r.json().get("rejected"),
                      "db_unchanged": (await _fp_of(BudgetEquipmentEntry, ids["s4"],
                                                    EQ_COLS)) == before}

        # ── ⑤a 新行定额解析失败：表三甲 quota_not_found ──────────────────────
        before = await _fp_of(BudgetEntry, ids["s5a"], ENTRY_COLS)
        r = await save(ids["s5a"], {"表三甲": {
            "baseline": [ids["c5a"]],
            "rows": [{"record_id": ids["c5a"], "cells": {}},
                     {"record_id": None, "quota_no": Q_BAD, "cells": {}}],
        }})
        out["s5a"] = {"status": r.status_code, "rejected": r.json().get("rejected"),
                      "db_unchanged": (await _fp_of(BudgetEntry, ids["s5a"],
                                                    ENTRY_COLS)) == before}

        # ── ⑤b 新行细表解析失败：workload_unresolved ────────────────────────
        before = await _fp_of(IntegrationWorkloadEntry, ids["s5b"], WL_COLS)
        r = await save(ids["s5b"], {"集成工作量细表": {
            "baseline": [],
            "rows": [{"record_id": None, "work_item": W_BAD, "attr": "新增", "cells": {}}],
        }})
        out["s5b"] = {"status": r.status_code, "rejected": r.json().get("rejected"),
                      "db_unchanged": (await _fp_of(IntegrationWorkloadEntry, ids["s5b"],
                                                    WL_COLS)) == before}

        # ── ⑤c 细表新行**不带 attr 键** → 仍须 400（不能 500）────────────────
        before = await _fp_of(IntegrationWorkloadEntry, ids["s5c"], WL_COLS)
        r = await save(ids["s5c"], {"集成工作量细表": {
            "baseline": [],
            "rows": [{"record_id": None, "work_item": W_OK, "cells": {}}],
        }})
        out["s5c"] = {"status": r.status_code, "rejected": r.json().get("rejected"),
                      "db_unchanged": (await _fp_of(IntegrationWorkloadEntry, ids["s5c"],
                                                    WL_COLS)) == before}

        # ── ⑥ 细表预填：没碰该表 ⇒ 仍 0 行；提交两行 ⇒ 落库 2 行 ─────────────
        r = await save(ids["s6"], {"表三甲": {
            "baseline": [ids["c6"]], "rows": [{"record_id": ids["c6"], "cells": {"E": 3}}]}})
        out["s6a"] = {"status": r.status_code,
                      "workload_rows": len(await _rows(IntegrationWorkloadEntry, ids["s6"]))}
        r = await save(ids["s6"], {"集成工作量细表": {
            "baseline": [],
            "rows": [{"record_id": None, "work_item": W_OK, "attr": "新增",
                      "cells": {"C": "设备甲", "G": 3}},
                     {"record_id": None, "work_item": W_OK, "attr": "新增",
                      "cells": {"C": "设备乙", "G": 1}}],
        }})
        body = r.json()
        wls = await _rows(IntegrationWorkloadEntry, ids["s6"])
        out["s6b"] = {
            "status": r.status_code, "applied": body.get("applied"),
            "rejected": body.get("rejected"),
            "rows": [{"device_name": x.device_name, "work_item": x.work_item, "attr": x.attr,
                      "unit": x.unit, "quantity": x.quantity, "unit_days": x.unit_days,
                      "sort_order": x.sort_order} for x in wls],
        }

        # ── ⑦ 多表同批成功：一次提交两张表，applied = 各行之和 ───────────────
        r = await save(ids["s7"], {
            "表三甲": {"baseline": [ids["c7"]],
                       "rows": [{"record_id": ids["c7"], "cells": {"E": 9}}]},
            "表四设备": {"baseline": [ids["e7_0"], ids["e7_1"]],
                          "rows": [{"record_id": ids["e7_0"], "cells": {"E": 2}},
                                   {"record_id": ids["e7_1"], "cells": {}}]},
        })
        body = r.json()
        cons = await _rows(BudgetEntry, ids["s7"], budget_type="construction")
        eqs = await _rows(BudgetEquipmentEntry, ids["s7"])
        out["s7"] = {
            "status": r.status_code, "applied": body.get("applied"),
            "rejected": body.get("rejected"),
            "cons_quantities": [x.quantity for x in cons],
            "eq_quantities": [x.quantity for x in eqs],
            "eq_sort_orders": [x.sort_order for x in eqs],
        }

        # ── ⑧ 表四主材：新行与既有行混排，重排后新行拿到对的字段 ─────────────
        r = await save(ids["s8"], {"表四主材": {
            "baseline": [ids["m8_0"], ids["m8_1"]],
            "rows": [{"record_id": None, "cells": {"B": "新乙供Q4API", "J": "乙供材料", "E": 2}},
                     {"record_id": ids["m8_1"], "cells": {}},
                     {"record_id": ids["m8_0"], "cells": {}}],
        }})
        body = r.json()
        mats = await _rows(BudgetMaterialEntry, ids["s8"])
        out["s8"] = {
            "status": r.status_code, "applied": body.get("applied"),
            "rejected": body.get("rejected"),
            "rows": [{"name": x.material_name, "supply_type": x.supply_type,
                      "quantity": x.quantity, "sort_order": x.sort_order} for x in mats],
        }

        # ── ⑨ 新行字段优先级：解析结果先写、cells 后覆盖 ─────────────────────
        r = await save(ids["s9"], {"表三甲": {
            "baseline": [ids["c9"]],
            "rows": [{"record_id": ids["c9"], "cells": {}},
                     {"record_id": None, "quota_no": Q_OK,
                      "cells": {"C": "手填名称", "E": 9}}],
        }})
        body = r.json()
        cons = await _rows(BudgetEntry, ids["s9"], budget_type="construction")
        new = [x for x in cons if x.quota_no == Q_OK]
        out["s9"] = {
            "status": r.status_code, "applied": body.get("applied"),
            "rejected": body.get("rejected"),
            "new": ({"quota_no": new[0].quota_no, "quota_name": new[0].quota_name,
                     "unit": new[0].unit, "quantity": new[0].quantity,
                     "skilled_days": new[0].skilled_days,
                     "unskilled_days": new[0].unskilled_days} if new else None),
        }

        # ── ⑩ 鉴权：会话不存在 / 他人会话 → 404 ─────────────────────────────
        r_missing = await save(999999, {"表三甲": {"baseline": [], "rows": []}})
        r_other = await save(ids["s10"], {"表三甲": {"baseline": [], "rows": []}})
        r_other_ok = await client.get(f"{API}/sessions/{ids['s10']}/preview",
                                      headers=other_hdrs)
        out["s10"] = {"missing": r_missing.status_code, "other": r_other.status_code,
                      "other_owner_ok": r_other_ok.status_code}

        # ── ⑫ 判别力：多表同批成功 ⇒ commit 恰好 1 次（"逐表 commit" 必被本用例抓住）──
        commits: list = []
        with _count_commits(commits):
            r = await save(ids["s11"], {
                "表三甲": {"baseline": [ids["c11"]],
                           "rows": [{"record_id": ids["c11"], "cells": {}},
                                    {"record_id": None, "quota_no": Q_OK, "cells": {}}]},
                "表三丙": {"baseline": [ids["i11"]],
                           "rows": [{"record_id": ids["i11"], "cells": {}},
                                    {"record_id": None, "quota_no": Q_OK, "cells": {}}]},
            })
        body = r.json()
        out["s11"] = {"status": r.status_code, "applied": body.get("applied"),
                      "rejected": body.get("rejected"), "commit_calls": len(commits)}

        # ── ⑬ 判别力：多表同批被拒 ⇒ commit 0 次，且两张表逐行零变化 ────────────
        before_i = await _fp_of(BudgetEntry, ids["s12"], ENTRY_COLS, budget_type="instrument")
        before_eq = await _fp_of(BudgetEquipmentEntry, ids["s12"], EQ_COLS)
        commits = []
        with _count_commits(commits):
            r = await save(ids["s12"], {
                "表三丙": {"baseline": [ids["i12"]],
                           "rows": [{"record_id": ids["i12"], "cells": {"E": 5}}]},
                "表四设备": {"baseline": [ids["e12"]],
                              "rows": [{"record_id": None, "cells": {"B": "漂在前的设备"}},
                                       {"record_id": ids["e12"], "cells": {}}]},
            })
        out["s12"] = {
            "status": r.status_code, "rejected": r.json().get("rejected"),
            "commit_calls": len(commits),
            "inst_unchanged": (await _fp_of(BudgetEntry, ids["s12"], ENTRY_COLS,
                                            budget_type="instrument")) == before_i,
            "eq_unchanged": (await _fp_of(BudgetEquipmentEntry, ids["s12"],
                                          EQ_COLS)) == before_eq,
        }

        # ── ⑮ 细表新行多命中：透传解析层成因（"多命中需消歧"），不是固定文案 ────────
        # 接替被删的 test_workload_unresolved_multihit_passes_cause_message；W_BAD（⑤b）
        # 走的是"无匹配"分支（hit.message 为 None → 回落固定文案），覆盖不到这条。
        before = await _fp_of(IntegrationWorkloadEntry, ids["s14"], WL_COLS)
        r = await save(ids["s14"], {"集成工作量细表": {
            "baseline": [],
            "rows": [{"record_id": None, "work_item": W_MULTI, "attr": "新增", "cells": {}}],
        }})
        out["s14"] = {"status": r.status_code, "rejected": r.json().get("rejected"),
                      "db_unchanged": (await _fp_of(IntegrationWorkloadEntry, ids["s14"],
                                                    WL_COLS)) == before}

        # ── ⑯ 表三丙新行成功：落 instrument 段 + 定额带出，且表三甲段逐字段未被动 ────
        # 接替被删的 test_insert_instrument_row_fills_from_quota（"表三丙分支从未被执行"）。
        before_c = await _fp_of(BudgetEntry, ids["s13"], ENTRY_COLS, budget_type="construction")
        r = await save(ids["s13"], {"表三丙": {
            "baseline": [ids["i13"]],
            "rows": [{"record_id": ids["i13"], "cells": {}},
                     {"record_id": None, "quota_no": Q_OK, "cells": {}}],
        }})
        body = r.json()
        inst = await _rows(BudgetEntry, ids["s13"], budget_type="instrument")
        out["s13"] = {
            "status": r.status_code, "applied": body.get("applied"),
            "rejected": body.get("rejected"),
            "rows": [{"budget_type": x.budget_type, "quota_no": x.quota_no,
                      "quota_name": x.quota_name, "unit": x.unit, "quantity": x.quantity,
                      "skilled_days": x.skilled_days, "unskilled_days": x.unskilled_days,
                      "sort_order": x.sort_order} for x in inst],
            "cons_unchanged": (await _fp_of(BudgetEntry, ids["s13"], ENTRY_COLS,
                                            budget_type="construction")) == before_c,
        }

        # ── ⑰ 空表补行：表三甲 0 行也能插新行，落 1 行且序号 1、字段由定额带出 ──────
        # 接替被删的 test_insert_into_empty_sheet（"生成后补一行"的首次操作）。
        r = await save(ids["s15"], {"表三甲": {
            "baseline": [],
            "rows": [{"record_id": None, "quota_no": Q_OK, "cells": {}}],
        }})
        body = r.json()
        cons = await _rows(BudgetEntry, ids["s15"], budget_type="construction")
        out["s15"] = {
            "status": r.status_code, "applied": body.get("applied"),
            "rejected": body.get("rejected"),
            "rows": [{"budget_type": x.budget_type, "quota_no": x.quota_no,
                      "quota_name": x.quota_name, "unit": x.unit, "quantity": x.quantity,
                      "skilled_days": x.skilled_days, "unskilled_days": x.unskilled_days,
                      "sort_order": x.sort_order} for x in cons],
        }

        # ── ⑱ 畸形载荷统一 400（不是 Pydantic 的 422）────────────────────────
        # spec §5.2：非 dict 的 `sheets` / body 非对象 / body 非法 JSON 都归 malformed_payload。
        before16 = await _fp_of(BudgetEntry, ids["s16"], ENTRY_COLS)
        mal: dict = {}
        for tag, resp in (
            ("sheets_list", await save(ids["s16"], [])),         # {"sheets": []}
            ("sheets_str", await save(ids["s16"], "abc")),        # {"sheets": "abc"}
            ("sheets_int", await save(ids["s16"], 123)),          # {"sheets": 123}
            ("body_list", await post_content(ids["s16"], b"[]")),     # body 顶层是数组
            ("body_str", await post_content(ids["s16"], b'"hehe"')),  # body 顶层是字符串
            ("body_null", await post_content(ids["s16"], b"null")),   # body 顶层是 null
        ):
            body = resp.json()
            mal[tag] = {"status": resp.status_code, "rejected": body.get("rejected"),
                        "detail": body.get("detail")}
        r_bad = await post_content(ids["s16"], b"{not json")
        mal["bad_json"] = {"status": r_bad.status_code,
                           "rejected": r_bad.json().get("rejected"),
                           "detail": r_bad.json().get("detail")}
        out["s16"] = {"cases": mal,
                      "db_unchanged": (await _fp_of(BudgetEntry, ids["s16"],
                                                    ENTRY_COLS)) == before16}

        # ── ⑲ rows:[] 清空该表，且不动同 session 的另一分段（表三丙）────────────
        # 端到端连线：空载荷的清空语义此前只有纯逻辑层 / 直调 bulk_replace_sheet 的用例守着。
        before_i17 = await _fp_of(BudgetEntry, ids["s17"], ENTRY_COLS, budget_type="instrument")
        r = await save(ids["s17"], {"表三甲": {
            "baseline": [ids["c17_0"], ids["c17_1"]], "rows": []}})
        body = r.json()
        out["s17"] = {
            "status": r.status_code, "applied": body.get("applied"),
            "rejected": body.get("rejected"),
            "cons_count": len(await _rows(BudgetEntry, ids["s17"],
                                          budget_type="construction")),
            "inst_unchanged": (await _fp_of(BudgetEntry, ids["s17"], ENTRY_COLS,
                                            budget_type="instrument")) == before_i17,
        }

    return out


@pytest.fixture(scope="module")
def built():
    return asyncio.run(_run_all())


# ── ① 改格 + 插新行 + 删除 ─────────────────────────────────────────────────
def test_patch_insert_delete_in_one_commit(built):
    b = built["s1"]
    assert b["status"] == 200, b
    assert b["applied"] == 2, b
    assert b["snapshot_sheets"], "响应必须带重建后的快照"
    assert {"表三甲", "表三丙", "表四主材", "表四设备"} <= b["coord_map_keys"], b["coord_map_keys"]
    # 库：表三甲只剩 2 行（A-2 缺省＝删除）
    assert len(b["rows"]) == 2, b["rows"]
    assert b["deleted_id_present"] is False, "缺省的行必须被删掉"
    # 顺序/序号：提交顺序即落行顺序，sort_order 1 起始
    assert [x["sort_order"] for x in b["rows"]] == [1, 2], b["rows"]
    # 既有行：用户改的 E 列（quantity）生效
    assert b["rows"][0]["quota_no"] == f"C-{built['ids']['s1']}-0"
    assert b["rows"][0]["quantity"] == 7.5
    # 新行：字段来自定额库解析（quota_name/unit/工日 都没出现在载荷里）
    new = b["rows"][1]
    assert new["quota_no"] == Q_OK
    assert new["quota_name"] == Q_NAME, "新行名称必须来自定额库解析"
    assert new["unit"] == Q_UNIT
    assert new["skilled_days"] == Q_SKILLED
    assert new["unskilled_days"] == Q_UNSKILLED
    # 新行只带"带出值"，其余为空：载荷没传数量 ⇒ 数量必须是 0，不是某条既有行的残值。
    assert new["quantity"] == 0, "新行必须是空的（数量等用户填）"
    # 未提交的段不受影响
    assert b["instrument_rows"] == 1


def test_old_changes_payload_rejected(built):
    b = built["old_payload"]
    assert b["status"] == 400, b
    assert [e["reason"] for e in b["rejected"]] == ["malformed_payload"], b


def test_empty_sheets_rejected(built):
    b = built["empty_sheets"]
    assert b["status"] == 400, b
    assert [e["reason"] for e in b["rejected"]] == ["malformed_payload"], b


# ── ② 陈旧快照 ─────────────────────────────────────────────────────────────
def test_stale_snapshot_400_and_db_untouched(built):
    b = built["s2"]
    assert b["status"] == 400, b
    assert [e["reason"] for e in b["rejected"]] == ["stale_snapshot"], b
    assert b["db_unchanged"], "陈旧快照被拒时 DB 必须零变化"


# ── ③ 原子性 ───────────────────────────────────────────────────────────────
def test_atomicity_plan_level_rejection_leaves_every_table_untouched(built):
    """一次提交两张表，一张被拒 → 两张表都零变化（核心验收）。"""
    b = built["s3a"]
    assert b["status"] == 400, b
    assert [e["reason"] for e in b["rejected"]] == ["unknown_category"], b
    assert b["inst_unchanged"], "同批的表三丙必须零变化"
    assert b["eq_unchanged"], "被拒的表四设备必须零变化"


def test_atomicity_resolve_level_rejection_leaves_every_table_untouched(built):
    b = built["s3b"]
    assert b["status"] == 400, b
    assert [e["reason"] for e in b["rejected"]] == ["quota_not_found"], b
    assert b["inst_unchanged"], "同批合法的表三丙也必须零变化（解析失败发生在写库之前）"
    assert b["cons_unchanged"]


# ── ④ 表四设备大类推断 ─────────────────────────────────────────────────────
def test_equipment_new_row_inherits_category_when_below(built):
    b = built["s4a"]
    assert b["status"] == 200, b
    assert b["applied"] == 4, b
    rows = b["rows"]
    # 重排：一 → 二 → 二 → 三（新行按"上方最近既有行"归入二块）
    assert [x["category"] for x in rows] == ["一", "二", "二", "三"], rows
    new = [x for x in rows if x["name"] == "新设备Q4API"]
    assert len(new) == 1, rows
    assert new[0]["category"] == "二", "新行必须继承上方既有行的大类"
    assert new[0]["quantity"] == 2, "新行的 cells 必须落在它自己那一行"
    assert new[0]["sort_order"] == 3, "重排后新行落在二块第 2 位"


def test_equipment_new_row_first_is_rejected_and_db_untouched(built):
    b = built["s4b"]
    assert b["status"] == 400, b
    assert [e["reason"] for e in b["rejected"]] == ["unknown_category"], b
    assert b["db_unchanged"]


# ── ⑤ 新行解析失败 ─────────────────────────────────────────────────────────
def test_quota_not_found_400_and_db_untouched(built):
    b = built["s5a"]
    assert b["status"] == 400, b
    assert [e["reason"] for e in b["rejected"]] == ["quota_not_found"], b
    assert b["rejected"][0]["row_index"] == 1, "row_index 是提交序下标（新行在 rows[1]）"
    assert b["db_unchanged"]


def test_workload_unresolved_400_and_db_untouched(built):
    b = built["s5b"]
    assert b["status"] == 400, b
    assert [e["reason"] for e in b["rejected"]] == ["workload_unresolved"], b
    assert b["db_unchanged"]


def test_workload_new_row_without_attr_key_is_400_not_500(built):
    """``resolve`` 里 ``attr`` 键**可能缺席**（``plan_commit`` 只在载荷带了它时才写入）。

    解析助手必须用 ``resolve.get("attr", "")``；用 ``resolve["attr"]`` 会 KeyError → 500。
    """
    b = built["s5c"]
    assert b["status"] == 400, b
    assert [e["reason"] for e in b["rejected"]] == ["workload_unresolved"], b
    assert b["db_unchanged"]


def test_workload_unresolved_multihit_passes_cause_message(built):
    """细表新行的 `work_item` **多命中**（同名跨多个 `item_name`）→ 400 `workload_unresolved`，
    且 `detail` 必须是**解析层透传的成因**，不是那句会把用户引向"参照库缺数据"的固定文案。

    接替被删的 `test_workload_unresolved_multihit_passes_cause_message`。判别力：把
    `preview_helpers._resolve_workload_or_400` 里 `hit.message or f"{work_item}/{attr} …"`
    的 `hit.message` 去掉（改回固定文案）后本用例 FAILED（其余用例仍绿）；成因文案的唯一
    来源是 `integration_workload.resolve_workload_entry` 的
    ``message="多个匹配,请传item_name消歧"``（integration_workload.py:353）。
    ⑤b 用的是"无匹配"的 `W_BAD`（`hit.message is None` → 回落固定文案），覆盖不到本分支。
    """
    b = built["s14"]
    assert b["status"] == 400, b
    assert [e["reason"] for e in b["rejected"]] == ["workload_unresolved"], b
    detail = b["rejected"][0]["detail"]
    # 贴着解析层的真实文案写（不是只钉"消歧"两字）。
    assert "多个匹配" in detail and "消歧" in detail, \
        f"必须透传解析层成因（多命中需消歧），当前 detail={detail!r}"
    assert b["db_unchanged"]


# ── ⑥ 细表预填 ─────────────────────────────────────────────────────────────
def test_untouched_workload_sheet_stays_empty(built):
    b = built["s6a"]
    assert b["status"] == 200, b
    assert b["workload_rows"] == 0, "没提交细表 ⇒ 仍 0 行（预填不落库）"


def test_workload_new_rows_persist_with_resolved_unit(built):
    b = built["s6b"]
    assert b["status"] == 200, b
    assert b["applied"] == 2, b
    rows = b["rows"]
    assert [x["sort_order"] for x in rows] == [1, 2], rows
    assert [x["device_name"] for x in rows] == ["设备甲", "设备乙"], rows
    for x in rows:
        assert x["work_item"] == W_OK
        assert x["attr"] == "新增"
        assert x["unit"] == W_UNIT, "单位由服务端解析带出"
        assert x["unit_days"] == W_UNIT_DAYS, "单位工日由服务端解析带出"
    assert [x["quantity"] for x in rows] == [3, 1]


# ── ⑦ 多表同批成功 ─────────────────────────────────────────────────────────
def test_multi_sheet_commit_applies_all_tables(built):
    b = built["s7"]
    assert b["status"] == 200, b
    assert b["applied"] == 3, "applied == 各行之和（表三甲 1 + 表四设备 2）"
    assert b["cons_quantities"] == [9]
    assert b["eq_quantities"] == [2, 1]
    assert b["eq_sort_orders"] == [1, 2]


# ── ⑧ 主材重排 + 新行 ──────────────────────────────────────────────────────
def test_material_reorder_keeps_new_row_fields(built):
    b = built["s8"]
    assert b["status"] == 200, b
    assert b["applied"] == 3, b
    rows = b["rows"]
    sid = built["ids"]["s8"]
    # 甲供段在前、乙供段在后；段内保持提交顺序（新行在提交序最前 ⇒ 乙供段内第 1）
    assert [x["name"] for x in rows] == [f"主材{sid}-0", "新乙供Q4API", f"主材{sid}-1"], rows
    assert [x["sort_order"] for x in rows] == [1, 2, 3], rows
    new = rows[1]
    assert new["supply_type"] == "乙供材料"
    assert new["quantity"] == 2, "重排后新行的 cells 仍落在它自己那一行"


# ── ⑨ 新行字段优先级 ───────────────────────────────────────────────────────
def test_new_row_cells_override_resolved_fields(built):
    b = built["s9"]
    assert b["status"] == 200, b
    new = b["new"]
    assert new is not None, b
    assert new["quota_name"] == "手填名称", "用户在新行填的 C 列必须覆盖解析结果"
    assert new["quantity"] == 9
    # 用户没碰的字段仍来自解析
    assert new["unit"] == Q_UNIT
    assert new["skilled_days"] == Q_SKILLED
    assert new["unskilled_days"] == Q_UNSKILLED


# ── ⑩ 鉴权 ─────────────────────────────────────────────────────────────────
def test_404_cases(built):
    b = built["s10"]
    assert b["missing"] == 404
    assert b["other"] == 404, "他人 token 打本会话必须 404"
    assert b["other_owner_ok"] == 200


# ── ⑪ resolved 按对象身份建映射（潜伏性守卫，非当前必要性的证明）──────────────
def test_build_sheet_rows_resolves_by_row_identity_not_position():
    """``build_sheet_rows`` 按 row_plan **对象身份**取解析结果 —— 这是**潜伏性守卫**。

    诚实说明（审查结论）：在**当前契约**下，``id(row_plan)`` 与"按下标"在端到端**不可
    区分** —— 会被重排的只有表四主材/设备（``order_plans``），而这两张表的新行 ``resolve``
    恒为 ``{}``、``resolve_new_row`` 对它们恒返回 ``None``，故 ``resolved`` 里**永远不会有**
    这两张表的条目，"重排 + 有解析结果"在当前契约下**不可能同时发生**。所以本用例锁的是
    **API 契约**（身份为键），不是"当前某条真实路径的必要性"；将来若给主材/设备配上解析
    键，它就是唯一防线（它成立的真实前提见 test_preview_commit 里的身份不变量用例）。
    """
    from app.api.preview_helpers import build_sheet_rows
    from app.models import BudgetEntry

    plan_new = {"record_id": None, "cells": {"quantity": 5},
                "resolve": {"quota_no": Q_OK}, "segment": None, "category": None}
    plan_old = {"record_id": 7, "cells": {}, "resolve": None,
                "segment": None, "category": None}
    db_rows = {7: BudgetEntry(id=7, agent_session_id=1, budget_type="construction",
                              quota_no="OLD", quota_name="旧", unit="项")}
    resolved = {id(plan_new): {"quota_no": Q_OK, "quota_name": "解析名", "unit": Q_UNIT,
                               "skilled_days": Q_SKILLED, "unskilled_days": Q_UNSKILLED}}

    out = build_sheet_rows(1, "表三甲", [plan_new, plan_old], db_rows, resolved)
    assert len(out) == 2
    assert out[1] is db_rows[7], "既有行必须复用读出的 ORM 对象（只 setattr 改动字段）"
    assert out[0].quota_name == "解析名", "新行必须拿到自己那条解析结果（按对象身份）"
    assert out[0].unit == Q_UNIT
    assert out[0].quantity == 5, "cells 覆盖解析结果（所见即所存）"


# ── ⑫⑬ 原子性判别力：commit 次数 ───────────────────────────────────────────
def test_multi_sheet_success_commits_exactly_once(built):
    """多表同批成功必须**恰好一次** ``commit``。

    返回码与 DB 终态都看不出"逐表 commit"（拒绝都发生在写库之前），只有 commit 次数能
    判别：把实现改成"每张表 bulk_replace 后各 commit 一次"，本批两张表就会 commit 多于
    一次 ⇒ FAILED（实测：注入"逐表 commit"后本用例 `assert 3 == 1` 失败）。
    """
    b = built["s11"]
    assert b["status"] == 200, b
    assert b["applied"] == 4, "表三甲 2 行 + 表三丙 2 行"
    assert b["commit_calls"] == 1, "两张表必须收进同一事务，只 commit 一次"


def test_multi_sheet_rejection_commits_zero(built):
    """多表同批被拒必须**零次** ``commit``，且同批两张表逐行零变化。"""
    b = built["s12"]
    assert b["status"] == 400, b
    assert [e["reason"] for e in b["rejected"]] == ["unknown_category"], b
    assert b["commit_calls"] == 0, "被拒的批次绝不能 commit"
    assert b["inst_unchanged"], "同批合法的表三丙必须零变化"
    assert b["eq_unchanged"], "被拒的表四设备必须零变化"


# ── ⑭ _rejected_entry：畸形 detail 不再 500 ─────────────────────────────────
def test_rejected_entry_tolerates_malformed_detail():
    """``_rejected_entry`` 只认 ``{"rejected": [dict]}``；畸形 detail 优雅降级，不抛 ValueError。

    审查实测：``HTTPException(400, detail={"rejected": ["boom"]})`` 曾让
    ``dict(rejected[0])`` 抛 ``ValueError: dictionary update sequence element #0 has length
    1; 2 is required`` → 端点变 500，还把原始信息吞了。这里 detail 形状**不受信任**。
    """
    from fastapi import HTTPException

    from app.api.preview_helpers import _rejected_entry

    # 元素不是 dict（str）→ 兜底 reason，不抛
    e = _rejected_entry(HTTPException(400, detail={"rejected": ["boom"]}), "表三甲", 1)
    assert e == {"sheet": "表三甲", "row_index": 1, "reason": "invalid_change"}, e
    # detail 本身是 str
    e = _rejected_entry(HTTPException(400, detail="boom"), "表三甲", 2)
    assert e["reason"] == "invalid_change", e
    # rejected 为空 list
    e = _rejected_entry(HTTPException(400, detail={"rejected": []}), "表三甲", 3)
    assert e["reason"] == "invalid_change", e
    # 正常形状（两个生产者的实际 detail）仍原样带出 code → reason 与其余字段
    e = _rejected_entry(HTTPException(400, detail={"rejected": [
        {"code": "quota_not_found", "quota_no": "X"}]}), "表三甲", 4)
    assert e == {"sheet": "表三甲", "row_index": 4, "reason": "quota_not_found",
                 "quota_no": "X"}, e


def test_rejected_entry_reraises_non_400():
    """非 400 的 HTTPException（如 500 内部错误）必须原样重抛，不伪装成 400 ``rejected``。"""
    from fastapi import HTTPException

    from app.api.preview_helpers import _rejected_entry

    exc = HTTPException(500, detail={"rejected": [{"code": "boom"}]})
    with pytest.raises(HTTPException) as got:
        _rejected_entry(exc, "表三甲", 0)
    assert got.value is exc, "必须原样重抛同一个异常对象"
    assert got.value.status_code == 500


# ── ⑯ 表三丙新行成功路径（接替被删的 test_insert_instrument_row_fills_from_quota）─────────
def test_instrument_new_row_fills_from_quota(built):
    """表三丙新行：落 `instrument` 段，`unit`/`skilled_days`/`unskilled_days` 由参照库带出，
    且表三甲段逐字段未被这次保存写坏。

    接替被删的 `test_insert_instrument_row_fills_from_quota` —— 该用例当初正是为"表三丙分支
    从未被执行"而写。判别力：改 `preview_edit.BUDGET_TYPE_BY_SHEET["表三丙"]`（实测：改成
    ``"construction"`` → 本用例 FAILED）。

    顺带记一条坑：`preview_helpers.new_row_instance` 里表三丙新行写进 ORM 的 ``budget_type``
    对**持久化是死值** —— ``bulk_replace_sheet`` 从 ``BUDGET_TYPE_BY_SHEET[sheet]`` 重新推导
    该字段，从不读 ``r.budget_type``，故把那里硬编码成 ``"construction"`` 本用例仍绿
    （实测：改它本文件 25 条全绿）。
    """
    b = built["s13"]
    assert b["status"] == 200, b
    assert b["applied"] == 2, b
    rows = b["rows"]
    assert [x["sort_order"] for x in rows] == [1, 2], rows
    new = rows[1]
    assert new["budget_type"] == "instrument", "表三丙新行必须落在 instrument 段"
    assert new["quota_no"] == Q_OK
    assert new["quota_name"] == Q_NAME, "名称必须来自定额库解析"
    assert new["unit"] == Q_UNIT
    assert new["skilled_days"] == Q_SKILLED
    assert new["unskilled_days"] == Q_UNSKILLED
    assert all(x["budget_type"] == "instrument" for x in rows), rows
    assert b["cons_unchanged"], "插表三丙污染了表三甲段"


# ── ⑰ 空表补行（接替被删的 test_insert_into_empty_sheet）───────────────────────────────
def test_insert_into_empty_sheet(built):
    """某表 DB 里 0 行时也能插入新行：`baseline: []` + 一条新行 → 200，落 1 行、序号 1。

    这是用户"生成后补一行"的第一次操作。注意与旧用例的差别：旧端点没有
    ``has_budget_entries`` 守卫，故旧用例的 session 可完全无 BudgetEntry；新端点在会话
    **完全无**预算数据时 404（见 preview.py:89），所以这里让表三甲 0 行、同时留一行表三丙
    满足守卫 —— 被钉的不变量仍是"目标表 0 行也能插入"。
    """
    b = built["s15"]
    assert b["status"] == 200, b
    assert b["applied"] == 1, b
    rows = b["rows"]
    assert len(rows) == 1, "空表插入应恰好落 1 行"
    row = rows[0]
    assert row["sort_order"] == 1
    assert row["budget_type"] == "construction"
    assert row["quota_no"] == Q_OK
    assert row["quota_name"] == Q_NAME
    assert row["unit"] == Q_UNIT
    assert row["skilled_days"] == Q_SKILLED
    assert row["unskilled_days"] == Q_UNSKILLED


# ── ⑱ 畸形载荷统一 400 malformed_payload（不是 Pydantic 的 422）────────────────────────
def test_malformed_payload_is_400_not_422(built):
    """spec §5.2：非 dict 的 `sheets` / body 非对象 / body 非法 JSON 一律 **400**
    `malformed_payload`，响应体是 `{rejected, detail}` —— 不是 Pydantic 的 422
    `{"detail": [...]}`。前端只需处理一种错误信封。

    端点自己不交给 Pydantic 判形（见 `preview.py:_parsed_body`）：模型级校验会先把它变成
    422。判别力（反证）：把端点改回"Pydantic 直接吃 dict"（`req: PreviewSaveRequest` +
    `sheets: dict`）→ 本用例 FAILED（实测：`{"sheets": []}` 得 422、响应体无 `rejected`）。
    """
    b = built["s16"]
    assert b["cases"], b
    for tag, c in b["cases"].items():
        assert c["status"] == 400, (tag, c)
        assert [e["reason"] for e in c["rejected"]] == ["malformed_payload"], (tag, c)
    assert b["db_unchanged"], "畸形载荷被拒时 DB 必须零变化"


# ── ⑲ `rows: []` 清空该表且不动同 session 的另一分段（端到端）───────────────────────────
def test_empty_rows_clears_sheet_and_spares_other_segment(built):
    """`rows: []` 的语义 = **清空该表**；同 session 的表三丙（与表三甲共用 `budget_entries`）
    必须逐字段原样。

    为何要这条端到端用例：清空语义此前只有纯逻辑层（`test_empty_rows_means_clear_the_sheet`）
    与直调 `bulk_replace_sheet` 的用例守着，没有一条走 HTTP 端点 —— 而"空载荷必须显式带
    `budget_type`，否则会把同 session 的另一段一起删光"正是本仓库踩过的老坑（C1）。
    判别力（反证）：去掉 `preview_helpers.bulk_replace_sheet` 里显式传给 `replace_entries`
    的 `budget_type=budget_type` → 空载荷下 `replace_entries` 判 `missing_budget_type` 抛 400
    （或串段删光表三丙），本用例 FAILED。
    """
    b = built["s17"]
    assert b["status"] == 200, b
    assert b["applied"] == 0, b
    assert b["cons_count"] == 0, "rows:[] 必须把表三甲清空"
    assert b["inst_unchanged"], "清空表三甲不得动到同 session 的表三丙（逐字段指纹）"
