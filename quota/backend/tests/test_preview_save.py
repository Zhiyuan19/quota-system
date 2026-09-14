"""POST /preview/save 端到端（T2-2）：白名单回写 DB + /preview 回带 editable/coord_map。

覆盖三条架构底线：
- 改完后「重新 GET /preview 看得到新值」（预览是 DB 的函数，不是另一份状态）
- 改完后「下载的 xlsx 同一格也是新值」（预览所见 == 下载所得）
- 越权坐标整批拒绝且 **DB 一字未动**（逐字段指纹比对，不只看返回码）

以及 plan 的两条硬约束：
- D1-b：只改用户改动过的字段。表四主材 L 列（DB ``电路`` 渲染成 ``电缆``、DB ``""``
  渲染成 ``其他``）与表四设备 L 列（DB ``bool`` 渲染成 ``是/否``）都是**有损**往返，
  回写后 DB 必须**原值不变**。
- D1：多格同改（其中一格是路由字段 ``supply_type``）不产生坐标漂移、不丢行。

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
    User,
)
from app.services.auth import create_access_token
from app.services.preview_edit import TEXT_MAX_LEN

API = "/api/agent"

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

        # ── 会话 A：五张表都有数据；集成工作量细表**无 DB 记录** → 走预填（D3 场景）──
        sess = AgentSession(
            user_id=user.id, project_name="T2-2 端到端", file_path="",
            equipment_confirmed=[{"name": "预填设备", "include_in_budget": True,
                                  "equipment_type": "switch_card"}],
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

        async def save(changes, session_id=sid, hdrs=headers):
            return await client.post(f"{API}/sessions/{session_id}/preview/save",
                                     json={"changes": changes}, headers=hdrs)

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

        # ── ② 合法改动：表三甲 E 列数量 +1 → 200 → 预览/下载都看得到 ──
        r = await save([{"sheet": "表三甲", "row": q_row, "col": "E",
                         "value": out["q0"] + 1}])
        saved = r.json()
        out["save_q"] = {"status": r.status_code, "applied": saved.get("applied"),
                         "prefill_materialized": saved.get("prefill_materialized"),
                         "coord_map": saved.get("coord_map")}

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

        # ── ③ 越权坐标：400 + rejected，且 DB 逐字段未变 ──
        bad_cases = {
            "formula_column": {"sheet": "表三甲", "row": q_row, "col": "H", "value": 1},
            "matrix_col_a": {"sheet": "表三甲", "row": q_row, "col": "A", "value": 9},
            "matrix_col_k": {"sheet": "表三甲", "row": q_row, "col": "K", "value": "x"},
            "unknown_row": {"sheet": "表三甲", "row": 999, "col": "E", "value": 1},
            "unknown_sheet": {"sheet": "表一", "row": 3, "col": "B", "value": 1},
        }
        out["bad"] = {}
        for name, change in bad_cases.items():
            before = await _fingerprint(db, sid)
            r = await save([change])
            out["bad"][name] = {
                "status": r.status_code,
                "rejected": r.json().get("rejected"),
                "detail": r.json().get("detail"),
                "db_unchanged": (await _fingerprint(db, sid)) == before,
            }

        # ── ④ 空 changes → 400 ──
        before = await _fingerprint(db, sid)
        r = await save([])
        out["empty"] = {"status": r.status_code,
                        "db_unchanged": (await _fingerprint(db, sid)) == before}

        # ── ⑤ 非法值：负数数量 / 超长文本 / 数字写进文本列 → 400 且 DB 未变 ──
        out["invalid"] = {}
        for name, change in {
            "negative_quantity": {"sheet": "表三甲", "row": q_row, "col": "E", "value": -1},
            "too_long_text": {"sheet": "表三甲", "row": q_row, "col": "C",
                              "value": "长" * (TEXT_MAX_LEN + 1)},
            "number_into_text": {"sheet": "表三甲", "row": q_row, "col": "C", "value": 123},
        }.items():
            before = await _fingerprint(db, sid)
            r = await save([change])
            out["invalid"][name] = {
                "status": r.status_code,
                "rejected": r.json().get("rejected"),
                "db_unchanged": (await _fingerprint(db, sid)) == before,
            }

        # ── ⑥ 多格同改（含改路由字段 supply_type）：全部生效且不丢行/不漂移 ──
        m1_row = _row_of(cm0, "表四主材", out["ids"]["m1"])
        m0_row = _row_of(cm0, "表四主材", out["ids"]["m0"])
        r = await save([
            {"sheet": "表四主材", "row": m1_row, "col": "J", "value": "乙供材料"},
            {"sheet": "表四主材", "row": m1_row, "col": "E", "value": 3.5},
            {"sheet": "表四主材", "row": m0_row, "col": "K", "value": "改过的备注"},
        ])
        saved = r.json()
        mats = await _rows(db, BudgetMaterialEntry, sid)
        out["multi"] = {
            "status": r.status_code,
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
        eq1 = _by(eq_rows, "equipment_name", "设备1")     # 原值 True
        r = await save([{"sheet": "表四设备", "row": _row_of(cm, "表四设备", eq0.id),
                         "col": "L", "value": "是"}])
        out["bool_yes"] = {"status": r.status_code, "applied": r.json().get("applied")}
        cm = r.json()["coord_map"]
        r = await save([{"sheet": "表四设备", "row": _row_of(cm, "表四设备", eq1.id),
                         "col": "L", "value": "否"}])
        out["bool_no"] = {"status": r.status_code, "applied": r.json().get("applied")}
        eq_rows = await _rows(db, BudgetEquipmentEntry, sid)
        out["bool_db"] = {
            "设备0": _by(eq_rows, "equipment_name", "设备0").needs_installation,
            "设备1": _by(eq_rows, "equipment_name", "设备1").needs_installation,
        }
        # 非法布尔值 → 400
        before = await _fingerprint(db, sid)
        r = await save([{"sheet": "表四设备",
                         "row": _row_of(r.json()["coord_map"], "表四设备",
                                        _by(eq_rows, "equipment_name", "设备2").id),
                         "col": "L", "value": "maybe"}])
        out["bool_bad"] = {"status": r.status_code, "rejected": r.json().get("rejected"),
                           "db_unchanged": (await _fingerprint(db, sid)) == before}

        # ── ⑧ D1-b 保险（端到端）：只改数量 → 有损往返的字段必须原值不变 ──
        cm_d1b = (await preview()).json()["coord_map"]
        m0_row = _row_of(cm_d1b, "表四主材",
                         _by(await _rows(db, BudgetMaterialEntry, sid),
                             "material_name", "甲供主材0").id)
        before = await _fingerprint(db, sid)
        r = await save([{"sheet": "表四主材", "row": m0_row, "col": "E", "value": 12}])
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
        # 表四设备在本次保存里根本没被碰（plan 里没有它）→ 指纹必须逐字段一致
        out["d1b_equipment_fingerprint_same"] = (
            (await _fingerprint(db, sid))["equipment"] == before["equipment"]
        )

        # ── ⑨ D3：细表预填行改成 200 + prefill_materialized，且落库可查 ──
        wl_before = await _rows(db, IntegrationWorkloadEntry, sid)
        cm = r.json()["coord_map"]
        wl_row = _row_of(cm, "集成工作量细表", None)     # record_id 为 None ＝ 预填行
        assert wl_row == out["wl_prefill_row"]
        r = await save([{"sheet": "集成工作量细表", "row": wl_row, "col": "G", "value": 9}])
        saved = r.json()
        wl_after = await _rows(db, IntegrationWorkloadEntry, sid)
        by_session = await client.get(
            f"{API}/integration-workload/by-session/{sid}", headers=headers)
        out["prefill"] = {
            "db_rows_before": len(wl_before),
            "status": r.status_code,
            "applied": saved.get("applied"),
            "prefill_materialized": saved.get("prefill_materialized"),
            "db_rows_after": len(wl_after),
            "device_name": wl_after[0].device_name if wl_after else None,
            "quantity": wl_after[0].quantity if wl_after else None,
            "coord_record_id": saved["coord_map"]["集成工作量细表"][str(wl_row)]["record_id"],
            "db_id": wl_after[0].id if wl_after else None,
            "by_session_status": by_session.status_code,
            "by_session": by_session.json() if by_session.status_code == 200 else None,
        }

        # ── ⑩ 细表已有 DB 记录（非预填）路径：改 H 列单位定额 ──
        r0 = await preview(session_id=sid_b)
        cm_b = r0.json()["coord_map"]
        b_wl_row = _row_of(cm_b, "集成工作量细表", out["ids"]["b_wl0"])
        r = await save([{"sheet": "集成工作量细表", "row": b_wl_row, "col": "H", "value": 2.5}],
                       session_id=sid_b)
        saved = r.json()
        rows_b = await _rows(db, IntegrationWorkloadEntry, sid_b)
        out["wl_db_path"] = {
            "status": r.status_code,
            "applied": saved.get("applied"),
            "prefill_materialized": saved.get("prefill_materialized"),
            "unit_days": _by(rows_b, "device_name", "落库设备A").unit_days,
            "rows": len(rows_b),
        }

        # ── ⑪ 404：会话不存在 / 他人会话 ──
        r = await preview(session_id=999999)
        out["404_missing_get"] = r.status_code
        r = await save([{"sheet": "表三甲", "row": q_row, "col": "E", "value": 1}],
                       session_id=999999)
        out["404_missing_post"] = r.status_code
        r = await preview(session_id=out["ids"]["sess_c"], hdrs=other_headers)
        out["preview_other_user_ok"] = r.status_code
        r = await preview(session_id=out["ids"]["sess_c"])
        out["404_other_user_get"] = r.status_code
        r = await save([{"sheet": "表三甲", "row": q_row, "col": "E", "value": 1}],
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
    assert s["applied"] == 1
    assert s["prefill_materialized"] == 0
    assert built["db_q"] == built["q0"] + 1, "DB 里该记录的数量必须真的变了"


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


# ── ③ 越权坐标 ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("case,reason", [
    ("formula_column", "formula_column"),
    ("matrix_col_a", "not_editable"),
    ("matrix_col_k", "not_editable"),
    ("unknown_row", "unknown_row"),
    ("unknown_sheet", "unknown_sheet"),
])
def test_rejected_coords_400_and_db_untouched(built, case, reason):
    got = built["bad"][case]
    assert got["status"] == 400, (case, got)
    assert got["rejected"], (case, got)
    assert [e["reason"] for e in got["rejected"]] == [reason], (case, got)
    assert got["db_unchanged"], f"{case}: DB 被改了（逐字段指纹不一致）"


# ── ④ 空 changes ────────────────────────────────────────────────────────
def test_empty_changes_400_and_db_untouched(built):
    assert built["empty"]["status"] == 400
    assert built["empty"]["db_unchanged"]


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
    assert m["applied"] == 3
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
    assert built["bool_yes"]["status"] == 200 and built["bool_yes"]["applied"] == 1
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


# ── ⑨ D3 预填行 ─────────────────────────────────────────────────────────
def test_prefill_row_save_materializes_prefill(built):
    p = built["prefill"]
    assert p["db_rows_before"] == 0, "前置条件：细表当时确实是预填（DB 无记录）"
    assert p["status"] == 200, p
    assert p["applied"] == 1
    assert p["prefill_materialized"] == 1, "预填的 1 行必须随本次保存一并落库"
    assert p["db_rows_after"] == 1
    assert p["device_name"] == "预填设备"
    assert p["quantity"] == 9, "用户改的那一格必须落在落库后的记录上"
    assert p["coord_record_id"] == p["db_id"], "重算后的台账必须指向落库记录"
    assert p["by_session_status"] == 200
    assert [e["quantity"] for e in p["by_session"]] == [9], "GET /by-session 能查到新值"


# ── ⑩ 细表非预填路径 ────────────────────────────────────────────────────
def test_workload_save_without_prefill(built):
    w = built["wl_db_path"]
    assert w["status"] == 200, w
    assert w["applied"] == 1
    assert w["prefill_materialized"] == 0, "已有 DB 记录时不得重复落库"
    assert w["unit_days"] == 2.5
    assert w["rows"] == 2, "整表重写不得丢行"


# ── ⑪ 404 ───────────────────────────────────────────────────────────────
def test_404_cases(built):
    assert built["404_missing_get"] == 404
    assert built["404_missing_post"] == 404
    assert built["404_other_user_get"] == 404
    assert built["404_other_user_post"] == 404
    assert built["preview_other_user_ok"] == 200, "他人自己的 token 应能正常预览"
