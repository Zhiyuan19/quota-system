#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0 黄金回归（结构往返）：把原项目数据回灌进清洗后的模板，验证与源文件逐格一致。

逻辑：模板 + 原项目数据快照 -> 应还原出与源文件等价的完整工作簿
（值/公式/数组公式/合并区/工作表可见性 100% 一致）。
注：源文件 512 个历史定义名称按清洗规则不恢复；数值重算对比待部署 LibreOffice 后再加。

用法:
    python3 design-agent/scripts/golden_roundtrip.py \
        --src design-agent/fixtures/source_20261202.xlsx \
        --template design-agent/templates/design_template_clean.xlsx \
        --out-xlsx design-agent/reports/golden_roundtrip.xlsx \
        --report design-agent/reports/golden_roundtrip_report.json
"""
import argparse
import json
from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.formula import ArrayFormula


def norm_value(v):
    if v is None:
        return None
    if isinstance(v, ArrayFormula):
        return ("ARRAY", v.ref, v.text)
    if isinstance(v, str) and v.startswith("="):
        return ("FORMULA", v)
    if isinstance(v, float):
        return round(v, 10)
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--template", required=True)
    ap.add_argument("--out-xlsx", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()

    src = openpyxl.load_workbook(args.src, data_only=False)
    tpl = openpyxl.load_workbook(args.template, data_only=False)

    # 模板上允许存在的“人工补充说明”（如端口表图例），回灌时源文件为空则保留
    baseline_extra = {}
    for name in tpl.sheetnames:
        for row in tpl[name].iter_rows():
            for c in row:
                if c.value is not None:
                    baseline_extra[(name, c.coordinate)] = norm_value(c.value)

    # 1) 回灌：把源文件每个非空单元格写回模板（模板样式不动）
    written = 0
    for name in src.sheetnames:
        s_ws, t_ws = src[name], tpl[name]
        for row in s_ws.iter_rows():
            for c in row:
                v = c.value
                if v is None:
                    continue
                if isinstance(v, ArrayFormula):
                    t_ws[c.coordinate].value = ArrayFormula(ref=v.ref, text=v.text)
                else:
                    t_ws[c.coordinate].value = v
                written += 1

    # 2) 恢复源文件的合并区
    restored_merges = 0
    for name in src.sheetnames:
        s_ws, t_ws = src[name], tpl[name]
        existing = {str(r) for r in t_ws.merged_cells.ranges}
        for rng in s_ws.merged_cells.ranges:
            if str(rng) not in existing:
                t_ws.merge_cells(str(rng))
                restored_merges += 1

    Path(args.out_xlsx).parent.mkdir(parents=True, exist_ok=True)
    tpl.save(args.out_xlsx)

    # 3) 重新加载对比
    rt = openpyxl.load_workbook(args.out_xlsx, data_only=False)
    value_mismatch = []
    checked_cells = 0
    for name in src.sheetnames:
        s_ws, r_ws = src[name], rt[name]
        rows = max(s_ws.max_row, r_ws.max_row)
        cols = max(s_ws.max_column, r_ws.max_column)
        for r in range(1, rows + 1):
            for c in range(1, cols + 1):
                checked_cells += 1
                a = norm_value(s_ws.cell(r, c).value)
                b = norm_value(r_ws.cell(r, c).value)
                if a is None and (name, f"{get_column_letter(c)}{r}") in baseline_extra \
                        and baseline_extra[(name, f"{get_column_letter(c)}{r}")] == b:
                    continue  # 模板手工补充的图例/说明，不属于源项目数据
                if a != b:
                    value_mismatch.append({
                        "sheet": name, "cell": f"{get_column_letter(c)}{r}",
                        "src": str(a)[:80], "roundtrip": str(b)[:80],
                    })

    merge_mismatch = []
    for name in src.sheetnames:
        sa = {str(r) for r in src[name].merged_cells.ranges}
        sb = {str(r) for r in rt[name].merged_cells.ranges}
        if sa != sb:
            merge_mismatch.append({"sheet": name, "missing": sorted(sa - sb)[:5], "extra": sorted(sb - sa)[:5]})

    state_mismatch = [n for n in src.sheetnames if src[n].sheet_state != rt[n].sheet_state]

    passed = not value_mismatch and not merge_mismatch and not state_mismatch
    report = {
        "passed": passed,
        "written_cells": written,
        "restored_merges": restored_merges,
        "checked_cells": checked_cells,
        "value_mismatch_count": len(value_mismatch),
        "value_mismatch_samples": value_mismatch[:10],
        "merge_mismatch_count": len(merge_mismatch),
        "merge_mismatch": merge_mismatch,
        "state_mismatch": state_mismatch,
        "scope_note": "比对源文件与回灌结果的全部单元格值/公式文本/数组公式、合并区、工作表可见性；源文件 512 个历史定义名称按清洗规则不恢复；数值重算对比待 LibreOffice 环境补做",
        "output": str(args.out_xlsx),
    }
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(json.dumps({
        "passed": passed,
        "written_cells": written,
        "restored_merges": restored_merges,
        "checked_cells": checked_cells,
        "value_mismatch_count": len(value_mismatch),
        "merge_mismatch_count": len(merge_mismatch),
        "state_mismatch": state_mismatch,
    }, ensure_ascii=False))
    if value_mismatch:
        print("first mismatches:", json.dumps(value_mismatch[:5], ensure_ascii=False))
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
