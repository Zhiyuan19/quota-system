"""公共契约层 —— 跨模块共享的数据模型与配置常量。

本期为兼容导出：models.py / config.py 物理上仍在 cad/ 根目录，
通过本包提供稳定的模块边界引用，不改变任何运行时行为。
"""
from ..config import (  # noqa: F401
    ProjectInput,
    RuleConfig,
    UNKNOWN,
    load_project_input,
    load_rules,
)
from ..models import (  # noqa: F401
    CableRow,
    DeviceInstance,
    DeviceType,
    Issue,
    LinkIntent,
    MaterialRow,
    Port,
    RunResult,
)
