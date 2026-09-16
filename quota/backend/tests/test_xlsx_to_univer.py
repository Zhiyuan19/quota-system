"""openpyxl Workbook → Univer IWorkbookData 转换器测试。"""
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.colors import Color
from openpyxl.worksheet.dimensions import ColumnDimension

from app.scripts.generate_budget import get_template_path
from app.services.xlsx_to_univer import workbook_to_univer_snapshot
from tests.test_budget_workbook import EXPECTED_SHEETS

# 一份最小但完整的 theme1.xml（clrScheme 的 12 个槽位齐全），色值与真实模板的
# "Office 2007 - 2010" 一致，用于验证 theme/tint 解析。
_THEME_XML = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b'<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="T">'
    b'<a:themeElements><a:clrScheme name="T">'
    b'<a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1>'
    b'<a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>'
    b'<a:dk2><a:srgbClr val="1F497D"/></a:dk2>'
    b'<a:lt2><a:srgbClr val="EEECE1"/></a:lt2>'
    b'<a:accent1><a:srgbClr val="4F81BD"/></a:accent1>'
    b'<a:accent2><a:srgbClr val="C0504D"/></a:accent2>'
    b'<a:accent3><a:srgbClr val="9BBB59"/></a:accent3>'
    b'<a:accent4><a:srgbClr val="8064A2"/></a:accent4>'
    b'<a:accent5><a:srgbClr val="4BACC6"/></a:accent5>'
    b'<a:accent6><a:srgbClr val="F79646"/></a:accent6>'
    b'<a:hlink><a:srgbClr val="0000FF"/></a:hlink>'
    b'<a:folHlink><a:srgbClr val="800080"/></a:folHlink>'
    b'</a:clrScheme></a:themeElements></a:theme>'
)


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


def _sheet(snap, index=0):
    return snap["sheets"][snap["sheetOrder"][index]]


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


def test_column_width_and_row_height_are_converted_to_pixels():
    """Univer 的 w/h 是像素；openpyxl 给的是字符数与磅，必须换算。

    列宽 30 字符 → 30 × 7 + 5 = 215px；行高 28pt → 28 × 4/3 = 37.33 → 37px。
    直接透传会得到 30/28，列被压窄到 1 个字符、行高矮 25%。
    """
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    assert snap["sheets"][sid]["columnData"][1]["w"] == 215
    assert snap["sheets"][sid]["rowData"][1]["h"] == 37
    assert snap["styles"][snap["sheets"][sid]["cellData"][0][0]["s"]].get("bl") == 1
    # A1 只设了 bold，未设 size（openpyxl Font(bold=True).size is None），故不产出 fs
    assert "fs" not in snap["styles"][snap["sheets"][sid]["cellData"][0][0]["s"]]


def test_styles_are_deduplicated_and_referenced():
    wb = Workbook()
    ws = wb.active
    ws.title = "去重"
    for r in range(1, 4):                     # 3 个格 = 同一套样式
        c = ws.cell(row=r, column=1, value=r)
        c.font = Font(bold=True, size=11)
        c.fill = PatternFill(fill_type="solid", fgColor="FFFF00")
    ws["B1"] = "x"
    ws["B1"].font = Font(bold=True, size=12)  # 另一套样式

    snap = workbook_to_univer_snapshot(wb)
    sid = snap["sheetOrder"][0]
    cd = snap["sheets"][sid]["cellData"]

    assert len(snap["styles"]) == 2, "同一样式必须只存一份（3 格同款 + 1 格异款）"
    assert cd[0][0]["s"] == cd[1][0]["s"] == cd[2][0]["s"]
    assert cd[0][1]["s"] != cd[0][0]["s"]
    assert snap["styles"][cd[0][0]["s"]].get("bl") == 1


def test_hidden_sheet_flag():
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "可见"
    ws2 = wb.create_sheet("隐藏")
    ws2.sheet_state = "hidden"
    snap = workbook_to_univer_snapshot(wb)
    by_name = {snap["sheets"][s]["name"]: snap["sheets"][s] for s in snap["sheetOrder"]}
    assert by_name["可见"]["hidden"] == 0
    assert by_name["隐藏"]["hidden"] == 1


def test_hidden_row_and_column_flag():
    """隐藏行里是有值的（且常含未替换的模板令牌），必须用 hd=1 标出。

    BooleanNumber：1 = 隐藏（不要用 CommonHideTypes 的 ON=0/OFF=1 反语义）。
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "隐藏行列"
    ws["A1"] = "x"
    row_dim = ws.row_dimensions[2]
    row_dim.hidden = True
    row_dim.height = 28
    col_dim = ws.column_dimensions["B"]
    col_dim.hidden = True
    col_dim.width = 10

    snap = workbook_to_univer_snapshot(wb)
    sheet = _sheet(snap)
    assert sheet["rowData"][1]["hd"] == 1
    assert sheet["rowData"][1]["h"] == 37
    assert sheet["columnData"][1]["hd"] == 1
    assert sheet["columnData"][1]["w"] == 75


def test_theme_and_indexed_colors_resolve_to_rgb():
    """theme 索引与 clrScheme 是奇偶交换的；tint 必须在这里解析成 rgb。

    Univer 的 IColorStyle 只有 {rgb, th}，没有 tint 字段；而 Excel 的 theme 索引与
    Univer 的 ThemeColorType 方向相反，直接塞 th 会黑白颠倒。
    """
    wb = Workbook()
    wb.loaded_theme = _THEME_XML
    ws = wb.active
    ws.title = "主题色"
    ws["A1"] = "灰"
    ws["A1"].fill = PatternFill(fill_type="solid", fgColor=Color(theme=0, tint=-0.25))
    ws["A2"] = "黑"
    ws["A2"].fill = PatternFill(fill_type="solid", fgColor=Color(theme=1))
    ws["A3"] = "橙"
    ws["A3"].fill = PatternFill(fill_type="solid", fgColor=Color(indexed=47))
    ws["A4"] = "浅灰"
    ws["A4"].fill = PatternFill(fill_type="solid", fgColor=Color(indexed=22))

    snap = workbook_to_univer_snapshot(wb)
    cd = _sheet(snap)["cellData"]

    def bg(row0):
        return snap["styles"][cd[row0][0]["s"]]["bg"]["rgb"]

    # theme=0 → clrScheme 的 lt1 = #FFFFFF；tint=-0.25 变暗：
    # 255 × (1 - 0.25) = 191.25 → 191 = 0xBF → #BFBFBF
    assert bg(0) == "#BFBFBF"
    # theme=1 → dk1 = #000000（不做奇偶交换会得到 #FFFFFF，即黑白颠倒）
    assert bg(1) == "#000000"
    # ECMA-376 内置 indexed 调色板
    assert bg(2) == "#FFCC99"   # indexed 47
    assert bg(3) == "#C0C0C0"   # indexed 22


def test_color_resolution_degrades_without_theme():
    """取不到主题调色板时降级为「无颜色」，不能让 /preview 500。"""
    wb = Workbook()                                   # 新建工作簿没有 loaded_theme
    ws = wb.active
    ws.title = "无色"
    ws["A1"] = "x"
    ws["A1"].fill = PatternFill(fill_type="solid", fgColor=Color(theme=3, tint=-0.25))

    snap = workbook_to_univer_snapshot(wb)
    cell = _sheet(snap)["cellData"][0][0]
    assert cell["v"] == "x"
    assert "bg" not in snap["styles"][cell["s"]]


def test_styled_empty_cells_are_emitted():
    """有样式无值的格（预留行边框、色带里的空格）必须产出，否则预览丢边框/丢色。

    但"纯空白"（只挂默认字体 size=11）不能产出——实测模板有 4 万余个这种格。
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "空格"
    ws["A1"] = "有值"
    ws["C1"] = "边界"                     # 让 B1 落入有值范围，作为"纯空白"反例
    ws["A2"].border = Border(bottom=Side(style="thin"))
    ws["A3"].fill = PatternFill(fill_type="solid", fgColor="FF0000")
    ws["A4"].alignment = Alignment(horizontal="center")

    snap = workbook_to_univer_snapshot(wb)
    cd = _sheet(snap)["cellData"]

    for row0, label in ((1, "带边框"), (2, "带填充"), (3, "带对齐")):
        assert "s" in cd[row0][0], f"{label}的空格应产出样式"
        assert "v" not in cd[row0][0], f"{label}的空格不应有值"
    assert 1 not in cd[0], "无任何可见样式的空白格不应产出"


def test_column_data_cropped_to_column_count_and_skips_group_keys():
    """越界列宽（Excel 幽灵列）永远渲染不到，属死重；分组列键无法转列号，必须跳过。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "裁剪"
    ws["A1"] = "x"                                    # columnCount 由 MIN_COL_COUNT 兜底为 12
    ws.column_dimensions["A"].width = 10
    ws.column_dimensions["Z"].width = 20              # 第 26 列，远超 columnCount
    ws.column_dimensions["A:C"] = ColumnDimension(ws, index="A:C")   # 分组列键

    snap = workbook_to_univer_snapshot(wb)
    sheet = _sheet(snap)
    assert sheet["columnCount"] == 12
    assert sheet["columnData"][0]["w"] == 75
    assert 25 not in sheet["columnData"], "越界列宽必须裁掉"


def test_real_template_row_count_is_faithful():
    """rowCount 取 max(有值范围, ws.max_row, MIN_ROW_COUNT)：表一模板 125 行、有值仅到 29 行。"""
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    by_name = {snap["sheets"][s]["name"]: snap["sheets"][s] for s in snap["sheetOrder"]}
    assert by_name["表一"]["rowCount"] == 125
    assert by_name["表二"]["rowCount"] == 125
    assert by_name["表五"]["rowCount"] == 133


def test_real_template_converts_without_error():
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    # 14 张模板表必须**按序**出现（名字、顺序、拼写都钉死）；合成的 _ext{n} 缓存表追加在后，
    # 不参与这条比对，故这里不钉死 sheet 总数（设计变动不必再改断言）。
    names = [snap["sheets"][sid]["name"] for sid in snap["sheetOrder"]]
    template_names = [n for n in names if not n.startswith("_ext")]
    assert template_names == EXPECTED_SHEETS


def test_real_template_default_font_color_is_black():
    """模板默认字体是 <color theme="1"/> = 黑字，把「黑字 88 : 白字 1」这一手测结论固化。

    若 theme 索引不做前两对交换，theme="1" 会被解析成 #FFFFFF（白字，白底白字不可见）。
    """
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    by_name = {snap["sheets"][s]["name"]: snap["sheets"][s] for s in snap["sheetOrder"]}
    cell = by_name["参数表"]["cellData"][1][2]
    assert cell["v"] == "建设项目名称"
    assert snap["styles"][cell["s"]]["cl"]["rgb"] == "#000000"


def test_real_template_hidden_sheets_are_flagged():
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    by_name = {snap["sheets"][s]["name"]: snap["sheets"][s] for s in snap["sheetOrder"]}
    # 模板里的 3 张隐藏表必须标 hidden=1，且**没有别的模板表被误标隐藏**（不钉死隐藏表绝对数量）。
    hidden_template = {n for n, s in by_name.items() if s["hidden"] and not n.startswith("_ext")}
    assert hidden_template == {"下拉表单", "信息填写表", "表三乙"}
    # 任何合成的 _ext* 缓存表也必须是隐藏表。
    assert all(s["hidden"] == 1 for n, s in by_name.items() if n.startswith("_ext"))


def test_real_template_values_are_json_safe():
    """Univer CellValue 只允许 string|number|boolean；一旦上游写进 datetime/Decimal，
    JSON 序列化会失败或静默变成文本，属难查的静默错误。"""
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    bad = []
    for sid, sheet in snap["sheets"].items():
        for row in sheet["cellData"].values():
            for cell in row.values():
                if "v" in cell and not isinstance(cell["v"], (str, int, float, bool)):
                    bad.append((sheet["name"], type(cell["v"]).__name__))
    assert not bad, f"出现不可 JSON 化的值类型: {bad[:5]}"


def test_font_family_is_converted():
    """模板主力字体是宋体；不转 ff 会让 Univer 用默认字体渲染。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "字体"
    ws["A1"] = "宋体"
    ws["A1"].font = Font(name="宋体", size=11)
    ws["B1"] = "Times"
    ws["B1"].font = Font(name="Times New Roman", size=9)

    snap = workbook_to_univer_snapshot(wb)
    sid = snap["sheetOrder"][0]
    cd = snap["sheets"][sid]["cellData"]
    s1 = snap["styles"][cd[0][0]["s"]]
    s2 = snap["styles"][cd[0][1]["s"]]
    assert s1.get("ff") == "宋体"
    assert s2.get("ff") == "Times New Roman"
    assert s1["ff"] != s2["ff"]


def test_font_name_is_a_style_dedup_dimension():
    """同字号同颜色、仅字体不同的两格必须落到不同 style id（ff 进了样式去重指纹）。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "字体去重"
    ws["A1"] = "甲"
    ws["A1"].font = Font(name="宋体", size=11, color="FF000000")
    ws["A2"] = "乙"
    ws["A2"].font = Font(name="Times New Roman", size=11, color="FF000000")

    snap = workbook_to_univer_snapshot(wb)
    cd = _sheet(snap)["cellData"]
    assert cd[0][0]["s"] != cd[1][0]["s"], "仅字体不同的两格不得复用同一样式"
    assert len(snap["styles"]) == 2


def test_font_family_omitted_when_name_missing():
    """未显式设字体（font.name 为 None）时不能产出空的 ff 字段。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "无字体"
    ws["A1"] = "x"
    ws["A1"].font = Font(bold=True)     # openpyxl：显式覆盖后 name 为 None

    snap = workbook_to_univer_snapshot(wb)
    style = snap["styles"][_sheet(snap)["cellData"][0][0]["s"]]
    assert "ff" not in style
    assert style.get("bl") == 1


def test_real_template_param_sheet_header_font_is_songti():
    """真实模板「参数表」B1='基本情况' 的字体应为宋体。"""
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    by_name = {snap["sheets"][s]["name"]: snap["sheets"][s] for s in snap["sheetOrder"]}
    cell = by_name["参数表"]["cellData"][0][1]      # openpyxl B1 → 0 基 (0,1)
    assert cell["v"] == "基本情况"
    assert snap["styles"][cell["s"]]["ff"] == "宋体"


def test_real_template_material_sheet_bad_freeze_is_sanitized():
    """模板「表四主材」的冻结窗格在 xlsx 里被误设为 C104（ySplit=103）：
    冻结区吞掉整个数据区，Univer 里这张表没有滚动条、无法滚动（用户实测）。
    模板文件有 md5 守护不能改，转换器须把它修正为 C9（表头 1–8 行 + A/B 列）。
    """
    wb = load_workbook(str(get_template_path()), data_only=False)
    # 原始 xlsx 里确实是坏值 C104（若模板将来有人修好，这条前置断言会提醒同步调整修正逻辑）
    assert wb["表四主材"].freeze_panes == "C104"
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    by_name = {snap["sheets"][s]["name"]: snap["sheets"][s] for s in snap["sheetOrder"]}
    material = by_name["表四主材"]
    assert material["freeze"] == {"xSplit": 2, "ySplit": 8, "startRow": 8, "startColumn": 2}
    # 其它表的冻结不受影响（表四设备自带合法的 B12）
    assert by_name["表四设备"]["freeze"]["ySplit"] == 11
