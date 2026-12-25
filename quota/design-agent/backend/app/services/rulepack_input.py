# -*- coding: utf-8 -*-
"""规则内核输入表识别与抽取：兼容迁移包自带输入格式
（`运行demo.xlsx`：设备清单 / 机架正视 / 组网描述；`完整设计表.xlsx` 同结构）。

抽取为 design-agent 标准事实：
- device        设备类型汇总（12 类，型号/厂家/数量/配置要求；设备清单只列类型，不逐台展开）
- rack_device   机柜设备（逐台实例，带真实机柜号 / 厂家型号 / 高度）
- rack_slot     机位（读「机架正视」真实 U 位与跨 U 高度，不推算）
- topology_text 组网文字描述（sheet「组网描述 / 组网说明 / 组网」）
- rulepack_meta 标记「设备清单按类型列示」
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import openpyxl

from .facts import FactDraft
from .rule_engine import _install_cad, normalize_rack

_NAME_RE = re.compile(r"^([\u4e00-\u9fa5A-Za-z（）()]+?)\s*[-－]\s*(\d+)$")


def looks_like_rulepack_input(path: Path) -> bool:
    """判断是否为规则内核的输入表格式（区别于 design-agent 自己的设计图纸模板）。"""
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception:
        return False
    names = wb.sheetnames
    try:
        if "设备清单" not in names:
            return False
        ws = wb["设备清单"]
        header = []
        for row in ws.iter_rows(min_row=1, max_row=2, max_col=16, values_only=True):
            header.extend("" if v is None else str(v) for v in row)
        head = " ".join(header)
        if "采购方式" in head and "设备名称" in head and "总数" in head:
            return True
        if ("机架正视" in names or "机架正视 " in names) and "材料表" in names and "总数量" not in head:
            return True
    finally:
        wb.close()
    return False


def _u_from_ruler(ws, row: int, name_col: int) -> int | None:
    """从机架正视某行的 U 标尺（设备名左右相邻列，如 '45U'）取 U；取不到按模板 47U 起算。"""
    for c in (name_col - 1, name_col + 1):
        if c < 1:
            continue
        v = ws.cell(row, c).value
        if isinstance(v, str):
            m = re.fullmatch(r"\s*(\d{1,2})\s*U\s*", v.strip(), re.I)
            if m:
                return int(m.group(1))
    return None


def _parse_rack_front(path: Path, known: set[str]):
    """解析「机架正视」：返回 {device_instance: (rack, start_u, height_u)}，按真实单元格与合并区还原。"""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["机架正视 "] if "机架正视 " in wb.sheetnames else wb["机架正视"]
    span: dict[tuple[int, int], int] = {}
    covered: set[tuple[int, int]] = set()
    for rng in ws.merged_cells.ranges:
        span[(rng.min_row, rng.min_col)] = rng.max_row - rng.min_row + 1
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                if (r, c) != (rng.min_row, rng.min_col):
                    covered.add((r, c))
    rack_cols: list[tuple[int, str]] = []
    for c in range(1, ws.max_column + 1):
        v = ws.cell(2, c).value
        if isinstance(v, str) and re.fullmatch(r"\d{1,2}-\d{1,2}", v.strip()):
            rack_cols.append((c, normalize_rack(v)))
    out: dict[str, tuple[str, int, int]] = {}
    for name_col, rack in rack_cols:
        for r in range(3, ws.max_row + 1):
            if (r, name_col) in covered:
                continue
            v = ws.cell(r, name_col).value
            if not isinstance(v, str) or not v.strip():
                continue
            first = v.replace("\r", "\n").split("\n")[0].strip()
            m = _NAME_RE.match(first)
            if not m:
                continue  # 资产编号行（GD-QY-...EC 等）不是设备
            dev = f"{m.group(1).strip()}-{m.group(2)}"
            if dev not in known:
                hit = next((k for k in known if k.replace(" ", "") == dev.replace(" ", "")), None)
                dev = hit or dev
            u_top = _u_from_ruler(ws, r, name_col)
            if u_top is None:
                u_top = 50 - r  # 模板第 3 行 = 47U，向下递减
            h = span.get((r, name_col), 1)
            h = max(1, min(int(h), 47))
            out[dev] = (rack, int(u_top), h)
    wb.close()
    return out


def extract_rulepack_input_facts(path: Path) -> list[FactDraft]:
    """用规则内核解析器读设备清单 + 机架正视，转成标准事实。"""
    _install_cad()
    from cad.parsers.devices import parse_device_list

    path = Path(path)
    types = parse_device_list(path)
    facts: list[FactDraft] = []

    facts.append(FactDraft(
        category="rulepack_meta", name="规则内核输入表",
        value=json.dumps({"device_listing": "type_level"}, ensure_ascii=False),
        evidence="rulepack:meta", confidence=0.95,
    ))

    # 0) 组网文字描述
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        topo_sheet = next((n for n in wb.sheetnames if "组网" in n), None)
        if topo_sheet:
            ws = wb[topo_sheet]
            lines = []
            for row in ws.iter_rows(values_only=True):
                for v in row:
                    if v not in (None, ""):
                        lines.append(str(v).strip())
                        break
            text = chr(10).join([x for x in lines if x])
            if text:
                facts.append(FactDraft(
                    category="topology_text", name=f"组网描述({topo_sheet})"[:120],
                    value=json.dumps({"text": text, "sheet": topo_sheet}, ensure_ascii=False)[:8000],
                    evidence=f"rulepack:{topo_sheet}", confidence=0.95,
                ))
    except Exception:
        pass

    # 1) 设备类型汇总（型号/厂家/数量/配置要求）
    type_meta: dict[str, tuple[str, str]] = {}
    for t in types:
        type_meta[t.name] = (t.vendor, t.model)
        val = {
            "设备名称": t.name, "厂家": t.vendor, "型号": t.model, "单位": t.unit or "台",
            "总数量": t.qty, "配置要求": t.config_text,
        }
        facts.append(FactDraft(
            category="device", name=t.name[:120],
            value=json.dumps(val, ensure_ascii=False)[:4000],
            evidence=f"rulepack:设备清单:{t.name}", confidence=0.95,
        ))

    # 2) 机柜设备 + 真实机位（Q 位/高度来自「机架正视」原表，不推算）
    instances: list[tuple[str, str]] = []
    for t in types:
        for i in range(1, int(t.qty or 0) + 1):
            instances.append((f"{t.name}-{i}", t.name))
    known = {n for n, _ in instances}
    placement = _parse_rack_front(path, known)
    for dev, tname in instances:
        if dev not in placement:
            continue  # 输入机架正视未布置 → 不进引用表/正视图，规则链路按未定位处理
        rack, u_top, h = placement[dev]
        vendor, model = type_meta.get(tname, ("", ""))
        spec = f"{vendor} {model}".strip()
        facts.append(FactDraft(
            category="rack_device", name=dev[:120],
            value=json.dumps({"机柜编号": rack, "设备": dev, "厂家型号": spec, "数量": 1, "单位": "台",
                              "单台高度": f"{h}U"}, ensure_ascii=False),
            evidence=f"rulepack:机架正视:{rack}!U{u_top}", confidence=0.92,
        ))
        facts.append(FactDraft(
            category="rack_slot", name=dev[:120],
            value=json.dumps({"rack": rack, "device": dev, "start_u": u_top, "height_u": h},
                             ensure_ascii=False),
            evidence=f"rulepack:机架正视:{rack}!U{u_top}", confidence=0.92,
        ))
    return facts
