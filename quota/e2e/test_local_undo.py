"""撤销语义 E2E：静止状态栈为空；本地插行后 Ctrl+Z 能撤掉那一行。

真值来源：`window.__univerAPI.undo()` 的返回值（撤销栈是否还有料）+ 网格 B 列业务键序列。
"""
import pytest

from helpers import open_workbook, preview, rows_sorted

SHEET = "表三甲"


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
