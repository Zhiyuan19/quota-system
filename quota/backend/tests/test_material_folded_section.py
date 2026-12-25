"""耗材表里「折叠隐藏的备用表」不该计入工程量。

背景：老装架图的「耗材表」sheet 里叠了多张表，作者把留档的第二张折叠起来了。
系统原先把整张 sheet 都累加，理线器 11 + 48 = 59，而图纸可见的只有 11。

判据：**表头那一行是否被折叠**。整段一起折叠时表头也是 hidden；
而普通打印分组只折叠明细行、表头仍可见，这类不能误伤。
"""
import pytest

from app.scripts.generate_budget import RackParser

HEADER = ["序号", "类型", "规格", "单位", "数量", "备注1"]


def _build(tmp_path, rows, hidden_rows=(), name="rack.xlsx"):
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("耗材表")
    for r in rows:
        ws.append(r)
    for r in hidden_rows:
        ws.row_dimensions[r].hidden = True
    path = tmp_path / name
    wb.save(path)
    return str(path)


def _rows():
    return [
        ["A栋1F机房01本期耗材表"],
        HEADER,
        [1, "多模光纤", "LC-LC,2芯,黄色,5m", "条", 10, ""],
        [2, "理线器", "", "个", 11, ""],
        [],
        HEADER,                                        # 第 6 行：第二张表的表头
        [1, "多模光纤", "LC-LC,2芯,黄色,5m", "条", 10, ""],
        [2, "理线器", "", "个", 48, ""],
    ]


def _qq(mats, typ):
    return sorted(m["quantity"] for m in mats if m["type"] == typ)


class TestFoldedMaterialSection:
    def test_folded_section_skipped(self, tmp_path):
        """第二张表整体折叠（表头也 hidden）→ 只算第一张。"""
        path = _build(tmp_path, _rows(), hidden_rows=[6, 7, 8])
        mats = RackParser(path, load_power=False).get_materials(["耗材表"])
        assert _qq(mats, "理线器") == [11.0]
        assert _qq(mats, "多模光纤") == [10.0]

    def test_visible_section_counted(self, tmp_path):
        """没折叠 → 两张表都算（业务上可能确实是两个机房）。"""
        path = _build(tmp_path, _rows())
        mats = RackParser(path, load_power=False).get_materials(["耗材表"])
        assert _qq(mats, "理线器") == [11.0, 48.0]

    def test_detail_rows_collapsed_but_header_visible(self, tmp_path):
        """只折叠部分明细行（打印分组），表头仍可见 → 两段照样都计入。

        判据只看表头，不看明细行：否则正常的分组折叠会被误判成「废弃数据」。
        """
        path = _build(tmp_path, _rows(), hidden_rows=[3])
        mats = RackParser(path, load_power=False).get_materials(["耗材表"])
        assert _qq(mats, "理线器") == [11.0, 48.0]
        assert _qq(mats, "多模光纤") == [10.0, 10.0]
