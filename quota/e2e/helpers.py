"""E2E 通用操作。取值一律走"服务端公开 API"或"用户真实操作路径"。"""
from conftest import TEMPLATE_SESSION_ID


def preview(api, session_id=TEMPLATE_SESSION_ID):
    """读服务端的 coord_map / editable —— 这是"哪一行落在哪个坐标"的真值来源。"""
    r = api.get(f"/api/agent/sessions/{session_id}/preview", timeout=120_000)
    assert r.ok, f"GET /preview 失败: {r.status} {r.text()[:300]}"
    return r.json()


def row_of_record(coord_map, sheet_name, record_id):
    """某条记录落在第几行（1 基）；不在该表则 None。"""
    for row, entry in (coord_map.get(sheet_name) or {}).items():
        if entry.get("record_id") == record_id:
            return int(row)
    return None


def rows_sorted(coord_map, sheet_name):
    return sorted(int(r) for r in (coord_map.get(sheet_name) or {}))


def open_workbook(page, frontend_url, session_id=TEMPLATE_SESSION_ID):
    page.goto(f"{frontend_url}/agent/{session_id}/workbook", wait_until="load", timeout=120_000)
    _wait_univer_api(page)
    page.wait_for_selector("canvas", timeout=60_000)
    page.wait_for_timeout(3000)  # Univer 没有 ready 事件，等首屏网格绘完


def reload_workbook(page, frontend_url, session_id=TEMPLATE_SESSION_ID):
    """重新加载预览页，让浏览器里的快照与 coord_map 跟上服务端的改动。

    ⚠️ 用 API 造完数据必须 reload：页面里的 snapshot/coord_map 是加载那一刻的旧值，
    而"选中行 → record_id"正是查它 —— 不刷新就会删错行。
    """
    page.reload(wait_until="load", timeout=120_000)
    _wait_univer_api(page)
    page.wait_for_selector("canvas", timeout=60_000)
    page.wait_for_timeout(3000)
    return page


def _wait_univer_api(page, timeout=120_000):
    """等 DEV-only 钩子 `window.__univerAPI` 出现（setup.js 常驻提供，spec §8.3 / D11）。

    超时必须给出可行动的提示 —— 最常见原因是把 dev server 跑成了 `vite preview`
    （生产构建里该钩子被 DCE 掉，必然超时）。
    """
    try:
        page.wait_for_function("!!window.__univerAPI", timeout=timeout)
    except Exception as exc:
        raise RuntimeError(
            "window.__univerAPI 未出现：请确认前端跑的是 **dev server**（vite），"
            "而不是 `vite preview` —— 生产构建里该 DEV-only 钩子会被 DCE 掉。"
        ) from exc


def activate_sheet(page, sheet_name):
    page.evaluate(
        "(name) => {"
        " const ws = window.__univerAPI.getActiveWorkbook().getSheetByName(name);"
        " if (!ws) throw new Error('找不到工作表: ' + name);"
        " ws.activate();"
        "}",
        sheet_name,
    )
    page.wait_for_timeout(300)


def activate_row(page, sheet_name, row1based):
    """把选区放到该表某行的 A 列。

    ⚠️ 必须用 A1 字符串：`getRange(row, column, numRows, numColumns)` 的多参签名是
    **数量**语义而非 end 语义（T0 实测：传 (19,0,19,12) 得到 A20:L38，不是 A20:M20）。

    程序化 `activate()` **不**触发 `onSelectionChange`（它走 ONLY_SET、不推 moveEnd），
    但**会**派发命令 `sheet.operation.set-selections` —— 组件已订阅该命令并刷新选区，
    所以这里不需要任何"键盘微动"。
    """
    activate_sheet(page, sheet_name)
    page.evaluate(
        "(a1) => window.__univerAPI.getActiveWorkbook().getActiveSheet().getRange(a1).activate()",
        f"A{row1based}",
    )
    page.wait_for_timeout(300)


def cell_value(page, sheet_name, a1):
    return page.evaluate(
        "([name, a1]) => window.__univerAPI.getActiveWorkbook()"
        ".getSheetByName(name).getRange(a1).getValue()",
        [sheet_name, a1],
    )


def grid_quota_nos(page, sheet_name, coord_map):
    """按网格行序读该表全部数据行的 B 列（定额编号）。

    🔴 这是行操作断言的**业务键序列**——不要用 record_id 差集定位新行：
    任何一次行操作都是整表删光重插，**全表 record_id 重新生成**
    （实测：插入 1 行后 diff 出 20 个"新" id），id 跨写库不稳定。
    """
    rows = rows_sorted(coord_map, sheet_name)
    args = [{"name": sheet_name, "a1": f"B{r}"} for r in rows]
    vals = page.evaluate(
        "(args) => args.map((x) => window.__univerAPI.getActiveWorkbook()"
        ".getSheetByName(x.name).getRange(x.a1).getValue())",
        args,
    )
    return [v if isinstance(v, str) else "" for v in vals]


def wait_cell_value(page, sheet_name, a1, expected, timeout=30_000):
    """等某格渲染成期望值（重建实例后用它做同步点）。"""
    page.wait_for_function(
        "([name, a1, want]) => window.__univerAPI.getActiveWorkbook()"
        ".getSheetByName(name).getRange(a1).getValue() === want",
        arg=[sheet_name, a1, expected],
        timeout=timeout,
    )


def grid_col_values(page, sheet_name, col0, r0, rows):
    """读某表从 r0（0 基）起 rows 行的某列（0 基）—— 行序断言用它比业务键序列。"""
    return page.evaluate(
        "([name, c, r, n]) => window.__univerAPI.getActiveWorkbook().getSheetByName(name)"
        ".getRange(r, c, n, 1).getValues().map((x) => x[0])",
        [sheet_name, col0, r0, rows],
    )


def undo_once(page):
    """点一次"撤销"（走 facade，与工具栏按钮同一条命令链）。返回是否真的撤销了。"""
    return page.evaluate("async () => await window.__univerAPI.undo()")


def undo_stack_depth(page, cap=100):
    """撤销栈深度（销毁式：会把栈耗尽 —— 只在需要"清点"的用例里用）。"""
    return page.evaluate(
        """async (cap) => {
          let n = 0;
          while (n < cap) { if (!(await window.__univerAPI.undo())) break; n += 1; }
          return n;
        }""",
        cap,
    )


def undo_button(page):
    """工具栏撤销键。

    ⚠️ 必须限定 `:visible`：实测同一时刻页面里有 **两个** 匹配
    `[data-u-command="univer.command.undo"]` 的节点（另一个在 `.univer-invisible`
    隐藏副本里），裸选择器会 `strict mode violation`。
    """
    return page.locator('[data-u-command="univer.command.undo"]:visible')


def reason_text(page):
    """操作条右侧的禁用原因文案（PreviewRowToolbar 里的 data-testid）。"""
    return page.get_by_test_id("row-op-reason").inner_text().strip()


def insert_row_via_api(api, sheet, after_record_id, **extra):
    """用 API 直接插一行（给"删除 / 调序"用例造靶子，避免每次都走一遍 UI）。

    ⚠️ 调完必须 `reload_workbook`：页面里的 snapshot / coord_map 此时是**旧**的，
    而"选中行 → record_id"正是查它 —— 不刷新就会删错行（这是本套 E2E 最容易
    写出"看起来通过其实删错行"的地方）。
    """
    payload = {"op": "insert", "sheet": sheet, "after_record_id": after_record_id, **extra}
    r = api.post(f"/api/agent/sessions/{TEMPLATE_SESSION_ID}/preview/rows", data=payload,
                 timeout=120_000)
    assert r.ok, f"插入失败: {r.status} {r.text()[:300]}"
    return r.json()


def delete_row_via_api(api, sheet, record_id):
    r = api.post(f"/api/agent/sessions/{TEMPLATE_SESSION_ID}/preview/rows",
                 data={"op": "delete", "sheet": sheet, "record_id": record_id},
                 timeout=120_000)
    assert r.ok, f"删除失败: {r.status} {r.text()[:300]}"
    return r.json()
