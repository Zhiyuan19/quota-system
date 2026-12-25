"""临时部署（预部署）识别：正式机房与临时机房分开记，未被识别到的条目要报出来。

真实场景（万卡智算池设计图纸）：一批设备先临时装在 A1栋4F综合机房12，
正式再装到 A3栋；旧逻辑会把 A1 当成正式机房，导致 A3 的安装量丢失、
临时段的安装/拆除也不体现。
"""
import pytest
from openpyxl import Workbook

from app.agent.classifier import initial_classify
from app.scripts.generate_budget import RackParser, _guess_temp_type


def _build(tmp_path, sheets: dict[str, list[list]], name="rack.xlsx") -> str:
    wb = Workbook()
    wb.remove(wb.active)
    for sn, rows in sheets.items():
        ws = wb.create_sheet(sn[:31])
        for row in rows:
            ws.append(row)
    path = tmp_path / name
    wb.save(path)
    return str(path)


BASE = {
    "设备清单": [
        ["序号", "设备名称", "规格型号", "数量", "单位"],
        [1, "GPU 服务器", "APGC", 10, "台"],
        [2, "万兆管理汇聚交换机", "S6805", 4, "台"],
    ],
    "机架功耗表（A3栋3F数据机房01）": [
        ["机柜编号", "设备名称", "厂家型号", "备注"],
        ["01-01", "GPU服务器-1", "APGC", "新增"],
        ["01-02", "GPU服务器-2", "APGC", "新增"],
    ],
    "临时部署设备（A1栋4F综合机房12）": [
        ["序号", "设备类型", "厂家型号", "单位", "数量", "备注"],
        [1, "GPU服务器", "APGC", "台", 2, "方案调整，新增"],
        [2, "通算服务器", "R4930", "台", 67, "除6台高速存储"],
    ],
    "机架功耗表（A1栋4F综合机房12）": [
        ["机柜编号", "设备名称", "厂家型号", "备注"],
        ["12-01", "GPU服务器-1", "APGC", "临时"],
        ["12-02", "GPU服务器-2", "APGC", "临时"],
    ],
}


def test_temp_sheet_parsed(tmp_path):
    p = _build(tmp_path, BASE)
    parser = RackParser(p, load_power=False)
    items = parser.get_temp_deployment()
    assert [i["name"] for i in items] == ["GPU服务器", "通算服务器"]
    assert items[0]["quantity"] == 2
    assert items[0]["room"] == "A1栋4F综合机房12"       # 从 sheet 名括号里取
    assert items[1]["remark"] == "除6台高速存储"


def test_formal_room_wins_over_temp_room(tmp_path):
    p = _build(tmp_path, BASE)
    eqs = RackParser(p).get_equipment()
    gpu = next(e for e in eqs if e["name"] == "GPU 服务器")
    # 正式机房是 A3，不是临时的 A1
    assert "A3栋3F数据机房01" in gpu["room"]
    assert gpu["deploy_phase"] == "temporary"
    assert gpu["room_temp"] == "A1栋4F综合机房12"
    assert gpu["temp_quantity"] == 2


def test_device_without_temp_marked_formal(tmp_path):
    p = _build(tmp_path, BASE)
    eqs = RackParser(p).get_equipment()
    sw = next(e for e in eqs if e["name"] == "万兆管理汇聚交换机")
    assert sw.get("deploy_phase") == "formal"
    assert not sw.get("room_temp")


def test_unmatched_temp_items_reported(tmp_path):
    """临时清单里对不上设备清单的条目仍会被单独记下（仅用于展示，不影响计列）。

    现行口径（2026-11-12）：临时清单全量计列，对不上也照算，所以这里只是
    「有没有对上」的观测值，不再是「要不要问用户」的开关。
    """
    p = _build(tmp_path, BASE)
    parser = RackParser(p)
    parser.get_equipment()
    unmatched = parser.get_temp_unmatched()
    assert [u["name"] for u in unmatched] == ["通算服务器"]
    assert unmatched[0]["quantity"] == 67


def test_no_temp_sheet_no_flag(tmp_path):
    sheets = {k: v for k, v in BASE.items() if not k.startswith("临时部署") and "A1栋" not in k}
    p = _build(tmp_path, sheets, name="plain.xlsx")
    eqs = RackParser(p).get_equipment()
    assert all(e.get("deploy_phase") == "formal" for e in eqs)
    assert RackParser(p).get_temp_deployment() == []


# ── 临时清单条目 → 设备类型（缩写要对得上设备清单里的写法） ──

POOL = [
    {"name": "核心交换机(DSW)", "equipment_type": "switch", "grade": "high"},
    {"name": "25GE接入交换机(25GE-ASW)", "equipment_type": "switch", "grade": "low"},
    {"name": "GPU 服务器 APGC", "equipment_type": "server", "grade": "high"},
    {"name": "分光器", "equipment_type": "", "grade": "mid"},
]


@pytest.mark.parametrize("temp_name,expect", [
    ("DSW", ("switch", "high")),                      # 缩写 ↔ 带括号全名
    ("25GE接入交换机(ASW)", ("switch", "low")),         # 型号前缀写法不同，靠 token 交集
    ("GPU服务器", ("server", "high")),                  # 归一化后同名
])
def test_guess_temp_type_matches_device_list(temp_name, expect):
    """清单里是缩写、设备清单里是同款全名 —— 要能沿用设备清单的类型与等级。

    等级不能靠猜：套哪档定额由 grade 决定，猜错就是整段工程量按错档算。
    """
    assert _guess_temp_type(temp_name, POOL) == expect


def test_guess_temp_type_splitter_by_classifier():
    """设备清单里没有可参照的分光器时，分类器要能认出来（TXL7-028 光分路器）。"""
    assert _guess_temp_type("分光器（CSWOPS）", POOL) == ("optical_splitter", "")
    assert initial_classify("分光器") == ("optical_splitter", "")
    assert initial_classify("光分路器") == ("optical_splitter", "")


def test_guess_temp_type_unknown_returns_empty():
    """认不出来时返回空，由上层报未匹配，不能瞎套一条定额。"""
    assert _guess_temp_type("外星设备XYZ", POOL) == ("", "")
