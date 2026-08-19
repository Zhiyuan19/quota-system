"""write_table_4_material: 复用模板表四主材 sheet 的单元测试。"""
from pathlib import Path
from openpyxl import load_workbook

TEMPLATE = Path(__file__).resolve().parents[1] / "app" / "templates" / "预算模板.xlsx"
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.scripts.generate_budget import write_table_4_material  # noqa: E402


def _mat(supply_type="甲供材料", category="光缆", name="多模光纤", qty=4, price=0, spec="LC-OS2", unit="条"):
    return {
        "material_name": name, "material_spec": spec, "unit": unit,
        "quantity": qty, "unit_price": price,
        "supply_type": supply_type, "material_category": category, "remark": "",
    }


def _wb():
    return load_workbook(str(TEMPLATE), data_only=False)


def test_reuses_template_without_deleting_sheet():
    wb = _wb()
    mats = [_mat(category="光缆"), _mat(category="电缆"), _mat(category="塑料"),
            _mat(category="木材"), _mat(category="水泥"), _mat(category="其他")]
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["A1"].value == '="国内器材"&概算预算&"表（表四）甲"'
    assert ws["I6"].value == "X"  # 罗马数字行保留
    # 公式列第10行不被覆写
    assert ws["G10"].value == "=E10*F10"
    assert ws["H10"].value == "=G10*0.13"
    assert ws["I10"].value == "=G10+H10"

def test_writes_materials_into_data_region_rows10_plus():
    wb = _wb()
    mats = [_mat(category="光缆"), _mat(category="电缆")]
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["A10"].value == 1
    assert ws["B10"].value == "多模光纤"
    assert ws["A11"].value == 2
    assert ws["B11"].value == "多模光纤"
    assert ws["G10"].value == "=E10*F10"

def test_does_not_touch_summary_region():
    wb = _wb()
    mats = [_mat(category="光缆")]
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["B109"].value == "甲供材料小计"  # 汇总区标题未动
    assert ws["G109"].value == '=ROUND(SUMIFS($G$9:$G$107,$J$9:$J$107,"甲供材料"),2)'

from app.scripts.generate_budget import _normalize_material_category





# ── 表五工程用电：功耗表 sheet 总功耗计算 ──

def _make_power_drawing(path, sheets):
    """构造测试用功耗表图纸。

    sheets: dict[sheet名, rows]；每行是列值列表：
      [机柜编号, 设备, 厂家型号, 数量, 单位, 单台功耗, 功耗小计, 机柜总功耗, ..., 备注]
    备注列（index 14）可放 原有设备/新增设备/搬迁设备 等状态标记。
    """
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for sn, rows in sheets.items():
        ws = wb.create_sheet(sn)
        for r in rows:
            ws.append(r)
    wb.save(str(path))
    return path


def test_power_sheet_mixed_original_counts_only_new_migrated():
    """有原有设备标记 → 只累加 新增设备/搬迁设备 的功耗。

    机柜 09-01（原有，整柜跳过）；15-01（整柜新增：功耗列写/但有机柜总功耗，
    应计入机柜总功耗）；02-05（混合：原有+搬迁，只加搬迁设备功耗小计）。
    """
    from tempfile import NamedTemporaryFile, mkdtemp
    import os
    from app.scripts.generate_budget import compute_power_sheet_totals

    d = mkdtemp()
    path = os.path.join(d, "drawing.xlsx")
    rows = [
        ["机柜编号", "设备", "厂家型号", "数量", "单位", "单台功耗", "功耗小计", "机柜总功耗", "", "", "", "", "", "", "备注"],
        ["09-01", "老交换机", "M1", 1, "台", 100, 100, 500, "", "", "", "", "", "", "原有设备"],
        ["15-01", "新GPU服务器", "G1", 1, "台", "/", "/", 54000, "", "", "", "", "", "", "新增设备"],
        ["", "新GPU服务器2", "G2", 1, "台", "/", "/", "", "", "", "", "", "", "", "新增设备"],
        ["02-05", "老路由器", "R1", 1, "台", 100, 100, 8000, "", "", "", "", "", "", "原有设备"],
        ["", "搬迁Spine", "S1", 1, "台", 3000, 3000, "", "", "", "", "", "", "", "搬迁设备"],
    ]
    _make_power_drawing(path, {"功耗表": rows})
    totals = compute_power_sheet_totals(path)
    # 15-01 整柜新增 → 机柜总功耗 54000；02-05 混合 → 搬迁设备 3000
    assert totals == [("功耗表", 57000.0)], totals


def test_power_sheet_brand_new_counts_all_rack_totals():
    """全新 sheet（无原有设备标记）→ 累加全部机柜总功耗。"""
    import os
    from tempfile import mkdtemp
    from app.scripts.generate_budget import compute_power_sheet_totals

    d = mkdtemp()
    path = os.path.join(d, "drawing.xlsx")
    rows = [
        ["机柜编号", "设备", "厂家型号", "数量", "单位", "单台功耗", "功耗小计", "机柜总功耗"],
        ["01-01", "新设备A", "X1", 1, "台", 100, 100, 7001],
        ["01-02", "新设备B", "X2", 1, "台", 200, 200, 7802],
    ]
    _make_power_drawing(path, {"风冷舱功耗表": rows})
    totals = compute_power_sheet_totals(path)
    assert totals == [("风冷舱功耗表", 14803.0)], totals




def test_power_fuzzy_header_matching_rack_total_variants():
    """表头模糊匹配：机架总功耗 代替 机柜总功耗、列顺序不同、表头不在首行。

    - 表头在第 3 行（前两行是标题/说明）
    - 机柜编号列在第 2 列、设备列在第 1 列（顺序与默认布局相反）
    - 总功耗列名写作"机架总功耗"（用户提到的变体）
    """
    import os
    from tempfile import mkdtemp
    from app.scripts.generate_budget import compute_power_sheet_totals

    d = mkdtemp()
    path = os.path.join(d, "drawing.xlsx")
    rows = [
        ["A2栋四层综合机房06功耗表", "", "", "", "", "", "", "", ""],
        ["（单位：W）", "", "", "", "", "", "", "", ""],
        ["设备", "机柜编号", "厂家型号", "数量", "单位", "单台功耗", "功耗小计", "机架总功耗", "备注"],
        ["新GPU-1", "15-06", "G1", 1, "台", "/", "/", 54000, "新增设备"],
        ["新GPU-2", "", "G2", 1, "台", "/", "/", "", "新增设备"],
        ["老交换机", "09-02", "M1", 1, "台", 100, 100, 11032, "原有设备"],
    ]
    _make_power_drawing(path, {"功耗表": rows})
    totals = compute_power_sheet_totals(path)
    # 15-06 整柜新增 → 机架总功耗 54000；09-02 原有 → 跳过
    assert totals == [("功耗表", 54000.0)], totals

def test_power_no_sheet_returns_empty():
    import os
    from tempfile import mkdtemp
    from app.scripts.generate_budget import compute_power_sheet_totals
    d = mkdtemp()
    path = os.path.join(d, "drawing.xlsx")
    _make_power_drawing(path, {"设备清单": [["a", "b"]]})
    assert compute_power_sheet_totals(path) == []
    assert compute_power_sheet_totals(os.path.join(d, "missing.xlsx")) == []

def test_normalize_material_category_helper():
    assert _normalize_material_category(None) == "其他"
    assert _normalize_material_category("") == "其他"
    assert _normalize_material_category("电路") == "电缆"
    assert _normalize_material_category("光缆") == "光缆"
    assert _normalize_material_category("电缆") == "电缆"
    assert _normalize_material_category("塑料") == "塑料"
    assert _normalize_material_category("木材") == "木材"
    assert _normalize_material_category("水泥") == "水泥"
    assert _normalize_material_category("其他") == "其他"
    assert _normalize_material_category("奇怪类型") == "其他"
    assert _normalize_material_category(" 光缆 ") == "光缆"  # strip 空白


def test_write_table_4_material_passes_through_category_when_already_normalized():
    # write_table_4_material 本身不做归一(归一在装配段); 这里直接验证透传
    wb = _wb()
    mats = [{"material_name": "x", "material_spec": "", "unit": "条", "quantity": 1, "unit_price": 0,
             "supply_type": "甲供材料", "material_category": "电缆", "remark": ""}]
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["L10"].value == "电缆"


def _dn(wb, name):
    return wb.defined_names[name].attr_text


def test_over_capacity_inserts_rows_in_jia_segment():
    # 原 test_over_capacity_raises：>98 条不再 raise，改为甲供段内插行
    wb = _wb()
    mats = [_mat(name=f"item{i}") for i in range(99)]  # 全甲供，超 81 行预留 18 行
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    # 甲供预留 r10-90 填满，溢出 18 行插在 r91..108
    assert ws["A10"].value == 1
    assert ws["A90"].value == 81
    assert ws["A91"].value == 82
    assert ws["A108"].value == 99
    assert ws["B108"].value == "item98"
    # 插行行公式 + 0.00 格式
    assert ws["G108"].value == "=E108*F108"
    assert ws["H108"].value == "=G108*0.13"
    assert ws["I108"].value == "=G108+H108"
    for col in ("F", "G", "H", "I"):
        assert ws[f"{col}108"].number_format == "0.00", col
    # 插行行 J（SUMIFS 判别列）必须写
    assert ws["J108"].value == "甲供材料"
    # SUMIFS 终点 = 最后数据行 108（汇总区整体下移 18 行：109 → 127）
    assert ws["B127"].value == "甲供材料小计"
    assert ws["G127"].value == '=ROUND(SUMIFS($G$9:$G$108,$J$9:$J$108,"甲供材料"),2)'
    assert '$G$9:$G$108' in ws["G128"].value  # 光缆运杂费_甲供
    # G119(甲供总计) → 137，SUM 起讫 = 甲供小计行..采购信息处理费行
    assert ws["B137"].value == "甲供总计"
    assert ws["G137"].value == "=ROUND(SUM(G127:G136),2)"
    # 定义名称移位
    assert _dn(wb, "表四主材.甲供总计.公式1") == "表四主材!$G$137"
    assert _dn(wb, "表四主材.乙供总计.公式1") == "表四主材!$G$149"
    assert _dn(wb, "表四主材.总计.公式1") == "表四主材!$G$151"


def test_yi_segment_overflow_inserts_rows():
    # 乙供紧接甲供末尾（保留原紧凑布局），只有把乙供段末行 95 挤满才插行：
    # 81 甲供占满 r10-90 → 空行 91 → 乙供 r92-95 → 溢出 2 条插在 96/97
    wb = _wb()
    mats = ([_mat(supply_type="甲供材料", name=f"j{i}") for i in range(81)]
            + [_mat(supply_type="乙供材料", name=f"y{i}") for i in range(6)])
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["A10"].value == 1
    assert ws["A90"].value == 81
    assert ws["A91"].value is None          # 段间空行保持
    # 序号全局连续
    assert [ws[f"A{r}"].value for r in range(92, 98)] == [82, 83, 84, 85, 86, 87]
    assert ws["J97"].value == "乙供材料"
    assert ws["G97"].value == "=E97*F97"
    assert ws["I97"].value == "=G97+H97"
    for col in ("F", "G", "H", "I"):
        assert ws[f"{col}97"].number_format == "0.00", col
    # 最后数据行 97 ≤ 107，SUMIFS 终点走移位（107+2）
    assert ws["B111"].value == "甲供材料小计"
    assert '$G$9:$G$109' in ws["G111"].value
    # 甲供总计（119 → 121）显式重写
    assert ws["B121"].value == "甲供总计"
    assert ws["G121"].value == "=ROUND(SUM(G111:G120),2)"
    assert _dn(wb, "表四主材.乙供小计.公式1") == "表四主材!$G$123"


def test_both_segments_overflow():
    wb = _wb()
    mats = ([_mat(supply_type="甲供材料", name=f"j{i}") for i in range(83)]
            + [_mat(supply_type="乙供材料", name=f"y{i}") for i in range(6)])
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    # 甲供：10-90 + 插 91,92
    assert ws["A92"].value == 83
    assert ws["B92"].value == "j82"
    # 段间空行随甲供插行下移到 93
    assert ws["A93"].value is None
    assert ws["B93"].value is None
    # 乙供：94-97（段末 95+2=97）+ 插 98,99；序号连续
    assert [ws[f"A{r}"].value for r in range(94, 100)] == [84, 85, 86, 87, 88, 89]
    assert ws["J99"].value == "乙供材料"
    assert ws["G99"].value == "=E99*F99"
    # last_data_row 99 ≤ 107 → 终点移位 107+4
    assert ws["B113"].value == "甲供材料小计"
    assert '$G$9:$G$111' in ws["G113"].value
    assert ws["G123"].value == "=ROUND(SUM(G113:G122),2)"   # 甲供总计 119+4


def test_all_yi_empty_jia_sets_g119_zero():
    # 无甲供时乙供从 DATA_FIRST+1 起（保留紧凑布局），86 条撑到段末 95 后插行
    wb = _wb()
    mats = [_mat(supply_type="乙供材料", name=f"y{i}") for i in range(86)]
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["A10"].value is None          # 甲供段全空
    assert [ws[f"A{r}"].value for r in range(11, 17)] == [1, 2, 3, 4, 5, 6]
    assert ws["A95"].value == 85            # 段末最后一条预留行
    assert ws["A96"].value == 86            # 溢出插行
    assert ws["G96"].value == "=E96*F96"
    assert ws["B120"].value == "甲供总计"    # 119 + 1 插行
    assert ws["G120"].value == "=0"          # 无甲供数据


def test_no_overflow_keeps_template_formulas_untouched():
    wb = _wb()
    mats = [_mat(supply_type="甲供材料")] * 3 + [_mat(supply_type="乙供材料")] * 4
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["G109"].value == '=ROUND(SUMIFS($G$9:$G$107,$J$9:$J$107,"甲供材料"),2)'
    assert ws["G119"].value == "=ROUND(SUM(G107:G118),2)"
    assert ws["G131"].value == "=ROUND(SUM(G121:G130),2)"
    assert _dn(wb, "表四主材.甲供总计.公式1") == "表四主材!$G$119"


def test_template_file_md5_unchanged():
    import hashlib
    wb = _wb()
    write_table_4_material(wb, [_mat(name=f"i{i}") for i in range(120)], project_name="")
    assert hashlib.md5(TEMPLATE.read_bytes()).hexdigest() == "984efd101822747922aada1f72cc74bb"


def test_equipment_v2_category_two_overflow_subtotal_2_6():
    from app.scripts.generate_budget import write_table_4_equipment_v2
    wb = _wb()
    cfg = {'logistics_rate': 0.05, 'warehouse_rate': 0.03, 'delivery_rate': 0.02,
           'e2e_delivery_rate': 0.01, 'wh2_rate': 0.03, 'delivery2_rate': 0.004}
    eq = [{'equipment_name': f'设备{i}', 'equipment_spec': '', 'unit': '台',
           'quantity': 1, 'unit_price': 100, 'material_code': '',
           'needs_installation': True, 'equipment_category': '二', 'remark': ''}
          for i in range(53)]  # 51 预留 + 2 溢出
    write_table_4_equipment_v2(wb, eq, cfg)
    ws = wb["表四设备"]
    # 溢出 2 行插在 2.6 末尾(115/116)，小计2.6 由 116 → 118
    assert ws["B118"].value == "小计2.6"
    assert ws["G118"].value == "=SUM(G113:G116)"   # 2.6 实际数据行，不含模板 spacer
    assert ws["H118"].value == "=SUM(H113:H116)"
    assert ws["I118"].value == "=SUM(I113:I116)"
    # 其他 2.x 小计按实际数据行重写（去掉模板 SUM 里的多余空行）
    assert ws["G77"].value == "=SUM(G54:G75)"
    assert ws["G102"].value == "=SUM(G80:G100)"
    # 合计/小计一 引用移位后的小计行
    assert ws["B123"].value == "小计一"
    assert ws["G123"].value == "=SUM(G46,G51,G77,G102,G110,G118)"
    assert ws["G116"].value == "=F116*E116"


def test_written_row_unit_price_format_shows_0_not_dash():
    # 回归: 模板数据区 F/G/H/I 是会计格式(_ * #,##0.00_; ... "-")，会把 0 显示成横杠"-"。
    # 写入数据行时必须把 F/G/H/I 数字格式改为普通 0.00，让单价即使为 0 也显示 0.00 而非 -。
    wb = _wb()
    mats = [_mat(category="光缆", price=0, qty=4)]
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    # 值写入了
    assert ws["F10"].value == 0
    assert ws["E10"].value == 4
    # 格式不再是会计格式(会计格式第三段把零显示成 -)；应为普通两位小数
    assert ws["F10"].number_format == "0.00", ws["F10"].number_format
    assert ws["G10"].number_format == "0.00", ws["G10"].number_format
    assert ws["H10"].number_format == "0.00", ws["H10"].number_format
    assert ws["I10"].number_format == "0.00", ws["I10"].number_format
    # 公式仍保留(G/H/I 不覆写成值)
    assert ws["G10"].value == "=E10*F10"


def test_equipment_v2_price_cols_use_0_00_format():
    # 回归: 表四设备数据行 F/G/H/I(单价/合计/增值税/含税) 必须用普通 0.00 格式，
    # 避免模板会计格式(_ * #,##0.00_; ... "-")把 0 显示成横杠；不同行的模板格式参差
    # (会计/General/#,##0.00) 会导致"有的-有的0"。统一为 0.00。
    from app.scripts.generate_budget import write_table_4_equipment_v2
    wb = _wb()
    cfg = {'logistics_rate':0.05,'warehouse_rate':0.03,'delivery_rate':0.02,
            'e2e_delivery_rate':0.01,'wh2_rate':0.03,'delivery2_rate':0.004}
    eq = [{'equipment_name': '测试设备', 'equipment_spec': '', 'unit': '台',
           'quantity': 2, 'unit_price': 0, 'material_code': '',
           'needs_installation': True, 'equipment_category': '二', 'remark': ''}]
    write_table_4_equipment_v2(wb, eq, cfg)
    ws = wb["表四设备"]
    # 单个 category 二 设备落到模板预置行 44
    assert ws["F44"].value == 0
    assert ws["E44"].value == 2
    for col, name in [(6, 'F'), (7, 'G'), (8, 'H'), (9, 'I')]:
        cell = ws.cell(row=44, column=col)
        assert cell.number_format == "0.00", f'{name}44 fmt={cell.number_format!r}'
    # 公式保留(G44 仍是公式)
    assert ws["G44"].value == "=F44*E44"


def test_supply_type_written_into_J_for_sumifs_match():
    # 关键 bug 回归：supply_type 必须写进 J 列（SUMIFS 判别列）才能命中
    # 汇总公式; K 列为备注。甲供段写在数据区起始行 10；乙供段在段间留空行后。
    wb = _wb()
    # 甲供 → J10（与模板预置/汇总 SUMIFS 匹配所需的关键判别值）
    mats = [_mat(supply_type="甲供材料", category="光缆"),
            _mat(supply_type="乙供材料", category="电缆")]
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["J10"].value == "甲供材料"   # J = 供货类型（SUMIFS 判别）
    assert ws["L10"].value == "光缆"        # L = 主材类型
    assert ws["K10"].value == ""            # K = 备注（默认空）
    # 乙供段：段间留一空行(11)，故乙供落在 12
    assert ws["J12"].value == "乙供材料"
    assert ws["L12"].value == "电缆"
    assert ws["G109"].value.startswith("=ROUND(SUMIFS")  # 汇总公式保留
