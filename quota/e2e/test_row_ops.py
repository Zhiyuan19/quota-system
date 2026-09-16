"""行操作 E2E：插入 / 删除 / 上移 / 下移（Task 7 基建 + Task 8 场景）。

断言一律基于两类真值：
  - **服务端返回的 coord_map**（哪一行落在哪个坐标）
  - **网格 B 列的定额编号序列**（业务键，跨写库稳定）

🔴 不要用 record_id 差集定位新行：任何一次行操作都是整表删光重插，全表
   record_id 重新生成（实测插入 1 行 diff 出 20 个"新" id）。见 helpers.grid_quota_nos。
"""
import re

import pytest

from helpers import (
    activate_row, cell_value, grid_quota_nos, insert_row_via_api, open_workbook,
    preview, reason_text, reload_workbook, rows_sorted,
)

SHEET = "表三甲"
#: antd 会给两个汉字的按钮自动插空格（「搜 索」），定位要用正则
SEARCH_BTN = re.compile(r"搜\s*索")


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return workbook_page(page)


def workbook_page(page):
    return page


def _insert_via_ui(workbook, keyword, quota_no):
    """走完整 UI：添加定额 → 搜索 → 选中 → 插入到选中行之后。"""
    workbook.get_by_role("button", name="添加定额").click()
    workbook.get_by_placeholder("输入项目名称或定额编号，如 母线 / TSY3-031").fill(keyword)
    workbook.get_by_role("button", name=SEARCH_BTN).click()
    workbook.get_by_text(quota_no, exact=True).first.click()
    workbook.get_by_role("button", name="插入到选中行之后").click()
    workbook.get_by_text("已插入").wait_for(timeout=60_000)


def test_smoke_preview_and_selection(workbook, api):
    """基建冒烟：网格能加载、facade 常驻、选区与 coord_map 对得上。"""
    data = preview(api)
    assert SHEET in data["coord_map"], "表三甲应在 coord_map 里（session 13 有 19 行）"

    rows = rows_sorted(data["coord_map"], SHEET)
    assert rows, "表三甲不应为空"

    anchor_row = rows[0]
    activate_row(workbook, SHEET, anchor_row)
    # 选中数据行后：删除按钮应可用 ⇒ 原因文案为空
    assert reason_text(workbook) == ""
    # 且这一行确实是数据行（coord_map 里有 record_id）
    assert data["coord_map"][SHEET][str(anchor_row)]["record_id"] is not None
    assert workbook.page_errors == []


def test_insert_quota_row_lands_right_after_anchor(workbook, api):
    """走完整 UI：选中中间一行 → 添加定额 → 新行必须紧跟在锚点之后。"""
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    assert len(rows) >= 3, "表三甲行数不足以区分「插到锚点后」与「插到末尾」"
    k = 1                                   # 用第二个数据行做锚点
    anchor_row = rows[k]
    seq_before = grid_quota_nos(workbook, SHEET, before["coord_map"])

    activate_row(workbook, SHEET, anchor_row)
    _insert_via_ui(workbook, "TSY3-031", "TSY3-031")

    after = preview(api)
    seq_after = grid_quota_nos(workbook, SHEET, after["coord_map"])
    # 整条序列比对：位置、内容、其它行一字不动（比"差集"强得多）
    assert seq_after == seq_before[:k + 1] + ["TSY3-031"] + seq_before[k + 1:]
    assert cell_value(workbook, SHEET, f"B{anchor_row + 1}") == "TSY3-031"

    # 清理：删掉刚插入的行（它就在锚点下一行），序列应回到原样
    activate_row(workbook, SHEET, anchor_row + 1)
    workbook.get_by_role("button", name="删除行").click()
    workbook.get_by_text("已删除").wait_for(timeout=60_000)
    final = preview(api)
    assert grid_quota_nos(workbook, SHEET, final["coord_map"]) == seq_before


def test_delete_row_removes_only_target(workbook, api, frontend_url):
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    k = 1
    anchor_row = rows[k]
    seq_before = grid_quota_nos(workbook, SHEET, before["coord_map"])
    anchor_id = before["coord_map"][SHEET][str(anchor_row)]["record_id"]

    # API 造靶子：在锚点后插一行（序列多出一位）
    insert_row_via_api(api, SHEET, anchor_id, quota_no="TSY3-032")
    reload_workbook(workbook, frontend_url)   # 页面里的 coord_map 是旧的，不刷新会删错行
    seeded = preview(api)
    seq_seeded = grid_quota_nos(workbook, SHEET, seeded["coord_map"])
    assert seq_seeded == seq_before[:k + 1] + ["TSY3-032"] + seq_before[k + 1:]

    # 目标行 = 锚点下一行（按位置定位，不靠 id）
    activate_row(workbook, SHEET, anchor_row + 1)
    workbook.get_by_role("button", name="删除行").click()
    workbook.get_by_text("已删除").wait_for(timeout=60_000)

    final = preview(api)
    assert grid_quota_nos(workbook, SHEET, final["coord_map"]) == seq_before, \
        "删除后序列应与最初完全一致（目标行消失、其余行原位）"


def test_move_up_swaps_two_rows(workbook, api, frontend_url):
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    k = 1
    anchor_row = rows[k]
    seq_before = grid_quota_nos(workbook, SHEET, before["coord_map"])
    anchor_no = seq_before[k]
    anchor_id = before["coord_map"][SHEET][str(anchor_row)]["record_id"]

    insert_row_via_api(api, SHEET, anchor_id, quota_no="TSY3-032")
    reload_workbook(workbook, frontend_url)   # 同上：不刷新就会移错行

    activate_row(workbook, SHEET, anchor_row + 1)
    workbook.get_by_role("button", name="上移").click()
    workbook.get_by_text("已调整顺序").wait_for(timeout=60_000)

    after = preview(api)
    seq_after = grid_quota_nos(workbook, SHEET, after["coord_map"])
    assert seq_after == seq_before[:k] + ["TSY3-032", anchor_no] + seq_before[k + 1:]

    # 清理：seed 上移后在锚点行上，删掉它，序列回原样
    activate_row(workbook, SHEET, anchor_row)
    workbook.get_by_role("button", name="删除行").click()
    workbook.get_by_text("已删除").wait_for(timeout=60_000)
    final = preview(api)
    assert grid_quota_nos(workbook, SHEET, final["coord_map"]) == seq_before


def test_move_at_first_row_is_idempotent(workbook, api):
    """首行上移不是错误：服务端幂等返回（applied），页面不报错、顺序不变。"""
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    first_row = rows[0]
    seq_before = grid_quota_nos(workbook, SHEET, before["coord_map"])

    activate_row(workbook, SHEET, first_row)
    workbook.get_by_role("button", name="上移").click()
    workbook.wait_for_timeout(5000)

    after = preview(api)
    assert grid_quota_nos(workbook, SHEET, after["coord_map"]) == seq_before
    assert workbook.page_errors == []
