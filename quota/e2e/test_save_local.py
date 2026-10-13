"""保存对接 E2E：按行提交（行序 + 字段补丁）、baseline 保护、失败保留本地改动。

真值来源：
  - **服务端返回的 `coord_map`**（DB 里哪一行落在哪个坐标）
  - **网格 B 列的定额编号序列**（业务键，跨写库稳定，见 `helpers.grid_quota_nos`）

断言口径（与计划 2 的 Task 5 对齐）：
  - 保存成功 ⇒ 提示含「已保存：新增 x 行、删除 x 行、修改 x 处」，且 DB 与网格一致
  - 保存被拒 ⇒ 本地脏数据 / 行序 / 撤销栈**一律保留**（用户可直接改完重试）
  - 行操作计入「保存修改（N）」计数
"""
import re

import pytest

from conftest import TEMPLATE_SESSION_ID
from helpers import activate_row, grid_quota_nos, open_workbook, preview, rows_sorted

SHEET = "表三甲"
WORKLOAD = "集成工作量细表"
#: antd 会给两个汉字的按钮自动插空格（「搜 索」），定位要用正则
SEARCH_BTN = re.compile(r"搜\s*索")
SAVE_BTN = re.compile(r"保存修改（\d+）")
#: 撤销键实测命中 2 个 DOM 节点（工具栏里有一个 `.univer-invisible` 的隐藏副本），
#: 裸选择器会 strict mode violation ⇒ 只取用户能看到的那个。
UNDO_SEL = '[data-u-command="univer.command.undo"]:visible'


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return page


def undo_btn(page):
    return page.locator(UNDO_SEL)


def b_seq_of_grid(page, sheet, span=200):
    """网格里该表 B 列的**非空**业务键序列（1 基行号 + 值），用于比对"行序有没有变"。

    ⚠️ 逐行读到工作表末尾为止：越界会直接抛 `Range is out of bounds`（实测），
    所以用 try/catch 收尾，不能盲读固定行数。
    """
    return page.evaluate(
        "([sheet, n]) => { const ws = window.__univerAPI.getActiveWorkbook().getSheetByName(sheet);"
        " const out = []; for (let r = 0; r < n; r += 1) { let v;"
        " try { v = ws.getRange(r, 1).getValue(); } catch (e) { break; }"
        " if (v) out.push({ r: r + 1, v: String(v) }); } return out; }", [sheet, span])


def insert_quota_via_ui(page, quota_no):
    """走完整 UI：添加定额 → 搜索 → 选中 → 插入到选中行之后（本地插入，无网络往返）。"""
    page.get_by_role("button", name="添加定额").click()
    page.get_by_placeholder("输入项目名称或定额编号，如 母线 / TSY3-031").fill(quota_no)
    page.get_by_role("button", name=SEARCH_BTN).click()
    page.get_by_text(quota_no, exact=True).first.click()
    page.get_by_role("button", name="插入到选中行之后").click()
    page.wait_for_timeout(1000)


def _rows_of(api, sheet):
    data = preview(api)
    return data, rows_sorted(data["coord_map"], sheet)


def api_insert_row(api, sheet, **extra):
    """用**新保存契约**的 API 往该表末尾插一行（给"陈旧快照"用例造靶子）。

    载荷形状与服务端契约一致（`quota/e2e/README.md`）：`baseline` = 当前既有
    record_id 集合，`rows` = 既有行（只带 record_id）+ 一行 `record_id: null` 的新行。
    """
    data, rows = _rows_of(api, sheet)
    band = data["coord_map"][sheet]
    ids = [band[str(r)]["record_id"] for r in rows]
    payload = {"sheets": {sheet: {
        "baseline": ids,
        "rows": [{"record_id": i, "cells": {}} for i in ids]
                + [{"record_id": None, "cells": {}, **extra}],
    }}}
    r = api.post(f"/api/agent/sessions/{TEMPLATE_SESSION_ID}/preview/save",
                 data=payload, headers={"Content-Type": "application/json"}, timeout=120_000)
    assert r.ok, f"API 插行失败: {r.status} {r.text()[:300]}"
    return r.json()


def db_row_count(api, sheet_name):
    """该表在 DB 里的行数（经 coord_map：落库的行 record_id 是整数）。"""
    band = preview(api)["coord_map"].get(sheet_name) or {}
    return sum(1 for v in band.values() if v.get("record_id") is not None)


def grid_cell(page, sheet, a1):
    return page.evaluate(
        "([name, ref]) => window.__univerAPI.getActiveWorkbook().getSheetByName(name)"
        ".getRange(ref).getValue()", [sheet, a1])


def grid_cell_formula(page, sheet, a1):
    return page.evaluate(
        "([name, ref]) => window.__univerAPI.getActiveWorkbook().getSheetByName(name)"
        ".getRange(ref).getFormula()", [sheet, a1])


def test_new_quota_row_shows_name_unit_days_immediately(workbook, api):
    """🔴 用户报障：本地插入的定额行必须**当场**带出名称 / 单位 / 技工 / 普工。

    报障原文：「这怎么插入的行 名称不写，单位和单位定额也没有呀，就一个编号」——
    本地先行之后插入不再走服务端往返，若不把挑选器已经拿到的字段写进网格，
    用户看到的就是一行空壳。

    真值来源：`GET /quota-search`（与服务端保存时读的同一份参照库数据）。
    另钉两条：① 带出值**不计入**「保存修改（N）」（它是显示用，真值在服务端）；
    ② 保存后网格里的值不变（服务端按定额编号重新带出，结果一致）。
    """
    quota_no = "TSY3-031"
    hits = api.get("/api/agent/budget-entries/quota-search",
                   params={"q": quota_no, "budget_type": "construction", "limit": 5},
                   timeout=120_000).json()
    truth = next(h for h in hits if h["quota_no"] == quota_no)

    before, rows = _rows_of(api, SHEET)
    anchor = rows[1]
    activate_row(workbook, SHEET, anchor)
    insert_quota_via_ui(workbook, quota_no)

    new_row = anchor + 1
    assert grid_cell(workbook, SHEET, f"B{new_row}") == quota_no
    assert grid_cell(workbook, SHEET, f"C{new_row}") == truth["quota_name"], "名称必须当场带出"
    assert grid_cell(workbook, SHEET, f"D{new_row}") == (truth["unit"] or ""), "单位必须当场带出"
    assert abs(float(grid_cell(workbook, SHEET, f"F{new_row}") or 0)
               - float(truth["skilled_days"] or 0)) < 1e-6, "技工工日必须当场带出"
    assert abs(float(grid_cell(workbook, SHEET, f"G{new_row}") or 0)
               - float(truth["unskilled_days"] or 0)) < 1e-6, "普工工日必须当场带出"

    # 只读列也要预填（用户报障 3：「序号合计都要预填」）：
    #   ① 序号（A）：锚点序号 + 1；
    #   ② 合计列（H = F×E、I = G×E）：Univer 插行**只继承样式、不复制公式**（T0-1 实测）
    #      ⇒ 必须从锚点行复刻公式并把行号平移到新行，否则新行没有 0.00；
    #   ③ 小计/总计的 SUM 区间要覆盖到新行。
    assert int(grid_cell(workbook, SHEET, f"A{new_row}")) \
        == int(grid_cell(workbook, SHEET, f"A{anchor}")) + 1, "序号必须预填（锚点 +1）"
    assert grid_cell_formula(workbook, SHEET, f"H{new_row}") == f"=F{new_row}*E{new_row}", \
        "合计列 H 必须复刻锚点行公式（行号平移到新行）"
    assert grid_cell_formula(workbook, SHEET, f"I{new_row}") == f"=G{new_row}*E{new_row}"
    sub = workbook.evaluate(
        """([name, fromRow]) => {
          const ws = window.__univerAPI.getActiveWorkbook().getSheetByName(name);
          for (let r = fromRow - 1; r < fromRow + 30; r += 1) {
            const b = ws.getRange(r, 1, 1, 1).getValue();
            const c = ws.getRange(r, 2, 1, 1).getValue();
            if (String(b || '').includes('小计') || String(c || '').includes('小计')) {
              return { row: r + 1, formula: ws.getRange(r, 8, 1, 1).getFormula() };
            }
          }
          return { row: null, formula: null };
        }""", [SHEET, new_row])
    # 区间必须**包含**新行：`=SUM(I8:I28)` 且新行 = 11 ⇒ 8 ≤ 11 ≤ 28。
    #（⚠️ 别断言"区间终点 = 新行"：新行插在中部，区间终点是数据带最后一行（也跟着下移了一行）。）
    m = re.fullmatch(r"=SUM\(I(\d+):I(\d+)\)", (sub["formula"] or "").upper().replace(" ", ""))
    assert m and int(m.group(1)) <= new_row <= int(m.group(2)), \
        f"小计区间必须覆盖新行（小计行={sub['row']}、公式={sub['formula']!r}、新行={new_row}）"

    # 带出值（名称 / 单位 / 数量 / 工日）只用于显示，**不计入**计数：
    # 计数 = 新增 1 行 + 1 笔真实写入（定额编号 B，它是解析键，必须提交）。
    # 若带出值没被挡住，这里会是（7）（插 1 行 + 6 格"修改"）。
    workbook.get_by_text("保存修改（2）").wait_for(timeout=30_000)
    assert preview(api)["coord_map"][SHEET] == before["coord_map"][SHEET], "插入阶段不得写库"

    # 保存后服务端按定额编号重新带出，网格里的值必须一致（载荷里没有这些格，也不会丢）
    workbook.get_by_role("button", name=SAVE_BTN).click()
    workbook.wait_for_timeout(8000)
    assert grid_cell(workbook, SHEET, f"C{new_row}") == truth["quota_name"], "保存后名称不变"
    assert grid_cell(workbook, SHEET, f"D{new_row}") == (truth["unit"] or ""), "保存后单位不变"
    assert abs(float(grid_cell(workbook, SHEET, f"F{new_row}") or 0)
               - float(truth["skilled_days"] or 0)) < 1e-6, "保存后技工工日不变"


def test_local_insert_then_save_persists_row(workbook, api):
    """本地插行 → 保存 → DB 里真的多一行，且行序与网格一致。

    ⚠️ 与计划原文的写法差异（语义不变）：计数断言写成**整串等值**（`保存修改（2）`）
    而不是子串 `"2" in ...` —— 子串断言在计数 12 / 20 时也成立，等于没断言。
    """
    before, rows = _rows_of(api, SHEET)
    k = 1
    anchor_row = rows[k]
    seq_before = grid_quota_nos(workbook, SHEET, before["coord_map"])

    activate_row(workbook, SHEET, anchor_row)
    insert_quota_via_ui(workbook, "TSY3-031")

    # 行操作（1）+ 新行那一笔格改动（1）= 2
    workbook.get_by_text("保存修改（2）").wait_for(timeout=30_000)
    assert preview(api)["coord_map"][SHEET] == before["coord_map"][SHEET], "保存前不得写库"

    workbook.get_by_role("button", name=SAVE_BTN).click()
    workbook.get_by_text("已保存：新增 1 行、删除 0 行、修改 1 处").wait_for(timeout=60_000)

    after = preview(api)
    assert grid_quota_nos(workbook, SHEET, after["coord_map"]) == \
        seq_before[:k + 1] + ["TSY3-031"] + seq_before[k + 1:], "保存后行序与网格一致"
    assert len(rows_sorted(after["coord_map"], SHEET)) == len(rows) + 1, "DB 里多了一行"


def test_rejected_save_keeps_local_changes(workbook, api):
    """被拒的保存不改网格、不清撤销栈：用户可以直接改完重试。

    「制造陈旧快照」用的是**更短的那种**做法（计划 Step 1 的实施提示给了两条路）：
    提交前用 API 往该表插一行，让 DB 多出一条记录 —— 页面手里的 baseline 是加载那一刻
    的集合，因此不再等于 DB 当前集合 ⇒ 保存必然被 `stale_snapshot` 拒掉。
    （另一条路是"提交缺一行的 rows"，要先把 baseline 取成删行前的集合，绕。）
    """
    data, rows = _rows_of(api, SHEET)
    anchor_row = rows[1]

    activate_row(workbook, SHEET, anchor_row)
    insert_quota_via_ui(workbook, "TSY3-031")
    workbook.get_by_text("保存修改（2）").wait_for(timeout=30_000)
    local_before_save = b_seq_of_grid(workbook, SHEET)
    assert preview(api)["coord_map"][SHEET] == data["coord_map"][SHEET], "本地插入不得写库"

    # 服务端侧制造陈旧：API 直接给该表加一行（页面看不到，baseline 因此过期）
    api_insert_row(api, SHEET, quota_no="TSY3-032")

    workbook.get_by_role("button", name=SAVE_BTN).click()
    # ⚠️ 必须用 wait_for 而不是"睡 8 秒再看"：antd message 3 秒后自动消失，
    # 睡完再 count() 恒为 0（这条断言曾经因此假失败）。
    # 陈旧快照 → 明确提示"请刷新后重试"，且本地那一行与行序原样保留
    #（文案取自 localRows.SAVE_ERR_TEXT.stale_snapshot ⇒ 断言它，而不是泛泛的「刷新」）
    workbook.get_by_text(re.compile("数据已变化，请刷新后重试")).wait_for(timeout=60_000)
    assert b_seq_of_grid(workbook, SHEET) == local_before_save, "被拒后本地插入的行必须保留"
    assert undo_btn(workbook).is_enabled(), "被拒的保存不得清空撤销栈（用户还能撤回本地操作）"
    assert len(rows_sorted(preview(api)["coord_map"], SHEET)) == len(rows) + 1, \
        "API 的插入确实写库了（陈旧是有来源的）"


def test_undone_insert_leaves_no_pending_change(workbook, api):
    """🔴 孤儿脏数据回归：本地"插行 → 撤销"后保存键必须变灰（计数归零）。

    插行占一条撤销记录、它的格改动随行一起消失（`undo.js::withSingleUndoStep`），
    于是 `dirty` 里会留下一笔 **key 已不存在** 的格改动。不过滤它的话，保存键常亮、
    点下去却什么都提交不出去（`sheetNeedsSubmit` 判为"没动过"）。过滤点见
    `BudgetWorkbook` 的 `liveDirty`。
    """
    before, rows = _rows_of(api, SHEET)
    activate_row(workbook, SHEET, rows[0])
    insert_quota_via_ui(workbook, "TSY3-031")
    workbook.get_by_text("保存修改（2）").wait_for(timeout=30_000)

    assert undo_btn(workbook).is_enabled(), "插行后撤销键必须可用"
    undo_btn(workbook).click()
    workbook.wait_for_timeout(800)

    workbook.get_by_text("保存修改（0）").wait_for(timeout=30_000)
    assert preview(api)["coord_map"][SHEET] == before["coord_map"][SHEET], "全程不得写库"


def test_prefill_rows_are_materialized_only_when_touched(workbook, api):
    """细表预填显示行：没碰 → DB 仍 0 行；改一格再保存 → 整批物化落库。

    ⚠️ 本用例在 session 13 上会 **skip**：该 session 的细表 DB 里已有 10 行 ⇒
    生成器不会派生"预填显示行"（`record_id` 为 null 的行）。要真跑起来，需要一个
    细表 DB 为 0 行的 session。

    物化行要带解析键：服务端对细表新行强制要 `work_item`（`preview_commit.RESOLVE_KEYS`），
    缺失即 400 `missing_work_item`。Task 5 实测到这一缺口（当时只发 `{record_id: null, cells}`），
    已修：`BudgetWorkbook.parseKeysOf` 在 `prefillMaterialize` 为真时也给 `p:` 行从网格
    D/E 列读 `work_item`/`attr`，D 列为空的预填行**照发**（服务端用 `missing_work_item`
    明确拒掉，用户在网格里补上即可），不静默丢行。
    """
    band = dict(preview(api)["coord_map"].get(WORKLOAD) or {})
    if not band:
        pytest.skip("该 session 的细表没有任何行（既无既有行也无预填显示行）")
    if all(v.get("record_id") is not None for v in band.values()):
        pytest.skip("该 session 细表 DB 里已有行，没有预填显示行（record_id 全为 null 的才是）")
    assert all(v["record_id"] is None for v in band.values()), "预填场景下细表 DB 应为 0 行"

    first_row = min(int(r) for r in band)
    save = workbook.get_by_role("button", name=SAVE_BTN)

    # ① 改一格再撤回：等于"没碰过" ⇒ 保存后 DB 仍 0 行（没碰过的预填行不得落库）
    activate_row(workbook, WORKLOAD, first_row)
    workbook.evaluate(
        "([name, a1, v]) => window.__univerAPI.getActiveWorkbook()"
        ".getSheetByName(name).getRange(a1).setValue(v)", [WORKLOAD, f"G{first_row}", 7])
    workbook.wait_for_timeout(500)
    workbook.evaluate("async () => await window.__univerAPI.undo()")
    workbook.wait_for_timeout(500)
    if "（0）" not in save.inner_text().replace(" ", ""):
        save.click()
        workbook.wait_for_timeout(8000)
    assert db_row_count(api, WORKLOAD) == 0, "没碰过的预填行不得落库"

    # ② 改一格并保存 ⇒ 整批物化
    workbook.evaluate(
        "([name, a1, v]) => window.__univerAPI.getActiveWorkbook()"
        ".getSheetByName(name).getRange(a1).setValue(v)", [WORKLOAD, f"G{first_row}", 7])
    workbook.wait_for_timeout(500)
    save.click()
    workbook.wait_for_timeout(8000)
    assert db_row_count(api, WORKLOAD) == len(band), "碰过之后应整批物化"


def test_local_move_round_trips_through_save(workbook, api):
    """调序的语义：**交换两行的值、不动行序**（record_id 位置不变），保存后与网格一致。

    为什么这样断言：调序若同时改行序与改值，就等于把同一件事表达两次 ——
    服务端按提交顺序重排 record 之后结果会与网格相反（Ctrl+Z 只回滚值那一半，
    行序留在错位状态，脏数据会按位置把编辑记到相邻行头上）。所以这里钉住两条：
      ① 保存后网格的 B 列序列 == 调序那一刻的序列（值换了、位置没换）
      ② 这两行的 record_id 位置**不变**（顺序没动，动的是列值）
    """
    before, rows = _rows_of(api, SHEET)
    row = rows[1]
    ids_before = [before["coord_map"][SHEET][str(r)]["record_id"] for r in (row, row + 1)]

    activate_row(workbook, SHEET, row)
    seq_before = grid_quota_nos(workbook, SHEET, before["coord_map"])
    k = row - rows[0]                      # 该行在业务键序列里的下标
    workbook.get_by_role("button", name="下移").click()
    workbook.wait_for_timeout(1000)
    swapped = grid_quota_nos(workbook, SHEET, before["coord_map"])
    assert swapped == seq_before[:k] + [seq_before[k + 1], seq_before[k]] + seq_before[k + 2:], \
        "下移必须把相邻两行的 B 列值互换，其余行一字不动"

    workbook.get_by_role("button", name=SAVE_BTN).click()
    workbook.wait_for_timeout(8000)

    after = preview(api)
    ids_after = [after["coord_map"][SHEET][str(r)]["record_id"] for r in (row, row + 1)]
    assert ids_after == ids_before, "调序不得改变这两行的 record_id 位置（只换值、不换序）"
    assert grid_quota_nos(workbook, SHEET, after["coord_map"]) == swapped, \
        "保存后网格必须与调序那一刻一致（值跟身份走，没有双重交换）"
