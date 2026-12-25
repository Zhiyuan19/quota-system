"""表四（设备/主材）数量列格式统一守卫。

问题：模板数据行带的是会计格式 `#,##0_);[Red](#,##0))`，尾部 `_)` 占一个字符宽度；
插入行是 General。同为右对齐，模板行比插入行偏左一格 —— 界面上看着就是
「数量列没对齐」。修法是所有数据行的 E 列统一成 General + 右对齐。

为什么是 General 而不是 `#,##0.##`：Univer 预览把 `#,##0.##` 的整数渲染成
「48.」——小数点留着、小数位为空，用户看到一列「48.」「2.」「1.」。
"""
from openpyxl import load_workbook

from app.scripts.generate_budget import (
    _QTY_FORMAT,
    get_template_path,
    write_table_4_equipment_v2,
    write_table_4_material,
)


def _qty_formats(ws, col=5):
    fmts = set()
    for r in range(1, ws.max_row + 1):
        cell = ws.cell(row=r, column=col)
        if isinstance(cell.value, (int, float)):
            fmts.add(cell.number_format)
    return fmts


def _qty_aligns(ws, col=5):
    """数量列的水平对齐集合 —— 应统一为右对齐。"""
    out = set()
    for r in range(1, ws.max_row + 1):
        cell = ws.cell(row=r, column=col)
        if isinstance(cell.value, (int, float)):
            out.add(cell.alignment.horizontal)
    return out


def _equipment(n, cat="三"):
    return [
        {"equipment_name": f"设备{i}", "equipment_spec": "X", "unit": "台",
         "quantity": i + 1, "unit_price": 0, "material_code": "",
         "needs_installation": True, "equipment_category": cat, "remark": ""}
        for i in range(n)
    ]


def test_equipment_quantity_format_uniform():
    """模板预留行 + 插行混用时，数量列格式必须一致（不再差一格）。"""
    wb = load_workbook(str(get_template_path()))
    # 30 台 → 超过 category 三 的预留行，必然既有模板行又有插行
    write_table_4_equipment_v2(wb, _equipment(30), {})
    ws = wb["表四设备"]
    assert _qty_formats(ws) == {_QTY_FORMAT}
    assert _qty_aligns(ws) == {"right"}
    wb.close()


def test_equipment_quantity_format_uniform_within_reserved_rows():
    """只填模板预留行（不插行）时也要统一 —— 这是截图里的情形。"""
    wb = load_workbook(str(get_template_path()))
    write_table_4_equipment_v2(wb, _equipment(3), {})
    ws = wb["表四设备"]
    assert _qty_formats(ws) == {_QTY_FORMAT}
    assert _qty_aligns(ws) == {"right"}
    wb.close()


def test_material_quantity_format_uniform():
    wb = load_workbook(str(get_template_path()))
    mats = [
        {"material_name": f"材料{i}", "material_spec": "X", "unit": "米",
         "quantity": 10.5 + i, "unit_price": 0, "supply_type": "甲供材料",
         "rate_jia": None, "remark": "", "material_category": "电缆"}
        for i in range(40)
    ]
    write_table_4_material(wb, mats, project_name="t")
    ws = wb["表四主材"]
    assert _qty_formats(ws) == {_QTY_FORMAT}
    wb.close()
