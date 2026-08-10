"""设备大类映射 — 表四设备五级分组

优先级：先看配套类型 → 再看采购状态
- 一配套器材：cabinet/pdu/cable_mgmt/optical_protector（无论 status）
- 三利旧/搬迁设备：非配套 且 purchase_status ∈ {existing, relocation}
- 二主合同设备：非配套 且 purchase_status == "new"
- 四通用软件 / 五应用软件：预留（无数据源）
"""

SUPPLY_TYPES = {"cabinet", "pdu", "cable_mgmt", "optical_protector"}

CATEGORY_LABELS = {
    "一": "配套器材",
    "二": "主合同设备",
    "三": "利旧/搬迁设备",
    "四": "通用软件",
    "五": "应用软件",
}


def category_map(equipment_type: str, purchase_status: str) -> str:
    """返回设备所属大类编号 一/二/三/四/五"""
    eq_type = (equipment_type or "").lower()
    status = (purchase_status or "").lower()

    # 优先：配套器材（无论状态）
    if eq_type in SUPPLY_TYPES:
        return "一"

    # 次优：利旧/搬迁
    if status in ("existing", "relocation"):
        return "三"

    # 默认：主合同（new 或未知）
    return "二"
