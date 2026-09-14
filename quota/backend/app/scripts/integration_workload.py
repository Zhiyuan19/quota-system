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

# 其他 sheet 对 集成工作量细表 的跨表引用(如 '=集成工作量细表!I76')在插行后同样
# 需要 +extra 修正, 否则会错位指向插空出来的数据行。只改指向集成工作量细表的引用。
_CROSS_SHEET_RE = re.compile(r"(集成工作量细表!\$?[A-Za-z]{1,3}\$?)(\d+)")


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


def _find_subtotal_row(ws, start_row):
    """在 start_row 之后找含'实施阶段小计'的行.

    小计行会随之前多次插行而下移, 窗口需覆盖到当前表的最大行, 而非固定 +20。
    """
    for r in range(start_row, ws.max_row + 1):
        v = ws.cell(row=r, column=3).value
        if isinstance(v, str) and SUBTOTAL_LABEL in v:
            return r
    return None


def _clear_data_area_dynamic(ws):
    """清空整个数据区(含插行延伸), 从 DATA_FIRST 到'实施阶段小计'前一行。

    之前插行会把数据区延伸到 64+extra 甚至之后; 若只清固定 11-63, shrink(先 fill 大
    再 fill 小)时会残留旧数据。此处动态找到当前小计行(其位置随历史插行下移), 把其上方
    所有数据行的 C-H 及 I(旧 =G*H 残留)一律清空。小计及以下(联调/再小计/验收段)的模板
    公式不动。
    """
    st = _find_subtotal_row(ws, DATA_FIRST)
    if st is None:
        return
    for r in range(DATA_FIRST, st):
        for col in range(3, 10):  # C..I
            c = ws.cell(row=r, column=col)
            if c.value is not None:
                c.value = None


def _shift_cross_sheet_refs(wb, insert_at, extra):
    """插行后修正整个工作簿里其他 sheet 对 集成工作量细表 的跨表引用。

    只处理指向 集成工作量细表 且行号 >=insert_at 的引用, +extra; 不改任何其他
    sheet 的引用。fill 只拿到了本 sheet(ws), 经 ws.parent 取回 workbook 传入。
    """
    if extra <= 0:
        return
    for other_ws in wb.worksheets:
        for row in other_ws.iter_rows():
            for cell in row:
                v = cell.value
                if isinstance(v, str) and "集成工作量细表!" in v:
                    def _repl(m):
                        col = m.group(1)
                        r = int(m.group(2))
                        if r >= insert_at:
                            return f"{col}{r + extra}"
                        return m.group(0)
                    shifted = _CROSS_SHEET_RE.sub(_repl, v)
                    if shifted != v:
                        cell.value = shifted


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


# 集成工作量细表可编辑列 → DB 字段；B(序号)/I(总工日) 是公式列，故不在表内。
WORKLOAD_COLS = {
    "C": "device_name", "D": "work_item", "E": "attr",
    "F": "unit", "G": "quantity", "H": "unit_days",
}


def fill_integration_workload_sheet(ws, workload_rows, coord_out: dict | None = None):
    """填集成工作量细表施工阶段(行11起). 超预留则插行扩展, 更新小计 SUM.

    ws: 集成工作量细表 worksheet
    workload_rows: list of dict {device_name, work_item, attr, unit, quantity, unit_days, total_days}
        （可选键 "_record_id"：该行对应的 DB 主键；只用于 coord_out 登记，不写单元格。
          预填行（DB 无记录）没有该键 → 登记为 None）
    coord_out: 可选传出字典。传入时每写一行登记一条
        {行号: {"record_id": <该行 _record_id 或 None>, "cols": WORKLOAD_COLS}}。
        行号是插行后的最终行号（1 基，与 openpyxl/Excel 一致）——插行在数据区之下
        (行 64 前)，故数据行行号不受影响。
    """
    rows = list(workload_rows or [])
    n = len(rows)
    wb = ws.parent  # 取回工作簿, 用于修正其他 sheet 的跨表引用

    # 清空整个数据区(含历史插行延伸), 覆盖 shrink 场景的残留
    _clear_data_area_dynamic(ws)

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
    extra = 0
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
        if coord_out is not None:
            # 写一行、记一行：row 已是最终行号，登记坐标 → DB 记录+字段
            coord_out[row] = {"record_id": r.get("_record_id"), "cols": WORKLOAD_COLS}

    # 更新小计 SUM 终点覆盖到最后一个数据行 (其行号即最终行号, 跳过移位)
    st = _find_subtotal_row(ws, last_data + 1)
    if st is not None:
        ws.cell(row=st, column=9, value=f"=SUM(I{DATA_FIRST}:I{last_data})")
        dyn_cells.add(f"I{st}")

    # 插行后公式行号修正: insert_rows 只移动单元格, 不改写其他单元格里的公式,
    # 模板的小计/联调/再小计/验收段/合计/总计等公式仍引用旧行号。此处按插行点
    # 把所有引用行号 >= insert_at 的公式 +extra; 本函数动态写入的公式已使用最终
    # 行号, 跳过。
    if extra > 0:
        for row_cells in ws.iter_rows():
            for cell in row_cells:
                v = cell.value
                if (isinstance(v, str) and v.startswith("=")
                        and cell.coordinate not in dyn_cells):
                    shifted = _shift_row_refs(v, _INSERT_AT, extra)
                    if shifted != v:
                        cell.value = shifted
        # Critical-1: 修正其他 sheet(如表五)对 集成工作量细表 行号的跨表引用,
        # 否则插行后它们会错位指向插空出来的数据行。
        _shift_cross_sheet_refs(wb, _INSERT_AT, extra)

    # 集成工作量细表 sheet 里残留的 HLOOKUP(集成定额, ...) 公式依赖外部 Data 命名区域、
    # 当前断链; Excel 打开会显示 #N/A。将这些公式包成 IFERROR(..., 0) 保留可读公式同时
    # 失败时返回 0（避免 #N/A）。模板本身不修改；仅在 fill 输出下载产物时重写。
    for row in ws.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith("=") and "HLOOKUP" in cell.value and "集成定额" in cell.value:
                cell.value = f"=IFERROR({cell.value[1:]},0)"
