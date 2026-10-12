"""新保存契约（按行提交）的纯逻辑层 —— 与 preview_edit.py 对称。

契约与理由见 specs/2026-10-12-preview-local-first-editing-design.md §5：
行清单 = 该表的**最终行序**（顺序即位置），每行只带**改动过的列**；
删除的表达是"该行不出现在清单里"；每张表带 baseline（进页面时看到的既有 record_id
集合）用于挡住陈旧快照 —— 否则客户端缺的那些行会被当成"用户删掉的"而静默删除。

本模块**不碰 DB、不碰 HTTP**：db_rows_by_sheet 由调用方给出（只读它的属性），
新行的解析（定额 / 集成项）由调用方在拿到 plan 之后做。
"""
from __future__ import annotations

from typing import Any

from app.services.preview_edit import (
    EDITABLE_COLS,
    FORMULA_COLS,
    _InvalidValue,
    _convert_value,
)

#: 五张表的权威清单 —— 与 preview_edit.EDITABLE_COLS 同源（不另起一份）。
SHEETS: tuple[str, ...] = tuple(EDITABLE_COLS)

#: 新行必须携带的解析键（值为空元组表示该表的新行不需要解析）
RESOLVE_KEYS: dict[str, tuple[str, ...]] = {
    "表三甲": ("quota_no",),
    "表三丙": ("quota_no",),
    "集成工作量细表": ("work_item",),
    "表四主材": (),
    "表四设备": (),
}

#: 表四主材的合法供货类型（与前端 SUPPLY_TYPES / writer 的 SEG_* 一致）
SUPPLY_TYPES: tuple[str, ...] = ("甲供材料", "乙供材料", "自购")


class CommitRejected(Exception):
    """载荷被拒绝。``errors`` 与端点返回的 ``rejected`` 同形。"""

    def __init__(self, errors: list[dict]) -> None:
        super().__init__(f"{len(errors)} 处被拒绝")
        self.errors = errors


def _err(reason: str, *, sheet=None, record_id=None, row_index=None, col=None, **extra):
    out = {"sheet": sheet, "reason": reason}
    if record_id is not None:
        out["record_id"] = record_id
    if row_index is not None:
        out["row_index"] = row_index
    if col is not None:
        out["col"] = col
    out.update(extra)
    return out


def _cells_to_fields(sheet: str, cells, errors: list[dict], *, record_id=None, row_index=None):
    """列字母 → 字段名 + 值域转换（沿用 preview_edit 的同一套转换表）。"""
    out: dict[str, Any] = {}
    if cells is None:
        return out
    if not isinstance(cells, dict):
        errors.append(_err("malformed_change", sheet=sheet, record_id=record_id,
                           row_index=row_index))
        return out
    cols = EDITABLE_COLS[sheet]
    for col, value in cells.items():
        col_key = col.strip().upper() if isinstance(col, str) else None
        if col_key is None or col_key not in cols:
            reason = ("formula_column" if col_key is not None
                      and col_key in FORMULA_COLS.get(sheet, ()) else "not_editable")
            errors.append(_err(reason, sheet=sheet, record_id=record_id,
                               row_index=row_index, col=col))
            continue
        field = cols[col_key]
        try:
            out[field] = _convert_value(field, value)
        except _InvalidValue as exc:
            errors.append(_err(exc.reason, sheet=sheet, record_id=record_id,
                               row_index=row_index, col=col))
    return out


def plan_commit(payload: Any, *, db_rows_by_sheet: dict) -> dict[str, list[dict]]:
    """校验整份载荷并产出「每张表的最终行清单」。

    Returns:
        ``{sheet: [row_plan, ...]}``；``row_plan = {"record_id",
        "cells"(字段名→值), "resolve"(新行的解析键或 None), "segment", "category"}``。
        行序已按段/块重排（表四主材按供货类型分段、表四设备按大类分块，见 ``order_plans``）。

    Raises:
        CommitRejected: 任一条不合规。``errors`` 里逐条给出原因，**不做部分成功**。

    不变量：**任何不合规都会抛 ``CommitRejected``，返回值永远不含半成品 plan**
    （不要改成 ``return plans, errors``，否则调用方会拿到缺行的计划而静默丢数据）。
    """
    errors: list[dict] = []
    if not isinstance(payload, dict) or not isinstance(payload.get("sheets"), dict) \
            or not payload["sheets"]:
        raise CommitRejected([_err("malformed_payload")])

    plans: dict[str, list[dict]] = {}

    for sheet, spec in payload["sheets"].items():
        if sheet not in SHEETS:
            errors.append(_err("unknown_sheet", sheet=sheet))
            continue
        if not isinstance(spec, dict) or not isinstance(spec.get("rows"), list):
            errors.append(_err("malformed_payload", sheet=sheet))
            continue

        db_rows: dict = db_rows_by_sheet.get(sheet) or {}
        baseline = spec.get("baseline")
        if not isinstance(baseline, list) or not all(
                isinstance(x, int) and not isinstance(x, bool) for x in baseline):
            errors.append(_err("malformed_payload", sheet=sheet))
            continue
        db_ids = set(db_rows)
        if set(baseline) != db_ids:
            # 两个方向都要报出来：`库里多出` = 别人新加的行（这次保存会把它删掉，是数据丢失风险）；
            # `提交里多出` = 客户端手里的行库里已经没了。
            parts = []
            if db_ids - set(baseline):
                parts.append(f"库里多出 {sorted(db_ids - set(baseline))}")
            if set(baseline) - db_ids:
                parts.append(f"提交里多出 {sorted(set(baseline) - db_ids)}")
            errors.append(_err("stale_snapshot", sheet=sheet,
                               detail="看到的行与库里的不一致（" + "；".join(parts) + "）"))
            continue

        seen: set[int] = set()
        rows_out: list[dict] = []
        for idx, raw in enumerate(spec["rows"]):
            if not isinstance(raw, dict):
                errors.append(_err("malformed_change", sheet=sheet, row_index=idx))
                continue
            record_id = raw.get("record_id")
            if record_id is not None and (isinstance(record_id, bool)
                                          or not isinstance(record_id, int)):
                errors.append(_err("malformed_change", sheet=sheet, row_index=idx))
                continue

            if record_id is not None:
                if record_id not in db_rows:
                    errors.append(_err("unknown_record", sheet=sheet, record_id=record_id))
                    continue
                if record_id in seen:
                    errors.append(_err("duplicate_record", sheet=sheet, record_id=record_id))
                    continue
                seen.add(record_id)
                cells = _cells_to_fields(sheet, raw.get("cells"), errors,
                                         record_id=record_id)
                rows_out.append({"record_id": record_id, "cells": cells, "resolve": None,
                                 "segment": None, "category": None})
                continue

            # ── 新行 ──
            resolve = {}
            # for/else：RESOLVE_KEYS 里的解析键**全部**通过才进 else（缺任何一个 key 就 break）
            for key in RESOLVE_KEYS[sheet]:
                value = raw.get(key)
                if not isinstance(value, str) or not value.strip():
                    errors.append(_err(f"missing_{key}", sheet=sheet, row_index=idx))
                    break
                resolve[key] = value.strip()
            else:
                if "attr" in raw:
                    attr = raw.get("attr")
                    if attr is None:
                        resolve["attr"] = ""
                    elif not isinstance(attr, str):
                        errors.append(_err("malformed_change", sheet=sheet, row_index=idx))
                        continue
                    else:
                        resolve["attr"] = attr.strip()
                cells = _cells_to_fields(sheet, raw.get("cells"), errors, row_index=idx)
                if sheet == "表四主材":
                    seg = cells.get("supply_type")
                    if seg not in SUPPLY_TYPES:
                        errors.append(_err("missing_supply_type", sheet=sheet, row_index=idx))
                        continue
                rows_out.append({"record_id": None, "cells": cells, "resolve": resolve,
                                 "segment": None, "category": None})

        plans[sheet] = rows_out

    if errors:
        raise CommitRejected(errors)

    # 表四设备的新行大类在这里推断（会把 unknown_category 追加进 errors）
    for sheet, rows in plans.items():
        _infer_new_row_categories(sheet, rows, db_rows_by_sheet.get(sheet) or {}, errors)
    if errors:
        raise CommitRejected(errors)

    return order_plans(plans, db_rows_by_sheet)


#: 表四主材的段序：甲供在前、乙供在后；未知一律归甲供段（与 writer 的 warn + 归甲供一致）
MATERIAL_SEGMENT_ORDER: tuple[str, ...] = ("甲供材料", "乙供材料")

#: 表四设备的大类顺序 = 模板预留行的键序
#: （generate_budget.TABLE4_EQUIPMENT_ROWS: "一".."五"）
EQUIPMENT_CATEGORY_ORDER: tuple[str, ...] = ("一", "二", "三", "四", "五")


def _segment_of(sheet: str, plan: dict, db_rows: dict) -> str | None:
    """该行的段落归属（表四主材用）；非分段表返回 None。"""
    if sheet != "表四主材":
        return None
    if plan["record_id"] is not None:
        row = db_rows[plan["record_id"]]
        return plan["cells"].get("supply_type") or getattr(row, "supply_type", None) \
            or "甲供材料"
    return plan["cells"].get("supply_type")


def _category_of(plan: dict, db_rows: dict) -> str | None:
    """该行的设备大类；新行取 ``plan["category"]``（由上方既有行推断而来）。"""
    if plan["record_id"] is not None:
        return getattr(db_rows[plan["record_id"]], "equipment_category", None) or ""
    return plan.get("category") or ""


def _infer_new_row_categories(sheet: str, rows: list[dict], db_rows: dict,
                              errors: list[dict]) -> None:
    """表四设备：新行的大类 = 它**上方最近的既有行**的大类（spec §5.2）。

    为什么用"上方最近的既有行"而不是前端传：`TABLE_4_EQUIPMENT_COLS` 里**没有大类列**
    （generate_budget.py:2415-2418），前端在网格里看不到也传不了它。而操作条只提供
    "插到选中行之后"，所以提交序里新行上方那条既有行就是锚点。
    推断不出来（新行在最前 / 上方既有行没有大类）→ 400 `unknown_category`，不猜。
    """
    if sheet != "表四设备":
        return
    for idx, plan in enumerate(rows):
        if plan["record_id"] is not None:
            continue
        anchor_cat = ""
        for above in reversed(rows[:idx]):
            if above["record_id"] is not None:
                anchor_cat = getattr(db_rows.get(above["record_id"]), "equipment_category",
                                     "") or ""
                break
        if not anchor_cat:
            errors.append(_err("unknown_category", sheet=sheet, row_index=idx,
                               detail="上方没有带大类的既有行，无法推断设备大类"))
            continue
        plan["category"] = anchor_cat


def order_plans(plans: dict[str, list[dict]], db_rows_by_sheet: dict | None = None) -> dict:
    """按段 / 块对每张表的行清单做**稳定排序**（段内保持提交顺序）。

    - 表四主材：甲供段 → 乙供段（生成器就是这么落行的）
    - 表四设备：大类 一→二→三→四→五
    - 其余三张表：原样（提交顺序就是最终顺序）

    ⚠️ 就地写 row_plan 的 segment/category；返回新 list/dict，但里面的 row_plan 对象
    与入参共享（不要把它当纯函数复用，否则会连带改到调用方手里的 plan）。
    """
    out: dict[str, list[dict]] = {}
    for sheet, rows in plans.items():
        db_rows = (db_rows_by_sheet or {}).get(sheet) or {}
        if sheet == "表四主材":
            for r in rows:
                r["segment"] = _segment_of(sheet, r, db_rows)
            out[sheet] = sorted(
                rows,
                key=lambda r: (MATERIAL_SEGMENT_ORDER.index(r["segment"])
                               if r["segment"] in MATERIAL_SEGMENT_ORDER else 0),
            )
        elif sheet == "表四设备":
            # 口径差（不在此收口）：空/未知大类在这里排**末位**；而生成器把空大类并入"二"块
            # （generate_budget.py:2453 `(e.get("equipment_category") or "二") == cat`），
            # 且 DB 的 equipment_category 默认值就是 ""（app/models/__init__.py:342）。
            # 影响仅限 DB sort_order 与渲染顺序不一致，无数据丢失（用户可见顺序由生成器重建）。
            for r in rows:
                r["category"] = _category_of(r, db_rows)
            out[sheet] = sorted(
                rows,
                key=lambda r: (EQUIPMENT_CATEGORY_ORDER.index(r["category"])
                               if r["category"] in EQUIPMENT_CATEGORY_ORDER
                               else len(EQUIPMENT_CATEGORY_ORDER)),
            )
        else:
            out[sheet] = list(rows)
    return out
