"""build_budget_workbook 产出的 coord_map / editable 测试。

坐标与 writer 同源（写一行、记一行），所以这里断言的是「writer 实际落行」：
行数、行号范围、列集合、record_id 语义、分段空行、设备行跳空。
另有一条护栏：带 coord_out 与不带 coord_out 两次构表的产物必须逐格 IDENTICAL
（用 tests/xlsx_diff.py 的比对逻辑），证明「记坐标」没有改动任何写入行为。

DB 用 app.database 的临时库（tests/conftest.py 已把 DATA_DIR 指到临时目录）；
所有异步操作放在一次 asyncio.run 里完成，避免多事件循环复用同一 engine。
"""
import asyncio
import os
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import select

from app.agent.models import AgentSession
from app.database import async_session, init_db
from app.models import (
    BudgetEntry,
    BudgetEquipmentEntry,
    BudgetMaterialEntry,
    IntegrationWorkloadEntry,
)
from app.scripts.generate_budget import TABLE_3A_COLS, TABLE4_EQUIPMENT_ROWS
from app.services.budget_workbook import build_budget_workbook
from tests.xlsx_diff import diff

# §6.1 数据行范围（1 基）
DATA_RANGE = {
    "表三甲": (9, 26),
    "表三丙": (10, 17),
    "表四主材": (10, 107),
    "集成工作量细表": (11, 63),
}
# 公式列（一律不得出现在 cols 里）
FORMULA_COLS = {
    "表三甲": {"H", "I"},
    "表三丙": {"I", "J"},
    "表四主材": {"G", "H", "I"},
    "表四设备": {"G", "H", "I"},
    "集成工作量细表": {"B", "I"},
}
# 期望的 列 → 字段（以 writer 为准）
EXPECTED_COLS = {
    "表三甲": {"B": "quota_no", "C": "quota_name", "D": "unit", "E": "quantity",
               "F": "skilled_days", "G": "unskilled_days", "K": "calc_note"},
    "表三丙": {"B": "quota_no", "C": "quota_name", "D": "unit", "E": "quantity",
               "F": "machine_name", "G": "machine_qty_per_unit", "H": "machine_unit_price"},
    "表四主材": {"B": "material_name", "C": "material_spec", "D": "unit", "E": "quantity",
                 "F": "unit_price", "J": "supply_type", "K": "remark", "L": "material_category"},
    "表四设备": {"B": "equipment_name", "C": "equipment_spec", "D": "unit", "E": "quantity",
                 "F": "unit_price", "J": "remark", "K": "material_code", "L": "needs_installation"},
    "集成工作量细表": {"C": "device_name", "D": "work_item", "E": "attr",
                       "F": "unit", "G": "quantity", "H": "unit_days"},
}

MAT_JIA, MAT_YI = 3, 2
EQ_CATS = ["一", "二", "二", "三"]   # 大类顺序即写行顺序


def _new_session(name, equipment_confirmed=None):
    return AgentSession(user_id=1, project_name=name, file_path="",
                        equipment_confirmed=equipment_confirmed or [])


async def _build():
    """建库 → 造数据 → 构表两次（带/不带 coord_out）→ 汇出断言所需快照。"""
    await init_db()
    out = {}
    async with async_session() as db:
        # ── 会话 1：五张表都有数据；集成工作量细表无 DB 记录 → 走预填 ──
        sess = _new_session("T1 坐标台账", [
            {"name": "预填设备", "include_in_budget": True, "equipment_type": "switch_card"},
        ])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)

        c_rows = [BudgetEntry(agent_session_id=sess.id, budget_type="construction",
                              quota_no=f"T3A-{i}", quota_name=f"施工项{i}", unit="项",
                              quantity=i + 1, skilled_days=1.5, unskilled_days=0.5)
                  for i in range(2)]
        i_rows = [BudgetEntry(agent_session_id=sess.id, budget_type="instrument",
                              quota_no=f"T3C-{i}", quota_name=f"仪表项{i}", unit="台",
                              quantity=i + 1, machine_name=f"仪表{i}",
                              machine_qty_per_unit=2.0, machine_unit_price=100.0)
                  for i in range(2)]
        m_rows = [BudgetMaterialEntry(agent_session_id=sess.id, material_name=f"甲供主材{i}",
                                      unit="条", quantity=1, unit_price=10,
                                      supply_type="甲供材料", material_category="光缆",
                                      remark="", sort_order=i)
                  for i in range(MAT_JIA)] + \
                 [BudgetMaterialEntry(agent_session_id=sess.id, material_name=f"乙供主材{i}",
                                      unit="条", quantity=1, unit_price=10,
                                      supply_type="乙供材料", material_category="电缆",
                                      remark="", sort_order=10 + i)
                  for i in range(MAT_YI)]
        e_rows = [BudgetEquipmentEntry(agent_session_id=sess.id, equipment_name=f"设备{i}",
                                       equipment_spec="", unit="台", quantity=1,
                                       unit_price=100, material_code=f"MC{i}",
                                       needs_installation=True, equipment_category=cat,
                                       remark="", sort_order=i)
                  for i, cat in enumerate(EQ_CATS)]
        db.add_all(c_rows + i_rows + m_rows + e_rows)
        await db.commit()

        def _ids(rows):
            return [r.id for r in rows]

        for rows in (c_rows, i_rows, m_rows, e_rows):
            for r in rows:
                await db.refresh(r)
        out["db_ids"] = {
            "表三甲": _ids(c_rows), "表三丙": _ids(i_rows),
            "表四主材": _ids(m_rows), "表四设备": _ids(e_rows),
        }
        out["mat_by_id"] = {r.id: r for r in m_rows}
        out["quota_no_by_id"] = {r.id: r.quota_no for r in c_rows + i_rows}
        out["wl_prefill_count"] = None  # 由下面的 coord_map 长度断言

        coord_out = {}
        wb = await build_budget_workbook(db, sess, coord_out=coord_out)
        wb_plain = await build_budget_workbook(db, sess)   # 旧调用语义（无 coord_out）
        out["coord_map"] = coord_out["coord_map"]
        out["editable"] = coord_out["editable"]
        # 每张表每条登记行的 B 列实际值（证明登记的行"就是那条记录的行"）
        out["b_cells"] = {
            (sn, row): wb[sn].cell(row=row, column=2).value
            for sn, rows_map in out["coord_map"].items() for row in rows_map
        }
        # 表四主材 A 列（纯序号，段间空行应为 None）
        out["mat_col_a"] = {r: wb["表四主材"].cell(row=r, column=1).value
                            for r in range(9, 20)}

        d = tempfile.mkdtemp(prefix="quota-coordmap-")
        p1, p2 = os.path.join(d, "with_coords.xlsx"), os.path.join(d, "plain.xlsx")
        wb.save(p1)
        wb_plain.save(p2)
        out["paths"] = (p1, p2)

        # ── 会话 2：集成工作量细表有 DB 记录 → record_id 必须非 None ──
        sess2 = _new_session("T1 坐标台账-落库细表")
        db.add(sess2)
        await db.commit()
        await db.refresh(sess2)
        wl = IntegrationWorkloadEntry(agent_session_id=sess2.id, device_name="落库设备",
                                      work_item="设备安装", attr="新增", unit="台",
                                      quantity=1, unit_days=2.0, total_days=2.0, sort_order=0)
        db.add(wl)
        await db.commit()
        await db.refresh(wl)
        coord_out2 = {}
        await build_budget_workbook(db, sess2, coord_out=coord_out2)
        out["wl_db_coord"] = coord_out2["coord_map"]["集成工作量细表"]
        out["wl_db_id"] = wl.id
    return out


@pytest.fixture(scope="module")
def built():
    return asyncio.run(_build())


def test_product_identical_with_and_without_coord_out(built, capsys):
    """护栏：记坐标不得改动写入行为 —— 两次构表产物必须逐格 IDENTICAL。"""
    rc = diff(built["paths"][0], built["paths"][1])
    printed = capsys.readouterr().out
    print(printed.strip())
    assert rc == 0, printed


def test_row_counts_match_written_rows(built):
    cm = built["coord_map"]
    assert len(cm["表三甲"]) == 2                       # 2 条 construction
    assert len(cm["表三丙"]) == 2                       # 2 条 instrument
    assert len(cm["表四主材"]) == MAT_JIA + MAT_YI      # 5 条主材
    assert len(cm["表四设备"]) == len(EQ_CATS)           # 4 条设备
    # 细表 DB 无记录 → 预填 1 台设备（equipment_confirmed 里 1 台）
    assert len(cm["集成工作量细表"]) == 1
    # 无数据的表不进 coord_map
    assert set(cm) == set(EXPECTED_COLS)


def test_rows_within_data_ranges(built):
    for sheet, (first, last) in DATA_RANGE.items():
        rows = sorted(built["coord_map"][sheet])
        assert rows, sheet
        assert first <= rows[0] and rows[-1] <= last, (sheet, rows)
    # 表四设备：落在模板声明的大类预留行里（不推算，用模板常量比对）
    eq_rows = sorted(built["coord_map"]["表四设备"])
    allowed = set(TABLE4_EQUIPMENT_ROWS["二"]) | set(TABLE4_EQUIPMENT_ROWS["三"]) | {32}
    assert set(eq_rows) <= allowed, eq_rows


def test_formula_columns_never_in_cols(built):
    for sheet, rows_map in built["coord_map"].items():
        for row, entry in rows_map.items():
            cols = entry["cols"]
            assert set(cols) == set(EXPECTED_COLS[sheet]), (sheet, row)
            assert not (set(cols) & FORMULA_COLS[sheet]), (sheet, row)
    # 表四设备的 equipment_category 没有单元格 → 不在 cols 里
    assert "equipment_category" not in set(built["coord_map"]["表四设备"][
        min(built["coord_map"]["表四设备"])]["cols"].values())


def test_editable_consistent_with_coord_map(built):
    cm, ed = built["coord_map"], built["editable"]
    assert set(ed) == set(cm)
    for sheet, rows_map in cm.items():
        assert set(ed[sheet]) == {str(r) for r in rows_map}, sheet
        for row, entry in rows_map.items():
            assert ed[sheet][str(row)] == sorted(entry["cols"]), (sheet, row)


def test_record_id_non_none_for_db_rows_and_none_for_prefill(built):
    cm = built["coord_map"]
    for sheet, ids in built["db_ids"].items():
        got = {e["record_id"] for e in cm[sheet].values()}
        assert got == set(ids), (sheet, got, ids)
        assert None not in got, sheet
    # 预填行（DB 无记录）→ record_id 为 None
    assert {e["record_id"] for e in cm["集成工作量细表"].values()} == {None}
    # 细表有 DB 记录时 → 非 None，且就是那条记录的 id
    assert built["wl_db_coord"][11]["record_id"] == built["wl_db_id"]


def test_recorded_row_is_the_record_row(built):
    """同源校验：登记的行上确实写着该 record_id 对应记录的值。"""
    cm = built["coord_map"]
    # 表三甲/丙：B 列 = quota_no，登记行上的值必须就是该 record_id 的定额编号
    for sheet in ("表三甲", "表三丙"):
        for row, entry in cm[sheet].items():
            assert built["b_cells"][(sheet, row)] == \
                built["quota_no_by_id"][entry["record_id"]]
    for row, entry in cm["表四主材"].items():
        assert built["b_cells"][("表四主材", row)] == \
            built["mat_by_id"][entry["record_id"]].material_name
    # 表三甲第一条登记在首个数据行 9 上，且序号 A9=1
    assert 9 in cm["表三甲"]
    assert cm["表三甲"][9]["cols"]["B"] == TABLE_3A_COLS["B"] == "quota_no"


def test_equipment_rows_not_contiguous_and_skip_title_rows(built):
    rows = sorted(built["coord_map"]["表四设备"])
    # 行不连续：大类之间/子组之间跳空（2.1→2.2 之间就有空行）
    assert rows != list(range(rows[0], rows[0] + len(rows))), rows
    assert any(b - a > 1 for a, b in zip(rows, rows[1:])), rows
    # 没有标题行/子组头/小计行/附加费行被当成数据行：每行的 B 列都是设备名
    for row in rows:
        assert built["b_cells"][("表四设备", row)] in {f"设备{i}" for i in range(len(EQ_CATS))}
    # 大类标题行（如 "一 配套器材" 所在行）不得被登记
    assert rows[0] == 32  # category 一 的子组预留行，而非标题行


def test_material_jia_yi_segments_have_one_blank_row(built):
    cm = built["coord_map"]["表四主材"]
    jia = sorted(r for r, e in cm.items() if built["mat_by_id"][e["record_id"]].supply_type == "甲供材料")
    yi = sorted(r for r, e in cm.items() if built["mat_by_id"][e["record_id"]].supply_type == "乙供材料")
    assert len(jia) == MAT_JIA and len(yi) == MAT_YI
    assert max(jia) < min(yi)
    # 段间固定空 1 行（writer: yi_start = 甲供末行 + 2）
    assert min(yi) - max(jia) == 2
    assert built["mat_col_a"][max(jia) + 1] is None
