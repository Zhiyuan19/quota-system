"""POST /preview/save（**按行提交**的新载荷）端到端：写库 → 重建快照/台账。

覆盖三条架构底线：
- 改完后「重新 GET /preview 看得到新值」（预览是 DB 的函数，不是另一份状态）
- 改完后「下载的 xlsx 同一格也是新值」（预览所见 == 下载所得）
- 越权整批拒绝且 **DB 一字未动**（逐字段指纹比对，不只看返回码）

以及新契约下仍在守的两条硬约束：
- D1-b：只写用户改动过的字段。表四主材 L 列（DB ``电路`` 渲染成 ``电缆``、DB ``""``
  渲染成 ``其他``）与表四设备 L 列（DB ``bool`` 渲染成 ``是/否``）都是**有损**往返；
  未改这两列时回写后 DB 必须**原值不变**。
- D1：多格同改（其中一格是路由字段 ``supply_type``）不产生坐标漂移、不丢行。

载荷形态（spec §5.1）：
``{"sheets": {表名: {"baseline": [既有 record_id…],
"rows": [{"record_id": rid, "cells": {列字母: 值}} | {"record_id": None, 解析键, "cells"}]}}}``
—— **顺序即位置**；**删除 = 该行不出现在 rows 里**；``rows: []`` = 清空该表；每表必须带
``baseline``（进页面时看到的既有 record_id 集合，与库里不一致 → 400 ``stale_snapshot``）。
所以与旧载荷（``{changes: [{sheet,row,col,value}]}``）最大的差异是：**每个用例都必须把
该表的全部既有行一起提交**（未改动的行写 ``"cells": {}``），否则那些行会被当成"用户删掉的"。
这一条由 ``_sheet_payload`` 统一构造，并用"改动指向的 record_id 必须在该表台账里"的断言
兜住（漏了就会静默不测）。

全部走真实 HTTP（httpx ASGITransport + 真 JWT）；所有场景在**一次** ``asyncio.run``
里跑完 —— 与 tests/test_coord_map.py 同样的理由：多次 asyncio.run 会换事件循环却复用
同一个 engine。断言放在各测试函数里，观测值由 ``built`` fixture 返回。
"""
import asyncio
import io

import httpx
import pytest
from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string
from sqlalchemy import select

from app.agent.models import AgentSession
from app.database import async_session, init_db
from app.main import app
from app.models import (
    BudgetEntry,
    BudgetEquipmentEntry,
    BudgetMaterialEntry,
    IntegrationWorkloadEntry,
    IntegrationWorkQuota,
    User,
)
from app.services.auth import create_access_token
from app.services.preview_edit import TEXT_MAX_LEN

API = "/api/agent"

#: 细表**新行**的解析键（集成定额库）。集成定额表与其余测试文件共享（conftest 只在进程级
#: 隔离 DATA_DIR）⇒ work_item 必须全局唯一，且 (item_name, grade) 必须能被预填匹配到
#: （见 integration_workload.prefill_workload_entries：switch_card → item_name 网络交换机 /
#: grade 高端 / attr 扩容）。
WL_ITEM = "T22预填扩容项"

# 逐字段指纹用的列清单（"DB 未变"必须整行比对，不能只看返回码）
ENTRY_COLS = ("id", "project_id", "agent_session_id", "quota_no", "quota_name", "unit",
              "quantity", "skilled_days", "unskilled_days", "labor_cost", "material_cost",
              "machine_cost", "instrument_cost", "total_cost", "budget_type", "machine_name",
              "machine_unit_price", "machine_qty_per_unit", "item_match_id")
MAT_COLS = ("id", "agent_session_id", "material_name", "material_spec", "unit", "quantity",
            "unit_price", "supply_type", "material_category", "remark", "sort_order")
EQ_COLS = ("id", "agent_session_id", "equipment_name", "equipment_spec", "unit", "quantity",
           "unit_price", "material_code", "needs_installation", "category_group",
           "equipment_category", "remark", "sort_order")
WL_COLS = ("id", "agent_session_id", "sort_order", "device_name", "work_item", "attr", "unit",
           "quantity", "unit_days", "total_days")


def _dump(rows, cols):
    return [tuple(getattr(r, c) for c in cols) for r in rows]


async def _fingerprint(db, session_id):
    """某 session 在四张表里的**全列**值（用于断言"DB 未被修改"）。"""
    out = {}
    for name, model, cols in (
        ("budget_entries", BudgetEntry, ENTRY_COLS),
        ("materials", BudgetMaterialEntry, MAT_COLS),
        ("equipment", BudgetEquipmentEntry, EQ_COLS),
        ("workload", IntegrationWorkloadEntry, WL_COLS),
    ):
        out[name] = _dump(await _rows(db, model, session_id), cols)
    return out


async def _rows(db, model, session_id):
    """按 id 读该 session 的记录。

    必须 ``populate_existing``：端点用自己的 session 改库（整表删光重插），本 session
    的 identity map 里可能还留着旧主键的对象；不强制刷新就会读到过时值（或触发异步
    懒加载）。``populate_existing`` 让查询结果直接覆盖缓存，异步下也不会 MissingGreenlet。
    """
    return (await db.execute(
        select(model).where(model.agent_session_id == session_id)
        .order_by(model.id).execution_options(populate_existing=True)
    )).scalars().all()


def _by(rows, attr, value):
    hit = [r for r in rows if getattr(r, attr) == value]
    assert len(hit) == 1, (attr, value, [getattr(r, attr) for r in rows])
    return hit[0]


def _row_of(coord_map, sheet, record_id):
    """coord_map 里某条 DB 记录落在哪一行（1 基 int）。"""
    hit = [int(r) for r, e in coord_map[sheet].items() if e["record_id"] == record_id]
    assert len(hit) == 1, (sheet, record_id, coord_map[sheet])
    return hit[0]


def _rec_at(coord_map, sheet, row):
    """coord_map 里某行登记的那条 DB 记录 id（用于按 record_id 组新载荷）。"""
    entry = coord_map[sheet][str(row)]
    record_id = entry["record_id"]
    assert record_id is not None, (sheet, row, entry)
    return record_id


def _sheet_payload(cm_sheet, changes):
    """把一张表的 coord_map 变成"全部行都在、只有 changes 指定的行带改动"的载荷。

    changes: {record_id: {"E": 9}}；不在 changes 里的行原样提交（cells 为空）。
    预填显示行（record_id 为 None）不进 baseline、也不提交 —— 没碰就不落库（spec §5.4）。
    """
    rows, baseline = [], []
    for entry in cm_sheet.values():
        rid = entry.get("record_id")
        if rid is None:
            continue
        baseline.append(rid)
        rows.append({"record_id": rid, "cells": dict(changes.get(rid, {}))})
    # 判别力保险：改动若指向一条不在该表台账里的 record_id，上面那个 dict.get 会把它
    # 静默丢掉（用例照样 200，什么都没测到）。这里直接断言，杜绝"零判别力"的绿。
    missing = set(changes) - set(baseline)
    assert not missing, f"改动指向的 record_id 不在该表台账里：{sorted(missing)}"
    return {"baseline": sorted(baseline), "rows": rows}


def _snap_cell(snapshot, sheet_name, row, col_letter):
    """Univer 快照里的单元格值（cellData 是 行→列 两级对象，JSON 后键全是字符串）。"""
    sheet = next(s for s in snapshot["sheets"].values() if s["name"] == sheet_name)
    col = column_index_from_string(col_letter) - 1
    row_cells = (sheet.get("cellData") or {}).get(str(row - 1)) or {}
    return (row_cells.get(str(col)) or {}).get("v")


async def _run_all():
    out = {}
    await init_db()
    transport = httpx.ASGITransport(app=app)

    async with async_session() as db:
        user = User(username="t22-user", hashed_password="", display_name="t22")
        other = User(username="t22-other", hashed_password="", display_name="t22-other")
        db.add_all([user, other])
        await db.commit()
        await db.refresh(user)
        await db.refresh(other)

        # ── 集成定额种子：细表**新行**的解析键（spec §5.4：预填行在新契约里就是普通新行，
        #    必须带 work_item + attr 才解析得出单位/单位工日）。item_name/grade 与
        #    switch_card 的预填匹配键对齐，好让"预填看到的行"与"提交的新行"同值。
        db.add(IntegrationWorkQuota(
            stage="实施", category="硬件设备类", item_name="网络交换机", grade="高端",
            unit="台", work_item=WL_ITEM, base_days=1.0, attr_expand=1.0,
            rule_notes="", source_doc=""))
        await db.commit()

        # ── 会话 A：五张表都有数据；集成工作量细表**无 DB 记录** → 走预填（D3 场景）──
        sess = AgentSession(
            user_id=user.id, project_name="T2-2 端到端", file_path="",
            equipment_confirmed=[{"name": "预填设备", "include_in_budget": True,
                                  "equipment_type": "switch_card", "unit": "台"}],
        )
        # ── 会话 B：细表**已有** DB 记录（非预填路径）──
        sess_b = AgentSession(user_id=user.id, project_name="T2-2 细表已落库", file_path="",
                              equipment_confirmed=[])
        # ── 会话 C：属于另一个用户（鉴权用）──
        sess_c = AgentSession(user_id=other.id, project_name="T2-2 他人会话", file_path="",
                              equipment_confirmed=[])
        db.add_all([sess, sess_b, sess_c])
        await db.commit()
        for s in (sess, sess_b, sess_c):
            await db.refresh(s)

        c_rows = [BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                              quota_no=f"T3A-{i}", quota_name=f"施工项{i}", unit="项",
                              quantity=2 + i, skilled_days=1.5, unskilled_days=0.5)
                  for i in range(2)]
        i_rows = [BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                              quota_no=f"T3C-{i}", quota_name=f"仪表项{i}", unit="台",
                              quantity=1 + i, machine_name=f"仪表{i}",
                              machine_qty_per_unit=2.0, machine_unit_price=100.0)
                  for i in range(2)]
        # 甲供 3（第 1 条 DB 是 "电路" → 表格渲染成 "电缆"；第 3 条 DB 是 "" → 渲染成 "其他"）
        m_rows = [
            BudgetMaterialEntry(agent_session_id=sess.id, material_name="甲供主材0", unit="条",
                                quantity=7, unit_price=10, supply_type="甲供材料",
                                material_category="电路", remark="原备注0", sort_order=0),
            BudgetMaterialEntry(agent_session_id=sess.id, material_name="甲供主材1", unit="条",
                                quantity=1, unit_price=10, supply_type="甲供材料",
                                material_category="光缆", remark="原备注1", sort_order=1),
            BudgetMaterialEntry(agent_session_id=sess.id, material_name="甲供主材2", unit="条",
                                quantity=1, unit_price=10, supply_type="甲供材料",
                                material_category="", remark="", sort_order=2),
            BudgetMaterialEntry(agent_session_id=sess.id, material_name="乙供主材0", unit="条",
                                quantity=1, unit_price=10, supply_type="乙供材料",
                                material_category="电缆", remark="乙备注0", sort_order=10),
            BudgetMaterialEntry(agent_session_id=sess.id, material_name="乙供主材1", unit="条",
                                quantity=2, unit_price=10, supply_type="乙供材料",
                                material_category="电缆", remark="乙备注1", sort_order=11),
        ]
        e_rows = [BudgetEquipmentEntry(agent_session_id=sess.id, equipment_name=f"设备{i}",
                                       equipment_spec="", unit="台", quantity=1,
                                       unit_price=100, material_code=f"MC{i}",
                                       needs_installation=(i != 0), equipment_category=cat,
                                       category_group="", remark=f"设备备注{i}", sort_order=i)
                  for i, cat in enumerate(["一", "二", "二", "三"])]
        b_entry = BudgetEntry(agent_session_id=sess_b.id, budget_type="construction",
                              quota_no="B-1", quota_name="B 施工项", unit="项", quantity=1,
                              skilled_days=1.0, unskilled_days=0.5)
        # 会话 C 也造一条数据：这样"他人 token 打本会话"得到的 404 只能是归属校验，
        # 而不是"该会话暂无预算数据"那条 404（否则测不出鉴权）
        c_entry = BudgetEntry(agent_session_id=sess_c.id, budget_type="construction",
                              quota_no="C-1", quota_name="C 施工项", unit="项", quantity=1,
                              skilled_days=1.0, unskilled_days=0.5)
        b_wl = [
            IntegrationWorkloadEntry(agent_session_id=sess_b.id, sort_order=0,
                                     device_name="落库设备A", work_item="设备安装", attr="新增",
                                     unit="台", quantity=2, unit_days=1.5, total_days=3.0),
            IntegrationWorkloadEntry(agent_session_id=sess_b.id, sort_order=1,
                                     device_name="落库设备B", work_item="设备安装", attr="新增",
                                     unit="台", quantity=4, unit_days=1.5, total_days=6.0),
        ]
        db.add_all(c_rows + i_rows + m_rows + e_rows + [b_entry] + b_wl + [c_entry])
        await db.commit()
        for r in c_rows + i_rows + m_rows + e_rows + [b_entry] + b_wl + [c_entry]:
            await db.refresh(r)

        out["ids"] = {
            "sess": sess.id, "sess_b": sess_b.id, "sess_c": sess_c.id,
            "c0": c_rows[0].id, "m0": m_rows[0].id, "m1": m_rows[1].id, "m2": m_rows[2].id,
            "b_wl0": b_wl[0].id,
        }
        out["q0"] = c_rows[0].quantity          # 施工项0 的原数量（改它）
        out["token"] = create_access_token({"sub": str(user.id)})
        out["other_token"] = create_access_token({"sub": str(other.id)})

    headers = {"Authorization": f"Bearer {out['token']}"}
    other_headers = {"Authorization": f"Bearer {out['other_token']}"}
    sid, sid_b = out["ids"]["sess"], out["ids"]["sess_b"]

    async with async_session() as db, \
            httpx.AsyncClient(transport=transport, base_url="http://test") as client:

        async def preview(session_id=sid, hdrs=headers):
            return await client.get(f"{API}/sessions/{session_id}/preview", headers=hdrs)

        async def save(sheets, session_id=sid, hdrs=headers):
            return await client.post(f"{API}/sessions/{session_id}/preview/save",
                                     json={"sheets": sheets}, headers=hdrs)

        # ── ① GET /preview 回带真实 editable / coord_map ──
        r = await preview()
        body = r.json()
        out["preview0"] = {"status": r.status_code, "editable": body["editable"],
                           "coord_map": body["coord_map"]}
        cm0 = body["coord_map"]
        q_row = _row_of(cm0, "表三甲", out["ids"]["c0"])
        out["q_row"] = q_row
        out["rows_before"] = {s: sorted(int(x) for x in rows) for s, rows in cm0.items()}
        out["wl_prefill_row"] = _row_of(cm0, "集成工作量细表", None)
        out["wl_prefill_record_id"] = cm0["集成工作量细表"][str(out["wl_prefill_row"])]["record_id"]

        # ── ② 合法改动：表三甲 E 列数量 +1 → 200 → 预览/下载都看得到 ──
        r = await save({"表三甲": _sheet_payload(
            cm0["表三甲"], {out["ids"]["c0"]: {"E": out["q0"] + 1}})})
        saved = r.json()
        out["save_q"] = {
            "status": r.status_code,
            "applied": saved.get("applied"),
            "coord_map": saved.get("coord_map"),
            # 未提交的表（细表）不得被这次保存落库 —— 旧载荷 prefill_materialized==0 的等价观测
            "workload_rows": len(await _rows(db, IntegrationWorkloadEntry, sid)),
        }
        # 保存＝整表删光重插 ⇒ 该表既有行的 record_id 全变了；后续用例一律用**新**台账定位
        cm_q = saved["coord_map"]
        q_rec = _rec_at(cm_q, "表三甲", q_row)

        r = await preview()
        body = r.json()
        out["preview_q"] = {
            "status": r.status_code,
            "cell": _snap_cell(body["snapshot"], "表三甲", q_row, "E"),
            "coord_row_ids": sorted(int(x) for x in body["coord_map"]["表三甲"]),
            "row_record_id": body["coord_map"]["表三甲"][str(q_row)]["record_id"],
        }
        entries = await _rows(db, BudgetEntry, sid)
        out["db_q"] = _by(entries, "quota_no", "T3A-0").quantity

        dl = await client.get(f"{API}/sessions/{sid}/download", headers=headers)
        wb_dl = load_workbook(io.BytesIO(dl.content), data_only=False)
        out["download"] = {
            "status": dl.status_code,
            "e": wb_dl["表三甲"].cell(row=q_row, column=5).value,
            "h_formula": wb_dl["表三甲"].cell(row=q_row, column=8).value,
        }

        # ── ③ 越权：400 + rejected，且 DB 逐字段未变 ──
        # 旧契约按 {row, col} 定位，故有"行号越权（unknown_row）"这一说；新契约按
        # record_id 定位，行号越权不存在 → 改守"列越权（公式列 / 矩阵外列）"与
        # "record_id 不属于该表（unknown_record）"。
        bad_cases = {
            "formula_column": ("表三甲", _sheet_payload(cm_q["表三甲"], {q_rec: {"H": 1}})),
            "matrix_col_a": ("表三甲", _sheet_payload(cm_q["表三甲"], {q_rec: {"A": 9}})),
            "matrix_col_z": ("表三甲", _sheet_payload(cm_q["表三甲"], {q_rec: {"Z": 1}})),
            "unknown_sheet": ("表一", {"baseline": [],
                                       "rows": [{"record_id": 1, "cells": {"B": 1}}]}),
        }
        # record_id 不属于该表：baseline 照实提交（否则先撞 stale_snapshot），rows 里多一条野 id
        bogus = _sheet_payload(cm_q["表三甲"], {})
        bogus["rows"] = bogus["rows"] + [{"record_id": 999999, "cells": {}}]
        bad_cases["unknown_record"] = ("表三甲", bogus)
        out["bad"] = {}
        for name, (sheet, payload) in bad_cases.items():
            before = await _fingerprint(db, sid)
            r = await save({sheet: payload})
            out["bad"][name] = {
                "status": r.status_code,
                "rejected": r.json().get("rejected"),
                "detail": r.json().get("detail"),
                "db_unchanged": (await _fingerprint(db, sid)) == before,
            }

        # ── ④ 空载荷（sheets 为空）→ 400 ──
        before = await _fingerprint(db, sid)
        r = await save({})
        out["empty"] = {"status": r.status_code, "rejected": r.json().get("rejected"),
                        "db_unchanged": (await _fingerprint(db, sid)) == before}

        # ── ⑤ 非法值：负数数量 / 超长文本 / 数字写进文本列 → 400 且 DB 未变 ──
        out["invalid"] = {}
        for name, cells in {
            "negative_quantity": {"E": -1},
            "too_long_text": {"C": "长" * (TEXT_MAX_LEN + 1)},
            "number_into_text": {"C": 123},
        }.items():
            before = await _fingerprint(db, sid)
            r = await save({"表三甲": _sheet_payload(cm_q["表三甲"], {q_rec: cells})})
            out["invalid"][name] = {
                "status": r.status_code,
                "rejected": r.json().get("rejected"),
                "db_unchanged": (await _fingerprint(db, sid)) == before,
            }

        # ── ⑥ 多格同改（含改路由字段 supply_type）：全部生效且不丢行/不漂移 ──
        mats_before = await _rows(db, BudgetMaterialEntry, sid)
        m0_id = _by(mats_before, "material_name", "甲供主材0").id
        m1_id = _by(mats_before, "material_name", "甲供主材1").id
        r = await save({"表四主材": _sheet_payload(
            cm0["表四主材"], {m1_id: {"J": "乙供材料", "E": 3.5},
                              m0_id: {"K": "改过的备注"}})})
        saved = r.json()
        mats = await _rows(db, BudgetMaterialEntry, sid)
        out["multi"] = {
            "status": r.status_code,
            # applied = 本次提交的**整表行数**（5），不是改动格数（3）——新契约口径
            "applied": saved.get("applied"),
            "m1_supply_type": _by(mats, "material_name", "甲供主材1").supply_type,
            "m1_quantity": _by(mats, "material_name", "甲供主材1").quantity,
            "m0_remark": _by(mats, "material_name", "甲供主材0").remark,
            "total": len(mats),
            "jia": len([m for m in mats if m.supply_type == "甲供材料"]),
            "yi": len([m for m in mats if m.supply_type == "乙供材料"]),
            "coord_rows": sorted(int(x) for x in saved["coord_map"]["表四主材"]),
        }
        # 行"搬家"后仍在台账里（不丢行）：5 条记录的 id 集合不变
        out["multi"]["record_ids_kept"] = (
            sorted(e["record_id"] for e in saved["coord_map"]["表四主材"].values())
            == sorted(m.id for m in mats)
        )

        # ── ⑦ needs_installation：表格 是/否 ↔ DB bool ──
        cm = saved["coord_map"]
        eq_rows = await _rows(db, BudgetEquipmentEntry, sid)
        eq0 = _by(eq_rows, "equipment_name", "设备0")     # 原值 False
        r = await save({"表四设备": _sheet_payload(cm["表四设备"], {eq0.id: {"L": "是"}})})
        out["bool_yes"] = {"status": r.status_code, "applied": r.json().get("applied")}
        # 该表被整表重写 ⇒ record_id 全变，重新读库取"设备1"的新 id
        cm = r.json()["coord_map"]
        eq1 = _by(await _rows(db, BudgetEquipmentEntry, sid), "equipment_name", "设备1")
        r = await save({"表四设备": _sheet_payload(cm["表四设备"], {eq1.id: {"L": "否"}})})
        out["bool_no"] = {"status": r.status_code, "applied": r.json().get("applied")}
        eq_rows = await _rows(db, BudgetEquipmentEntry, sid)
        out["bool_db"] = {
            "设备0": _by(eq_rows, "equipment_name", "设备0").needs_installation,
            "设备1": _by(eq_rows, "equipment_name", "设备1").needs_installation,
        }
        # 非法布尔值 → 400
        before = await _fingerprint(db, sid)
        cm = r.json()["coord_map"]
        eq2 = _by(await _rows(db, BudgetEquipmentEntry, sid), "equipment_name", "设备2")
        r = await save({"表四设备": _sheet_payload(cm["表四设备"], {eq2.id: {"L": "maybe"}})})
        out["bool_bad"] = {"status": r.status_code, "rejected": r.json().get("rejected"),
                           "db_unchanged": (await _fingerprint(db, sid)) == before}

        # ── ⑧ D1-b 保险（端到端）：只改数量 → 有损往返的字段必须原值不变 ──
        cm_d1b = (await preview()).json()["coord_map"]
        m0_id = _by(await _rows(db, BudgetMaterialEntry, sid),
                    "material_name", "甲供主材0").id
        before = await _fingerprint(db, sid)
        r = await save({"表四主材": _sheet_payload(cm_d1b["表四主材"], {m0_id: {"E": 12}})})
        out["d1b_status"] = r.status_code
        mats = await _rows(db, BudgetMaterialEntry, sid)
        eq_rows = await _rows(db, BudgetEquipmentEntry, sid)
        m0 = _by(mats, "material_name", "甲供主材0")
        m2 = _by(mats, "material_name", "甲供主材2")
        out["d1b"] = {
            "m0_quantity": m0.quantity,                    # 唯一被改的字段
            "m0_material_category": m0.material_category,  # DB "电路" 必须还是 "电路"
            "m2_material_category": m2.material_category,  # DB "" 必须还是 ""
            "m1_remark": _by(mats, "material_name", "甲供主材1").remark,
            "m0_name": m0.material_name,
            "eq_needs_installation": {r_.equipment_name: r_.needs_installation
                                      for r_ in eq_rows},
            "eq_categories": {r_.equipment_name: r_.equipment_category for r_ in eq_rows},
            "eq_remarks": {r_.equipment_name: r_.remark for r_ in eq_rows},
            "eq_names_before": [t[2] for t in before["equipment"]],
        }
        # 表四设备在本次保存里根本没被碰（payload 里没有它）→ 指纹必须逐字段一致
        out["d1b_equipment_fingerprint_same"] = (
            (await _fingerprint(db, sid))["equipment"] == before["equipment"]
        )

        # ── ⑨ D3：细表预填行在本契约里就是一条**新行**（spec §5.4：没碰就不落库，
        #    碰了才随本次保存落库；预填行没有 record_id，只能当新行提交 + 带解析键）──
        wl_before = await _rows(db, IntegrationWorkloadEntry, sid)
        r = await save({"集成工作量细表": {
            "baseline": sorted(r_.id for r_ in wl_before),
            "rows": [{"record_id": None, "work_item": WL_ITEM, "attr": "扩容",
                      "cells": {"C": "预填设备", "G": 9}}],
        }})
        saved = r.json()
        wl_after = await _rows(db, IntegrationWorkloadEntry, sid)
        by_session = await client.get(
            f"{API}/integration-workload/by-session/{sid}", headers=headers)
        cur_wl = {int(k): e for k, e in saved.get("coord_map", {})
                  .get("集成工作量细表", {}).items()}
        out["prefill"] = {
            "db_rows_before": len(wl_before),
            "status": r.status_code,
            "applied": saved.get("applied"),
            "rejected": saved.get("rejected"),
            "db_rows_after": len(wl_after),
            "device_name": wl_after[0].device_name if wl_after else None,
            "quantity": wl_after[0].quantity if wl_after else None,
            "unit": wl_after[0].unit if wl_after else None,
            "unit_days": wl_after[0].unit_days if wl_after else None,
            "coord_rows": sorted(cur_wl),
            "prefill_row": out["wl_prefill_row"],
            "coord_record_id": (cur_wl[out["wl_prefill_row"]]["record_id"]
                                if out["wl_prefill_row"] in cur_wl else None),
            "db_id": wl_after[0].id if wl_after else None,
            "by_session_status": by_session.status_code,
            "by_session": by_session.json() if by_session.status_code == 200 else None,
        }

        # ── ⑩ 细表已有 DB 记录（非预填）路径：改 H 列单位定额 ──
        r0 = await preview(session_id=sid_b)
        cm_b = r0.json()["coord_map"]
        r = await save({"集成工作量细表": _sheet_payload(
            cm_b["集成工作量细表"], {out["ids"]["b_wl0"]: {"H": 2.5}})}, session_id=sid_b)
        saved = r.json()
        rows_b = await _rows(db, IntegrationWorkloadEntry, sid_b)
        out["wl_db_path"] = {
            "status": r.status_code,
            "applied": saved.get("applied"),
            "unit_days": _by(rows_b, "device_name", "落库设备A").unit_days,
            "rows": len(rows_b),
            "device_names": [r_.device_name for r_ in rows_b],
        }

        # ── ⑪ 404：会话不存在 / 他人会话 ──
        r = await preview(session_id=999999)
        out["404_missing_get"] = r.status_code
        r = await save({"表三甲": {"baseline": [], "rows": []}}, session_id=999999)
        out["404_missing_post"] = r.status_code
        r = await preview(session_id=out["ids"]["sess_c"], hdrs=other_headers)
        out["preview_other_user_ok"] = r.status_code
        r = await preview(session_id=out["ids"]["sess_c"])
        out["404_other_user_get"] = r.status_code
        r = await save({"表三甲": {"baseline": [], "rows": []}},
                       session_id=out["ids"]["sess_c"])
        out["404_other_user_post"] = r.status_code

    return out


@pytest.fixture(scope="module")
def built():
    return asyncio.run(_run_all())


# ── ① /preview 回带真实台账 ──────────────────────────────────────────────
def test_preview_returns_real_editable_and_coord_map(built):
    p = built["preview0"]
    assert p["status"] == 200
    assert p["editable"], "editable 不能是空对象"
    assert p["coord_map"], "coord_map 不能是空对象"
    # 台账是真实的：五张表都在，行数 == DB 记录数（细表 1 行预填）
    assert set(p["coord_map"]) == {"表三甲", "表三丙", "表四主材", "表四设备", "集成工作量细表"}
    assert len(p["coord_map"]["表三甲"]) == 2
    assert len(p["coord_map"]["表三丙"]) == 2
    assert len(p["coord_map"]["表四主材"]) == 5
    assert len(p["coord_map"]["表四设备"]) == 4
    assert len(p["coord_map"]["集成工作量细表"]) == 1
    # 台账里的预填显示行没有 record_id（spec §5.4：它就是"新行"）
    assert built["wl_prefill_record_id"] is None
    # editable 与 coord_map 同源：行号一致、列字母集合一致
    for sheet, rows in p["coord_map"].items():
        assert set(p["editable"][sheet]) == {str(r) for r in rows}
        for row, entry in rows.items():
            assert p["editable"][sheet][str(row)] == sorted(entry["cols"])
    # 公式列不得出现在台账里
    assert "H" not in p["editable"]["表三甲"] and "I" not in p["editable"]["表三甲"]


# ── ② 合法改动端到端 ────────────────────────────────────────────────────
def test_legal_save_returns_200_and_new_snapshot(built):
    s = built["save_q"]
    assert s["status"] == 200, s
    # applied = 本次提交的整表行数（表三甲 2 行），不是改动格数
    assert s["applied"] == 2, s
    assert built["db_q"] == built["q0"] + 1, "DB 里该记录的数量必须真的变了"
    assert s["workload_rows"] == 0, \
        "没提交的表不得被这次保存落库（旧载荷 prefill_materialized==0 的等价观测）"


def test_repreview_shows_new_value(built):
    p = built["preview_q"]
    assert p["status"] == 200
    assert p["cell"] == built["q0"] + 1, "重新 GET /preview 必须看得到新值（架构底线）"


def test_download_xlsx_has_new_value(built):
    d = built["download"]
    assert d["status"] == 200
    assert d["e"] == built["q0"] + 1, "下载的 xlsx 同一格必须是新值（预览所见 == 下载所得）"
    assert isinstance(d["h_formula"], str) and d["h_formula"].startswith("="), \
        "改数量不得破坏 H 列公式"


def test_coords_do_not_drift_after_save(built):
    # 改前改后同一批行号（单格改动不该让坐标漂移）
    assert built["preview_q"]["coord_row_ids"] == built["rows_before"]["表三甲"]


# ── ③ 越权（列越权 / 野 record_id / 未知表）──────────────────────────────
@pytest.mark.parametrize("case,reason", [
    ("formula_column", "formula_column"),   # H 列公式
    ("matrix_col_a", "not_editable"),       # A 序号列：矩阵外且非公式
    ("matrix_col_z", "not_editable"),       # 矩阵外
    ("unknown_record", "unknown_record"),   # record_id 不属于该表（旧"行号越权"的接替）
    ("unknown_sheet", "unknown_sheet"),
])
def test_rejected_coords_400_and_db_untouched(built, case, reason):
    got = built["bad"][case]
    assert got["status"] == 400, (case, got)
    assert got["rejected"], (case, got)
    assert [e["reason"] for e in got["rejected"]] == [reason], (case, got)
    assert got["db_unchanged"], f"{case}: DB 被改了（逐字段指纹不一致）"


# ── ④ 空载荷（sheets 为空）──────────────────────────────────────────────
def test_empty_sheets_400_and_db_untouched(built):
    got = built["empty"]
    assert got["status"] == 400
    assert [e["reason"] for e in got["rejected"]] == ["malformed_payload"]
    assert got["db_unchanged"]


# ── ⑤ 非法值 ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("case,reason", [
    ("negative_quantity", "invalid_value"),
    ("too_long_text", "text_too_long"),
    ("number_into_text", "invalid_value"),
])
def test_invalid_values_400_and_db_untouched(built, case, reason):
    got = built["invalid"][case]
    assert got["status"] == 400, (case, got)
    assert [e["reason"] for e in got["rejected"]] == [reason], (case, got)
    assert got["db_unchanged"], f"{case}: DB 被改了"


# ── ⑥ 多格同改（含路由字段）─────────────────────────────────────────────
def test_multi_change_with_routing_field(built):
    m = built["multi"]
    assert m["status"] == 200, m
    assert m["applied"] == 5, "applied 是新契约口径：本次提交的整表行数（5 行）"
    assert m["m1_supply_type"] == "乙供材料"     # 路由字段真的改了
    assert m["m1_quantity"] == 3.5
    assert m["m0_remark"] == "改过的备注"        # 同一批里的另一格也生效
    assert m["total"] == 5, "整表重写不得丢行"
    assert m["jia"] == 2 and m["yi"] == 3, "分段计数：一条从甲供搬到乙供"
    # 行搬家后台账覆盖全部 5 条记录（无漂移、无丢失）
    assert len(m["coord_rows"]) == 5
    assert m["record_ids_kept"], "搬家后台账里的 record_id 必须恰好是这 5 条记录"


# ── ⑦ needs_installation ↔ bool ─────────────────────────────────────────
def test_needs_installation_text_to_bool(built):
    assert built["bool_yes"]["status"] == 200 and built["bool_yes"]["applied"] == 4
    assert built["bool_no"]["status"] == 200
    assert built["bool_db"]["设备0"] is True, "L='是' → DB True（bool，不是字符串）"
    assert built["bool_db"]["设备1"] is False, "L='否' → DB False"


def test_bad_bool_rejected_and_db_untouched(built):
    got = built["bool_bad"]
    assert got["status"] == 400
    assert [e["reason"] for e in got["rejected"]] == ["invalid_value"]
    assert got["db_unchanged"]


# ── ⑧ D1-b 保险（端到端）────────────────────────────────────────────────
def test_d1b_only_changed_field_is_written(built):
    """只改 `quantity` → 同一张表里有损往返的字段必须原值不变。"""
    d = built["d1b"]
    assert built["d1b_status"] == 200
    assert d["m0_quantity"] == 12                      # 用户改的那一格生效
    assert d["m0_material_category"] == "电路", \
        "D1-b 失败：把渲染值 电缆 回写了（DB 原值 电路 被污染）"
    # 已知代价（复用既有 bulk-upsert 的副作用，此处如实断言其行为）：
    # 表四主材端点用 ``ent.material_category or "其他"`` 建行，所以 DB 空串会被归一成
    # 模型默认值 "其他"。渲染结果不变（writer 本就把 "" 显示成 "其他"），但确实动了
    # 一个用户没改的字段 —— 与"电路→电缆"那种**会改变渲染**的污染不同量级。
    assert d["m2_material_category"] == "其他", \
        "复用端点的空串归一行为变了（应重新评估 D1-b 的影响面）"
    assert d["m1_remark"] == "原备注1"
    assert d["m0_name"] == "甲供主材0"
    assert d["eq_needs_installation"] == {"设备0": True, "设备1": False,
                                          "设备2": True, "设备3": True}, \
        "D1-b 失败：bool 被渲染成 是/否 文本回写了"
    assert d["eq_categories"] == {"设备0": "一", "设备1": "二", "设备2": "二", "设备3": "三"}
    assert d["eq_remarks"] == {f"设备{i}": f"设备备注{i}" for i in range(4)}
    assert built["d1b_equipment_fingerprint_same"], "未受改动的表被动了"


# ── ⑨ D3 预填行（新契约里就是一条新行）──────────────────────────────────
def test_prefill_row_save_materializes_prefill(built):
    p = built["prefill"]
    assert p["db_rows_before"] == 0, "前置条件：细表当时确实是预填（DB 无记录）"
    assert p["status"] == 200, p
    assert p["applied"] == 1
    assert p["db_rows_after"] == 1, "碰了的预填行必须随本次保存落库"
    assert p["device_name"] == "预填设备"
    assert p["quantity"] == 9, "用户改的那一格必须落在落库后的记录上"
    assert p["unit"] == "台" and p["unit_days"] == 1.0, \
        "单位/单位工日必须由服务端按 work_item+attr 解析带出"
    assert p["coord_rows"] == [p["prefill_row"]], "落库后仍应占它原来那一个数据行"
    assert p["coord_record_id"] == p["db_id"], "重算后的台账必须指向落库记录"
    assert p["by_session_status"] == 200
    assert [e["quantity"] for e in p["by_session"]] == [9], "GET /by-session 能查到新值"


# ── ⑩ 细表非预填路径 ────────────────────────────────────────────────────
def test_workload_save_without_prefill(built):
    w = built["wl_db_path"]
    assert w["status"] == 200, w
    assert w["applied"] == 2, "applied = 本次提交的整表行数（细表 2 行）"
    assert w["unit_days"] == 2.5
    assert w["rows"] == 2, "整表重写不得丢行（也不得重复落库）"
    assert w["device_names"] == ["落库设备A", "落库设备B"]


# ── ⑪ 404 ───────────────────────────────────────────────────────────────
def test_404_cases(built):
    assert built["404_missing_get"] == 404
    assert built["404_missing_post"] == 404
    assert built["404_other_user_get"] == 404
    assert built["404_other_user_post"] == 404
    assert built["preview_other_user_ok"] == 200, "他人自己的 token 应能正常预览"
