# -*- coding: utf-8 -*-
"""P2 确定性 Excel 写回引擎：DesignPlan → 用户手修定稿模板 → 新项目设计图纸 xlsx。

只按语义表头/固定模板坐标写值、复制模板样式、重建必要合并与公式；不调用 LLM 改单元格。
"""
import re
from copy import copy
from datetime import datetime
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Alignment, PatternFill
from openpyxl.worksheet.formula import ArrayFormula

from .design_plan import DesignPlan


def _copy_style(src_cell, dst_cell):
    try:
        if src_cell.has_style:
            dst_cell._style = copy(src_cell._style)
    except Exception:
        pass


def _snapshot_styles(ws, row, cols):
    return {col: copy(ws[f"{col}{row}"]._style) for col in cols}


def _apply_style_map(ws, row, cols, styles):
    for col in cols:
        if col in styles:
            ws[f"{col}{row}"]._style = copy(styles[col])


def _unmerge_from_row(ws, start_row):
    for rng in list(ws.merged_cells.ranges):
        if rng.min_row >= start_row:
            ws.unmerge_cells(str(rng))


def _clear_body(ws, start_row, max_col=None):
    max_col = max_col or ws.max_column
    for row in ws.iter_rows(min_row=start_row):
        for c in row:
            if isinstance(c, MergedCell):
                continue
            if c.column <= max_col:
                c.value = None


def _clear_cells(ws, rows, cols):
    for r in rows:
        for col in cols:
            c = ws[f"{col}{r}"]
            if not isinstance(c, MergedCell):
                c.value = None


def _status_fill(status: str):
    s = (status or "").strip()
    if s in ("新增", "新增设备"):
        return PatternFill(fill_type="solid", fgColor="FFFF0000")
    if s in ("改配", "改配设备", "扩容"):
        return PatternFill(fill_type="solid", fgColor="FFFFFF00")
    if s in ("搬迁", "搬迁设备"):
        return PatternFill(fill_type="solid", fgColor="FFFFC000")
    if s in ("相关", "相关设备"):
        return PatternFill(patternType="lightDown", fgColor="FF808080")
    return None


def _norm_rack(rack: str) -> str:
    return (rack or "").strip()


def render_drawing(template_path: Path, plan: DesignPlan, out_path: Path,
                   project_name: str | None = None, source_files: list[str] | None = None) -> dict:
    project_name = project_name or plan.project_name or "新项目"
    source_files = source_files or plan.source_refs or []
    wb = openpyxl.load_workbook(template_path)
    # 模板继承自源文件的 Normal（常规）命名样式被绑定了日期格式；Excel/WPS/LibreOffice
    # 对未显式设格式的单元格会按 Normal 样式显示成 1900 年日期，这里统一改回 General。
    try:
        _ns = wb._named_styles
        if len(_ns) > 0 and "F800" in str(getattr(_ns[0], "number_format", "") or ""):
            _ns[0].number_format = "General"
    except Exception:
        pass
    report = {"sheets": {}, "warnings": [], "notes": [], "provenance": []}
    prov = report["provenance"]
    default_cite = "、".join(source_files) if source_files else "基线模板"

    def add_prov(sheet, row_start, row_end, cols, kind, key, status, remark="", citation=None):
        """记录行级溯源（供在线预览单元格溯源面板 + 差异高亮使用）。"""
        cite = citation
        if not cite:
            # 依据可能包含多个输入文件（用；分隔），整段取出供“按文件反查”分组
            m = re.search(r"依据：(.+)$", str(remark or ""))
            if m:
                cite = m.group(1).strip()
        if not cite:
            cite = default_cite
        prov.append({
            "sheet": sheet, "row_start": int(row_start), "row_end": int(row_end),
            "cols": list(cols), "kind": kind, "key": str(key or "")[:120],
            "status": status or "沿用", "citation": cite[:300], "remark": str(remark or "")[:500],
        })

    # ------------------------------------------------------------ 修改情况（隐藏，写变更日志）
    ws = wb["修改情况"]
    _unmerge_from_row(ws, 1)
    # 清空原表内容（模板该表原本空白）
    for row in ws.iter_rows(min_row=1):
        for c in row:
            if not isinstance(c, MergedCell):
                c.value = None
    r = 3
    for entry in plan.change_log:
        ws[f"B{r}"] = str(entry.get("date", datetime.now().strftime("%Y%m%d")))
        ws[f"C{r}"] = str(entry.get("summary", ""))[:1000]
        r += 2
    refs = "、".join(source_files) if source_files else "（无输入引用文件）"
    ws[f"B{r}"] = datetime.now().strftime("%Y%m%d")
    ws[f"C{r}"] = f"未修改部分沿用输入参考文件：{refs}；修改依据见各表备注列及本表变更记录"
    report["sheets"]["修改情况"] = {"log_rows": len(plan.change_log) + 1}

    # ------------------------------------------------------------ 设备规格
    ws = wb["设备规格"]
    cols_u = [chr(ord("A") + i) for i in range(21)]  # A..U
    styles = _snapshot_styles(ws, 2, cols_u)
    _unmerge_from_row(ws, 2)
    _clear_body(ws, 2)
    for i, d in enumerate(plan.devices):
        rr = 2 + i
        _apply_style_map(ws, rr, cols_u, styles)
        ws[f"A{rr}"] = i + 1
        ws[f"B{rr}"] = d.name
        ws[f"C{rr}"] = d.model
        ws[f"D{rr}"] = d.unit
        ws[f"E{rr}"] = d.qty
        if d.height_u is not None:
            ws[f"J{rr}"] = d.height_u
        if d.power_w:
            ws[f"M{rr}"] = d.power_w
        if d.remark:
            ws[f"U{rr}"] = d.remark
        add_prov("设备规格", rr, rr, [chr(ord("A") + k) for k in range(21)], "device_summary",
                 d.name, d.status, d.remark)
    report["sheets"]["设备规格"] = {"rows": len(plan.devices)}

    # ------------------------------------------------------------ 设备清单
    ws = wb["设备清单"]
    cols_n = [chr(ord("A") + i) for i in range(14)]  # A..N
    cat_styles = _snapshot_styles(ws, 3, cols_n)
    dev_styles = _snapshot_styles(ws, 4, cols_n)
    _unmerge_from_row(ws, 3)
    _clear_body(ws, 3, 14)
    groups: list[tuple[str, list]] = []
    for d in plan.devices:
        cat = d.category or "设备"
        if not groups or groups[-1][0] != cat:
            found = next((g for g in groups if g[0] == cat), None)
            if found:
                found[1].append(d)
            else:
                groups.append((cat, [d]))
        else:
            groups[-1][1].append(d)
    rr = 3
    gidx = 1
    for cat, items in groups:
        _apply_style_map(ws, rr, cols_n, cat_styles)
        ws[f"A{rr}"] = f"{gidx}.{cat}"
        rr += 1
        gidx += 1
        for seq, d in enumerate(items, 1):
            _apply_style_map(ws, rr, cols_n, dev_styles)
            ws[f"A{rr}"] = seq
            ws[f"B{rr}"] = d.name
            ws[f"C{rr}"] = d.vendor
            ws[f"D{rr}"] = d.model
            ws[f"E{rr}"] = d.unit
            ws[f"F{rr}"] = d.qty
            ws[f"G{rr}"] = d.config
            if d.remark:
                ws[f"N{rr}"] = d.remark[:500]
            add_prov("设备清单", rr, rr, list("ABCDEFGHIJKLMN"), "device_summary",
                     d.name, d.status, d.remark)
            rr += 1
    report["sheets"]["设备清单"] = {"rows": rr - 3, "groups": len(groups)}

    # ------------------------------------------------------------ 功耗表
    ws = wb["功耗表"]
    cols_l = [chr(ord("A") + i) for i in range(7)]  # A..G
    row_styles = _snapshot_styles(ws, 4, cols_l)
    _unmerge_from_row(ws, 4)
    _clear_body(ws, 4, 7)
    ws["A1"] = project_name
    rr = 4
    racks = list(dict.fromkeys(plan.rack_order + [_norm_rack(x.rack) for x in plan.rack_devices if x.rack]))

    def _rack_sort_key(r: str):
        return re.sub(r"\d+", lambda m: m.group().zfill(4), r or "")

    racks_out = sorted([r for r in racks if r], key=_rack_sort_key)
    for rack in racks_out:
        items = [x for x in plan.rack_devices if _norm_rack(x.rack) == rack]
        if not items:
            continue
        start = rr
        for rd in items:
            _apply_style_map(ws, rr, cols_l, row_styles)
            ws[f"A{rr}"] = rack
            ws[f"B{rr}"] = rd.device
            ws[f"C{rr}"] = f"{(getattr(rd, 'vendor', '') or '').strip()}{(rd.model or '').strip()}"
            ws[f"D{rr}"] = rd.qty
            ws[f"E{rr}"] = rd.unit
            ws[f"F{rr}"] = f"{rd.height_u}U" if rd.height_u else ""
            ws[f"G{rr}"] = rd.remark[:300] if rd.remark else ""
            add_prov("功耗表", rr, rr, list("ABCDEFG"), "rack_device", f"{rack} {rd.device}",
                     rd.status, rd.remark)
            rr += 1
        if rr - 1 > start:
            ws.merge_cells(start_row=start, start_column=1, end_row=rr - 1, end_column=1)
    report["sheets"]["功耗表"] = {"rows": rr - 4}

    # ------------------------------------------------------------ 引用表
    ws = wb["引用表"]
    cols_g = list("ABCDEFG")
    ref_styles = _snapshot_styles(ws, 3, cols_g) if ws.max_row >= 3 else {}
    _unmerge_from_row(ws, 3)
    _clear_body(ws, 3, 7)
    rr = 3
    rack_dev_index: dict[str, list[str]] = {}
    for rack in racks_out:
        items = [x for x in plan.rack_devices if _norm_rack(x.rack) == rack]
        if not items:
            continue
        start = rr
        names = []
        for rd in items:
            _apply_style_map(ws, rr, cols_g, ref_styles)
            model = (rd.model or "").strip()
            vendor = (getattr(rd, "vendor", "") or "").strip()
            if not vendor:
                # 兼容旧口径/外部事实把「厂家 型号」拼在一个字段：仅当首段像厂家（不含数字且很短）才拆；
                # 「960GB SSD硬盘」这类首段带数字的型号整体保留，避免被拆成 厂家=960GB / 型号=SSD硬盘
                parts = model.split(maxsplit=1)
                if len(parts) == 2 and not re.search(r"\d", parts[0]) and len(parts[0]) <= 8:
                    vendor, model = parts[0], parts[1]
            ws[f"A{rr}"] = rack
            ws[f"B{rr}"] = rd.device
            ws[f"C{rr}"] = vendor
            ws[f"D{rr}"] = model
            ws[f"E{rr}"] = f'=CONCATENATE(B{rr},CHAR(10),F{rr})'
            ws[f"F{rr}"] = f'=CONCATENATE(C{rr}," ",D{rr})'
            ws[f"G{rr}"] = rack  # 辅助列：供机柜正视图 FILTER(引用表!$G:$G=rack) 使用
            names.append(rd.device)
            add_prov("引用表", rr, rr, list("ABCDEFG"), "rack_device", f"{rack} {rd.device}",
                     rd.status, rd.remark)
            rr += 1
        rack_dev_index[rack] = names
        if rr - 1 > start:
            ws.merge_cells(start_row=start, start_column=1, end_row=rr - 1, end_column=1)
    report["sheets"]["引用表"] = {"rows": rr - 3}

    # ------------------------------------------------------------ 机柜正视图（动态行组：每行最多 4 块，超出自动换行）
    ws = wb["机柜正视图"]
    RACKS_PER_ROW = 4
    GROUP_STRIDE = 49  # 标题行 1 + 机架号行 1 + 47 个 U 行
    BLOCK_COLS = [("B", "C", "D", "E"), ("F", "G", "H", "I"),
                  ("J", "K", "L", "M"), ("N", "O", "P", "Q")]
    cols_blocks = [c for blk in BLOCK_COLS for c in blk]
    tpl_styles = {}
    tpl_heights = {}
    for r0 in range(1, GROUP_STRIDE + 1):
        tpl_heights[r0] = ws.row_dimensions[r0].height
        for col in cols_blocks + ["A"]:
            tpl_styles[(col, r0)] = copy(ws[f"{col}{r0}"]._style)
    tpl_ruler = [ws[f"B{r0}"].value for r0 in range(3, 50)]
    # 统一设备单元格样式：居中 + 自动换行（名称一行、厂家型号一行），避免模板逐行样式不一致导致字体大小/对齐混乱
    canon_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    canon_font = copy(ws["C6"].font)
    for rng in list(ws.merged_cells.ranges):
        if rng.max_col <= 17:
            ws.unmerge_cells(str(rng))
    for row in ws.iter_rows(min_row=1, max_col=17):
        for c in row:
            if not isinstance(c, MergedCell):
                c.value = None
    for r0 in range(GROUP_STRIDE + 1, ws.max_row + 1):
        for c0 in range(1, 18):
            cell = ws.cell(r0, c0)
            if not isinstance(cell, MergedCell):
                cell.value = None
    warnings = []
    # 正视图机柜顺序：全部为标准「两位机架号」(04-08 类) 时按机架号自然排序，否则沿用 plan.rack_order
    if racks and all(re.fullmatch(r"\d{2}-\d{2}", str(r or "")) for r in racks):
        blocks = racks_out
    else:
        blocks = [r for r in racks if r]
    slots_written = 0
    rack_slot_counts = {}
    groups_n = max(1, (len(blocks) + RACKS_PER_ROW - 1) // RACKS_PER_ROW)
    for g in range(groups_n):
        title_row = 1 + g * GROUP_STRIDE
        rack_row = 2 + g * GROUP_STRIDE
        u_start = 3 + g * GROUP_STRIDE
        ws.row_dimensions[title_row].height = tpl_heights.get(1)
        ws.row_dimensions[rack_row].height = tpl_heights.get(2)
        ws[f"A{title_row}"] = project_name
        for ri in range(2, GROUP_STRIDE):
            tr = title_row + ri
            ws.row_dimensions[tr].height = tpl_heights.get(ri + 1)
            for col in cols_blocks:
                ws[f"{col}{tr}"]._style = copy(tpl_styles[(col, ri + 1)])
        for i, _u in enumerate(range(47, 0, -1)):
            rr_u = u_start + i
            label = tpl_ruler[i] if i < len(tpl_ruler) and tpl_ruler[i] else f"{_u}U"
            for left_c, _nc, right_c, _ic in BLOCK_COLS:
                ws[f"{left_c}{rr_u}"] = label
                ws[f"{right_c}{rr_u}"] = label
    for bi, rack in enumerate(blocks):
        g, pos = divmod(bi, RACKS_PER_ROW)
        left_c, nc, right_c, ic = BLOCK_COLS[pos]
        rack_row = 2 + g * GROUP_STRIDE
        u_start = 3 + g * GROUP_STRIDE
        ws[f"{nc}{rack_row}"] = rack
        dev_names = rack_dev_index.get(rack, [])
        occupied = [False] * 50
        slots = [s for s in plan.rack_slots if _norm_rack(s.rack) == rack and s.start_u]
        for s in slots:
            row = u_start + (47 - int(s.start_u))
            h = max(1, int(s.height_u or 1))
            if row < u_start or row + h - 1 > u_start + 46:
                warnings.append(f"{rack} {s.device} 起始U={s.start_u} 高度={h} 超出 1-47U，跳过")
                continue
            occ_lo = row - u_start
            if any(occupied[occ_lo:occ_lo + h]):
                warnings.append(f"{rack} {s.start_u}U 起 {h}U 与已有设备重叠：{s.device}")
                continue
            for rr0 in range(occ_lo, occ_lo + h):
                occupied[rr0] = True
            ord_idx = None
            for j, dn in enumerate(dev_names, 1):
                if dn and (dn in s.device or s.device in dn or dn.split()[0] in s.device):
                    ord_idx = j
                    break
            for rr0 in range(row, row + h):
                for col in (nc, ic):
                    c = ws[f"{col}{rr0}"]
                    if not isinstance(c, MergedCell):
                        _copy_style(ws[f"{nc}{row}"], c)
                        c.alignment = copy(canon_align)
                        c.font = copy(canon_font)
            if ord_idx is None:
                ws[f"{nc}{row}"] = s.device
                warnings.append(f"{rack} {s.start_u}U 设备“{s.device[:30]}”未匹配到引用表序号，正视图直接写名称")
            else:
                ws[f"{ic}{row}"] = ord_idx
                formula = (f'=IF(${ic}{row}="","",IFERROR(INDEX(_xlfn._xlws.FILTER(引用表!$E:$E,'
                           f'引用表!$G:$G={nc}${rack_row}),{ic}{row}),""))')
                ws[f"{nc}{row}"] = ArrayFormula(ref=f"{nc}{row}", text=formula)
            fill = _status_fill(s.status)
            if fill is not None:
                ws[f"{nc}{row}"].fill = fill
            if h > 1:
                ws.merge_cells(start_row=row, start_column=ws[f"{nc}{row}"].column,
                               end_row=row + h - 1, end_column=ws[f"{nc}{row}"].column)
            else:
                # 单 U 设备名称+型号两行显示，行高留足（避免换行后被裁切）
                cur_h = ws.row_dimensions[row].height or 0
                ws.row_dimensions[row].height = max(cur_h, 28)
            add_prov("机柜正视图", row, row + h - 1, [nc], "rack_slot",
                     f"{rack} {s.start_u}U {s.device}", s.status, s.remark)
            slots_written += 1
            rack_slot_counts[rack] = rack_slot_counts.get(rack, 0) + 1
    report["sheets"]["机柜正视图"] = {"racks": len(blocks), "slots": slots_written,
                                      "by_rack": rack_slot_counts, "groups": groups_n,
                                      "racks_per_row": RACKS_PER_ROW}
    report["warnings"].extend(warnings)

    # ------------------------------------------------------------ 分类型端口表（一种网络设备一张表）
    from openpyxl.styles import Border, Font, Side
    from .port_sheets import normalize_sheet_name, infer_port_type, port_sheet_names
    existing_port_sheets = port_sheet_names(wb.sheetnames)
    if not existing_port_sheets:
        existing_port_sheets = ["带内管理交换机端口表"]
    actual_sheet = {normalize_sheet_name(n): n for n in wb.sheetnames}
    anchor_actual = actual_sheet.get("带内管理交换机端口表") or actual_sheet.get(existing_port_sheets[0]) or existing_port_sheets[0]
    ports_by_sheet: dict[str, list] = {}
    for p in plan.ports:
        sh = normalize_sheet_name(p.port_sheet) if p.port_sheet else ""
        if not sh.endswith("端口表"):
            sh = infer_port_type(p.local_device)
        ports_by_sheet.setdefault(sh, []).append(p)
    port_sheet_report = {}
    for sh in ports_by_sheet:
        if sh not in actual_sheet:
            base_ws = wb[anchor_actual]
            new_ws = wb.copy_worksheet(base_ws)
            new_ws.title = sh
            actual_sheet[sh] = sh
            report.setdefault("notes", []).append(f"模板无 {sh}，已按「{anchor_actual}」版式克隆新建")

    # 端口表统一视觉样式（参照迁移包金标准「完整设计表」：居中、黑色清晰边框、同设备分块、不同设备留空隔开）
    PORT_COLS = list("ABCDEFGHIJ")
    THIN_SIDE = Side(style="thin", color="FF000000")
    MED_SIDE = Side(style="medium", color="FF000000")
    BODY_FONT = Font(name="宋体", sz=10, color="FF000000")
    HEAD_FONT = Font(name="宋体", sz=10, bold=True, color="FF000000")
    TITLE_FONT = Font(name="宋体", sz=11, bold=True, color="FF000000")
    CENTER_WRAP = Alignment(horizontal="center", vertical="center", wrap_text=True)
    LEFT_WRAP = Alignment(horizontal="left", vertical="center", wrap_text=True, indent=1)
    HEAD_FILL = PatternFill(fill_type="solid", fgColor="FFD9E2F3")
    TITLE_FILL = PatternFill(fill_type="solid", fgColor="FFEDF3FA")
    PORT_WIDTHS = {"A": 20, "B": 16, "C": 20, "D": 13, "E": 26, "F": 16, "G": 13, "H": 8, "I": 8, "J": 24}

    def _bd(left=None, right=None, top=None, bottom=None):
        return Border(left=left or Side(), right=right or Side(), top=top or Side(), bottom=bottom or Side())

    def _merge_bordered(ws_, r1, c1, r2, c2, left_med=False, right_med=False, top_med=False, bottom_med=False):
        """合并并逐格补边框：合并区内部不画横线，四周保留细/粗边，避免合并后边框消失。"""
        if r2 > r1 or c2 > c1:
            ws_.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
        for r_ in range(r1, r2 + 1):
            for c_ in range(c1, c2 + 1):
                if c_ == c1:
                    left = MED_SIDE if left_med else THIN_SIDE
                else:
                    left = Side()
                if c_ == c2:
                    right = MED_SIDE if right_med else THIN_SIDE
                else:
                    right = Side()
                if r_ == r1:
                    top = MED_SIDE if top_med else THIN_SIDE
                else:
                    top = Side()
                if r_ == r2:
                    bottom = MED_SIDE if bottom_med else THIN_SIDE
                else:
                    bottom = Side()
                ws_.cell(r_, c_).border = _bd(left=left, right=right, top=top, bottom=bottom)

    for sh in existing_port_sheets + [s for s in ports_by_sheet if s not in existing_port_sheets]:
        if sh not in actual_sheet:
            continue
        ws = wb[actual_sheet[sh]]

        # 1) 先快照模板底部图例（H/I 列，如「图例：原有端口/本期占用」），表体重排后按需放回/下移
        leg_start = None
        for r0 in range(60, ws.max_row + 1):
            if any(ws.cell(r0, c0).value not in (None, "") for c0 in (7, 8, 9, 10)):
                leg_start = r0
                break
        if leg_start is None:
            leg_start = max(70, ws.max_row + 1)
        leg_snap = {}
        for r0 in range(leg_start, ws.max_row + 1):
            for c0 in range(1, 11):
                cell = ws.cell(r0, c0)
                leg_snap[(r0, c0)] = (None if isinstance(cell, MergedCell) else cell.value, copy(cell._style))
        leg_merges = [str(m) for m in ws.merged_cells.ranges if m.min_row >= leg_start and m.max_col <= 10]

        # 2) 拆掉表体（A–J，第 3 行起）全部合并与样式，避免模板残留边框/旧格式
        old_max = ws.max_row
        for rng in list(ws.merged_cells.ranges):
            if rng.max_col <= 10 and rng.min_row >= 3:
                ws.unmerge_cells(str(rng))
        for r0 in range(3, old_max + 1):
            for c0 in range(1, 11):
                cell = ws.cell(r0, c0)
                if isinstance(cell, MergedCell):
                    continue
                cell.value = None
                cell.font = copy(BODY_FONT)
                cell.alignment = copy(CENTER_WRAP)
                cell.border = Border()
                cell.fill = PatternFill(fill_type=None)

        # 3) 标题行 / 表头行统一：居中、加粗、浅蓝底、黑色细边框
        if "A1:J1" not in {str(m) for m in ws.merged_cells.ranges}:
            ws.merge_cells("A1:J1")
        ws["A1"] = f"#{sh}"
        ws["A1"].font = copy(TITLE_FONT)
        ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
        ws["A1"].fill = copy(TITLE_FILL)
        ws.row_dimensions[1].height = 24
        ws["B2"] = "板卡名称"
        for c0 in range(1, 11):
            cell = ws.cell(2, c0)
            cell.font = copy(HEAD_FONT)
            cell.alignment = copy(CENTER_WRAP)
            cell.fill = copy(HEAD_FILL)
            cell.border = _bd(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
        ws.row_dimensions[2].height = 28
        # 先清掉模板里合并定义的列宽组（如 I:J 共用一组），再逐列设置，避免列宽 XML 重叠导致后列宽度失效
        for key in list(ws.column_dimensions.keys()):
            dim = ws.column_dimensions[key]
            if (dim.min or 0) <= 10 and (dim.max or 0) >= 1:
                del ws.column_dimensions[key]
        for col, w in PORT_WIDTHS.items():
            ws.column_dimensions[col].width = w

        # 4) 按本端设备分块写数据：A=设备名（合并居中）、B=板卡名称（同板卡合并），不同设备间空 2 行 + 各自粗外框
        rr = 3
        data_rows = 0
        items_all = ports_by_sheet.get(sh, [])
        groups_p: list[tuple[str, list]] = []
        for p in items_all:
            if groups_p and groups_p[-1][0] == p.local_device:
                groups_p[-1][1].append(p)
            else:
                found = next((g for g in groups_p if g[0] == p.local_device), None)
                if found:
                    found[1].append(p)
                else:
                    groups_p.append((p.local_device, [p]))
        for gi, (local_device, items) in enumerate(groups_p):
            if gi > 0:
                for _ in range(2):
                    rr += 1
                    for c0 in range(1, 11):
                        cell = ws.cell(rr, c0)
                        if not isinstance(cell, MergedCell):
                            cell.value = None
                            cell.border = Border()
                            cell.fill = PatternFill(fill_type=None)
                    ws.row_dimensions[rr].height = 7
            start = rr
            end = start + len(items) - 1
            # 板卡分组（连续相同 card 合并 B 列）
            runs: list[list] = []
            for idx, p in enumerate(items):
                key = (getattr(p, "card", "") or "").strip()
                if runs and runs[-1][0] == key and key:
                    runs[-1][2] = idx
                else:
                    runs.append([key, idx, idx])
            for idx, p in enumerate(items):
                r_ = start + idx
                ws[f"C{r_}"] = p.local_port
                ws[f"D{r_}"] = p.peer_rack
                ws[f"E{r_}"] = p.peer_device
                ws[f"F{r_}"] = p.peer_port
                ws[f"G{r_}"] = p.module
                ws[f"H{r_}"] = p.plane
                ws[f"I{r_}"] = p.vlan
                ws[f"J{r_}"] = p.remark[:300] if p.remark else ""
                add_prov(sh, r_, r_, PORT_COLS, "port",
                         f"{local_device} {p.local_port}", p.status, p.remark)
                data_rows += 1
            for r_ in range(start, end + 1):
                ws.row_dimensions[r_].height = 18
                for ci, col in enumerate(PORT_COLS, 1):
                    cell = ws[f"{col}{r_}"]
                    left = MED_SIDE if ci == 1 else THIN_SIDE
                    right = MED_SIDE if ci == len(PORT_COLS) else THIN_SIDE
                    top = MED_SIDE if r_ == start else THIN_SIDE
                    bottom = MED_SIDE if r_ == end else THIN_SIDE
                    cell.border = _bd(left=left, right=right, top=top, bottom=bottom)
                    cell.font = copy(BODY_FONT)
                    cell.alignment = copy(LEFT_WRAP if col == "J" else CENTER_WRAP)
                    cell.fill = PatternFill(fill_type=None)
            ws[f"A{start}"] = local_device
            if len(items) > 1:
                _merge_bordered(ws, start, 1, end, 1, left_med=True, top_med=True, bottom_med=True)
            for key, i0, i1 in runs:
                if not key:
                    continue
                r0, r1 = start + i0, start + i1
                ws[f"B{r0}"] = key
                if r1 > r0:
                    _merge_bordered(ws, r0, 2, r1, 2, top_med=(r0 == start), bottom_med=(r1 == end))
            rr = end + 1

        # 5) 图例放回：数据未超模板图例位则在原位，超出则随数据下移，不丢图例
        if leg_snap:
            leg_max = max(r0 for (r0, _c) in leg_snap)
            shift = 0
            if rr > leg_start:
                shift = (rr + 1) - leg_start
                warnings.append(f"{sh} 数据 {data_rows} 行，图例已下移至第 {leg_start + shift} 行")
            for (r0, c0), (val, st) in leg_snap.items():
                nr = r0 + shift
                if nr > leg_max + shift:
                    continue
                cell = ws.cell(nr, c0)
                if not isinstance(cell, MergedCell):
                    cell.value = val
                try:
                    cell._style = copy(st)
                except Exception:
                    pass
            for rng in leg_merges:
                m = re.match(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", rng)
                if not m:
                    continue
                c1_, r1_ = m.group(1), int(m.group(2)) + shift
                c2_, r2_ = m.group(3), int(m.group(4)) + shift
                try:
                    if f"{c1_}{r1_}:{c2_}{r2_}" not in {str(x) for x in ws.merged_cells.ranges}:
                        ws.merge_cells(f"{c1_}{r1_}:{c2_}{r2_}")
                except Exception:
                    pass
        port_sheet_report[sh] = {"rows": data_rows, "blocks": len(groups_p)}
    report["sheets"]["端口表"] = port_sheet_report
    report["port_sheets"] = port_sheet_report

    # ------------------------------------------------------------ 布线表
    ws = wb["布线表"]
    cols_aa = [openpyxl.utils.get_column_letter(i) for i in range(1, 27)]  # A..Z
    cable_styles = _snapshot_styles(ws, 6, cols_aa)
    _unmerge_from_row(ws, 5)
    _clear_body(ws, 5, 26)
    ws["A2"] = f"{project_name}本期布线表"
    rr = 5
    for link in plan.links:
        _apply_style_map(ws, rr, cols_aa, cable_styles)
        # 模板第 6 行起部分列被源文件绑定了日期数字格式；布线表数据/公式列统一 General，
        # 否则 Excel/WPS/LibreOffice 打开会把距离、长度、合计等数值显示成 1900 年日期。
        for _col in cols_aa:
            ws[f"{_col}{rr}"].number_format = "General"
        ws[f"A{rr}"] = f"=SUBTOTAL(103,$B$4:B{rr})"
        ws[f"B{rr}"] = link.name
        ws[f"C{rr}"] = link.spec
        ws[f"D{rr}"] = link.qty
        ws[f"E{rr}"] = link.length_m if link.length_m is not None else f'=IF(Y{rr}="","",CEILING(Y{rr},5))'
        ws[f"F{rr}"] = f'=IF(OR(G{rr}="",I{rr}=""),"",IF(G{rr}=I{rr},"同机柜","上走线"))'
        # 设备不在引用表/无机架号时返回空串（不产生 #N/A 级联），由复核清单列为未定位链路
        ws[f"G{rr}"] = f'=IFERROR(_xlfn.XLOOKUP(H{rr},引用表!$B:$B,引用表!$G:$G),"")'
        ws[f"H{rr}"] = link.from_device
        ws[f"I{rr}"] = f'=IFERROR(_xlfn.XLOOKUP(J{rr},引用表!$B:$B,引用表!$G:$G),"")' 
        ws[f"J{rr}"] = link.to_device
        ws[f"K{rr}"] = "建设单位"
        ws[f"L{rr}"] = "施工单位"
        ws[f"M{rr}"] = link.remark[:500] if link.remark else ""
        ws[f"P{rr}"] = f'=IF($G{rr}="","",IFERROR(VALUE(LEFT($G{rr},FIND("-",$G{rr})-1)),""))'
        ws[f"Q{rr}"] = f'=IF($I{rr}="","",IFERROR(VALUE(LEFT($I{rr},FIND("-",$I{rr})-1)),""))'
        ws[f"R{rr}"] = f'=IF($G{rr}="","",IFERROR(VALUE(MID($G{rr},FIND("-",$G{rr})+1,9)),""))'
        ws[f"S{rr}"] = f'=IF($I{rr}="","",IFERROR(VALUE(MID($I{rr},FIND("-",$I{rr})+1,9)),""))'
        ws[f"T{rr}"] = f'=IF(OR($P{rr}="",$Q{rr}=""),"",ABS($P{rr}-$Q{rr}))'
        ws[f"U{rr}"] = f'=IF(OR($R{rr}="",$S{rr}=""),"",ABS($R{rr}-$S{rr}))'
        ws[f"V{rr}"] = f'=IF($U{rr}="","",IF($T{rr}=0,($U{rr}+1)*0.6,($R{rr}+$S{rr})*0.6))'
        ws[f"W{rr}"] = 8
        ws[f"X{rr}"] = f'=IF($T{rr}="","",$T{rr}*2.3)'
        ws[f"Y{rr}"] = f'=IF($V{rr}="","",$V{rr}+$W{rr}+$X{rr})'
        ws[f"Z{rr}"] = f'=IF($Y{rr}="","",IF($Y{rr}>55,"",CEILING($Y{rr},5)))'
        add_prov("布线表", rr, rr, [openpyxl.utils.get_column_letter(k) for k in range(1, 27)],
                 "link", f"{link.name} {link.from_device}->{link.to_device}", link.status, link.remark)
        rr += 1
    last_cable_row = max(rr - 1, 5)
    report["sheets"]["布线表"] = {"rows": rr - 5, "last_row": last_cable_row}

    # ------------------------------------------------------------ 耗材表（保留目录/公式，统一公式范围到新布线表）
    ws = wb["耗材表"]
    ws["A1"] = f"{project_name}本期耗材表"
    end_row = max(last_cable_row, 40)
    range_re = re.compile(r"布线表!\$?([A-Z]+)\$?\d+:\$?([A-Z]+)\$?\d+")

    def _fix_formula(val):
        if isinstance(val, str) and val.startswith("=") and "布线表!" in val:
            return range_re.sub(lambda m: f"布线表!${m.group(1)}$5:${m.group(2)}${end_row}", val)
        return val

    for row in ws.iter_rows(min_row=3):
        for c in row:
            if isinstance(c.value, str) and c.value.startswith("="):
                c.value = _fix_formula(c.value)
    # 手工追加耗材
    if plan.materials:
        mcols = ["A", "B", "C", "D", "E", "F"]
        mstyles = _snapshot_styles(ws, 148, mcols)
        rr = ws.max_row + 1
        for i, m in enumerate(plan.materials, 1):
            _apply_style_map(ws, rr, mcols, mstyles)
            ws[f"A{rr}"] = i
            ws[f"B{rr}"] = m.category
            ws[f"C{rr}"] = m.spec
            ws[f"D{rr}"] = m.unit
            ws[f"E{rr}"] = m.qty
            ws[f"F{rr}"] = m.remark[:300]
            add_prov("耗材表", rr, rr, list("ABCDEF"), "material", f"{m.category} {m.spec}",
                     "新增", m.remark)
            rr += 1
    report["sheets"]["耗材表"] = {"catalog_rows": 146, "appended_materials": len(plan.materials), "formula_end_row": end_row}

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    report["output"] = out_path.name
    report["output_path"] = str(out_path)
    report["plan_summary"] = {
        "project_name": project_name,
        "device_summaries": len(plan.devices),
        "rack_devices": len(plan.rack_devices),
        "rack_slots": len(plan.rack_slots),
        "ports": len(plan.ports),
        "links": len(plan.links),
        "materials": len(plan.materials),
        "racks": plan.rack_order,
    }
    return report
