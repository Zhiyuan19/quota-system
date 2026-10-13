"""撤销语义 E2E：静止状态栈为空；本地插行后 Ctrl+Z 能撤掉那一行。

真值来源：`window.__univerAPI.undo()` 的返回值（撤销栈是否还有料）+ 网格 B 列业务键序列。
"""
import re

import pytest

from helpers import open_workbook, preview, rows_sorted

SHEET = "表三甲"
#: antd 会给两个汉字的按钮自动插空格（「搜 索」），定位要用正则
SEARCH_BTN = re.compile(r"搜\s*索")


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return page


def undo_stack_depth(page, cap=100):
    """数撤销栈深度（销毁式）。返回耗尽前成功撤销的次数。"""
    return page.evaluate(
        """async (cap) => {
          let n = 0;
          while (n < cap) { if (!(await window.__univerAPI.undo())) break; n += 1; }
          return n;
        }""",
        cap,
    )


def test_zero_operation_page_has_empty_undo_stack(workbook, api):
    """🔴 第二个缺陷的回归：刚进页面（用户零操作）撤销栈必须是空的。

    改造前实测是 20 条（applyReadOnlyHints 用命令画了 20 条只读底纹），
    这正是用户"点撤销有反馈但没效果"的来源。
    """
    assert preview(api)["coord_map"], "页面应已加载"
    assert undo_stack_depth(workbook) == 0, "静止状态下撤销栈必须为空（撤销键应为灰）"


def test_local_insert_row_is_undone_by_one_undo(workbook, api):
    """Univer 层能力：本地插行占且仅占一条撤销记录，一次撤销行就消失。

    ⚠️ 与计划原文的断言写法不同（写法 bug，非语义）：计划写的是
    `after_undo == after_insert[0:1] + after_undo[0:3][1:]`，右侧只拼出 3 个元素，
    而左侧 `after_undo` 是 4 个元素，恒为 False（实测报 "Left contains one more item"）。
    这里改成直白等价形式——直接比较"插行前 / 撤销后同一窗口的 B 列序列"，语义不变且更完整
    （4 格全比，不只 3 格）。
    """
    data = preview(api)
    rows = rows_sorted(data["coord_map"], SHEET)
    k = rows[1] - 1

    def b_col(r0):
        """读从 r0（0 基）起 4 行的 B 列值。"""
        return workbook.evaluate(
            "([sheet, r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
            ".getRange(r, 0, 4, 13).getValues().map((x) => x[1])", [SHEET, r0])

    before = b_col(k)
    workbook.evaluate(
        "([sheet, r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
        ".insertRowAfter(r)", [SHEET, k])
    workbook.wait_for_timeout(800)
    after_insert = b_col(k)
    assert after_insert[1] is None, "新行应为空行（B 列为空）"
    workbook.evaluate("async () => await window.__univerAPI.undo()")
    workbook.wait_for_timeout(800)
    after_undo = b_col(k)
    assert after_undo == before, "撤销后 B 列序列应回到插行前"
    assert after_undo[1] == after_insert[2], "锚点下一行应恢复成原来的第二行"


def test_reported_bug_insert_then_undo_removes_row(workbook, api):
    """🔴 用户报障的验收：UI 添加定额 → 行出现 → 按工具栏撤销 → 行消失。

    ⚠️ 与计划原文的断言写法有两处不同（都是**写法**问题，语义不变；如实记下）：

    1) 计划断言的是 `inserted[1] == "TSY3-031"` + `undone == before`。实测源库的锚点行
       （rows[1]，定额 TSY3-043）**下一行本来就是 TSY3-031** ⇒ 那条断言在"插入根本没发生"
       时也恒真（改造前实测就是靠它假通过），无法区分改造前后。这里改成"整窗序列 = 原窗
       插入一位"的比对：插入没发生 / 撤销没还原，两条路径都会 FAIL。
    2) 撤销按钮选择器实测命中 **2 个** DOM 节点（工具栏里有一个 `.univer-invisible` 的隐藏
       副本，见 strict mode violation）⇒ 裸选择器会直接报错。这里用 `:visible` 只取用户
       能看到的那个。**Task 7 的 `helpers.undo_enabled` 用同一个裸选择器，需要同样处理。**
    """
    data = preview(api)
    rows = rows_sorted(data["coord_map"], SHEET)
    k = 1
    anchor_row = rows[k]
    start0 = anchor_row - 1        # 读取窗口的 0 基起始行 = 锚点行本身
    span = 6

    def b_col():
        return workbook.evaluate(
            "([sheet, r, n]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
            ".getRange(r, 0, n, 13).getValues().map((x) => x[1])",
            [SHEET, start0, span])

    before = b_col()
    workbook.evaluate(
        "([sheet, r]) => window.__univerAPI.getActiveWorkbook().getSheetByName(sheet)"
        ".getRange(`A${r}`).activate()", [SHEET, anchor_row])

    workbook.get_by_role("button", name="添加定额").click()
    workbook.get_by_placeholder("输入项目名称或定额编号，如 母线 / TSY3-031").fill("TSY3-031")
    workbook.get_by_role("button", name=SEARCH_BTN).click()
    workbook.get_by_text("TSY3-031", exact=True).first.click()
    workbook.get_by_role("button", name="插入到选中行之后").click()
    workbook.wait_for_timeout(1000)

    inserted = b_col()
    # 窗口长度固定：插到锚点后 ⇒ 其余行整体下移一位，原窗口最后一行被挤出窗口
    expected = before[:1] + ["TSY3-031"] + before[1:-1]
    assert inserted == expected, \
        f"本地插行应立即出现在锚点之后（不等待网络），且其余行原位：{inserted} != {expected}"

    undo_btn = workbook.locator('[data-u-command="univer.command.undo"]:visible')
    assert undo_btn.is_enabled(), "插行后撤销键必须可用"
    undo_btn.click()
    workbook.wait_for_timeout(800)
    undone = b_col()
    assert undone == before, "撤销后网格行序必须回到插行前（这就是报障的 bug）"
    assert preview(api)["coord_map"][SHEET] == data["coord_map"][SHEET], "全程不得写库"
