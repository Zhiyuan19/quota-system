"""两个 xlsx 的逐格对比工具。

用法:
    cd backend && ./.venv/bin/python -m tests.xlsx_diff a.xlsx b.xlsx

对比维度: sheet 名称与顺序、每个非空单元格的值、合并单元格范围、列宽。
差异超过 max_report 条则截断输出。

退出码: 0 = 完全一致; 1 = 存在差异; 2 = 参数错误
"""
from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import load_workbook


def _cell_map(ws) -> dict[str, object]:
    """返回 {坐标: 值}，只含非空单元格。公式以原始字符串保留。"""
    out: dict[str, object] = {}
    for row in ws.iter_rows():
        for c in row:
            if c.value is not None:
                out[c.coordinate] = c.value
    return out


def dump(path: str | Path):
    wb = load_workbook(str(path), data_only=False)
    result = {}
    for name in wb.sheetnames:
        ws = wb[name]
        result[name] = {
            "cells": _cell_map(ws),
            "merges": sorted(str(r) for r in ws.merged_cells.ranges),
            "col_widths": {
                k: round(v.width, 4)
                for k, v in ws.column_dimensions.items()
                if v.width is not None
            },
        }
    wb.close()
    return result


def diff(a_path, b_path, max_report: int = 40) -> int:
    a, b = dump(a_path), dump(b_path)
    diffs: list[str] = []

    if list(a.keys()) != list(b.keys()):
        diffs.append(f"sheet 列表不同:\n  A={list(a.keys())}\n  B={list(b.keys())}")

    for name in a:
        if name not in b:
            continue
        ca, cb = a[name]["cells"], b[name]["cells"]
        for coord in sorted(set(ca) | set(cb)):
            va, vb = ca.get(coord), cb.get(coord)
            if va != vb:
                diffs.append(f"[{name}!{coord}] A={va!r}  B={vb!r}")
        if a[name]["merges"] != b[name]["merges"]:
            diffs.append(f"[{name}] 合并单元格不同\n  A={a[name]['merges']}\n  B={b[name]['merges']}")
        if a[name]["col_widths"] != b[name]["col_widths"]:
            only_a = {k: v for k, v in a[name]["col_widths"].items() if b[name]["col_widths"].get(k) != v}
            diffs.append(f"[{name}] 列宽不同: {only_a}")

    if not diffs:
        print("IDENTICAL")
        return 0

    print(f"DIFF COUNT: {len(diffs)}")
    for d in diffs[:max_report]:
        print("  " + d)
    if len(diffs) > max_report:
        print(f"  ... 还有 {len(diffs) - max_report} 条未显示")
    return 1


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    return diff(sys.argv[1], sys.argv[2])


if __name__ == "__main__":
    raise SystemExit(main())
