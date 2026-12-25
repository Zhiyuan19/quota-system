#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0 模板清洗：把参考成品设计图纸清洗成项目无关的空白模板 + 模板清单。

清洗原则（2026-12-20 修订）：
  1. 清项目实例数据（设备/链路/数量/机房/日期等），保留表头、表头样式、通用目录、公式逻辑；
  2. 保留全部原始合并结构（端口表分块、功耗表机柜分组、引用表机架分组、风冷/IPs/EU/抗D 分块）；
     仅机柜正视图按用户要求拆开设备跨 U 合并（设备 U 数大时由生成端再合并），并补齐四周边框；
  3. 清正文里的黄色/绿色高亮底色（新增/相关标记由生成端按需再上色），保留表头底色、
     布线表辅助列 P:Z 的整列分色、机柜正视图图例色块；
  4. 清除条件格式高亮（原 58 条 duplicateValues 粉底/红字规则）；
  5. 保留全部 1368 条公式：引用表 E/F、布线表 394、耗材表 565、风冷舱功耗表 G/H 143、
     机柜正视图 26 条 INDEX(FILTER(...))（空白安全 IF+IFERROR）、
     IPS/EU/抗D 的 186 条 VLOOKUP(...,#REF!) 修复为查引用表的 IFERROR(VLOOKUP(...,引用表!$B:$G,6,FALSE),"")。
"""
import argparse
import json
import re
from copy import copy
from datetime import datetime
from pathlib import Path

import openpyxl
import yaml
from openpyxl.cell.cell import MergedCell
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.styles import Border, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.cell_range import CellRange
from openpyxl.worksheet.formula import ArrayFormula

# ---------------------------------------------------------------- 规则表
U_LABEL_COLS = {"B", "D", "F", "H", "J", "L", "N", "P"}
LEGEND_CELLS = {"U36", "W38", "W40", "W43", "W47", "W49"}
RACK_FORMULA_COLS = {"C": "E", "G": "I", "K": "M", "O": "Q"}
HIGHLIGHT_COLORS = {"FFFFFF00", "FF92D050"}
CABLING_BAND_COLS = tuple("PQRSTUVWXYZ")

SHEET_RULES = {
    "修改情况": {
        "role": "change_log",
        "header_rows": [],
        "body_start": 1,
        "policy": "clear_all",
        "note": "hidden 历史修改记录表；正文全部清空，由系统写入变更日志",
    },
    "组网": {
        "role": "topology",
        "header_rows": [],
        "body_start": 1,
        "policy": "clear_all",
        "note": "原内嵌 EMF 组网图与 OLE 对象已移除，留作组网/拓扑引用页",
    },
    "平面图": {
        "role": "floorplan",
        "header_rows": [],
        "body_start": 1,
        "policy": "clear_all",
        "note": "原内嵌 EMF 平面图与 OLE 对象已移除，留作平面布置引用页",
    },
    "设备规格": {
        "role": "device_spec",
        "header_rows": [1],
        "body_start": 2,
        "policy": "clear_body",
        "note": "保留表头与空白样式行；设备规格逐行填入",
    },
    "设备清单": {
        "role": "device_list",
        "header_rows": [1, 2],
        "body_start": 3,
        "policy": "clear_body",
        "note": "两行表头（第1/2行合并）；保留类别分组样式与设备行的空白样式；分类灰底保留",
    },
    "功耗表": {
        "role": "power_list",
        "header_rows": [2, 3],
        "body_start": 4,
        "policy": "clear_body_keep_keycol",
        "note": "第1行机房标题清空；按机柜分块的空白样式行保留；正文黄底高亮清除",
    },
    "引用表": {
        "role": "device_index",
        "header_rows": [2],
        "body_start": 3,
        "policy": "keep_formulas",
        "note": "设备-机架索引；E/F 两列拼装公式（54 条）全部保留，其余输入列清空；正文黄底高亮清除",
    },
    "机柜正视图": {
        "role": "rack_elevation",
        "header_rows": [],
        "body_start": 2,
        "policy": "rack_grid",
        "note": "保留 47U-1U 网格、图例与 26 条 INDEX(FILTER(...)) 公式（包成空白安全）；机房标题/机架编号/设备/高度/填色清空；正文不预合并，按 U 数需要时再合并",
    },
    "带内管理端口表": {
        "role": "inband_port_table",
        "header_rows": [1, 2],
        "body_start": 3,
        "policy": "clear_body",
        "note": "保留标题与表头；按本端设备分块的数据行清空；正文黄底高亮清除",
    },
    "布线表": {
        "role": "cabling",
        "header_rows": [3, 4],
        "body_start": 5,
        "policy": "cabling",
        "note": "第2行标题清空；公式列（编号/线缆名称/距离/同机柜/XLOOKUP/几何列，394 条）保留；输入列清空；K/L 保留默认单位名；辅助列 P:Z 整列分色保留",
    },
    "耗材表": {
        "role": "material",
        "header_rows": [2],
        "body_start": 3,
        "policy": "material",
        "note": "第1行标题清空；保留耗材规格目录（B/C/D/H/I）与公式列（565 条）；数量公式随布线表归零",
    },
    "面板、端口、规格": {
        "role": "panel_reference",
        "header_rows": [],
        "body_start": 1,
        "policy": "clear_all",
        "note": "设备面板参考页；项目设备标签与 3 张内嵌图片已移除",
    },
    "风冷舱功耗表": {
        "role": "power_calc",
        "header_rows": [1, 2],
        "body_start": 3,
        "policy": "keep_formulas",
        "note": "hidden 功耗计算底表；表头保留，G/H 两列 143 条计算与分块合计公式保留，输入列清空；黄/绿高亮底色清除",
    },
    "IPS": {
        "role": "port_interconnect_ips",
        "header_rows": [3],
        "body_start": 4,
        "policy": "port_block",
        "extra_clear_rows": [2],
        "note": "hidden IPS 端口互联表；第2行设备标题/机架号清空，第3行双栏表头保留，原 30 条 #REF! 公式已清除",
    },
    "EU": {
        "role": "port_interconnect_eu",
        "header_rows": [3],
        "body_start": 4,
        "policy": "port_block",
        "extra_clear_rows": [2],
        "note": "hidden EU 端口互联表；第2行设备标题/机架号清空，第3行表头保留，原 56 条 #REF! 公式已清除",
    },
    "抗D": {
        "role": "port_interconnect_antid",
        "header_rows": [3],
        "body_start": 4,
        "policy": "port_block",
        "extra_clear_rows": [2],
        "note": "hidden 抗D 端口互联表；第2行设备标题/机架号清空，第3行双栏表头保留，原 100 条 #REF! 公式已清除",
    },
}


def is_formula(v):
    return isinstance(v, ArrayFormula) or (isinstance(v, str) and v.startswith("="))


def is_broken_formula(v):
    t = v.text if isinstance(v, ArrayFormula) else v
    return isinstance(t, str) and ("#REF!" in t or "#NAME?" in t)


def formula_text(v):
    return v.text if isinstance(v, ArrayFormula) else v


def _side_copy(side):
    return copy(side) if side is not None else Side()


def union_border(ws, rng):
    """取合并块四周最完整的边框（左/右/上/下各取该边第一个有样式的边）。"""
    cells = [[ws.cell(rr, cc) for cc in range(rng.min_col, rng.max_col + 1)]
             for rr in range(rng.min_row, rng.max_row + 1)]
    flat = [c for row in cells for c in row]

    def pick(attr, preferred):
        for c in preferred:
            side = getattr(c.border, attr)
            if side and side.style:
                return copy(side)
        for c in flat:
            side = getattr(c.border, attr)
            if side and side.style:
                return copy(side)
        return Side()

    return Border(
        left=pick("left", [row[0] for row in cells]),
        right=pick("right", [row[-1] for row in cells]),
        top=pick("top", cells[0]),
        bottom=pick("bottom", cells[-1]),
    )


def _apply_border_all(ws, rng, border):
    for rr in range(rng.min_row, rng.max_row + 1):
        for cc in range(rng.min_col, rng.max_col + 1):
            ws.cell(rr, cc).border = Border(
                left=_side_copy(border.left), right=_side_copy(border.right),
                top=_side_copy(border.top), bottom=_side_copy(border.bottom),
            )


def unmerge_from_row(ws, start_row, skip_pred=None):
    """拆正文合并区，并把合并块边框补到区域内每个单元格，保证拆开后表格线完整。"""
    removed = []
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row < start_row:
            continue
        if skip_pred and skip_pred(rng):
            continue
        border = union_border(ws, rng)
        rng_s = str(rng)
        ws.unmerge_cells(rng_s)
        _apply_border_all(ws, rng, border)
        removed.append(rng_s)
    return removed


def _fill_rgb(fill):
    try:
        fg = fill.fgColor
        if fg and fg.type == "rgb" and isinstance(fg.rgb, str):
            return fg.rgb.upper()
    except Exception:
        pass
    return None


def clear_highlight_fills(ws, name, rule, st):
    """清正文里的项目高亮底色；保留表头、布线表辅助列整列分色、机柜正视图图例色块。"""
    body_start = rule["body_start"]
    cleared = 0
    for row in ws.iter_rows(min_row=body_start):
        for c in row:
            if isinstance(c, MergedCell):
                continue
            f = c.fill
            if not f or not f.fill_type or f.fill_type == "none":
                continue
            if name == "机柜正视图" and c.column_letter in ("U", "V", "W", "X") and c.row >= 36:
                continue  # 图例色块
            if name == "布线表" and c.column_letter in CABLING_BAND_COLS:
                continue  # 辅助列整列分色（P/Q/S/T 绿、R/U 黄，属表头/列样式）
            rgb = _fill_rgb(f)
            should_clear = rgb in HIGHLIGHT_COLORS
            if name == "机柜正视图" and c.column_letter in tuple("BCDEFGHIJKLMNOPQ"):
                should_clear = True  # 机架网格区里的黄底/斜线纹都是项目标记
            if should_clear:
                c.fill = PatternFill(fill_type=None)
                cleared += 1
    st["cleared_fills"] = cleared
    return cleared


def clean_sheet(ws, stats):
    name = ws.title
    rule = SHEET_RULES[name]
    policy = rule["policy"]
    body_start = rule["body_start"]
    st = stats["sheets"].setdefault(name, {
        "role": rule["role"],
        "state": ws.sheet_state,
        "cleared_cells": 0,
        "kept_cells": 0,
        "kept_formulas": 0,
        "removed_formulas": 0,
        "repaired_formulas": 0,
        "cleared_fills": 0,
        "removed_merges": [],
        "removed_images": 0,
    })
    orig_formula_total = sum(1 for row in ws.iter_rows() for c in row if is_formula(c.value))
    extra_clear_rows = set(rule.get("extra_clear_rows", []))
    st["removed_formulas"] = 0

    # 1) 去掉正文区合并单元格（表头区保留；机柜正视图保留图例区 U 列合并）
    # 仅机柜正视图拆设备跨 U 合并（保留图例色块合并）；其余表保留原始合并结构
    if policy == "rack_grid":
        st["removed_merges"] = unmerge_from_row(ws, 1, skip_pred=lambda r: r.min_col >= 21)

    title_cells = {
        "功耗表": ["A1"],
        "布线表": ["A2"],
        "耗材表": ["A1"],
        "IPS": ["B2", "L2"],
        "EU": ["B2"],
        "抗D": ["B2", "L2"],
        "机柜正视图": ["A1"],
        "面板、端口、规格": ["A1"],
    }.get(name, [])

    # 2) 逐格处理：清数据、留公式
    for row in ws.iter_rows():
        for cell in row:
            v = cell.value
            r, coord = cell.row, cell.coordinate
            in_body = r >= body_start
            if coord in title_cells or r in extra_clear_rows:
                if v is not None:
                    if is_formula(v):
                        st["removed_formulas"] += 1
                    cell.value = None
                    st["cleared_cells"] += 1
                continue
            if not in_body:
                if v is not None:
                    st["kept_cells"] += 1
                continue
            if v is None:
                continue

            keep = False
            if policy == "clear_body_keep_keycol":
                keep = False
            elif policy == "keep_formulas":
                keep = is_formula(v) and not is_broken_formula(v)
            elif policy == "rack_grid":
                s = str(formula_text(v)) if is_formula(v) else str(v)
                keep = bool(re.fullmatch(r"\d+U", s)) and cell.column_letter in U_LABEL_COLS and 3 <= r <= 49
                keep = keep or (coord in LEGEND_CELLS)
                if is_formula(v) and cell.column_letter in RACK_FORMULA_COLS and r >= 3:
                    idx_col = RACK_FORMULA_COLS[cell.column_letter]
                    inner = formula_text(v)
                    if inner.startswith("="):
                        inner = inner[1:]
                    wrapped = f'=IF(${idx_col}{r}="","",IFERROR({inner},""))'
                    cell.value = ArrayFormula(ref=cell.coordinate, text=wrapped)
                    keep = True
            elif policy == "cabling":
                if is_formula(v):
                    keep = not is_broken_formula(v)
                elif cell.column_letter in ("K", "L") and v in ("建设单位", "施工单位"):
                    keep = True
            elif policy == "material":
                col = cell.column_letter
                if is_formula(v):
                    keep = not is_broken_formula(v)
                elif col in ("B", "C", "D", "H", "I"):
                    keep = True
                elif col == "E" and v == 0:
                    keep = True
            elif policy == "port_block":
                # 修复原 VLOOKUP(x,#REF!,3,FALSE)：改查引用表 B:G 第6列(机架号)，空值安全
                if is_formula(v) and not isinstance(v, ArrayFormula):
                    txt = formula_text(v)
                    m = re.search(r"VLOOKUP\(([^,]+),#REF!,\d+,FALSE\)", txt)
                    if m:
                        lookup = m.group(1).strip()
                        cell.value = f'=IFERROR(VLOOKUP({lookup},引用表!$B:$G,6,FALSE),"")'
                        st["repaired_formulas"] += 1
                        keep = True
                    else:
                        keep = False
                else:
                    keep = False
            else:  # clear_all / clear_body
                keep = False

            if keep:
                st["kept_cells"] += 1
            else:
                if is_formula(v):
                    st["removed_formulas"] += 1
                cell.value = None
                st["cleared_cells"] += 1

    st["kept_formulas"] = orig_formula_total - st["removed_formulas"]

    # 3) 清正文高亮底色（黄/绿）
    clear_highlight_fills(ws, name, rule, st)

    # 4) 图片/图表移除（面板参考页的 3 张项目图片）
    if name == "面板、端口、规格":
        imgs = len(getattr(ws, "_images", []))
        if imgs:
            ws._images.clear()
        st["removed_images"] = imgs


def build_manifest(wb_clean, rules, stats, source_path):
    """从清洗后的模板反向生成语义清单（表-表头-列-公式-规则）。"""
    manifest = {
        "version": 1,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source_workbook": Path(source_path).name,
        "template_file": "design_template_clean.xlsx",
        "global": {
            "sheet_count": len(wb_clean.worksheets),
            "defined_names_removed": stats["defined_names_removed"],
            "formula_cells_kept": stats["total_kept_formulas"],
            "formula_cells_removed": stats["total_removed_formulas"],
            "merges_removed": stats["total_removed_merges"],
            "images_removed": stats["total_removed_images"],
            "highlight_fills_cleared": stats["total_cleared_fills"],
            "conditional_formatting_rules_removed": stats["cf_rules_removed"],
            "broken_formulas_repaired": stats["total_repaired_formulas"],
            "project_data_policy": "项目实例数据（设备名/型号/机房/机架/数量/链路/日期等）全部清除；表头、表头样式、公式逻辑与通用目录保留；除机柜正视图设备跨 U 合并外的原始合并结构全部保留；正文高亮底色与条件格式清除",
            "address_policy": "模板不保留项目数据；行级内容由 ChangeSet applier 按表头锚点与列语义写入；机柜正视图仅设备跨 U 时由 applier 按需合并并补边框",
        },
        "sheets": [],
    }
    for ws in wb_clean.worksheets:
        name = ws.title
        rule = rules[name]
        st = stats["sheets"][name]
        header_rows = rule["header_rows"]

        merged_map = {}
        for rng in ws.merged_cells.ranges:
            if rng.min_row in header_rows and rng.max_row in header_rows:
                top_left = ws.cell(rng.min_row, rng.min_col).value
                for rr in range(rng.min_row, rng.max_row + 1):
                    for cc in range(rng.min_col, rng.max_col + 1):
                        merged_map[(rr, cc)] = top_left

        columns = []
        if header_rows:
            for col in range(1, ws.max_column + 1):
                parts = []
                for hr in header_rows:
                    val = merged_map.get((hr, col), ws.cell(hr, col).value)
                    if val is not None and not is_formula(val):
                        s = str(val).replace("\n", " ").strip()
                        if s and s not in parts:
                            parts.append(s)
                if parts:
                    columns.append({"col": get_column_letter(col), "label": " / ".join(parts)})

        formula_cols = {}
        if rule["policy"] in ("keep_formulas", "cabling", "material", "rack_grid", "port_block"):
            scan_end = ws.max_row if rule["policy"] == "rack_grid" else min(ws.max_row, rule["body_start"] + 2)
            for r in range(rule["body_start"], scan_end + 1):
                for col in range(1, ws.max_column + 1):
                    v = ws.cell(r, col).value
                    if is_formula(v):
                        L = get_column_letter(col)
                        if L not in formula_cols:
                            formula_cols[L] = formula_text(v)

        entry = {
            "name": name,
            "role": rule["role"],
            "state": ws.sheet_state,
            "header_rows": header_rows,
            "body_start_row": rule["body_start"],
            "body_end_row": ws.max_row,
            "columns": columns,
            "formula_columns": formula_cols,
            "policy": rule["policy"],
            "note": rule["note"],
        }
        if rule["policy"] == "rack_grid":
            entry["rack_grid"] = {
                "u_label_cols": sorted(U_LABEL_COLS),
                "u_label_rows": "3-49 (47U..1U)",
                "legend_cells": sorted(LEGEND_CELLS),
                "rack_no_cells": {"block1": "C2", "block2": "G2", "block3": "K2", "block4": "O2"},
                "name_cols": ["C", "G", "K", "O"],
                "index_cols": ["E", "I", "M", "Q"],
                "height_cols": ["E", "I", "M", "Q"],
                "note": "4 列机架块布局；设备名列公式=IF(${index}='','',IFERROR(INDEX(FILTER(引用表!$E:$E,引用表!$G:$G=机架号),index),''))，index 列为设备在引用表中的序号；设备 U 数>1 时由 applier 合并设备名单元格并按需补边框；不预合并",
            }
        entry["clean_stats"] = {
            "cleared_cells": st["cleared_cells"],
            "kept_cells": st["kept_cells"],
            "kept_formulas": st["kept_formulas"],
            "removed_formulas": st["removed_formulas"],
            "repaired_formulas": st["repaired_formulas"],
            "cleared_fills": st["cleared_fills"],
            "removed_merges": len(st["removed_merges"]),
            "removed_images": st["removed_images"],
        }
        manifest["sheets"].append(entry)
    return manifest


def fix_default_style_number_format(xlsx_path):
    """源文件默认样式 xf[0] 绑定了自定义日期格式（numFmtId=176/164），
    openpyxl 保存后会让所有默认样式单元格显示成日期；把 cellXfs 第一个 xf 的 numFmtId 改回 0。"""
    import shutil
    import tempfile
    import zipfile

    xlsx_path = str(xlsx_path)
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".xlsx")
    tmp.close()
    changed = 0
    with zipfile.ZipFile(xlsx_path, "r") as zin, zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/styles.xml":
                s = data.decode("utf-8")
                m = re.search(r'(<cellXfs\b[^>]*>\s*<xf\b[^>]*\bnumFmtId=")(\d+)(")', s)
                if m and m.group(2) != "0":
                    s = s[:m.start(2)] + "0" + s[m.end(2):]
                    changed = 1
                data = s.encode("utf-8")
            zout.writestr(item, data)
    shutil.move(tmp.name, xlsx_path)
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out-xlsx", required=True)
    ap.add_argument("--out-manifest", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()

    wb = openpyxl.load_workbook(args.src, data_only=False)
    missing = [s for s in SHEET_RULES if s not in wb.sheetnames]
    extra = [s for s in wb.sheetnames if s not in SHEET_RULES]
    if missing or extra:
        raise SystemExit(f"sheet rules mismatch: missing={missing} extra={extra}")

    stats = {"sheets": {}}
    sheet_order = list(wb.sheetnames)
    for name in sheet_order:
        clean_sheet(wb[name], stats)

    removed_names = 0
    try:
        for k in list(wb.defined_names):
            del wb.defined_names[k]
            removed_names += 1
    except Exception as ex:
        print("clear defined_names error:", ex)
    stats["defined_names_removed"] = removed_names

    try:
        wb._external_links = []
    except Exception:
        pass

    # 清条件格式（duplicateValues 等动态高亮，会残留粉底/红字；清洗后由生成端按需再加标记）
    cf_rules_removed = 0
    for ws in wb.worksheets:
        cf_list = ws.conditional_formatting
        for cf in list(cf_list):
            cf_rules_removed += len(cf.rules)
        ws.conditional_formatting = ConditionalFormattingList()
    stats["cf_rules_removed"] = cf_rules_removed

    stats["total_kept_formulas"] = sum(s["kept_formulas"] for s in stats["sheets"].values())
    stats["total_removed_formulas"] = sum(s["removed_formulas"] for s in stats["sheets"].values())
    stats["total_repaired_formulas"] = sum(s["repaired_formulas"] for s in stats["sheets"].values())
    stats["total_removed_merges"] = sum(len(s["removed_merges"]) for s in stats["sheets"].values())
    stats["total_removed_images"] = sum(s["removed_images"] for s in stats["sheets"].values())
    stats["total_cleared_fills"] = sum(s["cleared_fills"] for s in stats["sheets"].values())

    out_xlsx = Path(args.out_xlsx)
    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_xlsx)
    stats["default_style_numfmt_fixed"] = fix_default_style_number_format(out_xlsx)

    manifest = build_manifest(wb, SHEET_RULES, stats, args.src)
    manifest["template_file"] = out_xlsx.name
    with open(args.out_manifest, "w", encoding="utf-8") as f:
        yaml.safe_dump(manifest, f, allow_unicode=True, sort_keys=False)

    report = {
        "source": args.src,
        "template": str(out_xlsx),
        "sheet_order": sheet_order,
        "stats": stats,
        "sheets": [
            {"name": s["name"], "state": s["state"], "role": s["role"], **s["clean_stats"]}
            for s in manifest["sheets"]
        ],
    }
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print("template saved:", out_xlsx)
    print("manifest saved:", args.out_manifest)
    print(json.dumps({
        "sheets": len(sheet_order),
        "cleared_cells": sum(s["cleared_cells"] for s in stats["sheets"].values()),
        "kept_formulas": stats["total_kept_formulas"],
        "removed_formulas": stats["total_removed_formulas"],
        "repaired_formulas": stats["total_repaired_formulas"],
        "cleared_fills": stats["total_cleared_fills"],
        "cf_rules_removed": stats["cf_rules_removed"],
        "removed_merges": stats["total_removed_merges"],
        "removed_images": stats["total_removed_images"],
        "defined_names_removed": stats["defined_names_removed"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
