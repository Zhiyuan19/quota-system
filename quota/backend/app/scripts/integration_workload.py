"""集成工作量细表 sheet 填充。

从 integration_workload_entries 读出的行(按 sort_order) 填入
集成工作量细表 sheet 的施工阶段(行11起)。超出预留53行则插行,
更新实施阶段小计 SUM 终点, 并修正插行后下移的模板公式行号引用。
"""
from __future__ import annotations

import re

DATA_FIRST = 11
DATA_LAST_RESERVED = 63  # 施工阶段预留最后一行
DATA_RESERVED = DATA_LAST_RESERVED - DATA_FIRST + 1  # 53
SUBTOTAL_LABEL = "实施阶段小计"

# openpyxl 的 insert_rows 只移动单元格值, 不会改写其他单元格里残留的行号引用。
# 插行后下移的模板公式(联调/再小计/验收段/合计/总计等)必须按插行点 +extra 移位。
# 仅作用于单元格引用 (列字母 + 行号), 不动命名引用/跨表引用/字符串字面量/函数名。
_CELL_REF_RE = re.compile(r"(\$?[A-Za-z]{1,3}\$?)(\d+)")
# 插行点: 在 64 (DATA_LAST_RESERVED+1) 之前插入 extra 行, 即所有引用行号 >=64 的 +extra
_INSERT_AT = DATA_LAST_RESERVED + 1  # 64


def _write_data_row(ws, row, r):
    ws.cell(row=row, column=2, value='="2."&ROW()-10')
    ws.cell(row=row, column=3, value=r.get("device_name", "") or "")
    ws.cell(row=row, column=4, value=r.get("work_item", "") or "")
    ws.cell(row=row, column=5, value=r.get("attr", "") or "")
    ws.cell(row=row, column=6, value=r.get("unit", "") or "")
    ws.cell(row=row, column=7, value=float(r.get("quantity") or 0))
    h = ws.cell(row=row, column=8, value=float(r.get("unit_days") or 0))
    h.number_format = "0.00"
    ws.cell(row=row, column=9, value=f"=G{row}*H{row}")


def _clear_data_area(ws, first, last):
    """清空数据区 C-H 值(保留 I 列公式模板无需要重置)."""
    for r in range(first, last + 1):
        for col in range(3, 9):  # C..H
            c = ws.cell(row=r, column=col)
            if c.value is not None:
                c.value = None


def _find_subtotal_row(ws, start_row):
    """在 start_row 之后找含'实施阶段小计'的行."""
    for r in range(start_row, start_row + 20):
        v = ws.cell(row=r, column=3).value
        if isinstance(v, str) and SUBTOTAL_LABEL in v:
            return r
    return None


def _shift_row_refs(text: str, insert_at: int, extra: int) -> str:
    """把公式文本里所有指向 insert_at 之前插入点的单元格行号引用 +extra。

    仅匹配列字母+行号形式的单元格引用(如 G33, $G$31, I64, F65, E65&D65 等),
    不动命名引用/跨表引用/函数名/字符串字面量。
    """
    def _repl(m):
        col = m.group(1)
        row = int(m.group(2))
        if row >= insert_at:
            return f"{col}{row + extra}"
        return m.group(0)

    return _CELL_REF_RE.sub(_repl, text)


def fill_integration_workload_sheet(ws, workload_rows):
    """填集成工作量细表施工阶段(行11起). 超预留则插行扩展, 更新小计 SUM.

    ws: 集成工作量细表 worksheet
    workload_rows: list of dict {device_name, work_item, attr, unit, quantity, unit_days, total_days}
    """
    rows = list(workload_rows or [])
    n = len(rows)

    # 清空原数据区(适配已写过的 sheet)
    _clear_data_area(ws, DATA_FIRST, DATA_LAST_RESERVED)

    if n == 0:
        # n==0 时不再写 =SUM(I11:I10) 这类退化区间, 直接清空小计的 I 列。
        # 注意: 必须先绑定 Cell 对象再设 value=None; 直接 ws.cell(..., value=None)
        # 不会写回已有的 Cell (openpyxl 的 ws.cell 每次返回新 Cell 实例)。
        st = _find_subtotal_row(ws, DATA_LAST_RESERVED + 1)
        if st is not None:
            ws.cell(row=st, column=9).value = None
        return

    # 本函数动态写入的单元格集合 (其行号即最终行号, 不参与模板行号移位)
    dyn_cells = set()

    # 超出预留则插行(在64前插)
    if n > DATA_RESERVED:
        extra = n - DATA_RESERVED
        ws.insert_rows(_INSERT_AT, extra)  # 在 64 前插 extra 行

    # 写数据行 (B 列 + I 列公式用 self.row, 已正确)
    last_data = DATA_FIRST + n - 1
    for i, r in enumerate(rows):
        row = DATA_FIRST + i
        _write_data_row(ws, row, r)
        dyn_cells.add(f"I{row}")
        dyn_cells.add(f"B{row}")

    # 更新小计 SUM 终点覆盖到最后一个数据行 (其行号即最终行号, 跳过移位)
    st = _find_subtotal_row(ws, last_data + 1)
    if st is not None:
        ws.cell(row=st, column=9, value=f"=SUM(I{DATA_FIRST}:I{last_data})")
        dyn_cells.add(f"I{st}")

    # 插行后公式行号修正: insert_rows 只移动单元格, 不改写其他单元格里的公式,
    # 模板的小计/联调/再小计/验收段/合计/总计等公式仍引用旧行号。此处按插行点
    # 把所有引用行号 >= insert_at 的公式 +extra; 本函数动态写入的公式已使用最终
    # 行号, 跳过。
    if n > DATA_RESERVED:
        extra = n - DATA_RESERVED
        for row_cells in ws.iter_rows():
            for cell in row_cells:
                v = cell.value
                if (isinstance(v, str) and v.startswith("=")
                        and cell.coordinate not in dyn_cells):
                    shifted = _shift_row_refs(v, _INSERT_AT, extra)
                    if shifted != v:
                        cell.value = shifted
