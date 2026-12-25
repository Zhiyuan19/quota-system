"""工作簿整体理解（结构画像 + 按列语义查询）的守卫。

要覆盖「不同格式」：单行表头 / 两行表头 / 表头错位（列名与值不符）/ 机房写在机架号里 /
机房只写在 sheet 名 / 走线方式写法不统一。
"""
from openpyxl import Workbook

from app.services.concept_query import query_workbook
from app.services.workbook_profile import (
    clear_profile_cache,
    concept_of,
    normalize_routing_style,
    profile_workbook,
    room_match,
)


def _build(tmp_path, sheets: dict[str, list[list]], name="wb.xlsx") -> str:
    wb = Workbook()
    wb.remove(wb.active)
    for sn, rows in sheets.items():
        ws = wb.create_sheet(sn[:31])
        for row in rows:
            ws.append(row)
    path = tmp_path / name
    wb.save(path)
    return str(path)


# ── 单元级：语义识别 / 归一 / 机房比较 ──
def test_concept_of_guards_measure_words():
    assert concept_of("走线方式") == "走线方式"
    assert concept_of("走线 方式") == "走线方式"
    assert concept_of("电缆名称") == "线缆类型"
    assert concept_of("数量(条)") == "数量"
    # 带度量/编号词的列不能误判
    assert concept_of("跨机房距离") != "机房"
    assert concept_of("本机房线长") != "机房"
    assert concept_of("走线架号") != "走线方式"


def test_routing_style_normalize():
    assert normalize_routing_style("走线架上走线") == "上走线"
    assert normalize_routing_style("地板下走线") == "下走线"
    assert normalize_routing_style("在Z*2走线架布放线缆") == "桥架/线槽"
    assert normalize_routing_style("上走线") == "上走线"
    assert normalize_routing_style("") == ""


def test_room_match_ignores_project_prefix():
    assert room_match("知识城A3栋3F数据机房01", "A3栋3F数据机房01")
    assert room_match("粤港澳大湾区A2栋四层综合机房06", "A2栋四层综合机房06")
    assert not room_match("A3栋3F数据机房01", "A2栋二层综合机房02")


# ── 画像：不同版式的表头 ──
def test_header_single_row_and_two_row(tmp_path):
    clear_profile_cache()
    path = _build(tmp_path, {
        "单行表头": [
            ["序号", "电缆名称", "数量", "走线方式", "所在机房"],
            [1, "单模光纤", 5, "上走线", "A3栋3F数据机房01"],
        ],
        "两行表头": [
            ["编号", "电缆名称", "数量(条)", "自", "", "至", ""],
            ["", "", "", "机架编号", "设备", "机架编号", "设备"],
            [1, "多模光纤", 2, "08-01", "RDSW-1", "06-01", "Spine-1"],
        ],
    })
    wp = profile_workbook(path)
    by = {s.name: s for s in wp.sheets}

    one = by["单行表头"]
    assert one.header_row == 0 and one.data_start == 1
    assert [c.concept for c in one.columns][:5] == ["序号", "线缆类型", "数量", "走线方式", "机房"]

    two = by["两行表头"]
    names = [c.name for c in two.columns]
    assert "自/机架编号" in names and "至/机架编号" in names
    assert two.data_start == 2, "两行表头的数据从第 3 行开始"


def test_header_mislabeled_column_inferred_from_values(tmp_path):
    """列名写着「是否同机柜」，值全是上走线 → 靠取值反推成走线方式。"""
    clear_profile_cache()
    path = _build(tmp_path, {
        "布线表": [
            ["编号", "线缆名称", "数量(条)", "是否同机柜"],
            [1, "单模光纤", 1, "上走线"],
            [2, "单模光纤", 1, "走线架上走线"],
            [3, "单模光纤", 1, "地板下走线"],
        ],
    })
    wp = profile_workbook(path)
    sp = wp.sheets[0]
    assert [c.concept for c in sp.columns] == ["序号", "线缆类型", "数量", "走线方式"]


def test_query_group_by_routing_style_with_sum(tmp_path):
    clear_profile_cache()
    path = _build(tmp_path, {
        "业务布线表（A3栋3F数据机房01）": [
            ["编号", "电缆名称", "数量(条)", "走线方式", "所在机房"],
            [1, "多模光纤", 10, "上走线", "A3栋3F数据机房01"],
            [2, "多模光纤", 5, "走线架上走线", "A3栋3F数据机房01"],
            [3, "多模光纤", 7, "下走线", "A3栋3F数据机房01"],
            [4, "多模光纤", 3, "上走线", "A2栋二层综合机房02"],
            [5, "单模光纤", 2, "上走线", "A3栋3F数据机房01"],
        ],
    })
    wp = profile_workbook(path)

    res = query_workbook(wp, "*布线表*",
                         where=[{"field": "机房", "op": "contains", "value": "知识城A3栋3F数据机房01"}],
                         group_by="走线方式", agg={"type": "sum", "field": "数量"})
    assert res["ok"] and res["matched_rows"] == 4
    got = {g["key"]: (g["count"], g["sum"]) for g in res["groups"]}
    # 「走线架上走线」归一成「上走线」后与同名合并
    assert got["上走线"] == (3, 17)
    assert got["下走线"] == (1, 7)

    # 线缆类型过滤
    res2 = query_workbook(wp, "*布线表*",
                          where=[{"field": "线缆类型", "op": "eq", "value": "单模光纤"}])
    assert res2["matched_rows"] == 1


def test_query_room_written_inside_rack_cell(tmp_path):
    """没有「所在机房」列、机房写在「至/机架编号」格子里 → 整行兜底仍能过滤。"""
    clear_profile_cache()
    path = _build(tmp_path, {
        "布线表": [
            ["编号", "线缆名称", "数量(条)", "走线方式", "自", "", "至", ""],
            ["", "", "", "", "机架编号", "设备", "机架编号", "设备"],
            [1, "单模光纤", 4, "上走线", "15-01", "Spine-1", "A2栋二层综合机房02\n01-08", "BL-1"],
            [2, "单模光纤", 6, "上走线", "15-02", "Spine-2", "A3栋3F数据机房01\n06-01", "BL-2"],
        ],
    })
    wp = profile_workbook(path)
    res = query_workbook(wp, "*布线表*",
                         where=[{"field": "机房", "op": "contains", "value": "A2栋二层综合机房02"},
                                {"field": "走线方式", "op": "eq", "value": "上走线"}],
                         agg={"type": "sum", "field": "数量"})
    assert res["ok"] and res["matched_rows"] == 1
    assert res["groups"][0]["sum"] == 4


def test_index_lists_sheets_and_concepts(tmp_path):
    from app.agent.hermes.tools.quota.quota_workbook import _index

    clear_profile_cache()
    path = _build(tmp_path, {
        "业务布线表": [["编号", "电缆名称", "数量(条)", "走线方式"], [1, "单模光纤", 1, "上走线"]],
        "耗材表": [["序号", "类型", "规格", "数量"], [1, "多模光纤", "LC-LC", 24]],
    })
    from app.agent.hermes_adapter import session_ctx

    tok = session_ctx.set(type("S", (), {"file_path": path})())
    try:
        import json
        out = json.loads(_index({}))
        assert out["ok"] and out["sheet_count"] == 2
        kinds = {s["sheet"]: s["kind"] for s in out["sheets"]}
        assert kinds["业务布线表"] == "布线" and kinds["耗材表"] == "耗材"
        assert "走线方式" in out["sheets"][0]["concepts"]
    finally:
        session_ctx.reset(tok)
