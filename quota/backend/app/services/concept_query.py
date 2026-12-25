"""按「列语义」查询任意版式的工作表。

有了 workbook_profile 的列语义（机房/走线方式/数量/…），查询就不再依赖列号：
    where=[{field:"机房", op:"contains", value:"A3栋3F数据机房01"},
           {field:"走线方式", op:"eq", value:"上走线"}]
    group_by="走线方式", agg={type:"sum", field:"数量"}
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.services.workbook_profile import (
    Column,
    SheetProfile,
    WorkbookProfile,
    compact,
    concept_of,
    norm,
    normalize_routing_style,
    room_match,
    to_number,
)

MAX_SAMPLES = 20


@dataclass
class Filter:
    field: str
    op: str = "contains"      # contains / eq / ne / regex / nonempty / gt / lt
    value: str = ""
    column: Column | None = None
    row_fallback: bool = False   # 表里没有「机房」列 → 整行文本找机房名


def _pick_column(sp: SheetProfile, field: str) -> Column | None:
    """把「字段名」解析成具体列：先按语义，再按列名精确/包含。"""
    f = (field or "").strip()
    if not f:
        return None
    concept = f if any(f == c for c in _CONCEPT_NAMES) else concept_of(f)

    if concept:
        cands = sp.concept_cols(concept)
        if cands:
            # 同语义多列时的偏好：完全同名 > 含「总」> 含「数量/名称」> 第一列
            for c in cands:
                if compact(c.name) == compact(f):
                    return c
            for c in cands:
                if "总" in c.name:
                    return c
            return cands[0]

    target = compact(f)
    for c in sp.columns:
        if compact(c.name) == target:
            return c
    for c in sp.columns:
        if target and target in compact(c.name):
            return c
    return None


_CONCEPT_NAMES = {"走线方式", "机房", "机架", "设备", "线缆类型", "规格", "数量",
                  "长度", "ODF", "端口", "备注", "单位", "序号"}


def _cell_value(sp: SheetProfile, df, row: int, col: Column) -> str:
    v = norm(df.iloc[row, col.index]) if col.index < df.shape[1] else ""
    if col.concept == "走线方式":
        return normalize_routing_style(v) or v
    return v


def _match(op: str, cell: str, want: str) -> bool:
    c, w = cell.lower(), want.lower()
    if op == "eq":
        return c == w
    if op == "ne":
        return c != w
    if op == "regex":
        try:
            return bool(re.search(want, cell, re.I))
        except re.error:
            return False
    if op == "nonempty":
        return bool(c)
    if op in ("gt", "lt"):
        a, b = to_number(cell), to_number(want)
        if a is None or b is None:
            return False
        return a > b if op == "gt" else a < b
    # contains（默认）
    return w in c


def query_workbook(wp: WorkbookProfile, sheets: str | None, where: list[dict] | None = None,
                   group_by: str | None = None, agg: dict | None = None,
                   limit: int = MAX_SAMPLES, include_sections: bool = True) -> dict:
    """执行查询，返回 {matched, groups, samples, ...}。"""
    targets = wp.find(sheets) if sheets else wp.sheets
    if not targets:
        return {"ok": False, "error": f"没有匹配的 sheet: {sheets}",
                "available": [s.name for s in wp.sheets][:40]}

    from app.services.sheet_cache import load_sheets
    dfs = load_sheets(wp.path)

    filters: list[Filter] = []
    for w in (where or []):
        filters.append(Filter(field=str(w.get("field", "")),
                              op=str(w.get("op", "contains")).lower(),
                              value=str(w.get("value", ""))))

    total_matched = 0
    groups: dict[str, dict] = {}
    samples: list[dict] = []
    used_sheets: list[str] = []
    unresolved: list[str] = []

    agg_type = (agg or {}).get("type", "count")
    agg_field = (agg or {}).get("field", "")

    for sp in targets:
        df = dfs.get(sp.name)
        if df is None:
            continue

        # 条件列解析（每张表各自解析，列位置可不同）
        per_filters: list[Filter] = []
        missing = False
        for f in filters:
            col = _pick_column(sp, f.field)
            if col is None:
                # 机房写在机架号/标题里（如「A2栋二层综合机房02 / 01-08」）时没有机房列，
                # 退化成「整行文本里找机房名」，否则整张表会被跳过
                if concept_of(f.field) == "机房" and f.op in ("contains", "eq"):
                    per_filters.append(Filter(f.field, f.op, f.value, None, True))
                    continue
                unresolved.append(f"{sp.name}:{f.field}")
                missing = True
                break
            per_filters.append(Filter(f.field, f.op, f.value, col))
        if missing:
            continue

        gcol = _pick_column(sp, group_by) if group_by else None
        if group_by and gcol is None:
            unresolved.append(f"{sp.name}:{group_by}")
            continue
        acol = _pick_column(sp, agg_field) if agg_field else None
        if agg_type != "count" and agg_field and acol is None:
            unresolved.append(f"{sp.name}:{agg_field}")
            continue

        # 当前分组标题（用于回答「哪一段的线」）
        section = ""
        sec_rows = {s["row"]: s["text"] for s in sp.sections} if include_sections else {}

        sheet_rows = 0
        for i in range(sp.data_start, len(df)):
            if i in sec_rows:
                section = sec_rows[i]
                continue
            if not any(norm(df.iloc[i, j]) for j in range(min(df.shape[1], 12))):
                continue
            ok = True
            row_text = ""
            for f in per_filters:
                if f.row_fallback:
                    if not row_text:
                        row_text = " ".join(norm(v) for v in df.iloc[i].tolist()[:40])
                    if not room_match(row_text, f.value):
                        ok = False
                        break
                    continue
                cell = _cell_value(sp, df, i, f.column)
                if f.column.concept == "机房" and f.op in ("contains", "eq"):
                    if not room_match(cell, f.value):
                        ok = False
                        break
                    continue
                if not _match(f.op, cell, f.value):
                    ok = False
                    break
            if not ok:
                continue

            sheet_rows += 1
            total_matched += 1
            key = _cell_value(sp, df, i, gcol) if gcol else ""
            g = groups.setdefault(key or "（未填写）",
                                  {"key": key or "（未填写）", "count": 0, "sum": 0.0})
            g["count"] += 1
            if acol is not None:
                num = to_number(norm(df.iloc[i, acol.index]))
                if num is not None:
                    if agg_type in ("sum", "avg"):
                        g["sum"] += num
                    elif agg_type == "max":
                        g["sum"] = max(g["sum"], num)
                    elif agg_type == "min":
                        g["sum"] = num if g["count"] == 1 else min(g["sum"], num)

            if len(samples) < limit:
                snip = {"sheet": sp.name, "row": i + 1}   # row 是 Excel 行号（1 基）
                for f in per_filters:
                    if f.column and f.column.concept in ("机房", "走线方式", "线缆类型",
                                                         "数量", "机架", "设备"):
                        snip[f.column.concept or f.column.name] = _cell_value(sp, df, i, f.column)[:40]
                for c in sp.columns:
                    if c.concept and c.concept not in snip and c.concept in (
                            "线缆类型", "规格", "走线方式", "数量", "长度", "机房", "机架", "设备"):
                        snip[c.concept] = _cell_value(sp, df, i, c)[:40]
                if section:
                    snip["段"] = section
                samples.append(snip)

        if sheet_rows:
            used_sheets.append(sp.name)

    out_groups = sorted(groups.values(), key=lambda g: (-g["count"], -(g["sum"] or 0)))
    for g in out_groups:
        if agg_type == "avg" and g["count"]:
            g["avg"] = round(g["sum"] / g["count"], 2)
        if g["sum"]:
            g["sum"] = round(g["sum"], 2)
        elif agg_type == "count":
            g.pop("sum", None)

    return {
        "ok": True,
        "sheet_pattern": sheets or "*",
        "sheets_used": used_sheets,
        "matched_rows": total_matched,
        "filters": [{"field": f.field, "op": f.op, "value": f.value} for f in filters],
        "group_by": group_by or "",
        "agg": agg or {"type": "count"},
        "groups": out_groups[:limit],
        "samples": samples,
        "unresolved_fields": sorted(set(unresolved)),
    }
