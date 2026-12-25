#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0 审计：把参考设计图纸逐表解析成结构化 JSON，供清洗与模板清单使用。

用法:
    python3 design-agent/scripts/audit_workbook.py <xlsx> <out.json> [--rows N]
"""
import argparse
import json
import sys
from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter


def cell_info(c):
    v = c.value
    info = {"v": v}
    if c.number_format and c.number_format != "General":
        info["fmt"] = c.number_format
    if c.font and c.font.bold:
        info["bold"] = True
    if c.fill and c.fill.fill_type and c.fill.fgColor and c.fill.fgColor.rgb not in (None, "00000000"):
        info["fill"] = str(c.fill.fgColor.rgb)
    if c.alignment and (c.alignment.horizontal or c.alignment.vertical or c.alignment.wrap_text):
        info["align"] = [c.alignment.horizontal, c.alignment.vertical, bool(c.alignment.wrap_text)]
    return info


def audit(path: str):
    wb = openpyxl.load_workbook(path, data_only=False)
    wb_val = openpyxl.load_workbook(path, data_only=True)
    book = {
        "file": path,
        "sheet_order": wb.sheetnames,
        "defined_names": {
            "count": len(wb.defined_names),
            "names": {k: wb.defined_names[k].attr_text for k in list(wb.defined_names)[:600]},
        },
        "sheets": {},
    }
    for ws in wb.worksheets:
        wsv = wb_val[ws.title]
        rows = []
        formula_count = 0
        for row in ws.iter_rows():
            cells = {}
            for c in row:
                if c.value is not None:
                    info = cell_info(c)
                    if isinstance(c.value, str) and c.value.startswith("="):
                        formula_count += 1
                        cached = wsv[c.coordinate].value
                        info["cached"] = cached if not isinstance(cached, str) or len(cached) < 200 else cached[:200]
                    cells[c.coordinate] = info
            if cells:
                rows.append({"r": row[0].row, "cells": cells})
        merges = [str(m) for m in ws.merged_cells.ranges]
        entry = {
            "title": ws.title,
            "state": ws.sheet_state,
            "dimension": ws.dimensions,
            "max_row": ws.max_row,
            "max_column": ws.max_column,
            "freeze_panes": str(ws.freeze_panes) if ws.freeze_panes else None,
            "print_area": str(ws.print_area) if ws.print_area else None,
            "merged": merges,
            "images": len(getattr(ws, "_images", [])),
            "charts": len(getattr(ws, "_charts", [])),
            "tables": list(ws.tables.keys()) if getattr(ws, "tables", None) else [],
            "data_validations": len(ws.data_validations.dataValidation) if ws.data_validations else 0,
            "formula_count": formula_count,
            "col_widths": {
                k: round(v.width, 2) for k, v in ws.column_dimensions.items() if v.width
            },
            "row_heights": {
                str(k): v.height for k, v in ws.row_dimensions.items() if v.height
            },
            "rows": rows,
        }
        book["sheets"][ws.title] = entry
    return book


def summarize(book, max_rows=12):
    out = []
    out.append(f"file: {book['file']}")
    out.append(f"defined_names: {book['defined_names']['count']}")
    for name in book["sheet_order"]:
        s = book["sheets"][name]
        out.append(f"\n=== {name} | {s['state']} | {s['dimension']} | formulas={s['formula_count']} | merged={len(s['merged'])} | freeze={s['freeze_panes']} | images={s['images']}")
        for row in s["rows"][:max_rows]:
            cells = []
            for coord, info in row["cells"].items():
                v = info["v"]
                sv = str(v).replace("\n", "\\n")
                if len(sv) > 42:
                    sv = sv[:42] + "…"
                cells.append(f"{coord}={sv}")
            if cells:
                out.append(f"  r{row['r']}: " + " | ".join(cells))
        if len(s["rows"]) > max_rows:
            out.append(f"  ... ({len(s['rows'])} non-empty rows total)")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("out_json")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--rows", type=int, default=12)
    args = ap.parse_args()

    book = audit(args.xlsx)
    Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out_json, "w", encoding="utf-8") as f:
        json.dump(book, f, ensure_ascii=False, indent=1, default=str)
    if args.summary:
        print(summarize(book, args.rows))
    else:
        print("audit written:", args.out_json)


if __name__ == "__main__":
    main()
