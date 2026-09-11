"""build_budget_workbook 的结构守卫。

不做逐格断言（那是 xlsx_diff 的职责），只钉死"模板结构没被破坏"这一点：
sheet 数量与顺序、关键 sheet 存在。
"""
from openpyxl import load_workbook

from app.scripts.generate_budget import get_template_path

EXPECTED_SHEETS = [
    "下拉表单", "信息填写表", "参数表", "表一", "表二", "表二下浮后",
    "表三甲", "表三乙", "表三丙", "表四主材", "表四设备", "表五",
    "工程投资分析表", "集成工作量细表",
]


def test_template_has_14_sheets_in_expected_order():
    wb = load_workbook(str(get_template_path()), data_only=False)
    assert wb.sheetnames == EXPECTED_SHEETS
    wb.close()
