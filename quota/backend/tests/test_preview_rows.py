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
    # 入参的 dict 本身也不能被改写：实现若退化成 work = list(rows)（浅拷列表、共享 dict），
    # resequence 会把调用方的 sort_order 悄悄改掉 —— 只查 len 抓不到。
    assert rows[0]["sort_order"] == 1, "入参行的 sort_order 被就地改写了"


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


def test_insert_without_anchor_into_segment_goes_to_segment_end():
    """分段表 + 无锚点 → 落到**目标段末尾**，不是整表最前。

    这条专门区分两种可能的语义：若实现误把 None 当"整表最前"，
    结果会是 ["new", 10, 11]；正确结果是 [10, 11, "new"]。
    现有的 test_insert_into_empty_segment_appends 区分不了（表里只有一行时两者同位置）。
    """
    rows = _rows((10, 1, {"supply_type": "甲供材料"}),
                 (11, 2, {"supply_type": "甲供材料"}))
    new = plan_row_op(rows, {"op": "insert", "after_record_id": None},
                      new_fields={"supply_type": "甲供材料"}, new_key="new",
                      segment_field="supply_type")
    assert [r["id"] for r in new] == [10, 11, "new"]


def test_plan_row_op_propagates_unknown_record():
    """delete / move 用不存在的 record_id、insert 用不存在的锚点 → 都必须抛 unknown_record。

    端点的 400 路径依赖这个传播；若哪天被改成静默 no-op，这条会变红。
    """
    rows = _rows((10, 1, {}), (11, 2, {}))

    with pytest.raises(RowOpError) as e1:
        plan_row_op(rows, {"op": "delete", "record_id": 999})
    assert e1.value.code == "unknown_record"

    with pytest.raises(RowOpError) as e2:
        plan_row_op(rows, {"op": "move", "record_id": 999, "direction": "up"})
    assert e2.value.code == "unknown_record"

    with pytest.raises(RowOpError) as e3:
        plan_row_op(rows, {"op": "insert", "after_record_id": 999},
                    new_fields={}, new_key="new")
    assert e3.value.code == "unknown_record"


def test_insert_into_segment_with_unknown_anchor_raises():
    """分段表 + 锚点不存在 → 抛 unknown_record（**不是**落到该段末尾）。

    读实现确认：分段分支在目标段非空时无条件调用 ``anchor_index``，
    其中 ``_find_index`` 找不到就抛 —— "落段末尾"那条 else 只接住
    "锚点为 None"与"锚点存在但在别的段"两种情况，锚点根本不存在时先抛错。
    """
    rows = _rows((10, 1, {"supply_type": "甲供材料"}),)
    with pytest.raises(RowOpError) as e:
        plan_row_op(rows, {"op": "insert", "after_record_id": 999},
                    new_fields={"supply_type": "甲供材料"}, new_key="new",
                    segment_field="supply_type")
    assert e.value.code == "unknown_record"


def test_insert_without_segment_field_raises():
    rows = _rows((10, 1, {}),)
    with pytest.raises(RowOpError) as e:
        plan_row_op(rows, {"op": "insert", "after_record_id": 10},
                    new_fields={}, new_key="new", segment_field="supply_type")
    assert e.value.code == "missing_segment"


def test_move_across_segment_boundary_is_noop():
    """契约（Task 9 定）：分段表上**跨段 `move` = 原地不动**，且不报错。

    给了 `segment_field` 时，`move` 只在**同一段内**调序 —— 若交换对象的相邻行与本行
    不同段，则不打乱。这与 `insert` 同段定位、以及越界 move「原地不动、不算错误」的
    约定一致。理由：跨段换位会把行换到另一段、静默改变其业务归属（甲供↔乙供），
    而"上移/下移"的语义本就是**段内调序**。

    改前（Task 8）此处的行为是"把行换到另一段"（段被打散）——本 Task 起改为 no-op。
    """
    rows = _rows(
        (1, 1, {"supply_type": "甲供材料"}),
        (2, 2, {"supply_type": "甲供材料"}),
        (3, 3, {"supply_type": "乙供材料"}),
        (4, 4, {"supply_type": "乙供材料"}),
    )
    # 乙段首行上移、甲段末行下移 —— 两者都以跨段边界为目标 ⇒ 均原地不动
    for record_id, direction in ((3, "up"), (2, "down")):
        out = plan_row_op(
            rows, {"op": "move", "record_id": record_id, "direction": direction},
            segment_field="supply_type")
        assert [(r["id"], r["supply_type"]) for r in out] == [
            (1, "甲供材料"), (2, "甲供材料"), (3, "乙供材料"), (4, "乙供材料")], \
            f"{record_id} {direction} 跨段移动应原地不动"


def test_move_within_segment_still_swaps():
    """分段表上**同段内** `move` 仍正常交换（守住上一条的 no-op 不吞掉同段调序）。"""
    rows = _rows(
        (1, 1, {"supply_type": "甲供材料"}),
        (2, 2, {"supply_type": "甲供材料"}),
        (3, 3, {"supply_type": "乙供材料"}),
    )
    out = plan_row_op(rows, {"op": "move", "record_id": 2, "direction": "up"},
                      segment_field="supply_type")
    assert [(r["id"], r["supply_type"]) for r in out] == [
        (2, "甲供材料"), (1, "甲供材料"), (3, "乙供材料")]


def test_unknown_op_raises():
    with pytest.raises(RowOpError) as e:
        plan_row_op([], {"op": "swap"})
    assert e.value.code == "bad_op"
