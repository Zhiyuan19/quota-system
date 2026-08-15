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


def test_over_capacity_raises():
    import pytest
    wb = _wb()
    mats = [_mat(name=f"item{i}") for i in range(99)]
    with pytest.raises(ValueError, match="数据区不足"):
        write_table_4_material(wb, mats, project_name="")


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
