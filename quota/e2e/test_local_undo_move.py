"""置灰规则与计数文案 E2E（本地先行）。

覆盖三条：
  1. 跨段插入置灰（表四主材）：选中甲供行 + 供货类型切乙供 ⇒ 「添加主材」置灰。
  2. 跨段移动置灰（表四主材）：相邻两行供货段不同 ⇒ 上移/下移置灰。
  3. 跨大类移动置灰（表四设备）：相邻两行大类不同 ⇒ 上移/下移置灰。
  另加：行操作计入「保存修改（N）」。

antd 下拉**必须限定作用域**：Select 渲染 `.ant-select-content`、下拉项渲染
`.ant-select-item-option`（关闭后 DOM 仍残留）⇒ 全局 locator 会 strict violation。
这里用「供货类型」标签的祖先链定位到工具条里那**一个** Select，选项只在**可见**下拉里取。

🔴 关于"相邻"：工具条的判据是**物理相邻**（选中行的上一行 / 下一行，且那行得是数据行），
   不是"数据行列表里的相邻"（表四设备的数据行被大类/子组头隔开、并不连续）。
"""
import re

import pytest

from helpers import (activate_row, cell_value, open_workbook, preview, reason_text,
                     rows_sorted)

MATERIAL = "表四主材"
EQUIPMENT = "表四设备"
SHEET = "表三甲"
SAVE_BTN = re.compile(r"保存修改（\d+）")
#: 只在**可见**下拉里取选项（关闭后的隐藏副本会撞 strict mode）
SUPPLY_OPTION_VISIBLE = ".ant-select-dropdown:visible .ant-select-item-option"


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return page


def _supply_select(page):
    """工具条里的供货类型 Select（限定在「供货类型」标签所在的那个 Space 内）。"""
    return page.get_by_text("供货类型", exact=True).locator("xpath=../..").locator(".ant-select")


def _pick_supply_type(page, value):
    _supply_select(page).click()
    page.locator(SUPPLY_OPTION_VISIBLE).filter(has_text=value).click()
    page.wait_for_timeout(500)


def test_material_cross_segment_insert_is_disabled(workbook, api):
    """表四主材：选中甲供行 + 供货类型切乙供 ⇒ 添加置灰并说明原因。"""
    data = preview(api)
    rows = rows_sorted(data["coord_map"], MATERIAL)
    if not rows:
        pytest.skip("session 表四主材无数据行")
    activate_row(workbook, MATERIAL, rows[0])
    workbook.get_by_text("供货类型").wait_for(timeout=10_000)
    _pick_supply_type(workbook, "乙供材料")
    assert "同供货类型" in reason_text(workbook), "跨段插入必须置灰并说明原因"
    assert not workbook.get_by_role("button", name="添加主材").is_enabled()


def test_material_cross_segment_move_is_disabled(workbook, api):
    """表四主材：相邻两行供货段不同 ⇒ 上移/下移置灰 + 文案「跨供货段的行不能互换顺序」。

    数据现状（实测）：session 13 的 35 行主材 J 列**全是甲供材料**（同一段），
    不存在天然的跨段相邻行。于是本用例在网格里把第二行（rows[1]）的 J 列（供货类型，
    属可编辑列）本地改成「乙供材料」——这正是用户改了某一行的供货类型之后的真实场景——
    再选中第一行（rows[0]，仍是甲供段）断言「下移」置灰。数据行不足两行时 skip。
    """
    data = preview(api)
    rows = rows_sorted(data["coord_map"], MATERIAL)
    if len(rows) < 2:
        pytest.skip("表四主材数据行不足两行，无法构成相邻对")

    # 制造跨段相邻对：第二行供货类型本地改成乙供材料（首行仍是甲供）
    workbook.evaluate(
        "([name, a1, v]) => window.__univerAPI.getActiveWorkbook()"
        ".getSheetByName(name).getRange(a1).setValue(v)", [MATERIAL, f"J{rows[1]}", "乙供材料"])
    workbook.wait_for_timeout(500)
    assert cell_value(workbook, MATERIAL, f"J{rows[1]}") == "乙供材料"

    activate_row(workbook, MATERIAL, rows[0])
    workbook.wait_for_timeout(300)
    assert cell_value(workbook, MATERIAL, f"J{rows[0]}") == "甲供材料", "首行仍是甲供段"
    assert "跨供货段" in reason_text(workbook), "跨段相邻行的移动必须置灰并说明原因"
    assert not workbook.get_by_role("button", name="下移").is_enabled()


def test_equipment_cross_category_move_is_disabled(workbook, api):
    """表四设备：相邻行大类不同 ⇒ 上移/下移置灰并说明原因（找不到则 skip）。

    大类 = A 列（分类编号，形如 `2.3.5`）的首段。工具条判据是**物理相邻**的两行，
    故这里只在"行号连续"的数据行对里找；找不到就 skip（本会话实测：模板把每个大类
    排成连续块，物理相邻的数据行恒同大类，且 A 列不可编辑 ⇒ 无法就地制造该条件）。
    """
    data = preview(api)
    rows = rows_sorted(data["coord_map"], EQUIPMENT)
    if len(rows) < 2:
        pytest.skip("表四设备数据行不足两行")

    major = {}
    for r in rows:
        v = cell_value(workbook, EQUIPMENT, f"A{r}")
        major[r] = str(v).split(".")[0] if v not in (None, "") else ""

    idx = None
    for j in range(len(rows) - 1):
        if (rows[j + 1] - rows[j] == 1                       # 物理相邻（中间没有其它行）
                and major[rows[j]] and major[rows[j + 1]]
                and major[rows[j]] != major[rows[j + 1]]):
            idx = j
            break
    if idx is None:
        pytest.skip(
            "该 session 表四设备没有'物理相邻且大类不同'的数据行"
            f"（数据行={rows}，大类={[major[r] for r in rows]}；"
            "模板把每个大类排成连续块 ⇒ 物理相邻的数据行恒同大类）")

    activate_row(workbook, EQUIPMENT, rows[idx])
    workbook.wait_for_timeout(300)
    assert "跨设备大类" in reason_text(workbook), "跨大类移动必须置灰并说明原因"
    assert not workbook.get_by_role("button", name="下移").is_enabled()


def test_save_button_counts_row_ops(workbook, api):
    """行操作计入「保存修改（N）」：删一行后计数为 1。"""
    data = preview(api)
    rows = rows_sorted(data["coord_map"], SHEET)
    activate_row(workbook, SHEET, rows[1])
    workbook.get_by_role("button", name="删除行").click()
    workbook.wait_for_timeout(800)
    txt = workbook.get_by_role("button", name=SAVE_BTN).inner_text()
    assert "（1）" in txt.replace(" ", ""), f"删一行后计数应为 1，实际 {txt}"
