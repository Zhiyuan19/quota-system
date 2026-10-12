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
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {}}], [96, 97]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors == [{"sheet": "表三甲", "reason": "stale_snapshot",
                                 "detail": "看到的行与库里的不一致（2 vs 1）"}]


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


def test_material_new_row_requires_legal_supply_type():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表四主材", [{"record_id": None, "cells": {"B": "主材"}}], []),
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
