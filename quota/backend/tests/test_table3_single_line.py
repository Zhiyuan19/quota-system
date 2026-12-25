"""表三甲/表三丙：名称必须单行显示（不折行、不撑高行）。

现象：模板数据区部分行自带 `wrap_text=True`，再加上定额库里的名称本身带分节换行
（「线路段光端对测\\n①」），生成出来的预算表就折成两行、行高不一致。
做法：写入时把名称压成单行，并显式 `wrap_text=False`；项目名称列按最长名称放宽。
"""
from openpyxl import load_workbook

from app.scripts.generate_budget import (
    _single_line,
    get_template_path,
    write_table_3a_template,
    write_table_3c_template,
)

LONG_NAME = "拆除安装高、中端局域网交换机 安装机箱及 电源模块 (拆除按照*30%)"


def test_single_line_helper():
    assert _single_line("线路段光端对测\n①") == "线路段光端对测 ①"
    assert _single_line("  a\r\n\n b  ") == "a b"
    assert _single_line(None) == ""


def test_helpers_defined_before_main_entry():
    """`python -m app.scripts.generate_budget` 走的是文件末尾之前的 `if __name__` 分支，
    函数必须定义在它之前，否则 CLI 直接 NameError（曾踩过）。"""
    import inspect

    from app.scripts import generate_budget as gb

    src = inspect.getsource(gb)
    entry = src.index('if __name__ == "__main__"')
    for fn in ("def _single_line", "def _apply_row_style", "def _fit_text_column"):
        assert src.index(fn) < entry, f"{fn} 定义在 __main__ 入口之后，CLI 会 NameError"


def _blank_template():
    wb = load_workbook(str(get_template_path()))
    return wb


def test_table3a_names_are_single_line():
    wb = _blank_template()
    ws = wb["表三甲"]
    rows = [
        {"quota_no": "TSY2-059", "quota_name": "线路段光端对测\n①", "unit": "方向·系统",
         "quantity": 8, "skilled_days": 0.95, "unskilled_days": 0},
        {"quota_no": "TSY3-032", "quota_name": LONG_NAME, "unit": "台",
         "quantity": 2, "skilled_days": 0.36, "unskilled_days": 0,
         "calc_note": "四层综合机房06 2"},
    ]
    write_table_3a_template(ws, rows)

    assert ws.cell(row=9, column=3).value == "线路段光端对测 ①"
    assert ws.cell(row=10, column=3).value == LONG_NAME
    for r in (9, 10):
        cell = ws.cell(row=r, column=3)
        assert cell.alignment.wrap_text is False, "名称列不能开自动换行"
        assert "\n" not in (cell.value or "")
    # 列宽要能放下最长名称（中文按 2 计）
    need = sum(2 if ord(ch) > 127 else 1 for ch in LONG_NAME) + 2
    assert ws.column_dimensions["C"].width >= need - 1
    wb.close()


def test_table3c_names_are_single_line():
    wb = _blank_template()
    ws = wb["表三丙"]
    write_table_3c_template(ws, [
        {"quota_no": "TSY2-059", "quota_name": "线路段光端对测\n①", "unit": "方向·系统",
         "quantity": 8, "machine_name": "光时域反射仪", "machine_qty_per_unit": 0.1,
         "machine_unit_price": 10},
    ])
    cell = ws.cell(row=10, column=3)
    assert cell.value == "线路段光端对测 ①"
    assert cell.alignment.wrap_text is False
    wb.close()


def test_long_rows_keep_single_line_after_insert():
    """超出预留行（走插行分支）时，从模板复制样式不能把 wrap 带回来。"""
    wb = _blank_template()
    ws = wb["表三甲"]
    rows = [{"quota_no": f"TSY3-{i:03d}", "quota_name": LONG_NAME, "unit": "台",
             "quantity": 1, "skilled_days": 0.1, "unskilled_days": 0} for i in range(25)]
    write_table_3a_template(ws, rows)
    bad = [r for r in range(9, 9 + len(rows))
           if ws.cell(row=r, column=3).alignment.wrap_text]
    assert not bad, f"这些行仍开着自动换行：{bad}"
    wb.close()
