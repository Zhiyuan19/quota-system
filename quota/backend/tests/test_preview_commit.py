"""新保存载荷的纯逻辑层（spec 2026-10-12 §5）：校验、删除差集、段/块排序。

本文件只喂**手写**的 db_rows_by_sheet（简单对象即可，本层只读
`id` / `equipment_category` / `supply_type` 这类属性）—— 测试替身见 Step 4 的
`tests/commit_helpers.py`。
"""
import pytest

from tests.commit_helpers import Row      # tests/ 是包（有 __init__.py），须带 tests. 前缀（同 xlsx_diff 的用法）
from app.services.preview_commit import CommitRejected, plan_commit


def _payload(sheet, rows, baseline):
    return {"sheets": {sheet: {"baseline": baseline, "rows": rows}}}


def test_patch_only_touches_submitted_columns():
    plans = plan_commit(
        _payload("表三甲", [{"record_id": 96, "cells": {"E": 12}}], [96]),
        db_rows_by_sheet={"表三甲": {96: Row(id=96, budget_type="construction")}},
    )
    assert plans["表三甲"] == [
        {"record_id": 96, "cells": {"quantity": 12}, "resolve": None, "segment": None,
         "category": None},
    ]


def test_baseline_mismatch_is_rejected():
    # baseline=[96,97] 而库里只有 96 → 提交里多出 97（客户端手里的行库里已没了）。
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {}}], [96, 97]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors == [{"sheet": "表三甲", "reason": "stale_snapshot",
                                 "detail": "看到的行与库里的不一致（提交里多出 [97]）"}]


def test_baseline_db_extra_row_reports_library_side_detail():
    # 反向：baseline=[96] 而库里有 96/97 → 库里多出 97（那是别人新加的行，这次保存会删掉它）。
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {}}], [96]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96), 97: Row(id=97)}},
        )
    assert exc.value.errors == [{"sheet": "表三甲", "reason": "stale_snapshot",
                                 "detail": "看到的行与库里的不一致（库里多出 [97]）"}]


def test_baseline_with_non_int_element_is_malformed_not_500():
    # 混合类型 baseline（JSON 里可出现的 [96, "x"]）必须先被判非法，而不是在 sorted 比较里抛
    # TypeError 冒成 500。校验层不许崩。
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {}}], [96, "x"]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors == [{"sheet": "表三甲", "reason": "malformed_payload"}]


def test_baseline_with_bool_element_is_malformed():
    # bool 是 int 子类，必须显式拒绝（True 会等于 1）。
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {}}], [True]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors == [{"sheet": "表三甲", "reason": "malformed_payload"}]


def test_baseline_duplicates_are_tolerated():
    # spec §5 用**集合**语义：baseline 含重复元素（[96,96]）不该误报 stale_snapshot。
    plans = plan_commit(
        _payload("表三甲", [{"record_id": 96, "cells": {}}], [96, 96]),
        db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
    )
    assert [r["record_id"] for r in plans["表三甲"]] == [96]


def test_bool_record_id_is_rejected():
    # 既有约定（preview_edit._normalize_row）显式拒绝 bool；record_id=True 不是合法的行主键。
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": True, "cells": {}}], [96]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors == [{"sheet": "表三甲", "reason": "malformed_change", "row_index": 0}]


def test_unknown_record_is_rejected():
    with pytest.raises(CommitRejected) as exc:
        # baseline 必须与 DB 一致（否则先撞 stale_snapshot，到不了 unknown_record 分支）；
        # 而 rows 引用了一个不在该表里的 record_id 999。
        plan_commit(
            _payload("表三甲", [{"record_id": 999, "cells": {}}], [96]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors[0]["reason"] == "unknown_record"


def test_duplicate_record_is_rejected():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {}}, {"record_id": 96, "cells": {}}],
                     [96]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors[0]["reason"] == "duplicate_record"


def test_formula_column_and_not_editable_column_are_rejected():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {"H": 1, "Z": 2}}], [96]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    reasons = sorted(e["reason"] for e in exc.value.errors)
    assert reasons == ["formula_column", "not_editable"]


def test_invalid_value_is_rejected():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {"E": -1}}], [96]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors[0]["reason"] == "invalid_value"


def test_delete_is_expressed_by_absence():
    plans = plan_commit(
        _payload("表三甲", [{"record_id": 96, "cells": {}}], [96, 97]),
        db_rows_by_sheet={"表三甲": {96: Row(id=96), 97: Row(id=97)}},
    )
    assert [r["record_id"] for r in plans["表三甲"]] == [96]   # 97 缺省 = 删除


def test_empty_rows_means_clear_the_sheet():
    plans = plan_commit(
        _payload("表三甲", [], [96]),
        db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
    )
    assert plans["表三甲"] == []


def test_new_row_needs_quota_no():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": None, "cells": {"E": 1}}], []),
            db_rows_by_sheet={"表三甲": {}},
        )
    assert exc.value.errors[0]["reason"] == "missing_quota_no"


def test_new_row_carries_resolve_key():
    plans = plan_commit(
        _payload("表三甲", [{"record_id": None, "quota_no": "TXL7-029", "cells": {"E": 3}}], []),
        db_rows_by_sheet={"表三甲": {}},
    )
    assert plans["表三甲"][0]["resolve"] == {"quota_no": "TXL7-029"}
    assert plans["表三甲"][0]["cells"] == {"quantity": 3}


def test_resolve_value_is_stripped():
    # 带首尾空白的解析键必须裁剪：定额号是细表参照库的消歧键，"  TXL7-029  " 与
    # "TXL7-029" 会查不到。去掉实现里的 .strip() 这条会 FAILED（审查指出的核心缺口）。
    plans = plan_commit(
        _payload("表三甲", [{"record_id": None, "quota_no": "  TXL7-029  ", "cells": {"E": 3}}], []),
        db_rows_by_sheet={"表三甲": {}},
    )
    assert plans["表三甲"][0]["resolve"] == {"quota_no": "TXL7-029"}


def test_workload_new_row_needs_work_item():
    # 集成工作量细表的新行解析键是 work_item（RESOLVE_KEYS）；缺了要报 missing_work_item。
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("集成工作量细表", [{"record_id": None, "cells": {"G": 1}}], []),
            db_rows_by_sheet={"集成工作量细表": {}},
        )
    assert exc.value.errors[0]["reason"] == "missing_work_item"


def test_workload_new_row_carries_stripped_attr():
    # attr 是细表参照库的消歧键，透传时必须 strip（"  新增  " 与 "新增" 会查不到）。
    plans = plan_commit(
        _payload("集成工作量细表",
                 [{"record_id": None, "work_item": "安装", "attr": "  新增  ",
                   "cells": {"G": 2}}], []),
        db_rows_by_sheet={"集成工作量细表": {}},
    )
    assert plans["集成工作量细表"][0]["resolve"] == {"work_item": "安装", "attr": "新增"}


def test_workload_new_row_rejects_non_str_attr():
    # attr 非字符串（含 bool）一律 malformed_change，不能悄悄写进解析键。
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("集成工作量细表",
                     [{"record_id": None, "work_item": "安装", "attr": 5, "cells": {}}], []),
            db_rows_by_sheet={"集成工作量细表": {}},
        )
    assert exc.value.errors[0]["reason"] == "malformed_change"


def test_material_new_row_requires_legal_supply_type():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表四主材", [{"record_id": None, "cells": {"B": "主材"}}], []),
            db_rows_by_sheet={"表四主材": {}},
        )
    assert exc.value.errors[0]["reason"] == "missing_supply_type"


def test_material_new_row_rejects_illegal_supply_type_value():
    # J 列有值但不是合法供货类型（"乱写"）→ 同样 missing_supply_type（非法值分支）。
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表四主材", [{"record_id": None, "cells": {"J": "乱写"}}], []),
            db_rows_by_sheet={"表四主材": {}},
        )
    assert exc.value.errors[0]["reason"] == "missing_supply_type"


def test_unknown_sheet_is_rejected():
    with pytest.raises(CommitRejected) as exc:
        plan_commit({"sheets": {"表九": {"baseline": [], "rows": []}}}, db_rows_by_sheet={})
    assert exc.value.errors[0]["reason"] == "unknown_sheet"


def test_malformed_payload_is_rejected():
    for bad in (None, {}, {"sheets": {}}, {"sheets": []}):
        with pytest.raises(CommitRejected) as exc:
            plan_commit(bad, db_rows_by_sheet={})
        assert exc.value.errors[0]["reason"] == "malformed_payload"


def test_material_rows_are_grouped_by_segment_keeping_submission_order():
    """甲供段在前、乙供段在后；段内保持提交顺序（生成器就是这么落行的）。"""
    sheets = {"表四主材": {"baseline": [1, 2, 3],
                           "rows": [{"record_id": 3, "cells": {}},     # 乙供
                                    {"record_id": 1, "cells": {}},     # 甲供
                                    {"record_id": 2, "cells": {}}]}}   # 甲供
    plans = plan_commit({"sheets": sheets}, db_rows_by_sheet={"表四主材": {
        1: Row(id=1, supply_type="甲供材料"),
        2: Row(id=2, supply_type="甲供材料"),
        3: Row(id=3, supply_type="乙供材料"),
    }})
    assert [r["record_id"] for r in plans["表四主材"]] == [1, 2, 3]


def test_material_segment_follows_the_edited_supply_type():
    """J 列改了供货类型 ⇒ 该行按新段归位（与生成器一致）。"""
    sheets = {"表四主材": {"baseline": [1, 2],
                           "rows": [{"record_id": 1, "cells": {"J": "乙供材料"}},
                                    {"record_id": 2, "cells": {}}]}}
    plans = plan_commit({"sheets": sheets}, db_rows_by_sheet={"表四主材": {
        1: Row(id=1, supply_type="甲供材料"),
        2: Row(id=2, supply_type="甲供材料"),
    }})
    assert [r["record_id"] for r in plans["表四主材"]] == [2, 1]


def test_material_self_purchase_falls_into_first_segment():
    """'自购' 在 SUPPLY_TYPES 里，但段序表 MATERIAL_SEGMENT_ORDER 只有甲/乙供 ⇒ 走 else
    归段首（甲供段），排在乙供之前 —— 与生成器 generate_budget.py:1481-1491「非乙供一律并
    入甲供段」一致。提交序 [乙供, 自购] → 最终序 [自购, 乙供]，两条 segment 各为
    '自购' / '乙供材料'。"""
    sheets = {"表四主材": {"baseline": [1, 2],
                           "rows": [{"record_id": 1, "cells": {"J": "乙供材料"}},
                                    {"record_id": 2, "cells": {"J": "自购"}}]}}
    plans = plan_commit({"sheets": sheets}, db_rows_by_sheet={"表四主材": {
        1: Row(id=1, supply_type="甲供材料"),
        2: Row(id=2, supply_type="甲供材料"),
    }})
    assert [r["record_id"] for r in plans["表四主材"]] == [2, 1]
    assert {r["record_id"]: r["segment"] for r in plans["表四主材"]} == {
        2: "自购", 1: "乙供材料"}


def test_equipment_rows_are_grouped_by_category():
    """表四设备既有行按大类 一→二→三→四→五 分块重排（守大类排序这条主行为）。"""
    sheets = {"表四设备": {"baseline": [1, 2],
                           "rows": [{"record_id": 1, "cells": {}},   # 三
                                    {"record_id": 2, "cells": {}}]}}  # 一
    plans = plan_commit({"sheets": sheets}, db_rows_by_sheet={"表四设备": {
        1: Row(id=1, equipment_category="三"),
        2: Row(id=2, equipment_category="一"),
    }})
    assert [r["record_id"] for r in plans["表四设备"]] == [2, 1]


def test_equipment_unknown_categories_sort_last_keeping_submission_order():
    """不在 一..五 的未知大类排到已知大类之后，且未知之间**保持提交序**。
    提交序 [七, 一, 八] → 最终序 [一, 七, 八]。"""
    sheets = {"表四设备": {"baseline": [1, 2, 3],
                           "rows": [{"record_id": 1, "cells": {}},   # 七（未知）
                                    {"record_id": 2, "cells": {}},   # 一
                                    {"record_id": 3, "cells": {}}]}} # 八（未知）
    plans = plan_commit({"sheets": sheets}, db_rows_by_sheet={"表四设备": {
        1: Row(id=1, equipment_category="七"),
        2: Row(id=2, equipment_category="一"),
        3: Row(id=3, equipment_category="八"),
    }})
    assert [r["record_id"] for r in plans["表四设备"]] == [2, 1, 3]


def test_equipment_new_row_inherits_category_from_row_above():
    sheets = {"表四设备": {"baseline": [2],
                           "rows": [{"record_id": 2, "cells": {}},
                                    {"record_id": None, "cells": {}}]}}
    plans = plan_commit({"sheets": sheets}, db_rows_by_sheet={"表四设备": {
        2: Row(id=2, equipment_category="二"),
    }})
    assert plans["表四设备"][1]["category"] == "二"


def test_equipment_consecutive_new_rows_inherit_same_anchor_category():
    """连续两条新行都继承同一锚点（上方最近的**既有**行）的大类：推断必须跳过中间的新行
    继续上溯到既有行。提交序 [既有(二), 新, 新] → 两条新行 category 都是 '二'。"""
    sheets = {"表四设备": {"baseline": [2],
                           "rows": [{"record_id": 2, "cells": {}},
                                    {"record_id": None, "cells": {}},
                                    {"record_id": None, "cells": {}}]}}
    plans = plan_commit({"sheets": sheets}, db_rows_by_sheet={"表四设备": {
        2: Row(id=2, equipment_category="二"),
    }})
    assert plans["表四设备"][1]["category"] == "二"
    assert plans["表四设备"][2]["category"] == "二"


def test_equipment_new_row_without_any_row_above_is_rejected():
    """新行上方没有既有行 ⇒ 锚点缺失，报 unknown_category 而**不猜**大类。"""
    sheets = {"表四设备": {"baseline": [],
                           "rows": [{"record_id": None, "cells": {}}]}}
    with pytest.raises(CommitRejected) as exc:
        plan_commit({"sheets": sheets}, db_rows_by_sheet={"表四设备": {}})
    assert exc.value.errors[0]["reason"] == "unknown_category"


def test_equipment_new_row_above_has_no_category_is_rejected():
    """锚点既有行自身大类为空 ⇒ 同样报 unknown_category 而**不猜**（空大类不当默认值）。"""
    sheets = {"表四设备": {"baseline": [2],
                           "rows": [{"record_id": 2, "cells": {}},
                                    {"record_id": None, "cells": {}}]}}
    with pytest.raises(CommitRejected) as exc:
        plan_commit({"sheets": sheets}, db_rows_by_sheet={"表四设备": {
            2: Row(id=2, equipment_category=""),
        }})
    assert exc.value.errors[0]["reason"] == "unknown_category"


def test_equipment_unknown_category_reports_submission_index():
    """unknown_category 的 row_index 是**提交序下标**（不是重排后的位置）——新行在中间时
    也要报它原来在 rows 里的下标。提交序 [既有(0), 新(1)]，锚点无大类 ⇒ row_index == 1。"""
    sheets = {"表四设备": {"baseline": [1],
                           "rows": [{"record_id": 1, "cells": {}},     # 提交序 0
                                    {"record_id": None, "cells": {}}]}}  # 提交序 1（新行）
    with pytest.raises(CommitRejected) as exc:
        plan_commit({"sheets": sheets}, db_rows_by_sheet={"表四设备": {
            1: Row(id=1, equipment_category=""),
        }})
    assert exc.value.errors[0]["reason"] == "unknown_category"
    assert exc.value.errors[0]["row_index"] == 1


def test_other_sheets_keep_submission_order():
    """非表四的表原样保留提交顺序 —— 防止把段/块排序误加到其它表上。"""
    sheets = {"表三甲": {"baseline": [1, 2], "rows": [{"record_id": 2, "cells": {}},
                                                      {"record_id": 1, "cells": {}}]}}
    plans = plan_commit({"sheets": sheets}, db_rows_by_sheet={"表三甲": {1: Row(id=1), 2: Row(id=2)}})
    assert [r["record_id"] for r in plans["表三甲"]] == [2, 1]


def test_order_plans_reorders_lists_but_keeps_the_same_row_plan_objects():
    """``order_plans`` 只重排 list，**不重建 / 不拷贝** row_plan —— 重排后对象身份不变。

    这是端点在重排后仍按 ``id(row_plan)`` 建"解析结果映射"的**前提**：``plan_commit`` 会
    把行清单按段/块重排，映射之所以没失效，全靠「重排共享同一批 row_plan 对象」。若哪天把
    ``order_plans`` 改成重建 row_plan（或深拷贝），本用例 FAILED。
    """
    from app.services.preview_commit import order_plans

    # 表四主材：乙供段排在甲供之后 ⇒ 必然重排
    m_yi = {"record_id": 1, "cells": {"supply_type": "乙供材料"}, "resolve": None,
            "segment": None, "category": None}
    m_a = {"record_id": 2, "cells": {}, "resolve": None, "segment": None, "category": None}
    m_b = {"record_id": 3, "cells": {}, "resolve": None, "segment": None, "category": None}
    # 表四设备：大类 一 → 三 ⇒ 必然重排
    e_yi = {"record_id": 4, "cells": {}, "resolve": None, "segment": None, "category": None}
    e_san = {"record_id": 5, "cells": {}, "resolve": None, "segment": None, "category": None}
    plans = {"表四主材": [m_yi, m_a, m_b], "表四设备": [e_san, e_yi]}
    db = {"表四主材": {1: Row(id=1, supply_type="甲供材料"),
                       2: Row(id=2, supply_type="甲供材料"),
                       3: Row(id=3, supply_type="甲供材料")},
          "表四设备": {4: Row(id=4, equipment_category="一"),
                       5: Row(id=5, equipment_category="三")}}

    out = order_plans(plans, db)
    # 重排生效（顺序变了）……
    assert [id(r) for r in out["表四主材"]] == [id(m_a), id(m_b), id(m_yi)]
    assert [id(r) for r in out["表四设备"]] == [id(e_yi), id(e_san)]
    # ……但返回的仍是**同一批对象**（`is` 相等，而非同值新 dict）
    assert out["表四主材"][0] is m_a and out["表四主材"][2] is m_yi
    assert out["表四设备"][0] is e_yi
    assert {id(r) for r in out["表四主材"]} == {id(m_yi), id(m_a), id(m_b)}
    assert {id(r) for r in out["表四设备"]} == {id(e_yi), id(e_san)}
