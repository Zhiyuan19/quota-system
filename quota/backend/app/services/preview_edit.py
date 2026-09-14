"""预览编辑（P1）的纯逻辑层：白名单校验 → 坐标→记录映射 → 值域转换。

本模块**不碰 DB、不碰 HTTP、不碰 writer**：输入是 T1（commit 3bddb94）产出的
``coord_map``、调用方按 sheet 分组的 DB 记录，以及前端提交的 ``changes``；输出是
一份「只含用户改动字段」的写回计划，或整批拒绝的理由。端点（``POST /preview/save``）
与真正的读-改-写由 T2-2 负责。

为什么把这三件事抽成纯函数（对应 plan D1 / D1-b / D4 / D6）：

- **D1**：保存走「服务端读-改-写」。所有坐标都在**改前**那一份 ``coord_map`` 上定位，
  所以本次改动组里即使有一格改的是路由字段（如表四主材 J 列 ``supply_type``），也不会
  让组内其它坐标漂移 —— 全部落在同一份改前映射上；重建新快照是 T2-2 的事。
- **D1-b**：只把**用户改动过的字段**放进计划。这是防止把 DB 写脏的唯一保险 —— 渲染值有
  两处**有损**：表四主材 L 列 ``material_category``（``电路``→``电缆``，多对一不可逆）、
  表四设备 L 列 ``needs_installation``（``bool``→``是/否`` 文本）。若"读渲染值 → 整表覆盖"，
  就会把 ``电路`` 写成 ``电缆``、把 ``True`` 写成 ``"是"``。本模块的输出结构天然只含改过的
  字段：未改字段一个条目都不生成。
- **D4**：任一坐标越权或值非法 → **整批拒绝**（返回的 plan 为空），不做部分成功。
- **D6**：值域转换表逐条实现，见 ``_convert_value``。

四个已确认的坑与处理位置：

1. **表四主材 L 列是有损归一**（``电缆→电路`` 不可逆）→ 用户主动改 L 时**原样写入**，
   不做反向映射（``_convert_value`` 把 ``material_category`` 当文本列处理）；未改时
   **绝不**进计划（D1-b 保险）。
2. **表四设备 L 列 ``needs_installation``**：表格是 ``是/否`` 文本、DB 是 ``bool`` →
   ``_to_bool_zh``（``"是"→True``、``"否"→False``，其他一律拒绝）。
3. **``record_id`` 只在同一张表内唯一**（主材 id 与设备 id 会重叠）→ 计划按 **sheet**
   分组（``plan[sheet][record_id][field]``），并由 ``sheet_for_db_table`` 给出对应的 DB 表；
   ``db_rows_by_sheet`` 同样按 sheet 分组交叉校验（``unknown_record``）。
4. **writer 中途 ``raise`` 时 ``coord_out`` 里没有 ``coord_map`` 键** → 调用方必须先判键
   存在（T2-2）；本模块对 ``coord_map`` 为 ``None`` / 非 dict 时给出 ``coord_map_missing`` 兜底。

列矩阵 ``EDITABLE_COLS`` 直接复用各 writer 的列映射常量**对象**（同源，不会与 writer 漂移），
**只读**：``coord_map[sheet][row]["cols"]`` 与 writer 常量是同一份对象，本模块不做任何就地
修改（钉在 ``test_does_not_mutate_shared_cols``）。
"""

from __future__ import annotations

import math

from app.scripts.generate_budget import (
    TABLE_3A_COLS,
    TABLE_3C_COLS,
    TABLE_4_EQUIPMENT_COLS,
    TABLE_4_MATERIAL_COLS,
)
from app.scripts.integration_workload import WORKLOAD_COLS

# ---------------------------------------------------------------------------
# ① 可编辑列矩阵（spec §6.1；值就是各 writer 的常量对象，不经拷贝 —— 同源）
# ---------------------------------------------------------------------------
EDITABLE_COLS: dict[str, dict[str, str]] = {
    "表三甲": TABLE_3A_COLS,
    "表三丙": TABLE_3C_COLS,
    "表四主材": TABLE_4_MATERIAL_COLS,
    "表四设备": TABLE_4_EQUIPMENT_COLS,
    "集成工作量细表": WORKLOAD_COLS,
}

# ② 公式列（plan D4 明令"一律拒绝"）：用来把 locked_column 细分成 formula_column 与
# not_editable —— 矩阵外列（如 A 序号列）与公式列的前端提示文案不同。
FORMULA_COLS: dict[str, frozenset[str]] = {
    "表三甲": frozenset({"H", "I"}),
    "表三丙": frozenset({"I", "J"}),
    "表四主材": frozenset({"G", "H", "I"}),
    "表四设备": frozenset({"G", "H", "I"}),
    "集成工作量细表": frozenset({"B", "I"}),
}

# ③ sheet 名 → DB 表标识（坑 #3：record_id 只在同一张表内唯一，必须按 sheet 决定查哪张表）。
# 表三甲/表三丙 同属 BudgetEntry，用 budget_type 区分（见 BUDGET_TYPE_BY_SHEET）。
DB_TABLE_BY_SHEET: dict[str, str] = {
    "表三甲": "BudgetEntry",
    "表三丙": "BudgetEntry",
    "表四主材": "BudgetMaterialEntry",
    "表四设备": "BudgetEquipmentEntry",
    "集成工作量细表": "IntegrationWorkloadEntry",
}

# BudgetEntry 内部再按 budget_type 分施工/仪表（仅在 sheet 为表三甲/表三丙时有值）。
BUDGET_TYPE_BY_SHEET: dict[str, str] = {
    "表三甲": "construction",
    "表三丙": "instrument",
}

# 数值列：DB 里是数值类型，必须有限且非负。
NUMERIC_FIELDS: frozenset[str] = frozenset({
    "quantity", "unit_price", "skilled_days", "unskilled_days",
    "machine_qty_per_unit", "machine_unit_price", "unit_days",
})

# 布尔列的表格表示（表四设备 L 列）：
_ZH_TRUE, _ZH_FALSE = "是", "否"
BOOL_FIELD_ZH = {"needs_installation": (_ZH_TRUE, _ZH_FALSE)}

# 文本列长度上限。取 255：这是传统 DB varchar 的常规上限，且远大于本项目所有文本列
# 的实际长度（材料名/规格/备注/施工项名称等，实测最长几十字符）——够用又能挡住
# 粘贴进来的大段内容（D4 的"防止写入超长内容"）。
TEXT_MAX_LEN = 255


class _InvalidValue(Exception):
    """值域转换失败。``reason`` 直接作为拒绝理由返回给调用方。"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def sheet_for_db_table(sheet) -> str | None:
    """sheet 名 → DB 表标识（如 ``表四设备`` → ``"BudgetEquipmentEntry"``）。

    用途：坑 #3 —— ``record_id`` 只在同一张表内唯一（主材 id 1-7 与设备 id 1-6 直接重叠），
    回写必须先按 sheet 名决定查/写哪张表，绝不能只凭 id 猜表。
    未知 sheet 返回 None（不抛异常，调用方按未知表处理）。
    """
    return DB_TABLE_BY_SHEET.get(sheet)


def _normalize_row(row) -> int | None:
    """把前端传来的行号规整成 int；拿不到合法整数则返回 None（→ unknown_row）。

    ``coord_map`` 的行号键是 int（1 基，与 openpyxl/Excel 一致，见 T1 契约）。
    JSON 里的行号理应是整数，这里出于防御接受整数与纯数字串（``"9"``）；
    显式拒绝 bool（``True`` 会等于 1）与非整数的 float（``9.5``）。
    """
    if isinstance(row, bool):
        return None
    if isinstance(row, int):
        return row
    if isinstance(row, float) and row.is_integer():
        return int(row)
    if isinstance(row, str) and row.strip().isdigit():
        return int(row.strip())
    return None


def _to_bool_zh(value, field: str) -> bool:
    """表四设备 L 列 ``needs_installation``：表格 ``是/否`` 文本 ↔ DB ``bool``。

    只接受 ``"是"``/``"否"``（首尾空白裁剪）与 ``True``/``False``。用 ``is True`` /
    ``is False`` 判定，避免 ``1``/``0`` 被 Python 的 bool 是 int 子类而误接受 —— 它们
    语义不明（是"是"还是计数？），一律 ``invalid_value``。
    """
    zh_true, zh_false = BOOL_FIELD_ZH[field]
    if value is True:
        return True
    if value is False:
        return False
    if isinstance(value, str):
        text = value.strip()
        if text == zh_true:
            return True
        if text == zh_false:
            return False
    raise _InvalidValue("invalid_value")


def _to_number(value) -> int | float:
    """数值列：必须是**有限**且**非负**的数。

    判断与理由：
    - **允许 0**：0 在本项目里是合法值 —— writer 装配 DB 值时一律写 ``r.quantity or 0``，
      模板数据行也以 0.00 展示；"该行本期不用这么多"用 0 表达是既有语义，禁 0 反而让
      用户无法把已填数字清成 0。负数则无意义（数量/工日/单价/定额都为负会让小计与总计
      出现反号），故拒。
    - **``inf``/``nan`` 拒绝**：非有限数写进 DB 会污染小计/总计公式（Excel 里传播成
      #NUM!/#DIV/0!），且 JSON 无法精确往返。
    - **接受字符串数字**（如 ``"48.00"``）：Univer 的单元格值 ``v`` 通常已是 number，但
      文本格式的单元格会给出字符串；``"48.00"`` 语义唯一（就是 48），拒绝它会让用户看到
      "明明是数字却被拒"。故按 ``float()`` 解析后走同一套范围校验；解析不了一律拒绝。
      形如 ``"1,000"``、``"48元"``、空串都解析失败 → 拒绝。
    - **bool 拒绝**：``True`` 不是数值（虽然它是 int 子类），出现在数值列是类型混淆。
    - 整数值统一返回 int（48.0 → 48），避免把浮点写进 DB 的 Integer 列。
    """
    if isinstance(value, bool):
        raise _InvalidValue("invalid_value")
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            raise _InvalidValue("invalid_value")
    else:
        raise _InvalidValue("invalid_value")
    if not math.isfinite(number) or number < 0:
        raise _InvalidValue("invalid_value")
    return int(number) if number.is_integer() else number


def _to_text(value) -> str:
    """文本列：裁剪首尾空白，长度不得超过 ``TEXT_MAX_LEN``。

    - 非字符串（数字/布尔对象）一律拒绝：数值列与文本列在矩阵里是明确区分的，让数字
      悄悄变字符串会把 DB 的文本列写进"看起来是数字"的内容（例如把 ``unit`` 写成 ``48``）。
    - ``None`` 视作空串：用户清空单元格（``v`` 为 null）即"清空该字段"，与 writer 的
      ``r.get("remark", "")`` 语义一致。
    - 超长拒绝，理由用 ``text_too_long``（与 ``invalid_value`` 区分，前端可给出
      "不能超过 255 字"的具体提示）。
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _InvalidValue("invalid_value")
    text = value.strip()
    if len(text) > TEXT_MAX_LEN:
        raise _InvalidValue("text_too_long")
    return text


def _convert_value(field: str, value):
    """按 DB 字段名做值域转换（plan D6）→ 可直接写入 DB 的值。

    文本列 ``material_category`` 属 D1-b 的例外：用户主动改 L 列时**原样写入**，
    不做反向归一（``电缆`` 就存 ``电缆``，不猜回 ``电路``）。
    """
    if field in BOOL_FIELD_ZH:
        return _to_bool_zh(value, field)
    if field in NUMERIC_FIELDS:
        return _to_number(value)
    return _to_text(value)


def validate_and_plan(
    changes,
    coord_map,
    *,
    db_rows_by_sheet: dict | None = None,
) -> tuple[dict, list[dict]]:
    """校验前端提交的单元格改动，产出「只含改动字段」的写回计划。

    Args:
        changes: ``[{sheet, row, col, value}]``（来自前端；``value`` 是 Univer 的单元格值
            ``v``，不是显示串）。
        coord_map: T1 产出：``{sheet: {行号(int, 1 基): {"record_id": int | None,
            "cols": {列字母: DB 字段名}}}}``。
        db_rows_by_sheet: ``{sheet: {record_id: <ORM 对象或 dict>}}``，调用方按 sheet 读出的
            DB 记录（本模块只用来交叉校验 record_id 存在，不读任何字段，故纯函数）。
            传 ``None`` 表示跳过这道交叉校验（调用方自负其责）。**必须按 sheet 分组**，
            因为 record_id 只在同一张表内唯一（坑 #3）。

    Returns:
        ``(plan, errors)``：
        - 成功：``plan = {sheet: {record_id: {字段: 转换后的值}}}``，``errors == []``。
          同一格多次出现时以**最后一次**为准。
        - 失败：``errors = [{sheet, row, col, reason}]`` 且 ``plan == {}`` —— 任一坐标
          越权或值非法就**整批拒绝**（plan D4），不做部分成功。每条出问题的 change 各报一条。

        ``reason`` 取值：
        ``malformed_change``（条目不是 dict）｜``coord_map_missing``（coord_map 缺失/非 dict，
        对应坑 #4 的兜底）｜``unknown_sheet``｜``unknown_row``｜``formula_column``（公式列）｜
        ``not_editable``（矩阵外的非公式列）｜``prefill_row``（``record_id`` 为 None 的预填行，
        由 T2-2 按 D3 先落库）｜``unknown_record``（record_id 不在该 sheet 的 DB 记录里）｜
        ``invalid_value``｜``text_too_long``。
    """
    errors: list[dict] = []
    # 键为 (sheet, record_id, 字段)：同一格/同一字段重复出现时后者覆盖前者（最后一次生效）
    planned: dict[tuple, object] = {}

    for change in changes or []:
        if not isinstance(change, dict):
            errors.append({"sheet": None, "row": None, "col": None,
                           "reason": "malformed_change"})
            continue
        sheet, row, col = change.get("sheet"), change.get("row"), change.get("col")
        rejected = {"sheet": sheet, "row": row, "col": col}

        # 坑 #4 兜底：writer 中途 raise 时 coord_out 里没有 coord_map 键
        if not isinstance(coord_map, dict):
            errors.append({**rejected, "reason": "coord_map_missing"})
            continue

        # ① sheet 白名单
        if sheet not in coord_map:
            errors.append({**rejected, "reason": "unknown_sheet"})
            continue

        # ② 行号必须登记在案
        row_number = _normalize_row(row)
        rows_map = coord_map[sheet] or {}
        if row_number is None or row_number not in rows_map:
            errors.append({**rejected, "reason": "unknown_row"})
            continue
        rejected["row"] = row_number
        row_entry = rows_map[row_number] or {}

        # ③ 列必须在改前那一行的 cols 里（公式列与矩阵外列都落在这里）
        col_key = col.strip().upper() if isinstance(col, str) else None
        cols = row_entry.get("cols") or {}
        if col_key is None or col_key not in cols:
            reason = ("formula_column"
                      if col_key is not None and col_key in FORMULA_COLS.get(sheet, ())
                      else "not_editable")
            errors.append({**rejected, "reason": reason})
            continue

        # ⑥ record_id 为 None ＝ 预填行（D3：T2-2 先把预填集整体落库再应用改动）
        record_id = row_entry.get("record_id")
        if record_id is None:
            errors.append({**rejected, "reason": "prefill_row"})
            continue

        # 坑 #3：record_id 只在同一张表内唯一 → 必须在本 sheet 的记录集里找得到
        if db_rows_by_sheet is not None and record_id not in (db_rows_by_sheet.get(sheet) or {}):
            errors.append({**rejected, "reason": "unknown_record"})
            continue

        # ④ 值域转换
        field = cols[col_key]
        try:
            converted = _convert_value(field, change.get("value"))
        except _InvalidValue as exc:
            errors.append({**rejected, "reason": exc.reason})
            continue

        # ⑤ 只登记用户改过的这一个字段（D1-b 保险）
        planned[(sheet, record_id, field)] = converted

    if errors:
        return {}, errors

    plan: dict[str, dict] = {}
    for (sheet, record_id, field), converted in planned.items():
        plan.setdefault(sheet, {}).setdefault(record_id, {})[field] = converted
    return plan, []
