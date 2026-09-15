"""行操作（插入 / 删除 / 调序）的纯逻辑层。

为什么单独成层：与 services/preview_edit.py（/preview/save 的校验与写回计划）对称 ——
把"算出新的行列表"与 HTTP、DB、参照库查询解耦，让分段语义（表四主材按 supply_type
分段）与边界行为（首末行上下移动）可以脱离端点单测。

调用方义务：
- 传进来的 rows 必须是**该 sheet 的全量有序列表**（已按 sort_order, id 排好），
  每项至少含 ``id`` 与 ``sort_order``；表四主材还需含 ``supply_type``。
- ``new_fields`` 由调用方查参照库后给出（本层**不做任何 DB 访问**）。
- 拿到返回值后由调用方落库（本层**不写库**）。

序号约定：``sort_order`` 从 **1** 起始。0 是这些列的历史默认值，
故 0 只可能出现在"尚未重排"的临时行上，不可作为正常序号。
"""

from __future__ import annotations

from typing import Any

# 表四主材按供应类型分段 —— 位置只在同段内有意义（spec §7.1）
SEGMENT_FIELD_BY_SHEET: dict[str, str] = {"表四主材": "supply_type"}

_MOVE_DIRECTIONS = frozenset({"up", "down"})


class RowOpError(Exception):
    """行操作被拒绝。``code`` 会原样出现在 400 响应的 rejected 里。"""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail or code


def anchor_index(rows: list[dict], record_id: int | None) -> int:
    """把 ``after_record_id`` 解析成列表下标。

    ``None`` 表示"插到最前面"，返回 ``-1``。
    （注意：``-1`` 的最终解释权在调用方 —— 非分段表 = 整表最前；
      分段表下 ``plan_row_op`` 会把它当作"追加到该段末尾"。）
    找不到则抛 ``unknown_record`` —— 客户端手持陈旧快照时正是这种情况。
    """
    if record_id is None:
        return -1
    return _find_index(rows, record_id)


def _find_index(rows: list[dict], record_id: int) -> int:
    for i, r in enumerate(rows):
        if r["id"] == record_id:
            return i
    raise RowOpError("unknown_record", f"记录 {record_id} 不在本表")


def resequence(rows: list[dict]) -> None:
    """就地把 ``sort_order`` 重排为 1 起始的连续序号（原地修改，不返回）。"""
    for i, r in enumerate(rows, start=1):
        r["sort_order"] = i


def plan_row_op(
    rows: list[dict],
    op: dict[str, Any],
    *,
    new_fields: dict[str, Any] | None = None,
    new_key: Any = None,
    segment_field: str | None = None,
) -> list[dict]:
    """算出操作后的新行列表（返回新列表；不修改入参的列表结构）。

    Args:
        rows: 该 sheet 的全量有序行。
        op: 形如 ``{"op": "insert"|"delete"|"move", ...}``。
        new_fields: insert 时新行的字段（参照库填充结果由调用方给出）。
                    ⚠️ 不要在里面放 ``id`` —— 它会被 ``{"id": new_key, **fields}``
                    的展开顺序覆盖掉 ``new_key``。
        new_key: 新行的 ``id`` 占位值 —— 调用方落库后会被真实主键替换，
                 这里只为在返回列表里可定位（测试用）。
        segment_field: 分段字段名（表四主材传 ``"supply_type"``）。给了它，
                      insert 只在**同段内**按锚点定位；跨段时落到目标段末尾。
                      move 同样**只在同段内调序**：若交换对象的相邻行与本行不同段，
                      则原地不动（no-op，不报错）—— 跨段换位会静默改变行的业务归属
                      （甲供↔乙供），而"上移/下移"的语义本就是段内调序；这也与
                      "越界 move 原地不动"的边界约定一致。``segment_field`` 为
                      ``None``（非分段表）时 move 行为完全不变。
                      ⚠️ 注意 ``after_record_id=None`` 在分段表下表示
                      **追加到该段末尾**，而不是整表最前 ——
                      ``anchor_index`` 返回的 -1 的最终解释权在调用方。

    Raises:
        RowOpError: ``op`` 未知、锚点/目标记录不存在、move 方向非法、
                    或指定了 segment_field 但 new_fields 缺少该字段。
    """
    kind = op.get("op")
    work = [dict(r) for r in rows]

    if kind == "insert":
        fields = dict(new_fields or {})
        row: dict[str, Any] = {"id": new_key, **fields}
        if segment_field:
            seg = fields.get(segment_field)
            if seg is None:
                raise RowOpError("missing_segment", f"insert 缺少 {segment_field}")
            same = [i for i, r in enumerate(work) if r.get(segment_field) == seg]
            if not same:
                work.append(row)                      # 该段还没有行 → 落到整表末尾
            else:
                idx = anchor_index(work, op.get("after_record_id"))
                if idx >= 0 and work[idx].get(segment_field) == seg:
                    work.insert(idx + 1, row)          # 锚点在同段 → 紧随其后
                else:
                    work.insert(same[-1] + 1, row)     # 跨段/无锚点 → 该段末尾
        else:
            work.insert(anchor_index(work, op.get("after_record_id")) + 1, row)
        resequence(work)
        return work

    if kind == "delete":
        work.pop(_find_index(work, op["record_id"]))
        resequence(work)
        return work

    if kind == "move":
        direction = op.get("direction")
        if direction not in _MOVE_DIRECTIONS:
            raise RowOpError("bad_direction", f"未知方向 {direction!r}")
        i = _find_index(work, op["record_id"])
        j = i - 1 if direction == "up" else i + 1
        if 0 <= j < len(work):                          # 边界：原地不动，不算错误
            # 分段表：只在同段内调序。相邻行与本行不同段 ⇒ 不动（no-op，不报错）——
            # 跨段换位会静默改变行的业务归属（见 segment_field 的说明）。
            same_segment = (
                segment_field is None
                or work[i].get(segment_field) == work[j].get(segment_field)
            )
            if same_segment:
                work[i], work[j] = work[j], work[i]
        resequence(work)
        return work

    raise RowOpError("bad_op", f"未知操作 {kind!r}")
