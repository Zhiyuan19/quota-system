"""openpyxl Workbook → Univer IWorkbookData 转换器测试。"""
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from app.scripts.generate_budget import get_template_path
from app.services.xlsx_to_univer import workbook_to_univer_snapshot


def _mini_wb():
    wb = Workbook()
    ws = wb.active
    ws.title = "表三甲"
    ws["A1"] = "序号"
    ws["A1"].font = Font(bold=True)
    ws["B1"] = "项目名称"
    ws["A2"] = 1
    ws["B2"] = "TSY3-031"
    ws["C2"] = "=B2"
    ws["D2"] = 11.0
    ws["D2"].number_format = "0.00"
    ws["A1"].fill = PatternFill(fill_type="solid", fgColor="FFFF00")
    ws["A1"].alignment = Alignment(horizontal="center")
    ws["A1"].border = Border(left=Side(style="thin"))
    ws.merge_cells("A1:B1")
    ws.column_dimensions["B"].width = 30
    ws.row_dimensions[2].height = 28
    return wb


def test_snapshot_shape():
    snap = workbook_to_univer_snapshot(_mini_wb())
    assert "sheets" in snap and "sheetOrder" in snap
    assert len(snap["sheetOrder"]) == 1
    sid = snap["sheetOrder"][0]
    assert snap["sheets"][sid]["name"] == "表三甲"


def test_indices_are_zero_based():
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    cell = snap["sheets"][sid]["cellData"][0][0]   # openpyxl A1 → 0 基 (0,0)
    assert cell.get("v") == "序号"


def test_formula_becomes_f_key():
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    cell = snap["sheets"][sid]["cellData"][1][2]   # openpyxl C2 → 0 基 (1,2)
    assert cell.get("f") == "=B2"
    assert "v" not in cell


def test_merge_is_zero_based():
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    md = snap["sheets"][sid]["mergeData"]
    assert md == [{"startRow": 0, "startColumn": 0, "endRow": 0, "endColumn": 1}]


def test_column_width_and_row_height():
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    assert snap["sheets"][sid]["columnData"][1]["w"] == 30
    assert snap["sheets"][sid]["rowData"][1]["h"] == 28


def test_styles_are_deduplicated_and_referenced():
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    assert snap["styles"], "应至少产生一个样式"
    a1 = snap["sheets"][sid]["cellData"][0][0]
    assert "s" in a1, "带样式的单元格应引用 styles key"
    style = snap["styles"][a1["s"]]
    assert style.get("bl") == 1, "加粗应映射为 bl=1"


def test_real_template_converts_without_error():
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    assert len(snap["sheetOrder"]) == 14
    names = [snap["sheets"][sid]["name"] for sid in snap["sheetOrder"]]
    assert names[0] == "下拉表单"
    assert "表三甲" in names
    assert "集成工作量细表" in names
