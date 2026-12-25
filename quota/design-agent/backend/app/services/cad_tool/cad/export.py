"""导出引擎：打开原模板、清空示例数据区、仅写值，不重建表样。

版式保真原则：
  - 只写值，不重建表头：表头行及以上的合并区、列宽、表头文字严格保真
  - 端口表数据区按「一行一个端口」重排：端口行数 = 实际端口数，**不保留无端口号的空行**
  - 槽位/板卡列按连续段重新合并：板卡名中的数量 = 该板卡实际覆盖的端口行数
  - 备注列留空备用（不写「上联 / 预留 / 空端口」等状态词）
"""
from __future__ import annotations

import re
import shutil
from copy import copy
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import column_index_from_string, get_column_letter

from .models import RunResult
from .parsers.structure import Block, _scan_port_blocks, parse_structure

# 材料未提供信息的落表标记（与 config.UNKNOWN 保持一致；export 不反向依赖 config 以免循环引用）
UNKNOWN = "待确认"

PORT_FIELD_ORDER = [
    "槽位",
    "板卡名称",
    "端口号",
    "端口模块类型",
    "连接方式",
    "对端设备",
    "对端设备位置",
    "对端设备型号",
    "对端设备端口号",
    "对端端口",
    "备注",
]

BLOCK_GAP = 2  # 块间空行（模板版式），不属于数据行


def _norm(v) -> str:
    return "" if v is None else re.sub(r"\s+", "", str(v))


def _port_cell_values(port) -> dict[str, str]:
    """端口 → 各列写入值。槽位/板卡由合并函数统一写；备注恒留空。

    端口模块类型列（v3.0）：
        光口已实配模块 → 「10GE单模 / 25GE多模 / 100GE单模」
        光口未实配模块 → 「空」（端口仍然存在，仍然占一行）
        电口          → 「电口」（固化，无需模块）
        功能口        → 「Console / MGMT / COMBO」

    对端设备列（S3 口径，2026-12-18）：
        业务端口（光口/电口）未接线（peer_name 为空）→ 写「预留」
        功能口（Console / MGMT / COMBO）不写对端设备列
    """
    if port.module:
        module_type = port.module
    elif port.port_type == "电口":
        module_type = "电口"
    elif not port.speed:
        module_type = "Console" if port.role == "console" else ("MGMT" if port.role == "mgmt" else "")
    else:
        module_type = "空"
    peer_name = port.peer_name
    if not peer_name and port.role == "business":
        peer_name = "预留"
    return {
        "槽位": port.slot,
        "板卡名称": port.card,
        "端口号": port.display_no,
        "端口模块类型": module_type,
        "连接方式": "直连" if port.peer_name else "",
        "对端设备": peer_name,
        "对端设备位置": port.peer_location,
        "对端设备型号": port.peer_model,
        "对端设备端口号": port.peer_port,
        "对端端口": port.peer_port,
        "备注": "",  # 留空备用
    }


# ---------------------------------------------------------------- 行样式


def _capture_row(ws, row: int, max_col: int) -> dict:
    cells = []
    for c in range(1, max_col + 1):
        cell = ws.cell(row, c)
        cells.append(
            (
                copy(cell.font),
                copy(cell.border),
                copy(cell.fill),
                copy(cell.alignment),
                cell.number_format,
                copy(cell.protection),
            )
        )
    return {"cells": cells, "height": ws.row_dimensions[row].height}


def _apply_row(ws, row: int, layout: dict) -> None:
    for c, (font, border, fill, align, numfmt, prot) in enumerate(layout["cells"], start=1):
        cell = ws.cell(row, c)
        cell.font = font
        cell.border = border
        cell.fill = fill
        cell.alignment = align
        cell.number_format = numfmt
        cell.protection = prot
    ws.row_dimensions[row].height = layout["height"]


def _clone_row_style(ws, src: int, dst: int, max_col: int) -> None:
    """把 src 行的字体/边框/对齐/填充/行高复制到 dst 行。"""
    _apply_row(ws, dst, _capture_row(ws, src, max_col))


# ---------------------------------------------------------------- 块布局


def _layout_from_block(ws, block: Block, max_col: int) -> dict:
    return {
        "columns": dict(block.columns),
        "info_columns": {},
        "info": _capture_row(ws, block.info_row, max_col),
        "header": _capture_row(ws, block.header_row, max_col),
        "data": _capture_row(ws, block.data_start, max_col),
        "header_texts": {c: ws.cell(block.header_row, c).value for c in range(1, max_col + 1)},
    }


def _layout_from_default(ws, max_col: int) -> dict:
    """默认模板：第 1 行是标签行（设备名称/设备型号/安装机架），第 2 行表头，第 3 行起数据。"""
    header_row = 2
    for r in range(1, min(ws.max_row, 6) + 1):
        if any(_norm(ws.cell(r, c).value) == "槽位" for c in range(1, max_col + 1)):
            header_row = r
            break
    columns: dict[str, str] = {}
    for c in range(1, max_col + 1):
        v = ws.cell(header_row, c).value
        if v is not None:
            columns[_norm(v)] = get_column_letter(c)
    info_columns: dict[str, str] = {}
    for c in range(1, max_col + 1):
        v = ws.cell(header_row - 1, c).value
        if v is not None and _norm(v) in ("设备名称", "设备型号", "安装机架"):
            info_columns[_norm(v)] = get_column_letter(c)
    return {
        "columns": columns,
        "info_columns": info_columns,
        "info": _capture_row(ws, header_row - 1, max_col),
        "header": _capture_row(ws, header_row, max_col),
        "data": _capture_row(ws, header_row + 1, max_col),
        "header_texts": {c: ws.cell(header_row, c).value for c in range(1, max_col + 1)},
        "info_texts": {c: ws.cell(header_row - 1, c).value for c in range(1, max_col + 1)},
    }


def _write_info(ws, row: int, layout: dict, inst_name: str, device) -> None:
    cols = layout.get("info_columns") or {}
    mapping = {
        "设备名称": inst_name,
        "设备型号": getattr(device, "model", "") or "",
        "安装机架": getattr(device, "cabinet", "") or "",
    }
    written = False
    for field, value in mapping.items():
        col = cols.get(field)
        if not col or not value:
            continue
        cell = ws[f"{col}{row}"]
        if not isinstance(cell, MergedCell):
            cell.value = value
            written = True
    if not written:
        # 真表信息行没有标签列：取块内最左列写设备名
        cols_all = layout["columns"]
        if not cols_all:
            return
        left = min(cols_all.values(), key=column_index_from_string)
        cell = ws[f"{left}{row}"]
        if not isinstance(cell, MergedCell):
            cell.value = inst_name


def _write_port_row(ws, row: int, columns: dict[str, str], port) -> None:
    values = _port_cell_values(port)
    for field, col in columns.items():
        if field in ("槽位", "板卡名称"):
            continue  # 由 _merge_slot_card 统一写并合并
        v = values.get(field, "")
        if v in (None, ""):
            continue
        cell = ws[f"{col}{row}"]
        if not isinstance(cell, MergedCell):
            cell.value = v


def _merge_slot_card(ws, columns: dict[str, str], ports: list, start: int) -> None:
    """槽位/板卡列按连续段合并，保证「板卡名数量 = 该段端口行数」。

    板卡列按 (槽位, 板卡名) 分组：同型号多块业务板（如防火墙 2×NSQM1TG8A）
    即使板卡名相同，也按槽位断开，各段独立写板卡名并独立合并。
    """
    keys = {
        "槽位": lambda p: (p.slot,),
        "板卡名称": lambda p: (p.slot, p.card),
    }
    for field, keyfn in keys.items():
        col = columns.get(field)
        if not col:
            continue
        i = 0
        while i < len(ports):
            j = i
            while j + 1 < len(ports) and keyfn(ports[j + 1]) == keyfn(ports[i]):
                j += 1
            cell = ws[f"{col}{start + i}"]
            if not isinstance(cell, MergedCell):
                value = ports[i].slot if field == "槽位" else ports[i].card
                cell.value = value
            if j > i:
                ws.merge_cells(f"{col}{start + i}:{col}{start + j}")
            i = j + 1


def _draw_blocks(ws, layouts: list[dict], items: list, devices: list,
                 start_row: int = 3, first_in_place: bool = False,
                 extra_info_texts: bool = False) -> int:
    """按实际端口逐块重绘端口表数据区，返回写入端口行数。"""
    meta = {d.name: d for d in devices}
    row = start_row
    written = 0
    for idx, (inst_name, ports) in enumerate(items):
        lay = layouts[min(idx, len(layouts) - 1)]
        device = meta.get(inst_name)
        if idx == 0 and first_in_place:
            _write_info(ws, 1, lay, inst_name, device)
        else:
            _apply_row(ws, row, lay["info"])
            if extra_info_texts:
                for c, v in lay.get("info_texts", {}).items():
                    if v is not None:
                        ws.cell(row, c).value = v
            _write_info(ws, row, lay, inst_name, device)
            row += 1
            _apply_row(ws, row, lay["header"])
            for c, v in lay["header_texts"].items():
                if v is not None:
                    ws.cell(row, c).value = v
            row += 1
        first = row
        for port in ports:
            _apply_row(ws, row, lay["data"])
            _write_port_row(ws, row, lay["columns"], port)
            row += 1
        _merge_slot_card(ws, lay["columns"], ports, first)
        written += len(ports)
        if idx < len(items) - 1:
            row += BLOCK_GAP
    return written


def _clear_rows(ws, start: int, end: int, columns: list[str]) -> None:
    """只清值不清样式；合并区域内的非左上角单元格跳过。"""
    for r in range(start, end + 1):
        for col in columns:
            cell = ws[f"{col}{r}"]
            if isinstance(cell, MergedCell):
                continue
            cell.value = None


def _load_default_workbook(path: str | Path | None):
    if not path:
        return None
    p = Path(path)
    if not p.exists():
        return None
    return openpyxl.load_workbook(p, data_only=True)


# ---------------------------------------------------------------- 端口表


def _rebuild_port_sheet(ws, blocks: list[Block], items: list, result: RunResult,
                        sheet_name: str, report_issues: list) -> int:
    """清空数据区并按实际端口重排：不留空行、不丢设备、块数按设备数收敛。"""
    max_col = max(ws.max_column, 10)
    layouts = [_layout_from_block(ws, b, max_col) for b in blocks]

    if len(blocks) > len(items):
        report_issues.append(
            {
                "level": "info",
                "code": "PORT_BLOCK_TRIMMED",
                "message": f"{sheet_name}：模板有 {len(blocks)} 个设备块，实际 {len(items)} 台设备，"
                           f"多余块已不输出（不再留下无端口号的空块）",
            }
        )

    # 取消数据区（第 3 行起）的合并，随后整段删除，按实际端口重绘
    for m in list(ws.merged_cells.ranges):
        if m.min_row >= 3:
            ws.unmerge_cells(str(m))
    if ws.max_row >= 3:
        ws.delete_rows(3, ws.max_row - 2)

    return _draw_blocks(ws, layouts, items, result.devices, start_row=3, first_in_place=True)


def _check_port_layout(ws, sheet_name: str, report_issues: list) -> None:
    """端口表三条硬校验（对应 v2.9 口径）：

    1. 一行一个端口：数据区内不允许出现「无端口号」的行
    2. 板卡列与端口号列对应：板卡名中的数量 = 该板卡覆盖的端口行数
    3. 备注列留空备用
    """
    for b in _scan_port_blocks(ws):
        col_port = b.columns.get("端口号")
        col_card = b.columns.get("板卡名称")
        col_note = b.columns.get("备注")
        col_mod = b.columns.get("端口模块类型")
        if not col_port:
            continue
        rows = list(range(b.data_start, b.data_end + 1))

        def _is_functional(r: int) -> bool:
            """功能口（Console / MGMT / COMBO）固化电口，真表 C 列本就留空，不算缺端口号。"""
            if not col_mod:
                return False
            return str(ws[f"{col_mod}{r}"].value or "").strip().upper() in ("CONSOLE", "MGMT", "COMBO")

        missing = [
            r
            for r in rows
            if ws[f"{col_port}{r}"].value in (None, "") and not _is_functional(r)
        ]
        if missing:
            report_issues.append(
                {
                    "level": "blocking",
                    "code": "PORT_ROW_WITHOUT_NUMBER",
                    "message": f"{sheet_name} 第 {missing[:5]} 行没有端口号，"
                               f"违反「一行一个端口」（共 {len(missing)} 行）",
                }
            )

        if col_note:
            dirty = [r for r in rows if ws[f"{col_note}{r}"].value not in (None, "")]
            if dirty:
                report_issues.append(
                    {
                        "level": "warning",
                        "code": "NOTE_COLUMN_NOT_EMPTY",
                        "message": f"{sheet_name} 备注列第 {dirty[:5]} 行被写入内容，应留空备用",
                    }
                )

        if not col_card:
            continue
        # 合并单元格只有左上角有值，向下填充后按连续段比对
        filled: list[str] = []
        last = ""
        for r in rows:
            v = ws[f"{col_card}{r}"].value
            if v not in (None, ""):
                last = str(v)
            filled.append(last)
        i = 0
        while i < len(filled):
            j = i
            while j + 1 < len(filled) and filled[j + 1] == filled[i]:
                j += 1
            count = j - i + 1
            label = filled[i]
            m = re.match(r"(\d+)\s*\*", label)
            if m and int(m.group(1)) != count:
                report_issues.append(
                    {
                        "level": "warning",
                        "code": "CARD_COUNT_MISMATCH",
                        "message": f"{sheet_name} 第 {b.data_start + i}-{b.data_start + j} 行板卡名「{label}」"
                                   f"写明 {m.group(1)} 口，实际 {count} 行，板卡列与端口号列不对应",
                    }
                )
            i = j + 1


def _create_sheet_from_default(wb, default_wb, result: RunResult, type_name: str,
                               sheet_name: str, items: list, report_issues: list) -> int:
    """设计表缺该端口表 Sheet 时，按默认模板新建并按实际端口绘制。"""
    match = result.template_matches.get(type_name) or {}
    tpl_name = match.get("template_name", "")
    if default_wb is None or not tpl_name or tpl_name not in default_wb.sheetnames:
        report_issues.append(
            {
                "level": "warning",
                "code": "SHEET_MISSING",
                "message": f"模板缺少 Sheet：{sheet_name}，且未找到可用的默认模板（{tpl_name or '无匹配'}）",
            }
        )
        return 0

    src = default_wb[tpl_name]
    ws = wb.create_sheet(sheet_name)
    for k, v in src.column_dimensions.items():
        if getattr(v, "width", None):
            ws.column_dimensions[k].width = v.width

    max_col = max(src.max_column, 10)
    lay = _layout_from_default(src, max_col)
    # 第 1 行标签行 + 第 2 行表头行先落位
    _apply_row(ws, 1, lay["info"])
    _apply_row(ws, 2, lay["header"])
    for c in range(1, max_col + 1):
        for r in (1, 2):
            v = src.cell(r, c).value
            if v is not None:
                ws.cell(r, c).value = v
    total = _draw_blocks(ws, [lay], items, result.devices, start_row=3,
                         first_in_place=True, extra_info_texts=True)
    report_issues.append(
        {
            "level": "info",
            "code": "SHEET_CREATED",
            "message": f"设计表无 {sheet_name}，已按默认模板「{tpl_name}」新建（{len(items)} 块 / {total} 行）",
        }
    )
    return total


# ---------------------------------------------------------------- 主流程


def _sync_inventory(wb, src_path: str | Path) -> list[dict]:
    """设备清单以「本次输入」为准：逐格写值，不重建表样，只改有差异的格。

    背景：导出以版式模板（完整设计表）为底模，若本次输入清单与模板清单不同
    （如存储交换机 4 台 → 2 台），不覆盖会让输出表内部自相矛盾。
    规则：
      - 纯值格：直接同步
      - 公式格（如功耗预估 `=665*3`）：仅当形如「单台值*数量」且数量 == 该行旧总数时，
        按新总数重算公式（保持公式性质）；否则保留原值并记录 skipped 供人工核对
      - 跳过合并区非左上角格（MergedCell 不可赋值）
    """
    src = Path(src_path)
    if not src.exists():
        return []
    src_wb = openpyxl.load_workbook(src, data_only=True)
    if "设备清单" not in src_wb.sheetnames or "设备清单" not in wb.sheetnames:
        return []
    sws, tws = src_wb["设备清单"], wb["设备清单"]
    qty_col = 7  # G 列「总数」
    changes: list[dict] = []
    for r in range(1, min(sws.max_row, tws.max_row) + 1):
        old_total = tws.cell(r, qty_col).value
        new_total = sws.cell(r, qty_col).value
        for c in range(1, min(sws.max_column, tws.max_column) + 1):
            cell = tws.cell(r, c)
            if isinstance(cell, MergedCell):
                continue
            sv = sws.cell(r, c).value
            cur = cell.value
            rec = {
                "cell": f"{get_column_letter(c)}{r}",
                "header": _norm(tws.cell(1, c).value),
                "before": cur,
                "after": sv,
            }
            if isinstance(cur, str) and cur.startswith("="):
                m = re.fullmatch(r"=\s*([\d.]+)\s*\*\s*(\d+)\s*", cur)
                if m and isinstance(new_total, int) and int(m.group(2)) == int(old_total or -1):
                    rec["after"] = f"={m.group(1)}*{new_total}"
                    if rec["after"] != cur:  # 总数变了才重算，等值不算差异
                        rec["note"] = "公式按新总数重算"
                        cell.value = rec["after"]
                        changes.append(rec)
                    continue
                if cur == sv:
                    continue
                rec["note"] = "模板为公式且无法按新总数重算，保留原值，须人工核对"
                changes.append(rec)
                continue
            if cur == sv:
                continue
            cell.value = sv
            changes.append(rec)
    return changes


def export(
    result: RunResult,
    template: str | Path,
    out_path: str | Path,
    project_room: str = "",
    default_template: str | Path | None = None,
    inventory_source: str | Path | None = None,
) -> dict:
    template = Path(template)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    copy_note = ""
    try:
        shutil.copyfile(template, out_path)
    except PermissionError:
        # 目标文件被 Excel 等程序占用：另存为带时间戳的同名文件，不中断生成
        from datetime import datetime

        stamp = datetime.now().strftime("%H%M%S")
        out_path = out_path.with_name(f"{out_path.stem}_{stamp}{out_path.suffix}")
        shutil.copyfile(template, out_path)
        copy_note = f"原文件被占用，已另存为 {out_path.name}"

    before = parse_structure(template)
    before_map = {s["name"]: s for s in before["sheets"]}
    default_wb = _load_default_workbook(default_template)

    wb = openpyxl.load_workbook(out_path, data_only=False)
    written: dict[str, int] = {}
    report_issues: list[dict] = []

    # ---------- 设备清单：以本次输入为准（只改差异格，不重建表样）----------
    inventory_sync = _sync_inventory(wb, inventory_source) if inventory_source else []

    # ---------- 端口表（按设备类型分 Sheet，同名不同编号纵向分块）----------
    by_type: dict[str, list[tuple[str, list]]] = {}
    for inst_name, ports in result.port_tables.items():
        type_name = inst_name.rsplit("-", 1)[0]
        by_type.setdefault(type_name, []).append((inst_name, ports))

    for type_name, items in sorted(by_type.items()):
        items.sort(key=lambda kv: kv[0])
        sheet_name = f"{type_name}端口表"
        if sheet_name not in wb.sheetnames:
            written[sheet_name] = _create_sheet_from_default(
                wb, default_wb, result, type_name, sheet_name, items, report_issues
            )
            continue
        ws = wb[sheet_name]
        blocks = _scan_port_blocks(ws)
        if not blocks:
            report_issues.append({"level": "warning", "code": "BLOCK_MISSING", "message": f"{sheet_name} 未识别到设备块"})
            continue
        written[sheet_name] = _rebuild_port_sheet(ws, blocks, items, result, sheet_name, report_issues)
        _check_port_layout(ws, sheet_name, report_issues)

    # ---------- 布线表 ----------
    cabling = next((s for s in before["sheets"] if s["kind"] == "cabling"), None)
    if cabling:
        ws = wb[cabling["name"]]
        start = 3
        _clear_rows(ws, start, ws.max_row, list("ABCDEFGHIJKLMNO"))
        for i, c in enumerate(result.cables):
            r = start + i
            ws[f"A{r}"].value = c.seq
            ws[f"B{r}"].value = c.cable_name
            ws[f"C{r}"].value = c.spec
            ws[f"D{r}"].value = c.length_m if c.length_m is not None else UNKNOWN
            ws[f"E{r}"].value = c.qty
            ws[f"F{r}"].value = c.from_room
            ws[f"G{r}"].value = c.from_cabinet
            ws[f"H{r}"].value = c.from_device
            ws[f"I{r}"].value = c.to_room
            ws[f"J{r}"].value = c.to_cabinet
            ws[f"K{r}"].value = c.to_device
            ws[f"L{r}"].value = c.supplier
            ws[f"M{r}"].value = c.builder
            ws[f"N{r}"].value = c.route
            ws[f"O{r}"].value = c.note
        written[cabling["name"]] = len(result.cables)

    # ---------- 材料表 ----------
    material = next((s for s in before["sheets"] if s["kind"] == "material"), None)
    if material:
        ws = wb[material["name"]]
        start = 3
        _clear_rows(ws, start, ws.max_row, list("ABCDEF"))
        for i, m in enumerate(result.materials):
            r = start + i
            ws[f"A{r}"].value = m.seq
            ws[f"B{r}"].value = m.kind
            ws[f"C{r}"].value = m.spec
            ws[f"D{r}"].value = m.unit
            ws[f"E{r}"].value = m.qty
            ws[f"F{r}"].value = m.note
        written[material["name"]] = len(result.materials)

    wb.save(out_path)

    # ---------- 版式保真断言（分层）----------
    # 非端口表 Sheet：合并区/列宽/表头/状态全等
    # 端口表 Sheet：标题行与表头行（第 1–2 行）的合并区、列宽、表头文字全等；
    #               数据区按实际端口重排，合并区变化只作提示不判失败
    after = parse_structure(out_path)
    after_map = {s["name"]: s for s in after["sheets"]}
    fidelity: list[dict] = []
    data_area_notes: list[dict] = []
    for name, b in before_map.items():
        a = after_map.get(name)
        if not a:
            fidelity.append({"sheet": name, "check": "exists", "ok": False})
            continue
        for field in ("merges", "col_widths", "state"):
            if field == "merges" and b["kind"] == "port_table":
                top_a = _top_merges(a[field], 2)
                top_b = _top_merges(b[field], 2)
                fidelity.append({"sheet": name, "check": "merges(header)", "ok": top_a == top_b})
                if sorted(a[field]) != sorted(b[field]):
                    data_area_notes.append(
                        {"sheet": name, "check": "merges(data)", "before": len(b[field]), "after": len(a[field])}
                    )
                continue
            ok = sorted(a[field]) == sorted(b[field]) if field == "merges" else a[field] == b[field]
            fidelity.append({"sheet": name, "check": field, "ok": ok})
        hdr_ok = a["headers"] == b["headers"]
        fidelity.append({"sheet": name, "check": "headers", "ok": hdr_ok})

    failed = [f for f in fidelity if not f["ok"]]
    return {
        "output": str(out_path),
        "note": copy_note,
        "written": written,
        "fidelity_checks": len(fidelity),
        "fidelity_failed": failed,
        "fidelity_ok": not failed,
        "data_area_changes": data_area_notes,
        "inventory_sync": inventory_sync,
        "issues": report_issues,
        "stats": result.stats,
    }


def _top_merges(ranges: list[str], max_row: int) -> list[str]:
    """只取起始行 ≤ max_row 的合并区（标题行/表头行），用于端口表的结构保真比对。"""
    out = []
    for r in ranges:
        m = re.match(r"([A-Z]+)(\d+):", r)
        if m and int(m.group(2)) <= max_row:
            out.append(r)
    return sorted(out)
