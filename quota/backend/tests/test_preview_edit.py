"""新保存契约（按行提交）的纯逻辑层测试：白名单 / 值域转换 / 整批拒绝 / D1-b 保险。

原文件测的是旧 ``preview_edit.validate_and_plan``（按 ``{row, col}`` 定位）。该函数已被
``preview_commit.plan_commit``（按 ``record_id`` 定位）取代，本节把它守的**仍然活着**的
规则逐条迁到 ``plan_commit`` 的用例形态，只删掉随旧契约一起消失的规则：

- 值域转换（D6）：``_convert_value`` 的数值 / 文本 / bool 各分支 —— 只有这里逐条覆盖；
- 公式列与矩阵外列的区分（D4：两者都拒、但 ``reason`` 不同）、整批拒绝（**不返回**半成品
  计划，违规即抛 ``CommitRejected``）；
- ``EDITABLE_COLS`` 与 writer 常量同源、且连跑两次不被就地修改；
- ``unknown_record`` 必须落在**本表**的记录集里（坑 #3：id 只在同一张表内唯一）。

迁移落点为什么选**本文件**而不是并入 ``tests/test_preview_commit.py``（任务 6.2 要求二选一
并说明理由）：那个文件的 docstring 明确"只喂**手写**的 ``db_rows_by_sheet``"，而本文件保留
了**真实模板**这一数据来源（writer 真列常量 + 真 coord_map）。搬过去会把模板依赖拖进纯替身
文件，违背它的定位。

列矩阵与台账都取自真实来源，不另抄一份：``mat_coord_map`` 直接调 writer
（``write_table_4_material``）在真模板上跑一遍拿「写一行、记一行」的台账（用于断言
``cols`` 与 writer 是同**一份对象**）；列矩阵断言用 writer 的**真列常量对象**
（``TABLE_*_COLS`` / ``WORKLOAD_COLS``）。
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
from app.services.preview_commit import CommitRejected, plan_commit
from app.services.preview_edit import (
    EDITABLE_COLS,
    FORMULA_COLS,
    TEXT_MAX_LEN,
    sheet_for_db_table,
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

MAT_DB_ROWS = {rid: SimpleNamespace(id=rid, material_category=category,
                                    supply_type=supply_type, quantity=1)
               for rid, category, supply_type in MAT_DB}

# 白名单/锁定列用例用：每张表**一条** DB 记录（plan_commit 只读 id /
# equipment_category / supply_type 这类属性，本层不查表、不碰 DB）。
DB_ROW_FOR_SHEET = {
    "表三甲": {1: SimpleNamespace(id=1, budget_type="construction")},
    "表三丙": {1: SimpleNamespace(id=1, budget_type="instrument")},
    "表四主材": {1: SimpleNamespace(id=1, supply_type="甲供材料")},
    "表四设备": {1: SimpleNamespace(id=1, equipment_category="一")},
    "集成工作量细表": {1: SimpleNamespace(id=1)},
}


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


def _material_db_rows():
    """db_rows_by_sheet：按 sheet 分组的 DB 记录（主材列表 → {record_id: 记录}）。"""
    return {"表四主材": MAT_DB_ROWS}


def _equipment_db_rows(record_id, **attrs):
    """db_rows_by_sheet：设备表的 DB 记录（DB 里 needs_installation 是 bool）。"""
    fields = {"needs_installation": True, "quantity": 1}
    fields.update(attrs)
    record = SimpleNamespace(id=record_id, **fields)
    return {"表四设备": {record_id: record}}


def _payload(sheet, rows, baseline):
    """plan_commit 的载荷（spec §5.1）：``baseline`` 必须与库里的 record_id 集合一致。"""
    return {"sheets": {sheet: {"baseline": baseline, "rows": rows}}}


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
    """列矩阵必须与 writer 同源（同一份对象），不能另抄一份而慢慢漂移。

    新契约与旧实现共用这一份矩阵（``plan_commit`` 用它判白名单、``FORMULA_COLS`` 用它
    细分原因）—— 它是"哪些列可写"的**唯一**定义处。
    """
    assert EDITABLE_COLS["表三甲"] is TABLE_3A_COLS
    assert EDITABLE_COLS["表三丙"] is TABLE_3C_COLS
    assert EDITABLE_COLS["表四主材"] is TABLE_4_MATERIAL_COLS
    assert EDITABLE_COLS["表四设备"] is TABLE_4_EQUIPMENT_COLS
    assert EDITABLE_COLS["集成工作量细表"] is WORKLOAD_COLS
    for sheet, cols in EDITABLE_COLS.items():
        assert not (set(cols) & FORMULA_COLS[sheet]), sheet   # 公式列不在矩阵内


# ---------------------------------------------------------------------------
# ③ 白名单／锁定列（整批拒绝：违规即抛 CommitRejected，不返回半成品计划）
# ---------------------------------------------------------------------------

def test_unknown_sheet_rejects_whole_batch():
    """未知表 → ``unknown_sheet``，且它把**同批**其它表的合法改动一起带走（整批拒绝）。

    旧用例断言 ``plan == {}``；新契约里"没有半成品计划"由**抛异常**表达（见 plan_commit
    的不变量：不允许改成 ``return plans, errors``，否则调用方会拿到缺行的计划）。
    """
    with pytest.raises(CommitRejected) as exc:
        plan_commit({"sheets": {
            "表一": {"baseline": [], "rows": [{"record_id": 1, "cells": {"B": 1}}]},
            "表三甲": {"baseline": [1], "rows": [{"record_id": 1, "cells": {"E": 2}}]},
        }}, db_rows_by_sheet=DB_ROW_FOR_SHEET)
    assert exc.value.errors == [{"sheet": "表一", "reason": "unknown_sheet"}]


@pytest.mark.parametrize("sheet,col,reason", [
    ("表四主材", "G", "formula_column"),        # =E*F 合计除税
    ("表四主材", "h", "formula_column"),        # 小写列字母也要归一后判定
    ("表三甲", "I", "formula_column"),           # =G*E
    ("集成工作量细表", "B", "formula_column"),   # 公式序号列
    ("表四主材", "A", "not_editable"),          # 序号列：矩阵外且非公式
    ("表四主材", "M", "not_editable"),          # 矩阵外
    ("表四设备", "M", "not_editable"),
    ("表四主材", "1", "not_editable"),          # 非法列标识
])
def test_locked_columns(sheet, col, reason):
    """公式列与矩阵外列都拒，但 reason 要能区分（前端提示文案不同）。

    旧载荷按 ``{row, col}`` 传，新载荷按 ``{record_id, cells: {列字母: 值}}`` 传 ——
    "行号越权"这一说在新契约里不存在（按 record_id 定位），故本用例只守列越权。
    """
    with pytest.raises(CommitRejected) as exc:
        plan_commit(_payload(sheet, [{"record_id": 1, "cells": {col: 1}}], [1]),
                    db_rows_by_sheet=DB_ROW_FOR_SHEET)
    assert exc.value.errors == [{"sheet": sheet, "record_id": 1, "reason": reason,
                                 "col": col}]


def test_whole_batch_rejected_when_any_cell_invalid():
    """一条非法 → 整批拒绝（plan D4：不做部分成功；抛错即"不返回半成品计划"）。"""
    with pytest.raises(CommitRejected) as exc:
        plan_commit(_payload("表四主材", [
            {"record_id": 101, "cells": {"E": 9}},
            {"record_id": 104, "cells": {"E": -1}},
        ], sorted(MAT_DB_ROWS)), db_rows_by_sheet=_material_db_rows())
    errors = exc.value.errors
    assert [e["reason"] for e in errors] == ["invalid_value"]
    assert errors[0]["sheet"] == "表四主材" and errors[0]["col"] == "E"
    assert errors[0]["record_id"] == 104


# ---------------------------------------------------------------------------
# ⑤ 值域转换（D6）—— 只有本文件逐条覆盖这些分支
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("是", True), ("否", False), ("  是  ", True), (True, True), (False, False),
])
def test_needs_installation_zh_and_bool(value, expected):
    plans = plan_commit(_payload("表四设备", [{"record_id": 7, "cells": {"L": value}}], [7]),
                        db_rows_by_sheet=_equipment_db_rows(7))
    assert plans["表四设备"][0]["record_id"] == 7
    assert plans["表四设备"][0]["cells"] == {"needs_installation": expected}


@pytest.mark.parametrize("value", ["X", "", "true", "是 的", 1, 0, 2.0, None, ["是"]])
def test_needs_installation_invalid(value):
    with pytest.raises(CommitRejected) as exc:
        plan_commit(_payload("表四设备", [{"record_id": 7, "cells": {"L": value}}], [7]),
                    db_rows_by_sheet=_equipment_db_rows(7))
    assert [e["reason"] for e in exc.value.errors] == ["invalid_value"], value


@pytest.mark.parametrize("value", [-1, -0.01, float("inf"), float("-inf"), float("nan"),
                                   "abc", "", "1,000", "48元", None, True, False,
                                   {"v": 1}, [1]])
def test_numeric_column_rejects(value):
    with pytest.raises(CommitRejected) as exc:
        plan_commit(_payload("表四主材", [{"record_id": 101, "cells": {"E": value}}],
                             sorted(MAT_DB_ROWS)),
                    db_rows_by_sheet=_material_db_rows())
    assert [e["reason"] for e in exc.value.errors] == ["invalid_value"], value


@pytest.mark.parametrize("value,expected", [
    (48, 48), (48.5, 48.5), ("48.00", 48), (" 7 ", 7), (0, 0), (0.0, 0), ("0", 0),
])
def test_numeric_column_accepts(value, expected):
    plans = plan_commit(_payload("表四主材", [{"record_id": 101, "cells": {"E": value}}],
                                 sorted(MAT_DB_ROWS)),
                        db_rows_by_sheet=_material_db_rows())
    assert plans["表四主材"][0]["cells"]["quantity"] == expected


def test_text_column_trims_and_caps_length():
    """K 列（remark）＝文本列：裁剪首尾空白；255 上限单独报 ``text_too_long``。"""
    db_rows = _material_db_rows()

    def run(value):
        return plan_commit(_payload("表四主材", [{"record_id": 102, "cells": {"K": value}}],
                                    sorted(MAT_DB_ROWS)), db_rows_by_sheet=db_rows)

    assert run("  备注  ")["表四主材"][0]["cells"] == {"remark": "备注"}
    assert len(run("x" * TEXT_MAX_LEN)["表四主材"][0]["cells"]["remark"]) == TEXT_MAX_LEN

    with pytest.raises(CommitRejected) as exc:
        run("x" * (TEXT_MAX_LEN + 1))
    assert [e["reason"] for e in exc.value.errors] == ["text_too_long"]

    # 数字写进文本列 = 类型混淆 → 拒（否则 DB 文本列会存进"看起来是数字"的值）
    with pytest.raises(CommitRejected) as exc:
        run(48)
    assert [e["reason"] for e in exc.value.errors] == ["invalid_value"]


def test_material_category_written_verbatim():
    """坑 #1：用户主动改 L 列时原样写入，不做反向归一（电缆 → 不猜回 电路）。"""
    plans = plan_commit(_payload("表四主材", [{"record_id": 102, "cells": {"L": "电缆"}}],
                                 sorted(MAT_DB_ROWS)),
                        db_rows_by_sheet=_material_db_rows())
    assert plans["表四主材"][0]["cells"] == {"material_category": "电缆"}


# ---------------------------------------------------------------------------
# ⑥ D1-b 保险：计划只含用户改过的字段
# ---------------------------------------------------------------------------

def test_plan_contains_only_changed_fields():
    """只改数值列时，计划里**不得**出现任何归一化字段 —— 防写脏的唯一保险。

    表四主材 102 的 DB 原值是 "电路"（表格 L 列被归一成 "电缆"）；
    表四设备那条记录的 needs_installation 在 DB 是 bool（表格里是"是"）。
    若实现按渲染值回写，这两个字段就会被写成 "电缆" / "是"。
    """
    assert _normalize_material_category("电路") == "电缆"      # 前提：确实有损
    eq_id = 7
    plans = plan_commit({
        "sheets": {
            "表四主材": {"baseline": sorted(MAT_DB_ROWS),
                         "rows": [{"record_id": 102, "cells": {"E": 3}}]},
            "表四设备": {"baseline": [eq_id],
                         "rows": [{"record_id": eq_id, "cells": {"E": 2}}]},
        },
    }, db_rows_by_sheet={**_material_db_rows(),
                         **_equipment_db_rows(eq_id, needs_installation=True)})
    assert plans["表四主材"][0]["cells"] == {"quantity": 3}
    assert plans["表四设备"][0]["cells"] == {"quantity": 2}
    # 显式锁死：归一化/文本化字段一个都不许出现
    planned_fields = {f for per_sheet in plans.values()
                      for row in per_sheet for f in row["cells"]}
    assert planned_fields == {"quantity"}
    assert "material_category" not in planned_fields
    assert "needs_installation" not in planned_fields


# ---------------------------------------------------------------------------
# ⑦ record_id 按 sheet 唯一（坑 #3）
# ---------------------------------------------------------------------------

def test_record_id_must_exist_in_its_own_sheet():
    """坑 #3：id 只在同一张表内唯一 → 必须按 sheet 查；跨表同号不能蒙混过关。"""
    # 主材表里恰好有 id=1，但设备表里没有 → 拒（baseline 与库一致才走得到这一步）
    with pytest.raises(CommitRejected) as exc:
        plan_commit(_payload("表四设备", [{"record_id": 1, "cells": {"E": 2}}], []),
                    db_rows_by_sheet={"表四主材": {1: SimpleNamespace(id=1)},
                                      "表四设备": {}})
    assert [e["reason"] for e in exc.value.errors] == ["unknown_record"]
    # 同号落在**自己**那张表里则合法（跨表同号本身不是错误，查错表才是）
    plans = plan_commit(_payload("表四设备", [{"record_id": 1, "cells": {"E": 2}}], [1]),
                        db_rows_by_sheet={"表四主材": {1: SimpleNamespace(id=1)},
                                          "表四设备": {1: SimpleNamespace(id=1)}})
    assert plans["表四设备"][0]["cells"] == {"quantity": 2}


def test_malformed_row_entry_is_rejected():
    """行清单里的元素不是 dict（JSON 里可出现的 ``"oops"`` / ``null``）→ 逐条
    ``malformed_change``，且 ``row_index`` 是**提交序下标**。"""
    with pytest.raises(CommitRejected) as exc:
        plan_commit({"sheets": {"表三甲": {
            "baseline": [1],
            "rows": [{"record_id": 1, "cells": {}}, "oops", None]}}},
            db_rows_by_sheet=DB_ROW_FOR_SHEET)
    assert [e["reason"] for e in exc.value.errors] == ["malformed_change", "malformed_change"]
    assert [e["row_index"] for e in exc.value.errors] == [1, 2]


# ---------------------------------------------------------------------------
# ⑧ 共享 cols 对象：绝不就地修改
# ---------------------------------------------------------------------------

def test_does_not_mutate_shared_cols(mat_coord_map):
    """cols 是与 writer 共享的**同一份**模块常量对象 → 实现不得就地改它。

    新契约下 ``plan_commit`` 按 record_id 定位、不再收 coord_map，所以本用例守两件事：
    ① writer 台账里登记的 cols 就是 ``EDITABLE_COLS`` 里那份对象（前提：writer 与矩阵
       改成各抄一份，本用例立即 FAILED）；
    ② ``plan_commit`` 连跑两次结果一致，且没有就地改 ``EDITABLE_COLS`` / ``FORMULA_COLS``
       / 台账（``mat_coord_map`` 的 cols 与 ``EDITABLE_COLS`` 是同一批对象，故一起受检）。
    """
    rows = mat_coord_map["表四主材"]
    assert rows[_row_of(rows, 101)]["cols"] is TABLE_4_MATERIAL_COLS
    assert rows[_row_of(rows, 101)]["cols"] is EDITABLE_COLS["表四主材"]

    before_coord = copy.deepcopy(mat_coord_map)
    before_cols = copy.deepcopy(EDITABLE_COLS)
    before_formula = copy.deepcopy(FORMULA_COLS)
    payload = _payload("表四主材", [
        {"record_id": 101, "cells": {"E": 3}},
        {"record_id": 102, "cells": {"L": "电缆"}},
        {"record_id": 9999, "cells": {"Z": 1}},      # 失败路径：野 record_id + 矩阵外列
        {"record_id": 9999, "cells": {"G": 1}},      # 失败路径：野 record_id + 公式列
    ], sorted(MAT_DB_ROWS))

    def run():
        try:
            plan_commit(payload, db_rows_by_sheet=_material_db_rows())
        except CommitRejected as exc:
            return exc.errors
        raise AssertionError("这组载荷必须被拒（否则本用例失去失败路径覆盖）")

    first, second = run(), run()
    assert first == second                       # 幂等：连续调用结果一致
    assert EDITABLE_COLS == before_cols          # 两次调用都没改到共享列矩阵
    assert FORMULA_COLS == before_formula
    assert mat_coord_map == before_coord         # 也没改到台账
    assert rows[_row_of(rows, 101)]["cols"] is TABLE_4_MATERIAL_COLS
