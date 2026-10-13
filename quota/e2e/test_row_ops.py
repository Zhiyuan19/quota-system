"""行操作 E2E（本地先行）：插 / 删 / 调序都只改本地网格，保存前不写库、且可撤销。

真值来源：
  - **服务端返回的 coord_map**（DB 里哪一行落在哪个坐标；保存前必须逐字不变）
  - **网格 B 列的定额编号序列**（业务键，跨写库稳定，见 `helpers.grid_col_values`）

🔴 改造后行操作是 Univer **本地命令**（进撤销栈），不再整表重建、也不再即时写库 ⇒
   不要再等 "已插入 / 已删除 / 已调整顺序" 之类的服务端提示（本地操作没有网络往返），
   也不要用 `insert_row_via_api`（它打的是已删除的 `POST /preview/rows`，必 404）。
"""
import re

import pytest

from helpers import (activate_row, grid_col_values, open_workbook, preview, reason_text,
                     rows_sorted, undo_once)

SHEET = "表三甲"
#: antd 会给两个汉字的按钮自动插空格（「搜 索」），定位要用正则
SEARCH_BTN = re.compile(r"搜\s*索")
SAVE_BTN = re.compile(r"保存修改（\d+）")


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return page


def _insert_via_ui(workbook, quota_no):
    """走完整 UI：添加定额 → 搜索 → 选中 → 插入到选中行之后（本地插入，无网络往返）。"""
    workbook.get_by_role("button", name="添加定额").click()
    workbook.get_by_placeholder("输入项目名称或定额编号，如 母线 / TSY3-031").fill(quota_no)
    workbook.get_by_role("button", name=SEARCH_BTN).click()
    workbook.get_by_text(quota_no, exact=True).first.click()
    workbook.get_by_role("button", name="插入到选中行之后").click()
    workbook.wait_for_timeout(1000)


def test_insert_is_local_and_not_persisted(workbook, api):
    """走完整 UI 插一行：行立刻出现、服务端零变化，一次撤销后回到原序。"""
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    k = 1
    anchor = rows[k]
    seq_before = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows))

    activate_row(workbook, SHEET, anchor)
    _insert_via_ui(workbook, "TSY3-031")

    # 整条序列比对：新行紧跟在锚点之后，其余行一字不动
    seq_after = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows) + 1)
    assert seq_after == seq_before[:k + 1] + ["TSY3-031"] + seq_before[k + 1:]
    assert preview(api)["coord_map"][SHEET] == before["coord_map"][SHEET], "本地插入不得写库"

    undo_once(workbook)
    workbook.wait_for_timeout(800)
    assert grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows)) == seq_before, \
        "撤销后回到原序"


def test_delete_is_local_and_undo_restores_same_row(workbook, api):
    """删一行不写库；撤销回来时必须是**同一行身份**（不是新行）。

    ⚠️ 与计划原文的写法差异（写法问题，语义不变）：
    计划在"撤销"之后直接点「保存修改」——但撤销把删行抵消掉后 `dirtyCount` 归零、保存键是
    **禁用**的，Playwright 点禁用按钮会等超时（不是断言失败）。这里改用两条更硬的证据：
      ① 撤销后保存计数必须为 0 ⇒ 说明没有残留"幽灵新行"，即行身份确实还原了；
      ② 再删掉下面另一行、真的保存一次 ⇒ 被撤销回来的那一行 record_id 必须不变
         （身份若丢，它会被当成新增行重复落库，record_id 就会变）。
    """
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    target = rows[1]
    extra = rows[2]                       # 目标行**下面**的另一行：删它不会移动目标行的行号
    record_id = before["coord_map"][SHEET][str(target)]["record_id"]
    activate_row(workbook, SHEET, target)
    assert reason_text(workbook) == ""
    seq_before = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows))

    workbook.get_by_role("button", name="删除行").click()
    workbook.wait_for_timeout(800)
    seq_after = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows) - 1)
    assert seq_after == seq_before[:target - rows[0]] + seq_before[target - rows[0] + 1:], \
        "只有目标行消失，其余行原位"
    assert preview(api)["coord_map"][SHEET] == before["coord_map"][SHEET], "本地删除不得写库"

    undo_once(workbook)
    workbook.wait_for_timeout(800)
    assert grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows)) == seq_before, \
        "撤销后整表行序还原"

    save_btn = workbook.get_by_role("button", name=SAVE_BTN)
    assert "（0）" in save_btn.inner_text().replace(" ", ""), \
        "撤销删行后不得留下待提交改动（否则说明行身份丢了、被当成新增行）"

    # 身份还原的最终证据：真的跑一次保存（删掉下面另一行），被撤销回来的行 record_id 不变
    activate_row(workbook, SHEET, extra)
    workbook.get_by_role("button", name="删除行").click()
    workbook.wait_for_timeout(800)
    save_btn.click()
    workbook.wait_for_timeout(8000)
    after = preview(api)
    assert after["coord_map"][SHEET][str(target)]["record_id"] == record_id, \
        "撤销删行后保存，不能把它变成新增行（record_id 必须不变）"
    assert len(rows_sorted(after["coord_map"], SHEET)) == len(rows) - 1, "只应少掉 extra 那一行"


def test_move_swaps_two_rows_locally(workbook, api):
    """上移 = 交换相邻两行的可编辑列值（行序不动），保存前不写库；一次撤销整对还原。"""
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    k = 1
    seq_before = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows))
    activate_row(workbook, SHEET, rows[k + 1])
    workbook.get_by_role("button", name="上移").click()
    workbook.wait_for_timeout(800)
    seq_after = grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows))
    assert seq_after == seq_before[:k] + [seq_before[k + 1], seq_before[k]] + seq_before[k + 2:]
    assert preview(api)["coord_map"][SHEET] == before["coord_map"][SHEET], "本地调序不得写库"
    undo_once(workbook)                  # 一次撤销必须**整对**还原（批处理生效）
    workbook.wait_for_timeout(800)
    assert grid_col_values(workbook, SHEET, 1, rows[0] - 1, len(rows)) == seq_before
