"""装架图 sheet 缓存（services/sheet_cache）守卫。

背景：解析流水线是**串行**的（parse → 采购状态 → 机房 → 接口板 → ODF），
每一步都要读同一本装架图。原先每步各自 `pd.read_excel(path, sheet_name=sn)` 逐张打开，
pandas 每次都会重新打开整个工作簿（115 张表的图纸读一遍 24 s）。
改成一次读全部 sheet + 缓存复用，纯性能优化，不改变任何解析结果和执行顺序。
"""
import pytest
from openpyxl import Workbook


def _build(tmp_path, sheets: dict[str, list[list]], name: str = "rack.xlsx") -> str:
    wb = Workbook()
    wb.remove(wb.active)
    for sn, rows in sheets.items():
        ws = wb.create_sheet(sn[:31])
        for row in rows:
            ws.append(row)
    path = tmp_path / name
    wb.save(path)
    return str(path)


SHEETS = {
    "设备清单": [
        ["序号", "设备名称", "规格型号", "数量", "单位"],
        [1, "25G交换机", "S6850", 4, "台"],
    ],
    "布线表": [
        ["序号", "名称", "数量", "A端", "B端", "备注"],
        [1, "MPO-MPO光纤", 8, "GP01", "ODF001", ""],
    ],
}


def test_load_sheets_reads_all_and_reuses(tmp_path):
    from app.services import sheet_cache

    sheet_cache.clear_cache()
    path = _build(tmp_path, SHEETS)
    a = sheet_cache.load_sheets(path)
    b = sheet_cache.load_sheets(path)
    assert set(a) == {"设备清单", "布线表"}
    assert a is b, "第二次必须命中缓存（同一个 dict 对象）"

    sheet_cache.clear_cache()
    c = sheet_cache.load_sheets(path)
    assert c is not a, "清缓存后应重新读"


def test_cache_key_follows_mtime(tmp_path):
    """文件被覆盖后不能继续用旧缓存。"""
    from app.services import sheet_cache

    sheet_cache.clear_cache()
    path = _build(tmp_path, SHEETS)
    sheet_cache.load_sheets(path)

    # 改内容 + 重写，mtime/size 变化 → 必须重读
    _build(tmp_path, {**SHEETS, "新增表": [["a"], [1]]}, name="rack.xlsx")
    import os
    import time
    time.sleep(0.01)
    os.utime(path, None)
    again = sheet_cache.load_sheets(path)
    assert "新增表" in again


def test_rack_parser_read_sheet_uses_shared_cache(tmp_path):
    """RackParser 读 sheet 也走同一份缓存 —— 串行流水线里各步骤共享一次读取。"""
    from app.services import sheet_cache
    from app.scripts.generate_budget import RackParser

    sheet_cache.clear_cache()
    path = _build(tmp_path, SHEETS)
    sheet_cache.load_sheets(path)          # 模拟「第一步已经读过」
    parser = RackParser(path, load_power=False)
    df = parser._read_sheet("设备清单")
    assert df is not None and len(df) >= 2
    assert df is sheet_cache.load_sheets(path)["设备清单"], "必须是同一份 DataFrame"
