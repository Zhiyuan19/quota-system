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
