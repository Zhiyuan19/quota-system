"""quota 工具泛化能力回归测试。

背景：这些工具原先把 sheet 名、列序号、楼层楼栋词表写死（如「功耗表」必须叫这个名字、
设备名在第 1 列、搬迁对照表固定取第 5/9 列、楼层只认二~五楼、楼栋只认 A1/A2/A3 栋），
换一家设计院或换一份图纸就失效。下面锁定泛化后的契约：
  · 表名按别名正则匹配，一张图纸可以有 0..N 张同类表；
  · 列按表头文本定位，列序可以任意打乱；
  · 机房按 (楼栋, 楼层, 机房号) 归一后比较，不依赖固定词表；
  · 认不出来就不猜（返回空），不硬套位置兜底。
"""
import sys
from pathlib import Path

import pandas as pd
import pytest

_BACKEND = Path(__file__).resolve().parents[1]
_HERMES = _BACKEND / "app" / "agent" / "hermes"
for p in (str(_HERMES), str(_BACKEND)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.agent.classifier import initial_classify  # noqa: E402
from tools.quota import _sheet_utils as su  # noqa: E402
from tools.quota.quota_boards import count_boards_in_sheet  # noqa: E402
from tools.quota.quota_equipment import _relocation_names  # noqa: E402
from tools.quota.quota_rooms import _parse_power_tables, _infer_rooms  # noqa: E402
from tools.quota.quota_budget import _infer_material_category  # noqa: E402


def _build(tmp_path, sheets: dict[str, list[list]], name: str = "t.xlsx") -> str:
    """用 openpyxl 造一个最小 xlsx（sheet 名 → 行列表）"""
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for sn, rows in sheets.items():
        ws = wb.create_sheet(sn[:31])
        for row in rows:
            ws.append(row)
    path = tmp_path / name
    wb.save(path)
    return str(path)


# ── 表名 / 机房名归一 ────────────────────────────────────────
@pytest.mark.parametrize("sheet_name", [
    "功耗表", "机架功耗表（A3栋3F数据机房01）", "机柜功率表", "机房用电统计表", "风冷舱功耗表",
])
def test_power_sheet_aliases(sheet_name):
    assert su.is_sheet(sheet_name, "power")


@pytest.mark.parametrize("sheet_name", [
    "布线表", "业务布线表（A3栋3F数据机房01）", "带外布线表", "RASW到GPU布线表", "线缆表", "跳线表",
])
def test_cabling_sheet_aliases(sheet_name):
    assert su.is_sheet(sheet_name, "cabling")


@pytest.mark.parametrize("text,expected", [
    ("A2栋四层综合机房06", ("A2", 4, "06")),
    ("知识城A3栋3楼综合机房01", ("A3", 3, "01")),
    ("A3栋3F数据机房01", ("A3", 3, "01")),
    ("301机房", ("", 3, "01")),       # 3 位号码 = 楼层 + 机房号
    ("B1栋地下1层机房02", ("B1", -1, "02")),
    ("A1栋404", ("A1", 4, "04")),
])
def test_room_key_variants(text, expected):
    assert su.room_key(text) == expected


def test_same_room_across_writings():
    assert su.same_room("A3栋3F数据机房01", "知识城A3栋3楼综合机房01")
    assert su.same_room("A2栋四层综合机房06", "粤港澳大湾区一体化数据中心A2栋4层综合机房06")
    assert not su.same_room("A3栋3F数据机房01", "A3栋3F数据机房02")


def test_floor_and_building_not_hardcoded():
    """楼层/楼栋不再写死「二楼..五楼」「A1/A2/A3 栋」"""
    assert su.floor_no("十一层") == 11
    assert su.floor_no("12F") == 12
    assert su.building_of("B7栋5F") == "B7"
    assert su.building_of("SEG1-401") == ""          # 型号里的字母数字不能被当楼栋
    assert su.building_of("C3座3楼", require_unit=True) == "C3"


# ── 表头驱动取列 ────────────────────────────────────────────
def test_find_header_row_and_cols_by_text():
    rows = [
        ["", "某机房说明"],
        ["备注", "设备功耗(W)", "上架设备名称", "所属DC舱", "设备型号", "机架号"],
        ["新增设备", 760, "GPU服务器-1", "DC舱1", "R4930 G7", "01-01"],
    ]
    hdr = su.find_header_row(rows, [["机架号", "机柜编号"], ["设备名称", "设备", "网元"]])
    assert hdr == 1
    header = rows[hdr]
    assert su.col_of(header, ["上架设备名称", "设备名称"]) == 2
    assert su.col_of(header, ["设备型号", "厂家型号"]) == 4
    assert su.col_of(header, ["机架号", "机柜编号"]) == 5


# ── 功耗表解析：列序打乱 + 一个机房一张表 ────────────────────
def test_power_table_reordered_columns(tmp_path):
    path = _build(tmp_path, {
        "机架功耗表（A3栋3F数据机房01）": [
            ["", "知识城A3栋3楼综合机房01"],
            ["备注", "设备功耗(W)", "上架设备名称", "所属DC舱", "设备型号", "机架号", "数量"],
            ["新增设备", 760, "GPU服务器-1", "DC舱1", "R4930 G7", "01-01", 1],
            ["", 760, "GPU服务器-2", "", "R4930 G7", "01-02", 1],
            ["原有设备", 500, "存储服务器-1", "", "AS5300", "01-03", 1],
        ],
    })
    recs = _parse_power_tables(path, pd.ExcelFile(path).sheet_names)
    assert [r["raw_name"] for r in recs] == ["GPU服务器-1", "GPU服务器-2", "存储服务器-1"]
    assert {r["room"] for r in recs} == {"知识城A3栋3楼综合机房01"}
    assert {r["model"] for r in recs} == {"R4930 G7", "AS5300"}
    assert recs[0]["status"] == "新增"
    assert recs[2]["status"] == "原有"


def test_power_table_multi_segment_one_sheet(tmp_path):
    """老模板：一张功耗表里按机房分段（段落标题行写机房名）"""
    path = _build(tmp_path, {
        "功耗表": [
            ["粤港澳大湾区一体化数据中心A2栋四层综合机房06"],
            ["机柜编号", "设备", "厂家型号", "数量"],
            ["01-01", "25G交换机-1", "S6850", 1],
            ["A2栋二层综合机房02"],
            ["机柜编号", "设备", "厂家型号", "数量"],
            ["02-01", "GPU服务器-1", "R5500", 1],
        ],
    })
    recs = _parse_power_tables(path, pd.ExcelFile(path).sheet_names)
    rooms = {r["raw_name"]: r["room"] for r in recs}
    assert rooms["25G交换机-1"].endswith("A2栋四层综合机房06")
    assert "A2栋二层综合机房02" in rooms["GPU服务器-1"]


def test_power_summary_sheet_ignored(tmp_path):
    """「机房机柜功耗统计」是汇总视图（DC舱/总计功耗行），不能当设备来源"""
    path = _build(tmp_path, {
        "机房机柜功耗统计": [
            ["", "A3栋3F综合机房01"],
            ["", "DC舱1", "机架编号", "机柜功耗"],
            ["", "DC舱1", "01-01", 1000],
            ["", "总计功耗", "", 1234],
        ],
    })
    assert _parse_power_tables(path, pd.ExcelFile(path).sheet_names) == []


# ── 接口板：表头别名 + 并排列组 + 空槽标记 ───────────────────
def _df(rows):
    return pd.DataFrame(rows)


def test_boards_parallel_groups_and_aliases():
    df = _df([
        ["GPU服务器-1", "", "", "GPU服务器-2", ""],
        ["槽位", "板卡名称", "", "插槽", "单板"],
        [1, "GE板卡A", "", 1, "10GE板卡X"],
        [2, "GE板卡B", "", 2, "空"],
        [3, "空", "", 3, "10GE板卡Y"],
        ["", "", "", 4, "-"],
    ])
    assert count_boards_in_sheet(df, device_prefix="GPU服务器") == 4


def test_boards_header_below_row_10():
    """表头不一定在前 10 行，前面可能是说明/封面"""
    rows = [["装架图说明"]] * 12 + [
        ["服务器A", ""],
        ["槽位", "板卡名称"],
        [1, "板卡1"],
        [2, "板卡2"],
    ]
    assert count_boards_in_sheet(_df(rows), device_prefix="服务器A") == 2


def test_boards_other_device_not_counted():
    df = _df([
        ["服务器A", "", "服务器B", ""],
        ["槽位", "板卡名称", "槽位", "板卡名称"],
        [1, "板卡1", 1, "板卡X"],
        [2, "板卡2", 2, "板卡Y"],
    ])
    assert count_boards_in_sheet(df, device_prefix="服务器A") == 2


# ── 搬迁对照表：不写死列号、不误取图纸类 sheet ───────────────
def test_relocation_sheet_column_by_header(tmp_path):
    path = _build(tmp_path, {
        "割接对照表": [
            ["序号", "搬迁前机房名称", "搬迁前设备名称", "搬迁后机房名称", "搬迁后设备名称", "设备型号"],
            [1, "A2栋二层综合机房02", "old-sw-1", "A2栋四层综合机房06", "new-sw-1", "S6850"],
        ],
    })
    names = _relocation_names(path)
    assert "new-sw-1" in names and "old-sw-1" in names
    assert "S6850" not in names          # 型号列不是设备名列


def test_relocation_ignores_drawing_sheet(tmp_path):
    """「机柜正视图（搬迁拆除）」里有「搬迁至…」文字，但不是清单表"""
    path = _build(tmp_path, {
        "机柜正视图（搬迁拆除）": [
            ["37U", "BMGW网关服务器-1 四川虹信 TG225B1", "37U", "搬迁至A2栋4楼综合机房06"],
        ],
    })
    assert _relocation_names(path) == set()


# ── 机房推断端到端 ──────────────────────────────────────────
def test_infer_rooms_end_to_end(tmp_path):
    from app.agent.models import AgentSession
    from app.agent.hermes_adapter import session_ctx

    path = _build(tmp_path, {
        "设备清单": [
            ["序号", "设备名称", "规格型号", "数量", "单位"],
            [1, "GPU服务器", "H3C R4930 G7", 4, "台"],
            [2, "核心交换机", "华为 CE16808", 2, "台"],
        ],
        "机架功耗表（A3栋3F数据机房01）": [
            ["", "知识城A3栋3楼综合机房01"],
            ["备注", "上架设备名称", "厂家型号", "机架号"],
            ["新增设备", "GPU服务器-1", "R4930 G7", "01-01"],
            ["新增设备", "GPU服务器-2", "R4930 G7", "01-02"],
        ],
        "机架功耗表（A1栋4F综合机房12）": [
            ["", "知识城A1栋4楼数据机房12"],
            ["备注", "上架设备名称", "厂家型号", "机架号"],
            ["新增设备", "核心交换机-1", "CE16808", "03-01"],
        ],
    })
    session = AgentSession()
    session.file_path = path
    session.equipment_raw = [
        {"name": "GPU服务器", "spec": "H3C R4930 G7", "raw_spec": "H3C R4930 G7", "quantity": 4},
        {"name": "核心交换机", "spec": "华为 CE16808", "raw_spec": "华为 CE16808", "quantity": 2},
    ]
    session.equipment_confirmed = []
    token = session_ctx.set(session)
    try:
        import json
        out = json.loads(_infer_rooms({}))
    finally:
        session_ctx.reset(token)

    assert out["updated_count"] == 2
    rooms = [c["room"] for c in session.equipment_confirmed]
    assert rooms[0] == "知识城A3栋3楼综合机房01"
    assert rooms[1] == "知识城A1栋4楼数据机房12"


def test_infer_rooms_does_not_guess_without_power_table(tmp_path):
    from app.agent.models import AgentSession
    from app.agent.hermes_adapter import session_ctx

    path = _build(tmp_path, {
        "设备清单": [["序号", "设备名称", "数量"], [1, "GPU服务器", 4]],
    })
    session = AgentSession()
    session.file_path = path
    session.equipment_raw = [{"name": "GPU服务器", "spec": "", "raw_spec": "", "quantity": 4}]
    session.equipment_confirmed = []
    token = session_ctx.set(session)
    try:
        import json
        out = json.loads(_infer_rooms({}))
    finally:
        session_ctx.reset(token)
    assert out["updated_count"] == 0        # 没有机房信息就不写


# ── 主材类型判定：规则表驱动 ─────────────────────────────────
@pytest.mark.parametrize("type_str,category", [
    ("单模尾纤", "光缆"),
    ("光缆", "光缆"),
    ("理线架", "塑料"),          # 以前会被「线」抢成电路
    ("扎带", "塑料"),
    ("电源线", "电路"),
    ("网线", "电路"),
    ("木板", "木材"),
    ("水泥", "水泥"),
    ("未知材料", "其他"),
])
def test_material_category_rules(type_str, category):
    assert _infer_material_category(type_str) == category


# ── 设备分类：最长关键词优先，不靠规则表顺序 ─────────────────
@pytest.mark.parametrize("name,expected", [
    ("服务器板卡", ("server_card", "")),
    ("交换机板卡", ("switch_card", "")),
    ("GPU服务器", ("server", "high")),
    ("核心交换机", ("switch", "high")),
    ("接入交换机", ("switch", "low")),
    ("磁盘阵列", ("storage", "")),
])
def test_classifier_longest_keyword_wins(name, expected):
    assert initial_classify(name) == expected
