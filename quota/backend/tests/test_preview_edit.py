"""preview_edit 纯逻辑层测试（T2-1）。

覆盖 plan D1 / D1-b / D4 / D6 与 §1.6 的四个坑：白名单校验、坐标→记录映射、
值域转换，以及"只写用户改过的字段"这条防写脏保险。

坐标映射用**真实** coord_map 造：直接调 writer（write_table_4_material）在真模板上
跑一遍，拿到「写一行、记一行」的台账 —— 这样测的是真布局下的行号/列集/共享 cols
对象，而不是手编的假坐标。设备/细表部分用 writer 的**真列常量对象**
（TABLE_4_EQUIPMENT_COLS / WORKLOAD_COLS）构造坐标，同样不另抄一份列矩阵。
"""
import copy
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from app.scripts.generate_budget import (
    TABLE_3A_COLS,
    TABLE_3C_COLS,
    TABLE_4_EQUIPMENT_COLS,
    TABLE_4_MATERIAL_COLS,
    _normalize_material_category,
    get_template_path,
    write_table_4_material,
)
from app.scripts.integration_workload import WORKLOAD_COLS
from app.services.preview_edit import (
    EDITABLE_COLS,
    FORMULA_COLS,
    TEXT_MAX_LEN,
    sheet_for_db_table,
    validate_and_plan,
)

# 表四主材样例：(DB record_id, DB 里的 material_category, supply_type)
# 102 是坑 #1 的活样本：DB 存 "电路"，表格 L 列归一成 "电缆"（有损且不可逆）。
MAT_DB = [
    (101, "光缆", "甲供材料"),
    (102, "电路", "甲供材料"),
    (103, "其他", "甲供材料"),
    (104, "电缆", "乙供材料"),
    (105, "其他", "乙供材料"),
]

EQ_ROW = 32          # 表四设备 category 一 的子组预留行（T1 实测）
WL_ROW = 11          # 集成工作量细表首个数据行

MAT_DB_ROWS = {rid: SimpleNamespace(id=rid, material_category=category, quantity=1,
                                    needs_installation=None)
               for rid, category, _ in MAT_DB}


@pytest.fixture(scope="module")
def mat_coord_map():
    """真实 coord_map：{"表四主材": {行号: {"record_id", "cols"}}}。"""
    wb = load_workbook(str(get_template_path()), data_only=False)
    mats = [
        {
            "material_name": f"主材{rid}", "material_spec": "", "unit": "条",
            "quantity": 1, "unit_price": 10, "supply_type": supply_type,
            # 与 budget_workbook 一致：写入前先归一（所以表格里的 L 列是归一值）
            "material_category": _normalize_material_category(category),
            "remark": "", "_record_id": rid,
        }
        for rid, category, supply_type in MAT_DB
    ]
    coord_out: dict = {}
    write_table_4_material(wb, mats, project_name="T2-1", coord_out=coord_out)
    return {"表四主材": coord_out}

def _row_of(rows_map, record_id):
    """登记行号（改前映射里那条 record_id 的行）。"""
    return next(r for r, e in rows_map.items() if e["record_id"] == record_id)


def _material_values(_coord_map=None):
    """db_rows_by_sheet：按 sheet 分组的 DB 记录（主材列表 → {record_id: 记录}）。"""
    return {"表四主材": MAT_DB_ROWS}


def _equipment_coord_map(record_id):
    return {"表四设备": {EQ_ROW: {"record_id": record_id,
                                 "cols": TABLE_4_EQUIPMENT_COLS}}}


def _equipment_db_rows(record_id, **attrs):
    """db_rows_by_sheet：设备表的 DB 记录（DB 里 needs_installation 是 bool）。"""
    fields = {"needs_installation": True, "quantity": 1}
    fields.update(attrs)
    record = SimpleNamespace(id=record_id, **fields)
    return {"表四设备": {record_id: record}}


# ---------------------------------------------------------------------------
# ② sheet → DB 表
# ---------------------------------------------------------------------------

def test_sheet_for_db_table_known_and_unknown():
    assert sheet_for_db_table("表三甲") == "BudgetEntry"
    assert sheet_for_db_table("表三丙") == "BudgetEntry"
    assert sheet_for_db_table("表四主材") == "BudgetMaterialEntry"
    assert sheet_for_db_table("表四设备") == "BudgetEquipmentEntry"
    assert sheet_for_db_table("集成工作量细表") == "IntegrationWorkloadEntry"
    assert sheet_for_db_table("表一") is None      # 不可编辑的表 → 无 DB 表


def test_editable_cols_are_the_writer_constants():
    """列矩阵必须与 writer 同源（同一份对象），不能另抄一份而慢慢漂移。"""
    assert EDITABLE_COLS["表三甲"] is TABLE_3A_COLS
    assert EDITABLE_COLS["表三丙"] is TABLE_3C_COLS
    assert EDITABLE_COLS["表四主材"] is TABLE_4_MATERIAL_COLS
    assert EDITABLE_COLS["表四设备"] is TABLE_4_EQUIPMENT_COLS
    assert EDITABLE_COLS["集成工作量细表"] is WORKLOAD_COLS
    for sheet, cols in EDITABLE_COLS.items():
        assert not (set(cols) & FORMULA_COLS[sheet]), sheet   # 公式列不在矩阵内


# ---------------------------------------------------------------------------
# ③ 合法改动 → 计划
# ---------------------------------------------------------------------------

def test_valid_single_cell_plan(mat_coord_map):
    rows = mat_coord_map["表四主材"]
    plan, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": _row_of(rows, 101), "col": "E", "value": 48}],
        mat_coord_map, db_rows_by_sheet=_material_values(mat_coord_map),
    )
    assert errors == []
    assert plan == {"表四主材": {101: {"quantity": 48}}}


def test_last_of_duplicate_cells_wins(mat_coord_map):
    rows = mat_coord_map["表四主材"]
    row = _row_of(rows, 101)
    plan, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": row, "col": "E", "value": 5},
         {"sheet": "表四主材", "row": row, "col": "E", "value": 7}],
        mat_coord_map, db_rows_by_sheet=_material_values(mat_coord_map),
    )
    assert errors == []
    assert plan == {"表四主材": {101: {"quantity": 7}}}


def test_multi_cell_plan_uses_pre_change_coord_map(mat_coord_map):
    """D1：多格同改（含改路由字段 supply_type）全部落在**同一份改前映射**上。"""
    before = copy.deepcopy(mat_coord_map)
    rows = mat_coord_map["表四主材"]
    row101, row104 = _row_of(rows, 101), _row_of(rows, 104)
    plan, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": row101, "col": "E", "value": 5},
         # J 列是路由字段：改完该行重建后会落到乙供段，但本次定位仍用改前行号
         {"sheet": "表四主材", "row": row101, "col": "J", "value": "乙供材料"},
         {"sheet": "表四主材", "row": row104, "col": "F", "value": 20.5}],
        mat_coord_map, db_rows_by_sheet=_material_values(mat_coord_map),
    )
    assert errors == []
    assert plan == {"表四主材": {
        101: {"quantity": 5, "supply_type": "乙供材料"},
        104: {"unit_price": 20.5},
    }}
    # 改前映射一个字节都没动（含共享 cols 对象）
    assert mat_coord_map == before
    assert rows[row101]["record_id"] == 101 and rows[row104]["record_id"] == 104


def test_empty_changes_is_an_empty_plan(mat_coord_map):
    """空 changes 的拒绝是端点的事（T2-2），纯逻辑层只回空计划。"""
    assert validate_and_plan([], mat_coord_map) == ({}, [])


# ---------------------------------------------------------------------------
# ④ 白名单／锁定列
# ---------------------------------------------------------------------------

def test_unknown_sheet(mat_coord_map):
    plan, errors = validate_and_plan(
        [{"sheet": "表一", "row": 9, "col": "B", "value": 1}], mat_coord_map)
    assert plan == {}
    assert errors == [{"sheet": "表一", "row": 9, "col": "B", "reason": "unknown_sheet"}]


def test_unknown_row(mat_coord_map):
    for bad_row in (9999, "abc", None, 11.5, True):
        plan, errors = validate_and_plan(
            [{"sheet": "表四主材", "row": bad_row, "col": "E", "value": 1}],
            mat_coord_map)
        assert plan == {}, bad_row
        assert errors == [{"sheet": "表四主材", "row": bad_row, "col": "E",
                           "reason": "unknown_row"}], bad_row


@pytest.mark.parametrize("sheet,row,col,reason", [
    ("表四主材", 10, "G", "formula_column"),        # =E*F 合计除税
    ("表四主材", 10, "h", "formula_column"),        # 小写列字母也要归一后判定
    ("表三甲", 9, "I", "formula_column"),           # =G*E
    ("集成工作量细表", 11, "B", "formula_column"),   # 公式序号列
    ("表四主材", 10, "A", "not_editable"),          # 序号列：矩阵外且非公式
    ("表四主材", 10, "M", "not_editable"),          # 矩阵外
    ("表四设备", 32, "M", "not_editable"),
    ("表四主材", 10, "1", "not_editable"),          # 非法列标识
])
def test_locked_columns(sheet, row, col, reason):
    """公式列与矩阵外列都拒，但 reason 要能区分（前端提示文案不同）。"""
    coord_map = {"表四主材": {10: {"record_id": 1, "cols": TABLE_4_MATERIAL_COLS}},
                 "表三甲": {9: {"record_id": 1, "cols": TABLE_3A_COLS}},
                 "表四设备": {32: {"record_id": 1, "cols": TABLE_4_EQUIPMENT_COLS}},
                 "集成工作量细表": {11: {"record_id": 1, "cols": WORKLOAD_COLS}}}
    plan, errors = validate_and_plan(
        [{"sheet": sheet, "row": row, "col": col, "value": 1}], coord_map)
    assert plan == {}
    assert errors == [{"sheet": sheet, "row": row, "col": col, "reason": reason}]


def test_whole_batch_rejected_when_any_cell_invalid(mat_coord_map):
    rows = mat_coord_map["表四主材"]
    plan, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": _row_of(rows, 101), "col": "E", "value": 9},
         {"sheet": "表四主材", "row": _row_of(rows, 104), "col": "E", "value": -1}],
        mat_coord_map, db_rows_by_sheet=_material_values(mat_coord_map),
    )
    assert plan == {}                       # 不做部分成功（D4）
    assert [e["reason"] for e in errors] == ["invalid_value"]
    assert errors[0]["sheet"] == "表四主材" and errors[0]["col"] == "E"


# ---------------------------------------------------------------------------
# ⑤ 值域转换（D6）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("是", True), ("否", False), ("  是  ", True), (True, True), (False, False),
])
def test_needs_installation_zh_and_bool(value, expected):
    coord_map = _equipment_coord_map(7)
    plan, errors = validate_and_plan(
        [{"sheet": "表四设备", "row": EQ_ROW, "col": "L", "value": value}],
        coord_map, db_rows_by_sheet=_equipment_db_rows(7))
    assert errors == [], value
    assert plan == {"表四设备": {7: {"needs_installation": expected}}}


@pytest.mark.parametrize("value", ["X", "", "true", "是 的", 1, 0, 2.0, None, ["是"]])
def test_needs_installation_invalid(value):
    coord_map = _equipment_coord_map(7)
    plan, errors = validate_and_plan(
        [{"sheet": "表四设备", "row": EQ_ROW, "col": "L", "value": value}],
        coord_map, db_rows_by_sheet=_equipment_db_rows(7))
    assert plan == {}, value
    assert [e["reason"] for e in errors] == ["invalid_value"], value


@pytest.mark.parametrize("value", [-1, -0.01, float("inf"), float("-inf"), float("nan"),
                                   "abc", "", "1,000", "48元", None, True, False,
                                   {"v": 1}, [1]])
def test_numeric_column_rejects(mat_coord_map, value):
    rows = mat_coord_map["表四主材"]
    plan, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": _row_of(rows, 101), "col": "E", "value": value}],
        mat_coord_map, db_rows_by_sheet=_material_values(mat_coord_map))
    assert plan == {}, value
    assert [e["reason"] for e in errors] == ["invalid_value"], value


@pytest.mark.parametrize("value,expected", [
    (48, 48), (48.5, 48.5), ("48.00", 48), (" 7 ", 7), (0, 0), (0.0, 0), ("0", 0),
])
def test_numeric_column_accepts(mat_coord_map, value, expected):
    rows = mat_coord_map["表四主材"]
    plan, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": _row_of(rows, 101), "col": "E", "value": value}],
        mat_coord_map, db_rows_by_sheet=_material_values(mat_coord_map))
    assert errors == [], value
    assert plan["表四主材"][101]["quantity"] == expected


def test_text_column_trims_and_caps_length(mat_coord_map):
    rows = mat_coord_map["表四主材"]
    row = _row_of(rows, 102)
    db_rows = _material_values(mat_coord_map)
    plan, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": row, "col": "K", "value": "  备注  "}],
        mat_coord_map, db_rows_by_sheet=db_rows)
    assert errors == [] and plan == {"表四主材": {102: {"remark": "备注"}}}

    ok, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": row, "col": "K", "value": "x" * TEXT_MAX_LEN}],
        mat_coord_map, db_rows_by_sheet=db_rows)
    assert errors == [] and len(ok["表四主材"][102]["remark"]) == TEXT_MAX_LEN

    plan, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": row, "col": "K", "value": "x" * (TEXT_MAX_LEN + 1)}],
        mat_coord_map, db_rows_by_sheet=db_rows)
    assert plan == {}
    assert [e["reason"] for e in errors] == ["text_too_long"]

    # 数字写进文本列 = 类型混淆 → 拒（否则 DB 文本列会存进"看起来是数字"的值）
    plan, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": row, "col": "K", "value": 48}],
        mat_coord_map, db_rows_by_sheet=db_rows)
    assert plan == {}
    assert [e["reason"] for e in errors] == ["invalid_value"]


def test_material_category_written_verbatim(mat_coord_map):
    """坑 #1：用户主动改 L 列时原样写入，不做反向归一（电缆 → 不猜回 电路）。"""
    rows = mat_coord_map["表四主材"]
    plan, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": _row_of(rows, 102), "col": "L", "value": "电缆"}],
        mat_coord_map, db_rows_by_sheet=_material_values(mat_coord_map))
    assert errors == []
    assert plan == {"表四主材": {102: {"material_category": "电缆"}}}


# ---------------------------------------------------------------------------
# ⑥ D1-b 保险：计划只含用户改过的字段
# ---------------------------------------------------------------------------

def test_plan_contains_only_changed_fields(mat_coord_map):
    """只改数值列时，计划里**不得**出现任何归一化字段 —— 防写脏的唯一保险。

    表四主材 102 的 DB 原值是 "电路"（表格 L 列被归一成 "电缆"）；
    表四设备那条记录的 needs_installation 在 DB 是 bool（表格里是"是"）。
    若实现按渲染值回写，这两个字段就会被写成 "电缆" / "是"。
    """
    assert _normalize_material_category("电路") == "电缆"      # 前提：确实有损
    rows = mat_coord_map["表四主材"]
    mat_row = _row_of(rows, 102)
    eq_id = 7
    coord_map = {**mat_coord_map, **_equipment_coord_map(eq_id)}

    plan, errors = validate_and_plan(
        [{"sheet": "表四主材", "row": mat_row, "col": "E", "value": 3},
         {"sheet": "表四设备", "row": EQ_ROW, "col": "E", "value": 2}],
        coord_map,
        db_rows_by_sheet={**_material_values(mat_coord_map),
                          **_equipment_db_rows(eq_id, needs_installation=True)},
    )
    assert errors == []
    assert plan == {"表四主材": {102: {"quantity": 3}},
                    "表四设备": {eq_id: {"quantity": 2}}}
    # 显式锁死：归一化/文本化字段一个都不许出现
    planned_fields = {f for per_sheet in plan.values()
                      for fields in per_sheet.values() for f in fields}
    assert planned_fields == {"quantity"}
    assert "material_category" not in planned_fields
    assert "needs_installation" not in planned_fields


# ---------------------------------------------------------------------------
# ⑦ 预填行 / record_id 按 sheet 唯一（坑 #3） / coord_map 缺失（坑 #4）
# ---------------------------------------------------------------------------

def test_prefill_row_reported_not_planned():
    """D3：record_id 为 None 的预填行由 T2-2 先落库，纯逻辑层只识别并报出。"""
    coord_map = {"集成工作量细表": {WL_ROW: {"record_id": None, "cols": WORKLOAD_COLS}}}
    plan, errors = validate_and_plan(
        [{"sheet": "集成工作量细表", "row": WL_ROW, "col": "G", "value": 2}],
        coord_map, db_rows_by_sheet={"集成工作量细表": {}})
    assert plan == {}
    assert errors == [{"sheet": "集成工作量细表", "row": WL_ROW, "col": "G",
                       "reason": "prefill_row"}]


def test_record_id_must_exist_in_its_own_sheet():
    """坑 #3：id 只在同一张表内唯一 → 必须按 sheet 查；跨表同号不能蒙混过关。"""
    coord_map = {"表四设备": {EQ_ROW: {"record_id": 1, "cols": TABLE_4_EQUIPMENT_COLS}}}
    change = [{"sheet": "表四设备", "row": EQ_ROW, "col": "E", "value": 2}]
    # 主材表里恰好有 id=1，但设备表里没有 → 拒
    plan, errors = validate_and_plan(
        change, coord_map,
        db_rows_by_sheet={"表四主材": {1: SimpleNamespace(id=1)}, "表四设备": {}})
    assert plan == {}
    assert [e["reason"] for e in errors] == ["unknown_record"]
    # 不传 db_rows_by_sheet ＝ 调用方自负交叉校验
    plan, errors = validate_and_plan(change, coord_map)
    assert errors == [] and plan == {"表四设备": {1: {"quantity": 2}}}


def test_coord_map_missing_and_malformed_change():
    """坑 #4：writer 中途 raise 时 coord_out 里没有 coord_map 键。"""
    change = {"sheet": "表四主材", "row": 10, "col": "E", "value": 1}
    for broken in (None, [], "x", 3):
        plan, errors = validate_and_plan([change], broken)
        assert plan == {}
        assert [e["reason"] for e in errors] == ["coord_map_missing"], broken
    plan, errors = validate_and_plan([change, "oops", None], {"表四主材": {}})
    assert plan == {}
    assert [e["reason"] for e in errors] == ["unknown_row", "malformed_change",
                                             "malformed_change"]


# ---------------------------------------------------------------------------
# ⑧ 共享 cols 对象：绝不就地修改 coord_map
# ---------------------------------------------------------------------------

def test_does_not_mutate_shared_cols(mat_coord_map):
    """cols 是与 writer 共享的**同一份**模块常量对象 → 实现不得就地改它。"""
    rows = mat_coord_map["表四主材"]
    assert rows[_row_of(rows, 101)]["cols"] is TABLE_4_MATERIAL_COLS
    before = copy.deepcopy(mat_coord_map)
    changes = [
        {"sheet": "表四主材", "row": _row_of(rows, 101), "col": "E", "value": 3},
        {"sheet": "表四主材", "row": _row_of(rows, 102), "col": "L", "value": "电缆"},
        {"sheet": "表四主材", "row": 9999, "col": "Z", "value": 1},   # 失败路径
        {"sheet": "表四主材", "row": 9999, "col": "G", "value": 1},   # 失败路径
    ]
    first = validate_and_plan(changes, mat_coord_map,
                              db_rows_by_sheet=_material_values(mat_coord_map))
    second = validate_and_plan(changes, mat_coord_map,
                               db_rows_by_sheet=_material_values(mat_coord_map))
    assert first == second                       # 幂等：连续调用结果一致
    assert mat_coord_map == before               # 两次调用都没改到 coord_map
    assert rows[_row_of(rows, 101)]["cols"] is TABLE_4_MATERIAL_COLS
