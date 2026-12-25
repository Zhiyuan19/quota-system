# -*- coding: utf-8 -*-
"""参考设计图纸（xlsx）→ 项目事实模型 的结构化抽取（基于 template_manifest.yaml 的角色）。"""
import json
import re
from pathlib import Path

import yaml

from .facts import FactDraft

NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _s(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).replace("\n", " ").strip()


def _num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    m = NUMBER_RE.search(str(v))
    return float(m.group()) if m else None


def load_manifest(manifest_path: Path) -> dict:
    with open(manifest_path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def looks_like_design_drawing(path: Path, manifest_path: Path) -> bool:
    """根据 sheet 名与 manifest 角色判断是否为设计图纸工作簿。"""
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        names = set(wb.sheetnames)
        wb.close()
    except Exception:
        return False
    manifest = load_manifest(manifest_path)
    role_names = {s["name"] for s in manifest.get("sheets", [])}
    hit = names & role_names
    # 至少命中 4 张典型设计图纸表
    return len(hit) >= 4


def _col_map(entry: dict) -> dict[str, str]:
    """把 manifest columns 的 label 转成 {关键字: 列字母} 的简单列定位器。"""
    cols = entry.get("columns") or []
    return {c["label"]: c["col"] for c in cols}


def _find_col(cols: dict[str, str], *keywords: str) -> str | None:
    for kw in keywords:
        for label, col in cols.items():
            if kw in label:
                return col
    return None


def _row_values(ws, row: int, cols: dict[str, str]) -> dict[str, str]:
    out = {}
    for label, col in cols.items():
        v = _s(ws[f"{col}{row}"].value)
        if v:
            out[label] = v
    return out


def _get_cells(ws, row: int, mapping: dict[str, str | None]) -> dict[str, str]:
    out = {}
    for key, col in mapping.items():
        if not col:
            continue
        v = _s(ws[f"{col}{row}"].value)
        if v:
            out[key] = v
    return out


def extract_drawing_facts(path: Path, manifest_path: Path) -> list[FactDraft]:
    import openpyxl
    from openpyxl.utils import get_column_letter

    manifest = load_manifest(manifest_path)
    roles = {s["role"]: s for s in manifest.get("sheets", [])}
    wb = openpyxl.load_workbook(path, data_only=True)
    sheet_names = set(wb.sheetnames)
    facts: list[FactDraft] = []

    def use(role: str):
        meta = roles.get(role)
        if not meta or meta["name"] not in sheet_names:
            return None, None
        return wb[meta["name"]], meta

    # 图纸元信息
    title_candidates = []
    for role in ("power_list", "rack_elevation", "cabling", "material"):
        ws, meta = use(role)
        if ws is None:
            continue
        for coord in ("A1", "A2"):
            v = _s(ws[coord].value)
            if v and ("机房" in v or "表" in v):
                title_candidates.append(v)
    facts.append(FactDraft(
        category="drawing_meta", name="图纸结构",
        value=json.dumps({"sheets": wb.sheetnames, "title_candidates": sorted(set(title_candidates))}, ensure_ascii=False),
        evidence="workbook", confidence=0.9,
    ))

    # 1) 设备规格
    ws, meta = use("device_spec")
    if ws is not None:
        cols = _col_map(meta)
        m = {
            "设备名称": _find_col(cols, "设备名称"),
            "型号": _find_col(cols, "型号"),
            "数量": _find_col(cols, "数量"),
            "功耗W": _find_col(cols, "实配运行功耗", "功耗"),
            "高度U": _find_col(cols, "大小(U)", "设备大小"),
            "供电类型": _find_col(cols, "供电类型"),
        }
        for r in range(meta["body_start_row"], ws.max_row + 1):
            vals = _get_cells(ws, r, m)
            if vals.get("设备名称") and (vals.get("型号") or vals.get("数量")):
                facts.append(FactDraft(
                    category="device_spec", name=f"{vals.get('设备名称')} {vals.get('型号', '')}".strip(),
                    value=json.dumps(vals, ensure_ascii=False),
                    evidence=f"sheet:{ws.title}!r{r}", confidence=0.9,
                ))

    # 2) 设备清单（按设备汇总）
    ws, meta = use("device_list")
    if ws is not None:
        cols = _col_map(meta)
        m = {
            "设备名称": _find_col(cols, "设备名称"),
            "厂家": _find_col(cols, "厂家"),
            "型号": _find_col(cols, "型号"),
            "总数量": _find_col(cols, "总数量"),
            "单位": _find_col(cols, "单位"),
            "配置要求": _find_col(cols, "配置要求"),
        }
        for r in range(meta["body_start_row"], ws.max_row + 1):
            vals = _get_cells(ws, r, m)
            if vals.get("设备名称"):
                if vals.get("配置要求") and len(vals["配置要求"]) > 200:
                    vals["配置要求"] = vals["配置要求"][:200] + "…"
                facts.append(FactDraft(
                    category="device", name=f"{vals.get('设备名称')} {vals.get('型号', '')}".strip(),
                    value=json.dumps(vals, ensure_ascii=False),
                    evidence=f"sheet:{ws.title}!r{r}", confidence=0.9,
                ))

    # 3) 功耗表（按机柜的设备清单，机柜列合并需向下填充）
    ws, meta = use("power_list")
    if ws is not None:
        cols = _col_map(meta)
        rack_col = _find_col(cols, "机柜编号")
        m = {
            "设备": _find_col(cols, "设备", "设备名称"),
            "厂家型号": _find_col(cols, "厂家型号", "型号"),
            "数量": _find_col(cols, "数量"),
            "单台高度": _find_col(cols, "单台高度", "高度"),
        }
        last_rack = ""
        for r in range(meta["body_start_row"], ws.max_row + 1):
            rack = _s(ws[f"{rack_col}{r}"].value) if rack_col else ""
            if rack:
                last_rack = rack
            vals = _get_cells(ws, r, m)
            if vals.get("设备"):
                vals["机柜编号"] = last_rack
                facts.append(FactDraft(
                    category="rack_device", name=f"{last_rack} {vals.get('设备')}".strip(),
                    value=json.dumps(vals, ensure_ascii=False),
                    evidence=f"sheet:{ws.title}!r{r}", confidence=0.85,
                ))

    # 4) 引用表（机架号合并需向下填充）
    ws, meta = use("device_index")
    if ws is not None:
        cols = _col_map(meta)
        rack_col = _find_col(cols, "机架号")
        m = {
            "设备名称": _find_col(cols, "设备名称"),
            "厂家": _find_col(cols, "厂家"),
            "设备型号": _find_col(cols, "设备型号"),
        }
        last_rack = ""
        for r in range(meta["body_start_row"], ws.max_row + 1):
            rack = _s(ws[f"{rack_col}{r}"].value) if rack_col else ""
            if rack:
                last_rack = rack
            vals = _get_cells(ws, r, m)
            if vals.get("设备名称"):
                vals["机架号"] = last_rack
                facts.append(FactDraft(
                    category="device_index", name=f"{last_rack} {vals.get('设备名称')}".strip(),
                    value=json.dumps(vals, ensure_ascii=False),
                    evidence=f"sheet:{ws.title}!r{r}", confidence=0.85,
                ))

    # 5) 机柜正视图（设备跨 U 合并区 → 机架/起始U/高度U）
    ws, meta = use("rack_elevation")
    if ws is not None:
        grid = meta.get("rack_grid") or {}
        name_cols = grid.get("name_cols") or ["C", "G", "K", "O"]
        block_cols = {"C": "C", "G": "G", "K": "K", "O": "O"}
        # 合并区索引：top-left -> (rowspan)
        span_by_top_left = {}
        for rng in ws.merged_cells.ranges:
            if rng.min_col == rng.max_col:
                col = get_column_letter(rng.min_col)
                span_by_top_left[f"{col}{rng.min_row}"] = rng.max_row - rng.min_row + 1
        # 左侧 U 标签列：C 左邻 B，G 左邻 F，K 左邻 J，O 左邻 N
        left_label = {}
        for nc in name_cols:
            ci = openpyxl.utils.column_index_from_string(nc)
            left_label[nc] = get_column_letter(ci - 1)
        for nc in name_cols:
            rack = _s(ws[f"{block_cols[nc]}2"].value)
            if not rack:
                continue
            for r in range(3, min(ws.max_row, 49) + 1):
                v = _s(ws[f"{nc}{r}"].value)
                if not v or re.search(r"高[×xX*]宽|尺寸|mm", v):
                    continue
                span = span_by_top_left.get(f"{nc}{r}", 1)
                u_label = _s(ws[f"{left_label[nc]}{r}"].value)
                m_u = re.search(r"(\d+)\s*U", u_label)
                start_u = int(m_u.group(1)) if m_u else None
                # 清理设备名中的换行格式："设备名 厂家 型号" / "设备名\n厂家 型号"
                device = re.sub(r"\s+", " ", v).strip()
                facts.append(FactDraft(
                    category="rack_slot", name=f"{rack} {device}"[:120],
                    value=json.dumps({"rack": rack, "device": device, "start_u": start_u, "height_u": span}, ensure_ascii=False),
                    evidence=f"sheet:{ws.title}!{nc}{r}", confidence=0.8,
                ))

    # 6) 布线表（按行提取线缆连接）
    ws, meta = use("cabling")
    if ws is not None:
        cols = _col_map(meta)
        m = {
            "线缆名称": _find_col(cols, "线缆名称"),
            "规格": _find_col(cols, "线缆 规格", "线缆规格", "规格"),
            "数量": _find_col(cols, "数量"),
            "距离m": _find_col(cols, "距离"),
            "自机架": _find_col(cols, "自 / 机架编号", "自"),
            "自设备": _find_col(cols, "自 / 设备"),
            "至机架": _find_col(cols, "至 / 机架编号", "至"),
            "至设备": _find_col(cols, "至 / 设备"),
            "备注": _find_col(cols, "备注"),
        }
        for r in range(meta["body_start_row"], ws.max_row + 1):
            vals = _get_cells(ws, r, m)
            if vals.get("线缆名称") and (vals.get("规格") or vals.get("数量")):
                facts.append(FactDraft(
                    category="cable", name=f"{vals.get('线缆名称', '')} {vals.get('规格', '')}".strip()[:120],
                    value=json.dumps(vals, ensure_ascii=False),
                    evidence=f"sheet:{ws.title}!r{r}", confidence=0.85,
                ))

    # 7) 耗材表（只取数量 > 0 的行）
    ws, meta = use("material")
    if ws is not None:
        cols = _col_map(meta)
        m = {
            "类型": _find_col(cols, "类型"),
            "规格": _find_col(cols, "规格"),
            "单位": _find_col(cols, "单位"),
            "数量": _find_col(cols, "数量"),
        }
        for r in range(meta["body_start_row"], ws.max_row + 1):
            vals = _get_cells(ws, r, m)
            qty = _num(vals.get("数量"))
            if qty is not None and qty > 0 and (vals.get("类型") or vals.get("规格")):
                vals["数量"] = qty
                facts.append(FactDraft(
                    category="material", name=f"{vals.get('类型', '')} {vals.get('规格', '')}".strip()[:120],
                    value=json.dumps(vals, ensure_ascii=False),
                    evidence=f"sheet:{ws.title}!r{r}", confidence=0.85,
                ))

    # 8) 分类型端口表（一种网络设备一张表；旧名「带内管理端口表」按别名兼容）
    from .port_sheets import normalize_sheet_name
    port_metas = []
    seen_port_names = set()
    for s in manifest.get("sheets", []):
        if s.get("role") == "inband_port_table":
            nm = normalize_sheet_name(s.get("name", ""))
            if nm in seen_port_names:
                continue
            seen_port_names.add(nm)
            # 兼容旧名：manifest 用新名但实际文件可能是旧名
            actual = s["name"] if s["name"] in sheet_names else None
            if actual is None:
                for alt in sheet_names:
                    if normalize_sheet_name(alt) == nm:
                        actual = alt
                        break
            if actual:
                port_metas.append((s, actual))
    header_words = {"本端设备", "本端设备端口", "对端设备", "对端设备机架号", "对端设备端口", "光模块", "平面", "vlan", "备注"}
    for meta, actual in port_metas:
        ws = wb[actual]
        last_local = ""
        for r in range(meta.get("body_start_row", 3), ws.max_row + 1):
            a = _s(ws[f"A{r}"].value)
            if a:
                last_local = re.sub(r"\s+", " ", a).strip()
            c = _s(ws[f"C{r}"].value)
            d = _s(ws[f"D{r}"].value)
            e = _s(ws[f"E{r}"].value)
            if not c or c in ("…", "...") or c in header_words or a in header_words:
                continue
            if not (d or e) or last_local in header_words:
                continue
            if not re.search(r"\d", c):
                continue
            vals = {
                "local_device": last_local, "local_port": c,
                "port_sheet": normalize_sheet_name(ws.title),
                "peer_rack": d, "peer_device": e, "peer_port": _s(ws[f"F{r}"].value),
                "module": _s(ws[f"G{r}"].value), "plane": _s(ws[f"H{r}"].value),
                "vlan": _s(ws[f"I{r}"].value), "remark": _s(ws[f"J{r}"].value),
            }
            facts.append(FactDraft(
                category="inband_port", name=f"{last_local} {c}"[:120],
                value=json.dumps(vals, ensure_ascii=False),
                evidence=f"sheet:{ws.title}!r{r}", confidence=0.85,
            ))
    return facts
