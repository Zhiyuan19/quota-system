"""行操作纯函数层测试。

这一层不碰 DB、不碰 HTTP，只做「给一串有序行 + 一个操作 → 返回新的有序行列表」。
放在纯函数里的原因：分段语义（表四主材按供应类型分段）与边界行为
（首末行上下移动）都容易写错，必须能脱离 HTTP 单独钉住。
"""
import pytest

from app.services.preview_rows import RowOpError, anchor_index, plan_row_op, resequence


def _rows(*specs):
    """specs: (record_id, sort_order, extra_dict)"""
    return [{"id": rid, "sort_order": so, **extra} for rid, so, extra in specs]


def test_anchor_index_found():
    rows = _rows((10, 1, {}), (11, 2, {}))
    assert anchor_index(rows, 11) == 1


def test_anchor_index_missing_raises():
    rows = _rows((10, 1, {}),)
    with pytest.raises(RowOpError) as e:
        anchor_index(rows, 99)
    assert e.value.code == "unknown_record"


def test_anchor_index_none_means_before_first():
    rows = _rows((10, 1, {}),)
    assert anchor_index(rows, None) == -1


def test_resequence_is_one_based():
    rows = _rows((10, 5, {}), (11, 9, {}), (12, 3, {}))
    resequence(rows)
    assert [r["sort_order"] for r in rows] == [1, 2, 3]


def test_insert_after_anchor():
    rows = _rows((10, 1, {}), (11, 2, {}), (12, 3, {}))
    new = plan_row_op(rows, {"op": "insert", "after_record_id": 10},
                      new_fields={"quota_no": "X"}, new_key="new")
    assert [r["id"] for r in new] == [10, "new", 11, 12]
    assert [r["sort_order"] for r in new] == [1, 2, 3, 4]
    assert new[1]["quota_no"] == "X"


def test_insert_at_head_when_anchor_is_none():
    rows = _rows((10, 1, {}), (11, 2, {}))
    new = plan_row_op(rows, {"op": "insert", "after_record_id": None},
                      new_fields={}, new_key="new")
    assert [r["id"] for r in new] == ["new", 10, 11]


def test_insert_does_not_mutate_input():
    rows = _rows((10, 1, {}),)
    plan_row_op(rows, {"op": "insert", "after_record_id": None},
                new_fields={}, new_key="new")
    assert len(rows) == 1, "plan_row_op 不应修改入参列表"


def test_delete_removes_and_resequences():
    rows = _rows((10, 1, {}), (11, 2, {}), (12, 3, {}))
    new = plan_row_op(rows, {"op": "delete", "record_id": 11})
    assert [r["id"] for r in new] == [10, 12]
    assert [r["sort_order"] for r in new] == [1, 2]


def test_move_up():
    rows = _rows((10, 1, {}), (11, 2, {}), (12, 3, {}))
    new = plan_row_op(rows, {"op": "move", "record_id": 12, "direction": "up"})
    assert [r["id"] for r in new] == [10, 12, 11]


def test_move_down():
    rows = _rows((10, 1, {}), (11, 2, {}), (12, 3, {}))
    new = plan_row_op(rows, {"op": "move", "record_id": 10, "direction": "down"})
    assert [r["id"] for r in new] == [11, 10, 12]


def test_move_at_boundary_is_noop():
    rows = _rows((10, 1, {}), (11, 2, {}))
    assert [r["id"] for r in plan_row_op(
        rows, {"op": "move", "record_id": 10, "direction": "up"})] == [10, 11]
    assert [r["id"] for r in plan_row_op(
        rows, {"op": "move", "record_id": 11, "direction": "down"})] == [10, 11]


def test_move_bad_direction_raises():
    rows = _rows((10, 1, {}),)
    with pytest.raises(RowOpError) as e:
        plan_row_op(rows, {"op": "move", "record_id": 10, "direction": "left"})
    assert e.value.code == "bad_direction"


def test_insert_into_other_segment_goes_to_segment_end():
    """锚点在甲供段、但选了乙供 → 落到乙供段末尾（spec §7.1）。"""
    rows = _rows(
        (10, 1, {"supply_type": "甲供材料"}),
        (11, 2, {"supply_type": "甲供材料"}),
        (12, 3, {"supply_type": "乙供材料"}),
    )
    new = plan_row_op(rows, {"op": "insert", "after_record_id": 10},
                      new_fields={"supply_type": "乙供材料"}, new_key="new",
                      segment_field="supply_type")
    assert [r["id"] for r in new] == [10, 11, 12, "new"]


def test_insert_within_segment_honours_anchor():
    rows = _rows(
        (10, 1, {"supply_type": "甲供材料"}),
        (11, 2, {"supply_type": "甲供材料"}),
        (12, 3, {"supply_type": "乙供材料"}),
    )
    new = plan_row_op(rows, {"op": "insert", "after_record_id": 10},
                      new_fields={"supply_type": "甲供材料"}, new_key="new",
                      segment_field="supply_type")
    assert [r["id"] for r in new] == [10, "new", 11, 12]


def test_insert_into_empty_segment_appends():
    rows = _rows((10, 1, {"supply_type": "甲供材料"}),)
    new = plan_row_op(rows, {"op": "insert", "after_record_id": 10},
                      new_fields={"supply_type": "乙供材料"}, new_key="new",
                      segment_field="supply_type")
    assert [r["id"] for r in new] == [10, "new"]


def test_insert_without_segment_field_raises():
    rows = _rows((10, 1, {}),)
    with pytest.raises(RowOpError) as e:
        plan_row_op(rows, {"op": "insert", "after_record_id": 10},
                    new_fields={}, new_key="new", segment_field="supply_type")
    assert e.value.code == "missing_segment"


def test_unknown_op_raises():
    with pytest.raises(RowOpError) as e:
        plan_row_op([], {"op": "swap"})
    assert e.value.code == "bad_op"
