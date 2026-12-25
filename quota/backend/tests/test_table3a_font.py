"""表三甲模板填充：段标题的加粗不能污染数据行。

2026-11-13 用户反馈「项目名称文字全都加粗了」。根因：插行时从
`DATA_LAST`(26) 复制字体，而分段标题行可能正好落在第 26 行 —— 于是之后
插入的所有行都继承了段标题的加粗。修法是在写任何内容之前先给模板行拍
样式快照，插行只用快照。
"""
import openpyxl

from app.scripts.generate_budget import write_table_3a_template

TEMPLATE = "app/templates/预算模板.xlsx"
DATA_FIRST = 9


def _data(i):
    return {"quota_no": f"TSY3-{i:03d}", "quota_name": f"安装设备 {i}", "unit": "台",
            "quantity": 1, "skilled_days": 1.0, "unskilled_days": 0}


def _wb():
    wb = openpyxl.load_workbook(TEMPLATE)
    return wb, wb["表三甲"]


def test_inserted_rows_not_bold_even_if_section_lands_on_last_template_row():
    wb, ws = _wb()

    # 元素下标 i 写到第 9+i 行；下标 17 → 第 26 行（模板数据区最后一行）。
    # 让「临时部署」正好落在第 26 行，后面还有数据行要插行 —— 这就是当初的触发点。
    rows = [{"_section": "正式部署"}]
    rows += [_data(i) for i in range(1, 17)]
    assert len(rows) == 17                      # 下标 0..16
    rows.append({"_section": "临时部署"})        # 下标 17 → 第 26 行
    rows += [_data(i) for i in range(17, 23)]   # 会触发插行

    write_table_3a_template(ws, rows)

    bold_titles, normal_names = [], []
    for r in range(DATA_FIRST, ws.max_row + 1):
        c = ws.cell(row=r, column=3)
        if c.value is None:
            continue
        if c.value in ("正式部署", "临时部署"):
            bold_titles.append(c.value)
            assert c.font.bold is True, f"段标题应加粗：第 {r} 行"
        elif str(c.value).startswith("安装设备"):
            normal_names.append(r)
            assert c.font.bold is not True, f"数据行被加粗了：第 {r} 行 {c.value}"

    assert bold_titles == ["正式部署", "临时部署"]
    assert len(normal_names) == 22


def test_section_title_only_in_column_c():
    """段标题只占 C 列，不写序号/编号/数量。"""
    wb, ws = _wb()
    write_table_3a_template(ws, [{"_section": "正式部署"}, _data(1), {"_section": "临时部署"}])

    title_rows = [r for r in range(DATA_FIRST, ws.max_row + 1)
                  if ws.cell(row=r, column=3).value in ("正式部署", "临时部署")]
    assert title_rows == [9, 11]
    for r in title_rows:
        for col in (1, 2, 4, 5, 6, 7, 11):
            assert ws.cell(row=r, column=col).value is None
