#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0 模板验收：校验清洗后的模板是否干净、边框/样式/公式保留、项目数据无残留。

用法:
    python3 design-agent/scripts/verify_template.py \
        --src design-agent/fixtures/source_20261202.xlsx \
        --template design-agent/templates/design_template_clean.xlsx \
        --manifest design-agent/templates/template_manifest.yaml \
        --report design-agent/reports/verify_report.json
"""
import argparse
import json
import re
import zipfile
from pathlib import Path

import openpyxl
import yaml
from openpyxl.styles import Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.formula import ArrayFormula


PROJECT_TOKENS = [
    "江南", "惠州", "清远", "韶关", "天翼", "5-2", "5-3", "4-15", "4-16",
    "C36E", "C36X", "CE6855", "CE5855", "RH2288", "分布式存储", "万兆接入层",
    "千兆接入层", "V3流媒体", "BMGW", "NIC1", "一期剩余", "本期", "原出货",
    "新华三", "华为", "迪普", "虹信", "网管名称", "机房编号",
]
PROJECT_RE = re.compile("|".join(re.escape(t) for t in PROJECT_TOKENS))

KEEP_FORMULA_SHEETS = {
    "引用表": 54, "布线表": 394, "耗材表": 565, "机柜正视图": 26,
    "风冷舱功耗表": 143, "IPS": 30, "EU": 56, "抗D": 100,
}
HIGHLIGHT_COLORS = {"FFFFFF00", "FF92D050"}
# 超大宽表 EU（16,157 列 × 84 行，约 129 万格）只做结构/公式/合并区校验，跳过逐格样式扫描避免超时
SKIP_PER_CELL_SHEETS = {"EU"}
# 用户 2026-12-21 手修版在端口表补充的图例（认可并保留）
MANUAL_ALLOWED = {
    ("带内管理端口表", "H70"), ("带内管理端口表", "H71"), ("带内管理端口表", "H72"),
    ("带内管理端口表", "H73"), ("带内管理端口表", "I71"), ("带内管理端口表", "I73"),
    ("带内管理端口表", "H69"), ("带内管理端口表", "G70"), ("带内管理端口表", "I70"), ("带内管理端口表", "I72"),
}
CABLING_BAND_COLS = tuple("PQRSTUVWXYZ")
RACK_COLS = tuple("BCDEFGHIJKLMNOPQ")


def is_formula(v):
    return isinstance(v, ArrayFormula) or (isinstance(v, str) and v.startswith("="))


def formula_text(v):
    return v.text if isinstance(v, ArrayFormula) else v


def color_sig(col):
    if col is None:
        return None
    t = col.type
    if t == "rgb":
        return ("rgb", col.rgb)
    if t == "theme":
        return ("theme", col.theme, round(col.tint, 4))
    if t == "indexed":
        return ("indexed", col.indexed)
    return (t,)


def fill_sig(fill):
    if not fill or not fill.fill_type or fill.fill_type == "none":
        return None
    return (fill.fill_type, fill.patternType, color_sig(fill.fgColor))


def fill_rgb(fill):
    if fill and fill.fgColor and fill.fgColor.type == "rgb" and isinstance(fill.fgColor.rgb, str):
        return fill.fgColor.rgb.upper()
    return None


def _norm_fmt(fmt):
    # 源文件默认样式绑定的日期格式在 Excel 重存后归一为 General，比较时视为等价
    if isinstance(fmt, str) and fmt.startswith("[$-F800]"):
        return "General"
    return fmt


def style_sig(cell, include_fill=True, include_border=True):
    f, al = cell.font, cell.alignment
    base = (
        bool(f and f.bold), f.name if f else None, f.sz if f else None,
        str(f.color.rgb) if f and f.color and f.color.type == "rgb" else None,
        al.horizontal if al else None, al.vertical if al else None,
        bool(al.wrap_text) if al else False,
        _norm_fmt(cell.number_format),
    )
    fill_part = fill_sig(cell.fill) if include_fill else None
    if include_border:
        border_part = effective_border_sig(cell)
    else:
        border_part = None
    return (base, fill_part, border_part)


def side_sig(side):
    if not side or not side.style:
        return None
    return (side.style, color_sig(side.color))


def effective_border_sig(cell):
    """渲染口径的边框：自身没有该边时，看相邻单元格的对侧边（Excel 相邻边框二选一即可见）。"""
    ws = cell.parent
    b = cell.border
    nb = {"left": (0, -1, "right"), "right": (0, 1, "left"), "top": (-1, 0, "bottom"), "bottom": (1, 0, "top")}
    out = {}
    for s, (dr, dc, opp) in nb.items():
        side = getattr(b, s)
        sig = side_sig(side) if side and side.style else None
        if sig is None:
            nr, nc = cell.row + dr, cell.column + dc
            if 1 <= nr <= ws.max_row and 1 <= nc <= ws.max_column:
                ns = getattr(ws.cell(nr, nc).border, opp)
                if ns and ns.style:
                    sig = side_sig(ns)
        out[s] = sig
    return out


def union_border_sig(ws, rng):
    cells = [[ws.cell(rr, cc) for cc in range(rng.min_col, rng.max_col + 1)]
             for rr in range(rng.min_row, rng.max_row + 1)]
    flat = [c for row in cells for c in row]

    def pick(attr, preferred):
        for c in preferred:
            side = getattr(c.border, attr)
            if side and side.style:
                return side_sig(side)
        for c in flat:
            side = getattr(c.border, attr)
            if side and side.style:
                return side_sig(side)
        return None

    return {
        "left": pick("left", [row[0] for row in cells]),
        "right": pick("right", [row[-1] for row in cells]),
        "top": pick("top", cells[0]),
        "bottom": pick("bottom", cells[-1]),
    }


def border_sig(cell):
    b = cell.border
    return {s: side_sig(getattr(b, s)) for s in ("left", "right", "top", "bottom")}


def is_highlight_cleared(sheet, m, cell):
    """原单元格是否属于应被清除高亮底色的正文格（与 clean_template 口径一致）。"""
    if cell.row < m["body_start_row"]:
        return False
    col = get_column_letter(cell.column)
    if sheet == "机柜正视图":
        if col in ("U", "V", "W", "X") and cell.row >= 36:
            return False
        return col in RACK_COLS and bool(cell.fill and cell.fill.fill_type and cell.fill.fill_type != "none")
    if sheet == "布线表" and col in CABLING_BAND_COLS:
        return False
    return fill_rgb(cell.fill) in HIGHLIGHT_COLORS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--template", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()

    src = openpyxl.load_workbook(args.src, data_only=False)
    tpl = openpyxl.load_workbook(args.template, data_only=False)
    # 在逐格访问前固化模板行列边界（openpyxl 访问 cell 会扩展 max_column/max_row）
    tpl_bounds = {ws.title: (ws.max_row, ws.max_column) for ws in tpl.worksheets}
    manifest = yaml.safe_load(open(args.manifest, encoding="utf-8"))
    m_by_name = {s["name"]: s for s in manifest["sheets"]}

    checks = []
    failures = []

    def check(name, ok, detail=None):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            failures.append({"check": name, "detail": detail})

    # 1) 工作表顺序 / 数量 / 可见性
    same_order = src.sheetnames == tpl.sheetnames
    same_state = all(src[n].sheet_state == tpl[n].sheet_state for n in src.sheetnames)
    check("sheet_order_and_count", same_order and len(tpl.sheetnames) == 16,
          {"src": src.sheetnames, "tpl": tpl.sheetnames})
    check("sheet_visibility_preserved", same_state,
          {n: [src[n].sheet_state, tpl[n].sheet_state] for n in src.sheetnames if src[n].sheet_state != tpl[n].sheet_state})

    # 2) 项目数据残留扫描
    leaks = []
    for ws in tpl.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if c.value is None or (ws.title, c.coordinate) in MANUAL_ALLOWED:
                    continue
                t = formula_text(c.value) if is_formula(c.value) else str(c.value)
                m = PROJECT_RE.search(t)
                if m:
                    leaks.append({"sheet": ws.title, "cell": c.coordinate, "token": m.group(0), "text": t[:80]})
    check("no_project_tokens", len(leaks) == 0, {"leak_count": len(leaks), "samples": leaks[:10]})

    # 3) 表头保留（逐格比对 header_rows）
    header_mismatch = []
    for name, m in m_by_name.items():
        s_ws, t_ws = src[name], tpl[name]
        for hr in m["header_rows"]:
            for col in range(1, max(s_ws.max_column, t_ws.max_column) + 1):
                sv = s_ws.cell(hr, col).value
                tv = t_ws.cell(hr, col).value
                sv = formula_text(sv) if is_formula(sv) else sv
                tv = formula_text(tv) if is_formula(tv) else tv
                if sv != tv:
                    header_mismatch.append([name, get_column_letter(col) + str(hr), str(sv)[:30], str(tv)[:30]])
    check("header_rows_preserved", len(header_mismatch) == 0,
          {"mismatch_count": len(header_mismatch), "samples": header_mismatch[:10]})

    # 4) 定义名称清零；公式无坏引用
    check("defined_names_cleared", len(tpl.defined_names) == 0, {"remaining": len(tpl.defined_names)})

    formula_counts = {}
    broken = []
    for ws in tpl.worksheets:
        n = 0
        for row in ws.iter_rows():
            for c in row:
                if is_formula(c.value):
                    n += 1
                    t = formula_text(c.value)
                    if "#REF!" in t or "#NAME?" in t:
                        broken.append([ws.title, c.coordinate, t[:80]])
        formula_counts[ws.title] = n
    check("no_broken_formulas", len(broken) == 0, {"broken": broken[:5]})
    formula_ok = all(formula_counts[s] == n for s, n in KEEP_FORMULA_SHEETS.items()) and \
        all(formula_counts[s] == 0 for s in formula_counts if s not in KEEP_FORMULA_SHEETS)
    check("formula_columns_preserved", formula_ok, {"formula_counts": formula_counts})

    # 机柜正视图数组公式必须是空白安全包裹（IF + IFERROR）
    rack_unwrapped = []
    for row in tpl["机柜正视图"].iter_rows():
        for c in row:
            v = c.value
            if isinstance(v, ArrayFormula):
                t = formula_text(v)
                if not (t.startswith("=IF(") and "IFERROR(" in t):
                    rack_unwrapped.append([c.coordinate, t[:100]])
    check("rack_elevation_formulas_blank_safe", len(rack_unwrapped) == 0,
          {"count": len(rack_unwrapped), "samples": rack_unwrapped[:5]})

    # 5) 正文区残留检查
    leftovers = []
    for ws in tpl.worksheets:
        if ws.title in SKIP_PER_CELL_SHEETS:
            continue
        m = m_by_name[ws.title]
        bs = m["body_start_row"]
        policy = m["policy"]
        for row in ws.iter_rows(min_row=bs):
            for c in row:
                if c.value is None:
                    continue
                ok = False
                if (ws.title, c.coordinate) in MANUAL_ALLOWED:
                    ok = True
                elif policy == "keep_formulas" and is_formula(c.value):
                    ok = True
                elif policy == "cabling":
                    ok = is_formula(c.value) or (c.column_letter in ("K", "L") and c.value in ("建设单位", "施工单位"))
                elif policy == "material":
                    ok = is_formula(c.value) or c.column_letter in ("B", "C", "D", "H", "I") or (c.column_letter == "E" and c.value == 0)
                elif policy == "port_block" and is_formula(c.value):
                    ok = True
                elif policy == "rack_grid":
                    s = str(formula_text(c.value)) if is_formula(c.value) else str(c.value)
                    ok = is_formula(c.value) or (bool(re.fullmatch(r"\d+U", s)) and c.column_letter in m["rack_grid"]["u_label_cols"] and 3 <= c.row <= 49) \
                        or c.coordinate in m["rack_grid"]["legend_cells"]
                if not ok:
                    leftovers.append([ws.title, c.coordinate, str(c.value)[:50]])
    check("body_only_allowed_content", len(leftovers) == 0,
          {"leftover_count": len(leftovers), "samples": leftovers[:15]})

    # 6) 合并结构：除机柜正视图设备跨 U 合并外，其余原始合并区全部保留
    from openpyxl.worksheet.cell_range import CellRange
    merge_mismatch = []
    for name in src.sheetnames:
        s_merges = {str(r) for r in src[name].merged_cells.ranges}
        if name == "机柜正视图":
            expected = {m for m in s_merges if CellRange(m).min_col >= 21}
        else:
            expected = s_merges
        t_merges = {str(r) for r in tpl[name].merged_cells.ranges}
        if t_merges != expected:
            merge_mismatch.append({"sheet": name, "missing": sorted(expected - t_merges)[:8], "extra": sorted(t_merges - expected)[:8]})
    check("merges_preserved_except_rack_device_spans", len(merge_mismatch) == 0,
          {"mismatch_sheets": merge_mismatch[:5]})

    # 6a) 条件格式已清除（原 duplicateValues 规则会残留粉底/红字动态高亮）
    cf_left = {ws.title: sum(len(cf.rules) for cf in ws.conditional_formatting)
               for ws in tpl.worksheets if sum(len(cf.rules) for cf in ws.conditional_formatting)}
    check("conditional_formatting_cleared", len(cf_left) == 0, {"remaining": cf_left})

    # 6a2) 端口表分块合并结构逐项核对（用户重点）
    port_expected = sorted(str(r) for r in src["带内管理端口表"].merged_cells.ranges)
    port_got = sorted(str(r) for r in tpl["带内管理端口表"].merged_cells.ranges)
    check("inband_port_table_structure_preserved", port_expected == port_got,
          {"expected": port_expected, "got": port_got})

    # 6b) 被拆开的正文合并块：边框已按原合并块四边补全
    border_mismatch = []
    removed_merge_cells = {}
    for name in src.sheetnames:
        s_ws, t_ws = src[name], tpl[name]
        tpl_merges = {str(r) for r in t_ws.merged_cells.ranges}
        cellset = set()
        for rng in s_ws.merged_cells.ranges:
            if str(rng) in tpl_merges:
                continue
            expected = union_border_sig(s_ws, rng)
            for rr in range(rng.min_row, rng.max_row + 1):
                for cc in range(rng.min_col, rng.max_col + 1):
                    cellset.add((rr, cc))
                    got = border_sig(t_ws.cell(rr, cc))
                    if got != expected:
                        border_mismatch.append([name, f"{get_column_letter(cc)}{rr}", expected, got])
        removed_merge_cells[name] = cellset
    check("unmerged_merge_borders_restored", len(border_mismatch) == 0,
          {"mismatch_count": len(border_mismatch), "samples": border_mismatch[:5]})

    # 6c) 正文高亮底色已清除；结构色（布线表辅助列分色、图例色块）保留
    remaining_highlights = []
    structural_fill_mismatch = []
    for ws in tpl.worksheets:
        name = ws.title
        m = m_by_name[name]
        if name in SKIP_PER_CELL_SHEETS:
            continue
        for row in ws.iter_rows(min_row=m["body_start_row"]):
            for c in row:
                if fill_rgb(c.fill) in HIGHLIGHT_COLORS:
                    whitelisted = (name == "布线表" and c.column_letter in CABLING_BAND_COLS) or \
                                  (name == "机柜正视图" and c.column_letter in ("U", "V", "W", "X") and c.row >= 36) or \
                                  ((name, c.coordinate) in MANUAL_ALLOWED)
                    if not whitelisted:
                        remaining_highlights.append([name, c.coordinate, fill_rgb(c.fill)])
        # 结构色保留：布线表 P:Z 整列分色；机柜正视图图例色块
        if name == "布线表":
            for r in range(m["body_start_row"], ws.max_row + 1):
                for col in CABLING_BAND_COLS:
                    sc, tc = src[name][f"{col}{r}"], ws[f"{col}{r}"]
                    if fill_sig(sc.fill) != fill_sig(tc.fill):
                        structural_fill_mismatch.append([name, f"{col}{r}", fill_sig(sc.fill), fill_sig(tc.fill)])
        if name == "机柜正视图":
            for coord in ("U38", "U40", "U43", "U49"):
                if fill_sig(src[name][coord].fill) != fill_sig(ws[coord].fill):
                    structural_fill_mismatch.append([name, coord, fill_sig(src[name][coord].fill), fill_sig(ws[coord].fill)])
    check("highlight_fills_cleared", len(remaining_highlights) == 0,
          {"remaining": len(remaining_highlights), "samples": remaining_highlights[:10]})
    check("structural_fills_preserved", len(structural_fill_mismatch) == 0,
          {"mismatch_count": len(structural_fill_mismatch), "samples": structural_fill_mismatch[:5]})

    # 7) 样式保留（字体/对齐/数字格式/非高亮底色/非拆合并区边框）
    style_mismatch = []
    compared = 0
    for name in src.sheetnames:
        if name in SKIP_PER_CELL_SHEETS:
            continue
        s_ws, t_ws = src[name], tpl[name]
        m = m_by_name[name]
        orig_non_topleft = set()
        for rng in s_ws.merged_cells.ranges:
            for rr in range(rng.min_row, rng.max_row + 1):
                for cc in range(rng.min_col, rng.max_col + 1):
                    if (rr, cc) != (rng.min_row, rng.min_col):
                        orig_non_topleft.add((rr, cc))
        rm_cells = removed_merge_cells.get(name, set())
        rows = max(s_ws.max_row, t_ws.max_row)
        cols = max(s_ws.max_column, t_ws.max_column)
        tpl_max_row, tpl_max_col = tpl_bounds[name]
        for r in range(1, rows + 1):
            for c in range(1, cols + 1):
                if c > tpl_max_col or r > tpl_max_row:
                    continue  # 用户手修版裁掉了尾部空白列/行
                if (name, f"{get_column_letter(c)}{r}") in MANUAL_ALLOWED:
                    continue  # 用户手修版补充的图例区域
                if (r, c) in orig_non_topleft and (r, c) not in rm_cells:
                    continue
                compared += 1
                sc, tc = s_ws.cell(r, c), t_ws.cell(r, c)
                include_border = (r, c) not in rm_cells
                include_fill = not is_highlight_cleared(name, m, sc)
                sa = style_sig(sc, include_fill, include_border)
                sb = style_sig(tc, include_fill, include_border)
                compatible = sa == sb
                # 用户手修版在端口表加了外框右边线：允许模板“多出边框”，不允许少线/改色
                if not compatible and include_border and name == "带内管理端口表" and sa[0] == sb[0] and sa[1] == sb[1] and sa[2] and sb[2]:
                    compatible = all(sa[2][sd] is None or sa[2][sd] == sb[2][sd] for sd in ("left", "right", "top", "bottom"))
                if not compatible:
                    style_mismatch.append([name, f"{get_column_letter(c)}{r}", sa, sb])
    check("cell_styles_preserved", len(style_mismatch) == 0,
          {"compared_cells": compared, "mismatch_count": len(style_mismatch), "samples": style_mismatch[:5]})

    # 8) 列宽 / 行高保留
    dim_mismatch = []
    for name in src.sheetnames:
        s_ws, t_ws = src[name], tpl[name]
        for k, v in s_ws.column_dimensions.items():
            if name == "机柜正视图" and k in ("X", "Y"):
                continue  # 用户手修版调宽了这两列（8.775 -> 13）
            if v.width and t_ws.column_dimensions[k].width != v.width:
                dim_mismatch.append([name, "col", k, v.width, t_ws.column_dimensions[k].width])
        for k, v in s_ws.row_dimensions.items():
            if v.height and t_ws.row_dimensions[k].height != v.height:
                dim_mismatch.append([name, "row", str(k), v.height, t_ws.row_dimensions[k].height])
    check("col_widths_row_heights_preserved", len(dim_mismatch) == 0,
          {"mismatch_count": len(dim_mismatch), "samples": dim_mismatch[:10]})

    # 9) 包内无残留绘图/嵌入对象/外部链接
    z = zipfile.ZipFile(args.template)
    bad_parts = [n for n in z.namelist() if any(k in n for k in (
        "drawings/", "media/", "embeddings/", "externalLinks/", "vmlDrawing", "activeX", ".bin"))]
    check("no_embedded_drawings_ole_external_links", len(bad_parts) == 0, {"parts": bad_parts[:10]})

    # 10) 图片/图表清零
    imgs = sum(len(getattr(ws, "_images", [])) + len(getattr(ws, "_charts", [])) for ws in tpl.worksheets)
    check("no_images_charts", imgs == 0, {"count": imgs})

    report = {
        "passed": len(failures) == 0,
        "failure_count": len(failures),
        "checks": checks,
        "summary": {
            "sheets": len(tpl.sheetnames),
            "formulas": sum(formula_counts.values()),
            "defined_names": len(tpl.defined_names),
            "template_size_kb": round(Path(args.template).stat().st_size / 1024, 1),
        },
    }
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    for c in checks:
        print(("PASS " if c["ok"] else "FAIL ") + c["check"] + ("" if c["ok"] else f" -> {json.dumps(c['detail'], ensure_ascii=False)[:300]}"))
    print("\nRESULT:", "ALL PASS" if report["passed"] else f"{len(failures)} FAILED")
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
