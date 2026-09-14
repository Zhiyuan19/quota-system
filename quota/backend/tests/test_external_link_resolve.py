"""Excel 外部工作簿引用 → 本地隐藏表 的解析测试。

背景：模板的 8 个定义名称指向外部工作簿 [n]Data!…，Univer 不读外部链接，
预览里 18 个公式格报 #NAME?。数据其实完整保存在模板的
xl/externalLinks/externalLink{n}.xml 的 <sheetDataSet> 里。
"""
import re
from pathlib import Path

from app.scripts.generate_budget import get_template_path
from app.services.xlsx_to_univer import (
    parse_external_link_cache,
    workbook_to_univer_snapshot,
)
from openpyxl import load_workbook


def test_parse_external_link_cache_real_template():
    cache = parse_external_link_cache(Path(get_template_path()))
    assert cache, "应解析出外部链接缓存"
    # 外部表 Data 的 98/99/100 行
    data = cache[1]["Data"] if 1 in cache else None
    assert data is not None, "externalLink1 应含名为 Data 的外部工作表"
    assert data[(98, "AV")] == "工作内容"
    assert data[(98, "AZ")] == "新增高端磁盘阵列"
    assert data[(99, "AZ")] == 12          # 工日 → 数字
    assert data[(100, "AZ")] == "台"
    assert data[(136, "D")] == 1           # 调整系数 → 数字


def test_parse_external_link_cache_preserves_zero_string():
    """AX98 原始值是字符串 '00'（t="str"），不能凭"看起来像数字"转成 0。

    若误用 int('00') 会得到 0，把工料机编号这类前导零数据破坏掉。
    """
    cache = parse_external_link_cache(Path(get_template_path()))
    data = cache[1]["Data"]
    assert data[(98, "AX")] == "00"
    assert isinstance(data[(98, "AX")], str)


def test_parse_external_link_cache_missing_path_returns_empty():
    """入参路径不存在 → 返回 {}，不抛异常（保证 /preview 不 500）。"""
    assert parse_external_link_cache(Path("/nonexistent/definitely-not-here.xlsx")) == {}


def test_parse_external_link_cache_is_typed_per_t_attribute():
    """按 t 属性定类型：t="str" 留字符串，无 t 转数字。"""
    cache = parse_external_link_cache(Path(get_template_path()))
    data = cache[1]["Data"]
    assert isinstance(data[(98, "AV")], str)     # 工作内容（t="str"）
    assert isinstance(data[(99, "AZ")], int)     # 工日（无 t）
    assert isinstance(data[(100, "AZ")], str)    # 单位（t="str"）
    assert isinstance(data[(136, "D")], int)     # 系数（无 t）


def _snapshot():
    wb = load_workbook(str(get_template_path()), data_only=False)
    try:
        return workbook_to_univer_snapshot(wb)
    finally:
        wb.close()


def test_snapshot_synthesizes_hidden_external_sheets():
    snap = _snapshot()
    by_name = {snap["sheets"][s]["name"]: snap["sheets"][s] for s in snap["sheetOrder"]}
    assert "_ext1" in by_name, "应合成 _ext1（集成工作量细表 的局部名指向 [1]）"
    assert by_name["_ext1"]["hidden"] == 1, "_ext1 应隐藏"
    # 18 个公式全部命中「集成工作量细表」的局部名（指向 [1]，局部覆盖全局）；全局名指向的
    # [2] 没有任何公式引用 → 不合成 _ext2，避免一份完全相同的冗余载荷。
    assert "_ext2" not in by_name, "_ext2 未被任何公式引用，不应合成"
    # $AV$98 → 0 基 (97, 47)
    assert by_name["_ext1"]["cellData"][97][47]["v"] == "工作内容"
    # $AZ$99 工日 → 0 基 (98, 51)，且是数字
    assert by_name["_ext1"]["cellData"][98][51]["v"] == 12
    # $AZ$100 单位 → (99, 51)
    assert by_name["_ext1"]["cellData"][99][51]["v"] == "台"
    # $AX$98 '00' 不被转成 0
    assert by_name["_ext1"]["cellData"][97][49]["v"] == "00"


# 真实外部工作簿引用的形态：[n] 紧跟工作表名再接 !（如 [2]Data!$AV$98）。
# 不能用朴素的 \[\d+\]：模板里有 3 个字符串字面量公式含 [2016]/[2002]/[2013] 之类，
# 那是文本而非外部链接，朴素正则会把它们误判为残留。
_EXTERNAL_REF_IN_FORMULA = re.compile(r"\[\d+\][^\s!\"]*!")


def test_snapshot_has_no_external_workbook_refs_left():
    """全部 sheet 的公式里不再有 [n]Sheet! 外部引用；受影响表出现 _ext1!。"""
    snap = _snapshot()
    residue = []
    for sid in snap["sheetOrder"]:
        for row in snap["sheets"][sid]["cellData"].values():
            for c in row.values():
                f = c.get("f") or ""
                if _EXTERNAL_REF_IN_FORMULA.search(f):
                    residue.append(f)
    assert residue == [], f"残留外部引用: {residue[:3]}"

    sid = [s for s in snap["sheetOrder"]
           if snap["sheets"][s]["name"] == "集成工作量细表"][0]
    fs = [c.get("f", "") for row in snap["sheets"][sid]["cellData"].values()
          for c in row.values() if c.get("f")]
    assert any("_ext1!" in f for f in fs), "集成工作量细表 的公式应引用 _ext1!"


def test_snapshot_leaves_bracket_year_literals_untouched():
    """含 [2016] 的字符串字面量公式不是外部引用，不该被改写。"""
    snap = _snapshot()
    for sid in snap["sheetOrder"]:
        for row in snap["sheets"][sid]["cellData"].values():
            for c in row.values():
                f = c.get("f") or ""
                if "财建[2016]504号文" in f:
                    assert f == '="按财建[2016]504号文计算，按50%计列"'
                    return
    raise AssertionError("未找到预期的字符串字面量公式")
