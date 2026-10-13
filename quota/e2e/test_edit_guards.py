"""编辑守卫 E2E：脏数据与行操作的关系 / 放弃修改还原 / 离开拦截（含 C1 回归）。**全部不写库。**

断言口径：
- 行操作**本地先行**之后，"有未保存的修改"**不再**阻止行操作（旧 D8 规则作废）⇒
  脏着也能插/删/移，且行操作会计入「保存修改（N）」。
- 要断言行操作被挡时，断言按钮 `disabled` + `row-op-reason` 文案；**不要**断言行操作
  的 warning toast（disabled 按钮吞掉 click，真实鼠标点击派发 0 个 click 事件）。
"""
import pytest

from helpers import (
    activate_row, cell_value, grid_col_values, open_workbook, preview, reason_text,
    rows_sorted, undo_once, wait_cell_value,
)

SHEET = "表三甲"
CONFIRM_TEXT = "有未保存的修改，确定离开吗？"


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return workbook_page(page)


def workbook_page(page):
    return page


def _editable_cell(api):
    """找一个当前可编辑的数值格（用 editable 白名单，别猜列）。"""
    data = preview(api)
    rows = rows_sorted(data["coord_map"], SHEET)
    for row in rows:
        cols = data["editable"][SHEET][str(row)]
        for col in ("E", "D", "F", "G"):   # 数量 / 工日一类的可直接填的列
            if col in cols:
                return row, col
    raise AssertionError("表三甲里找不到可编辑的数值列")


def _editable_cell_not_first(api):
    """同 `_editable_cell`，但跳过该表第一个数据行。

    为什么要跳：第一个数据行上面没有数据行 ⇒ 「上移」本来就该是灰的（位置判据，不是脏判据）。
    本用例要断言"脏数据不阻塞行操作"，得选一个四面都有邻居的行。
    """
    data = preview(api)
    rows = rows_sorted(data["coord_map"], SHEET)
    for row in rows[1:]:
        cols = data["editable"][SHEET][str(row)]
        for col in ("E", "D", "F", "G"):
            if col in cols:
                return row, col
    raise AssertionError("表三甲里找不到第二个可编辑的数值行")


def _set_cell(page, sheet, row, col, value):
    """facade setValue 写格（内部走 set-range-values 命令链 ⇒ 会被脏数据采集捕获）。"""
    page.evaluate(
        "([name, a1, v]) => window.__univerAPI.getActiveWorkbook()"
        ".getSheetByName(name).getRange(a1).setValue(v)",
        [sheet, f"{col}{row}", value],
    )
    page.wait_for_timeout(500)


def test_dirty_does_not_block_row_ops(workbook, api):
    """脏数据**不再**阻止行操作（本地先行之后，旧 D8 的"请先保存或放弃"已作废）。

    改造前这条用例断言的是"脏数据 ⇒ 四个按钮全禁用 + 一句原因文案"；
    改动后行操作本身就是可撤销的本地动作，与格编辑互不排斥 ⇒ 反过来断言"可用且真的生效"。
    """
    row, col = _editable_cell_not_first(api)
    # ⚠️ 必须先把活动表切到目标表：默认活动表是「参数表」，工具条插入按钮的文案
    # 随活动表变化（参数表上是「插入行」），不切的话后面按「添加定额」定位会落空。
    activate_row(workbook, SHEET, row)
    _set_cell(workbook, SHEET, row, col, 123)

    # 保存按钮上的计数是"脏数据确实被采集到"的证据
    workbook.get_by_text("保存修改（1）").wait_for(timeout=30_000)
    assert reason_text(workbook) == "", "脏数据不再构成行操作的禁用原因"

    for label in ("删除行", "上移", "下移", "添加定额"):
        assert workbook.get_by_role("button", name=label).is_enabled(), f"{label} 不应被脏数据禁用"

    # 脏着也能真做一次本地调序：行操作计入保存计数，且立刻反映在网格上。
    # 计数口径 = 格改动条数 + 行操作条数；调序写入的 12 格归成"1 处调序"
    #（`swapGroups`），所以"改一格 + 移一行"仍是（1）—— 那一格的值随交换一起移动，
    # 采集器把它与其余 11 格一并记进这次调序。
    seq_before = grid_col_values(workbook, SHEET, 1, row - 1, 2)
    workbook.get_by_role("button", name="下移").click()
    workbook.wait_for_timeout(1000)
    workbook.get_by_text("保存修改（1）").wait_for(timeout=30_000)
    assert grid_col_values(workbook, SHEET, 1, row - 1, 2) == list(reversed(seq_before)), \
        "下移必须真的交换相邻两行（本地生效、立即反映在网格上）"

    # 撤销这次调序（把两行的值换回来），别把改动留给后面的断言
    assert undo_once(workbook) is True
    workbook.wait_for_timeout(1000)
    assert grid_col_values(workbook, SHEET, 1, row - 1, 2) == seq_before, "撤销一次应整对还原"
    workbook.get_by_text("保存修改（1）").wait_for(timeout=30_000)


def test_discard_restores_grid(workbook, api):
    """放弃修改后网格必须还原（d9565e0 的行为，此前无回归保护）。"""
    row, col = _editable_cell(api)
    original = cell_value(workbook, SHEET, f"{col}{row}")

    _set_cell(workbook, SHEET, row, col, 999)
    workbook.get_by_text("保存修改（1）").wait_for(timeout=30_000)
    # 不断言中间值：数值列的 getValue 返回格式化串（如 '999.00'），与写入的 999 不逐字相等；
    # "脏数据已生效"由上面的计数断言覆盖，"还原"由下面的 wait_cell_value 覆盖。

    workbook.get_by_role("button", name="放弃修改").click()
    # 重建实例是异步的，等它把值渲染回原值
    wait_cell_value(workbook, SHEET, f"{col}{row}", original, timeout=60_000)
    workbook.get_by_text("保存修改（0）").wait_for(timeout=30_000)
    assert workbook.page_errors == []


def test_leave_guard_pushstate_navigation(workbook, api):
    """网内导航（点「返回预算助手」）→ 必须弹确认；取消则留在本页。"""
    dialogs = []
    workbook.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))

    row, col = _editable_cell(api)
    _set_cell(workbook, SHEET, row, col, 7)
    workbook.get_by_text("保存修改（1）").wait_for(timeout=30_000)

    workbook.get_by_role("button", name="返回预算助手").click()
    workbook.wait_for_timeout(1500)
    assert dialogs and dialogs[0] == CONFIRM_TEXT, f"应弹确认，实际 {dialogs}"
    assert "/workbook" in workbook.url, "取消后必须留在预览页"


def test_leave_guard_popstate_back_button(workbook, api):
    """浏览器后退键 → 必须弹确认（哨兵条目机制）。"""
    dialogs = []
    workbook.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))

    row, col = _editable_cell(api)
    _set_cell(workbook, SHEET, row, col, 8)
    workbook.get_by_text("保存修改（1）").wait_for(timeout=30_000)

    workbook.go_back()
    workbook.wait_for_timeout(2000)
    assert dialogs and dialogs[0] == CONFIRM_TEXT, f"应弹确认，实际 {dialogs}"


def test_c1_sentinel_still_guards_after_discard(page, frontend_url, api):
    """C1 回归：干净时后退一次 → 再编辑 → 后退**必须**仍弹确认。

    以前写错去重判据（「这个 URL 上压过哨兵」而不是「当前条目是哨兵」）时，
    这条路径会连确认弹窗都不弹、脏数据静默丢失（commit a135c97 修的正是它）。
    """
    open_workbook(page, frontend_url)
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))

    row, col = _editable_cell(api)
    original = cell_value(page, SHEET, f"{col}{row}")

    # ① 编辑 → 有脏数据（此时会压哨兵）
    _set_cell(page, SHEET, row, col, 11)
    page.get_by_text("保存修改（1）").wait_for(timeout=30_000)

    # ② 放弃修改 → 脏数据归零（哨兵条目留在历史里，History API 删不掉）
    page.get_by_role("button", name="放弃修改").click()
    page.get_by_text("保存修改（0）").wait_for(timeout=30_000)
    wait_cell_value(page, SHEET, f"{col}{row}", original)

    # ③ 干净状态下按一次后退（无弹窗，落在哨兵下面那条同 URL 条目上）
    page.go_back()
    page.wait_for_timeout(2000)

    # ④ 再编辑 → 必须重新确认"当前条目不是哨兵"并压一条新的
    dialogs.clear()
    _set_cell(page, SHEET, row, col, 12)
    page.get_by_text("保存修改（1）").wait_for(timeout=30_000)

    # ⑤ 后退必须弹确认 —— C1 就是在这里静默丢数据的
    page.go_back()
    page.wait_for_timeout(2000)
    assert CONFIRM_TEXT in dialogs, f"C1 回归：后退必须弹确认，实际 {dialogs}"
