# -*- coding: utf-8 -*-
"""P4 单元格级溯源：把写回报告里的行级 provenance 映射到具体单元格 + 在线编辑记录。"""
import re
from typing import Any, Optional

from openpyxl.utils import column_index_from_string, get_column_letter

BASELINE_STATUSES = {"", "沿用", "现状", "原有", "模板"}


def parse_coord(coord: str) -> tuple[int, int]:
    m = re.match(r"^\$?([A-Za-z]{1,3})\$?(\d+)$", str(coord or "").strip())
    if not m:
        raise ValueError(f"非法单元格坐标：{coord}")
    return int(m.group(2)), column_index_from_string(m.group(1).upper())


def coord_of(row: int, col: int) -> str:
    return f"{get_column_letter(col)}{row}"


def _entry_cols(entry: dict) -> list[int]:
    raw = entry.get("cols")
    if isinstance(raw, (list, tuple)):
        cols = []
        for x in raw:
            try:
                cols.append(column_index_from_string(str(x).upper()))
            except Exception:
                pass
        return sorted(set(cols))
    if isinstance(raw, str) and raw:
        s = raw.strip().upper()
        if ":" in s:
            a, b = s.split(":", 1)
            try:
                c1, c2 = column_index_from_string(a), column_index_from_string(b)
                return list(range(min(c1, c2), max(c1, c2) + 1))
            except Exception:
                return []
        if "," in s:
            out = []
            for x in s.split(","):
                try:
                    out.append(column_index_from_string(x.strip()))
                except Exception:
                    pass
            return sorted(set(out))
        try:
            return [column_index_from_string(s)]
        except Exception:
            return []
    return []


def _covers(entry: dict, row: int, col: int) -> bool:
    rs, re_ = int(entry.get("row_start") or 0), int(entry.get("row_end") or entry.get("row_start") or 0)
    if not (rs <= row <= re_):
        return False
    return col in _entry_cols(entry)


def entries_for_cell(provenance: list[dict], sheet: str, coord: str) -> list[dict]:
    row, col = parse_coord(coord)
    out = []
    for e in provenance or []:
        if e.get("sheet") != sheet:
            continue
        if _covers(e, row, col):
            out.append({k: v for k, v in e.items() if not k.startswith("_")})
    return out


def is_changed_entry(e: dict) -> bool:
    st = str(e.get("status") or "").strip()
    if st and st not in BASELINE_STATUSES:
        return True
    remark = str(e.get("remark") or "")
    return "【新增】" in remark or "【调整】" in remark or "【新增端口】" in remark or \
        "【新增布线】" in remark or "【新增耗材】" in remark or "【改配】" in remark


def build_marks(provenance: list[dict], sheet: str, edits: Optional[list[dict]] = None) -> dict[str, dict]:
    """返回当前表的改动标记：coord -> {status, kind, citation}；只标新增/调整/编辑过的格。"""
    marks: dict[str, dict] = {}
    for e in provenance or []:
        if e.get("sheet") != sheet or not is_changed_entry(e):
            continue
        rs, re_ = int(e.get("row_start") or 0), int(e.get("row_end") or e.get("row_start") or 0)
        cols = _entry_cols(e)
        if re_ - rs > 100 or len(cols) > 30:
            continue  # 大块模板区不逐格标
        for r in range(rs, re_ + 1):
            for c in cols:
                marks[coord_of(r, c)] = {
                    "status": e.get("status") or "调整",
                    "kind": e.get("kind") or "",
                    "citation": e.get("citation") or "",
                }
    for ed in edits or []:
        if ed.get("sheet") != sheet:
            continue
        coord = str(ed.get("coord") or "")
        if coord:
            marks[coord] = {
                "status": "已编辑",
                "kind": "cell_edit",
                "citation": ed.get("note") or "在线编辑",
            }
    return marks


def summarize_provenance(provenance: list[dict], edits: Optional[list[dict]] = None) -> dict:
    """按表汇总：来源依据、改动行数、在线编辑次数。"""
    by_sheet: dict[str, dict] = {}
    for e in provenance or []:
        sh = e.get("sheet") or "?"
        d = by_sheet.setdefault(sh, {"sheet": sh, "rows": 0, "changed_rows": 0, "citations": [],
                                     "kinds": {}, "online_edits": 0})
        rows = max(1, int(e.get("row_end") or 0) - int(e.get("row_start") or 0) + 1)
        d["rows"] += rows
        if is_changed_entry(e):
            d["changed_rows"] += rows
        cite = e.get("citation") or ""
        if cite and cite not in d["citations"]:
            d["citations"].append(cite)
        k = e.get("kind") or "数据"
        d["kinds"][k] = d["kinds"].get(k, 0) + 1
    for ed in edits or []:
        sh = ed.get("sheet") or "?"
        d = by_sheet.setdefault(sh, {"sheet": sh, "rows": 0, "changed_rows": 0, "citations": [],
                                     "kinds": {}, "online_edits": 0})
        d["online_edits"] += 1
        cite = ed.get("note") or "在线编辑"
        if cite not in d["citations"]:
            d["citations"].append(cite)
    sheets = list(by_sheet.values())
    total_changed = sum(x["changed_rows"] for x in sheets)
    total_edits = sum(x["online_edits"] for x in sheets)
    all_cites = []
    for x in sheets:
        for c in x["citations"]:
            if c not in all_cites:
                all_cites.append(c)
    return {
        "sheet_count": len(sheets),
        "entry_count": len(provenance or []),
        "changed_cells_rows": total_changed,
        "online_edit_count": total_edits,
        "citations": all_cites[:30],
        "sheets": sheets,
    }


def group_by_citation(provenance: list[dict]) -> list[dict]:
    """按引用依据（输入文件）反查：该文件影响了哪些工作表/行、产生多少变更。"""
    groups: dict[str, dict] = {}
    for e in provenance or []:
        raw = e.get("citation") or "（无依据）"
        parts = [p.strip() for p in re.split(r"[；;]+", str(raw)) if p.strip()] or ["（无依据）"]
        for p in parts:
            g = groups.setdefault(p, {"citation": p, "count": 0, "sheets": {}, "statuses": {},
                                      "changed": 0, "samples": []})
            g["count"] += 1
            sh = e.get("sheet") or "?"
            g["sheets"][sh] = g["sheets"].get(sh, 0) + 1
            st = str(e.get("status") or "沿用")
            g["statuses"][st] = g["statuses"].get(st, 0) + 1
            if is_changed_entry(e):
                g["changed"] += 1
            if len(g["samples"]) < 5:
                g["samples"].append({"sheet": sh, "row": e.get("row_start"), "kind": e.get("kind"),
                                     "key": e.get("key"), "status": st})
    out = []
    for g in groups.values():
        g["sheets"] = sorted([{"sheet": k, "rows": v} for k, v in g["sheets"].items()],
                             key=lambda x: -x["rows"])
        out.append(g)
    out.sort(key=lambda x: -x["count"])
    return out
