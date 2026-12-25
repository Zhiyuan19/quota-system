"""模板结构解析：只采信结构元数据（表头/列位/合并区/列宽/块边界），不读业务数值。"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter

PORT_SHEET_RE = re.compile(r"端口表\s*$")


@dataclass
class Block:
    """端口表内的一个设备块：设备信息行 + 表头行 + 数据行。"""
    device_label: str
    info_row: int
    header_row: int
    data_start: int
    data_end: int
    columns: dict[str, str] = field(default_factory=dict)


@dataclass
class SheetMeta:
    name: str
    state: str
    dimensions: str
    kind: str
    header_row: int = 0
    headers: list[str] = field(default_factory=list)
    merges: list[str] = field(default_factory=list)
    col_widths: dict[str, float] = field(default_factory=dict)
    blocks: list[Block] = field(default_factory=list)
    title_row: int = 0
    title_text: str = ""


KIND_RULES = [
    ("设备清单", "device_list"),
    ("机架正视", "rack"),
    ("布线表", "cabling"),
    ("材料表", "material"),
    ("机柜测算", "rack_calc"),
]


def _norm(s: str) -> str:
    return (s or "").replace(" ", "").replace("\u3000", "").strip()


def detect_kind(name: str, headers: list[str]) -> str:
    n = _norm(name)
    for key, kind in KIND_RULES:
        if n.startswith(key):
            return kind
    if PORT_SHEET_RE.search(n):
        return "port_table"
    if any("线缆名称" in h for h in headers):
        return "cabling"
    if any(h == "类型" for h in headers) and any(h == "规格" for h in headers):
        return "material"
    return "unknown"


def _header_columns(ws, header_row: int) -> dict[str, str]:
    """表头行 → {字段名: 列字母}，支持两级表头（合并单元格取上层文字）。"""
    cols: dict[str, str] = {}
    if header_row <= 0:
        return cols
    for c in range(1, ws.max_column + 1):
        v = ws.cell(header_row, c).value
        if v is None:
            continue
        cols[_norm(str(v))] = get_column_letter(c)
    return cols


def _merged_value(ws, row: int, col: int):
    """取单元格值；若被合并区域覆盖且自身为空，回读合并区左上角。"""
    v = ws.cell(row, col).value
    if v is not None:
        return v
    for m in ws.merged_cells.ranges:
        if m.min_row <= row <= m.max_row and m.min_col <= col <= m.max_col:
            return ws.cell(m.min_row, m.min_col).value
    return None


def _scan_port_blocks(ws) -> list[Block]:
    """按「设备信息行 + 表头行 + 数据行」切块。

    同一 Sheet 内允许块之间列结构不同（防火墙 Sheet 有三套列位），
    因此列映射按块记录，模板库以块为粒度。
    """
    header_rows: list[tuple[int, int]] = []
    for r in range(1, ws.max_row + 1):
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            if v is not None and _norm(str(v)) == "槽位":
                header_rows.append((r, c))
                break

    blocks: list[Block] = []
    for i, (hr, slot_col) in enumerate(header_rows):
        # 下一块从「信息行 + 表头行」开始，故本块止于表头行前两行
        end = header_rows[i + 1][0] - 2 if i + 1 < len(header_rows) else ws.max_row
        # 块尾回退到最后一个非空行：功能口行（Console/MGMT）端口号列有值但可能为空，
        # 必须留在块内，否则写端口表时会越界覆盖到下一块
        while end > hr and not any(
            ws.cell(end, c).value not in (None, "") for c in range(1, ws.max_column + 1)
        ):
            end -= 1
        columns: dict[str, str] = {}
        for c in range(1, ws.max_column + 1):
            v = ws.cell(hr, c).value
            if v is not None:
                columns[_norm(str(v))] = get_column_letter(c)
        label = _norm(str(_merged_value(ws, hr - 1, slot_col) or ""))
        # 数据行：端口号列非空
        port_col = columns.get("端口号")
        data_rows = [
            r for r in range(hr + 1, end + 1)
            if port_col and ws[f"{port_col}{r}"].value is not None
        ]
        if not data_rows:
            continue
        blocks.append(
            Block(
                device_label=label,
                info_row=hr - 1,
                header_row=hr,
                data_start=data_rows[0],
                data_end=end,
                columns=columns,
            )
        )
    return blocks


def parse_structure(path: str | Path) -> dict:
    """返回整本的版式断言结构与块元数据。"""
    path = Path(path)
    wb = openpyxl.load_workbook(path, data_only=True)
    sheets: list[SheetMeta] = []
    for ws in wb.worksheets:
        header_row = 0
        headers: list[str] = []
        # 找表头行：含「序号」或「槽位」或「设备名称」的行
        for r in range(1, min(ws.max_row, 12) + 1):
            vals = [_norm(str(ws.cell(r, c).value)) for c in range(1, ws.max_column + 1) if ws.cell(r, c).value]
            if any(v in ("序号", "槽位", "设备名称", "线缆名称", "类型") for v in vals):
                header_row = r
                headers = vals
                break
        kind = detect_kind(ws.title, headers)
        meta = SheetMeta(
            name=ws.title,
            state=ws.sheet_state,
            dimensions=ws.dimensions,
            kind=kind,
            header_row=header_row,
            headers=headers,
            merges=[str(m) for m in ws.merged_cells.ranges],
            col_widths={
                k: round(v.width, 2)
                for k, v in ws.column_dimensions.items()
                if getattr(v, "width", None)
            },
        )
        if kind == "port_table":
            meta.blocks = _scan_port_blocks(ws)
            meta.title_row = 1
            meta.title_text = _norm(str(ws.cell(1, 1).value or ws.cell(1, 2).value or ""))
        sheets.append(meta)
    return {
        "source": str(path),
        "sheet_count": len(sheets),
        "sheets": [asdict(s) for s in sheets],
    }


def port_table_layout(struct: dict) -> dict[str, dict]:
    """端口表 Sheet → 列映射（按块归并，取出现次数最多的列位定义）。"""
    out: dict[str, dict] = {}
    for s in struct["sheets"]:
        if s["kind"] != "port_table":
            continue
        col_counts: dict[str, dict[str, int]] = {}
        for b in s["blocks"]:
            for field_name, col in b["columns"].items():
                col_counts.setdefault(field_name, {})
                col_counts[field_name][col] = col_counts[field_name].get(col, 0) + 1
        layout = {k: max(v, key=v.get) for k, v in col_counts.items()}
        out[s["name"]] = {
            "columns": layout,
            "blocks": len(s["blocks"]),
            "data_col_letters": sorted(set(layout.values())),
        }
    return out
