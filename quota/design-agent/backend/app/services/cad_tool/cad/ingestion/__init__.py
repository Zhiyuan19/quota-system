"""① 输入解析模块 —— 三类材料 → 标准数据表，并填充项目信息槽位。

显式边界（v3.7 四模块调整）：devices / topology / modules / structure 归位于此。
本期只建立包边界与兼容导出，不改变任何运行时行为。
"""
from ..parsers.devices import (  # noqa: F401
    detect_room,
    instantiate,
    parse_cabinets,
    parse_device_list,
)
from ..parsers.topology import ConnectionRule, load_topology  # noqa: F401
