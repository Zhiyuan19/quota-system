"""④ 推理生成模块 —— 消费标准数据表 / 数据模板 / 规则引擎结果，编排生成最终表格。

显式边界（v3.7 四模块调整）：pipeline / export / golden / semantic 归位于此。
C 方案（2026-12-23）：语义适配层提供 JSON 规则稿通道（已确认才生效，草稿不落表）。
"""
from .semantic import (  # noqa: F401
    JsonTopologyAdapter,
    NullSemanticAdapter,
    OfflineTopologyAdapter,
    SemanticAdapter,
    TopologyGateError,
    default_adapter,
    payload_to_rules,
    review_topology_draft,
    rules_to_payload,
)
