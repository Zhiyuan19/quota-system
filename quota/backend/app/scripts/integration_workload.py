"""集成工作量细表 sheet 填充。

从 integration_workload_entries 读出的行(按 sort_order) 填入
集成工作量细表 sheet 的施工阶段(行11起)。超出预留53行则插行,
更新实施阶段小计 SUM 终点。
"""
from __future__ import annotations

DATA_FIRST = 11
DATA_LAST_RESERVED = 63  # 施工阶段预留最后一行
DATA_RESERVED = DATA_LAST_RESERVED - DATA_FIRST + 1  # 53
SUBTOTAL_LABEL = "实施阶段小计"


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
        # 更新小计 SUM 终点为 0(仅参考)
        st = _find_subtotal_row(ws, DATA_LAST_RESERVED + 1)
        if st is not None:
            ws.cell(row=st, column=9, value=f"=SUM(I{DATA_FIRST}:I{DATA_FIRST-1})")
        return

    # 超出预留则插行(在64前插)
    if n > DATA_RESERVED:
        extra = n - DATA_RESERVED
        ws.insert_rows(DATA_LAST_RESERVED + 1, extra)  # 在64前插 extra 行

    # 写数据行
    for i, r in enumerate(rows):
        row = DATA_FIRST + i
        _write_data_row(ws, row, r)

    # 更新小计 SUM 终点覆盖到最后一个数据行
    last_data = DATA_FIRST + n - 1
    st = _find_subtotal_row(ws, last_data + 1)
    if st is not None:
        ws.cell(row=st, column=9, value=f"=SUM(I{DATA_FIRST}:I{last_data})")
