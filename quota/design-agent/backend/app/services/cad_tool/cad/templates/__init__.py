"""② 数据模板模块 —— 跨项目通用的模板与数据资产。

显式边界（v3.7 四模块调整）：端口表模板 / 形态库 / 型号库 / 光模块库 / 线缆介质库归位于此。
本期只建立包边界与兼容导出，不改变任何运行时行为。
"""
from ..form_lib import load_form_library  # noqa: F401
from ..parsers.modules import load_dictionary  # noqa: F401

__all__ = ["load_form_library", "load_dictionary"]
