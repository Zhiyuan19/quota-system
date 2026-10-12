"""预览编辑的共享列矩阵常量与值域转换（纯函数）。

本模块**不碰 DB、不碰 HTTP、不碰 writer**。白名单校验与写回计划（旧 ``validate_and_plan``）
已由 ``preview_commit.plan_commit``（按 ``record_id`` 定位）取代，本模块只剩两类内容：

- **共享列矩阵常量**：``EDITABLE_COLS`` 直接复用各 writer 的列映射常量**对象**（同源，
  不会与 writer 漂移，是"哪些列可写"的**唯一**定义处）；``FORMULA_COLS`` 把锁定列细分成
  公式列与矩阵外列（前端提示文案不同）；``BUDGET_TYPE_BY_SHEET`` 区分表三甲/三丙
  （同属 ``BudgetEntry``）。矩阵**只读**：``coord_map[sheet][row]["cols"]`` 与 writer
  常量是同一份对象，本模块不做任何就地修改（钉在 ``test_does_not_mutate_shared_cols``）。
- **值域转换（plan D6）**：``_convert_value`` 按 DB 字段名把前端格子值转成可写入 DB 的值，
  逐条规则见其 docstring。

两条已确认的坑仍由本模块体现：

1. **表四主材 L 列 ``material_category`` 是有损归一**（``电路→电缆`` 不可逆）→ 用户主动改
   L 时**原样写入**（``_convert_value`` 把它当文本列处理）；未改时**绝不**进计划（D1-b 保险）。
2. **表四设备 L 列 ``needs_installation``**：表格是 ``是/否`` 文本、DB 是 ``bool`` →
   ``_to_bool_zh``（``"是"→True``、``"否"→False``，其他一律拒绝）。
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

# ③ BudgetEntry 内部再按 budget_type 分施工/仪表（仅在 sheet 为表三甲/表三丙时有值）。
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
