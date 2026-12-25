"""数据模型：所有跨模块传递的结构都在这里，带来源标记。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

# ---------------- 来源标记（可追溯性的最小单元） ----------------
Source = Literal[
    "input",                                   # 清单/组网说明直接给出
    "rule",                                    # 确定性规则推导
    "rule_config",                             # 由配置的规则驱动
    "model",                                   # 语义层（LLM）产出
    "human",                                   # 人工填写/确认
    "default_fallback",                        # 空集降级（端口按号升序等）
    "default_assumption_needs_verification",   # 缺省假设，须人工核实
]

STATUS_OCCUPIED = "已占用"
STATUS_RESERVED = "预留"
STATUS_EMPTY = "空"


@dataclass
class PortSpec:
    """设备端口形态：端口类型与速率分开存。"""
    speed: str            # GE / 10GE / 25GE / 100GE / 200GE
    port_type: str        # 电口 / 光口
    package: str          # RJ45 / SFP+ / SFP28 / QSFP28 / QSFP+
    media: str            # 电口 / 多模 / 单模 / 未知
    count: int
    role: str = "business"        # mgmt / console / business / uplink_only

    def label(self) -> str:
        return f"{self.count}*{self.speed}({self.media})"


@dataclass
class OpticalModule:
    """实配光模块：字典型号 + 速率 + 媒体 + 数量。"""
    speed: str
    media: str
    count: int
    package: str = ""
    model: str = ""
    max_distance_m: int | None = None
    connector: str = ""


@dataclass
class DeviceType:
    seq: int
    name: str
    vendor: str
    model: str
    unit: str
    qty: int
    config_text: str
    ports: list[PortSpec] = field(default_factory=list)
    modules: list[OpticalModule] = field(default_factory=list)
    power_modules: int = 2
    power_module_source: Source = "default_assumption_needs_verification"
    is_network: bool = False
    device_class: str = "terminal"      # network / terminal
    notes: list[str] = field(default_factory=list)


@dataclass
class DeviceInstance:
    """设备实例：设备类型 × 编号，如「业务交换机-1」。"""
    type_name: str
    index: int
    name: str
    vendor: str
    model: str
    cabinet: str = ""
    room: str = ""
    is_network: bool = False

    @property
    def location(self) -> str:
        return self.cabinet or "待确认"


@dataclass
class Port:
    """单个物理端口（端口表的一行来源）。

    物理端口 = 交换机端口（固定 / 由业务板卡决定）+ 端口模块（选配）。
    speed / port_type / package 描述**端口本身**的形态；
    module_* 描述**插在这个端口上的模块**（选配）。
    实配为空不等于端口不存在——无模块的端口照样占一行，module 显示「空」。
    """
    slot: str
    card: str
    number: int
    speed: str                      # 端口硬件速率
    port_type: str                  # 光口 / 电口
    package: str
    media: str
    display_no: str = ""            # 端口表 C 列显示值（X/X/X，v3.6 起；功能口为空）
    numbering: str = "global"       # 编号口径：global（盒式 0/0/端口）/ per_card（框式 板卡/0/端口）
    role: str = "business"          # business / mgmt / console / combo
    # ---- 端口能力（v3.6，来自型号档案）----
    speed_modes: list[str] = field(default_factory=list)          # 端口支持速率档，如 [25GE, 50GE]
    supported_modules: list[dict] = field(default_factory=list)   # 可插模块清单 [{speed, package}]
    status: str = STATUS_EMPTY      # 已占用 / 预留 / 空（链路占用层面）
    # ---- 实配模块（选配）----
    module: str = ""                # 端口模块类型列显示值：10GE单模 / 空 / 电口 / MGMT
    module_speed: str = ""
    module_media: str = "单模"
    module_distance_m: int | None = None
    module_source: Source = "rule"  # input（清单声明）/ rule（按链路推导）/ default_fallback（无模块）
    module_declared: bool = True     # 清单是否声明过实配模块（False = 数量未知，端口按可接线处理）
    # ---- 对端 ----
    peer_name: str = ""
    peer_location: str = ""
    peer_model: str = ""
    peer_port: str = ""
    note: str = ""
    source: Source = "rule"

    def full_no(self) -> str:
        """端口编号：框式 槽位/板卡/端口，盒式 0/0/端口。"""
        return f"{self.slot}/{self.card}/{self.number}"

    def has_module(self) -> bool:
        """该端口能否接链路。

        电口与功能口固化，无需模块；
        未声明实配模块的设备（清单只写端口规格）按可接线处理，接线后按链路回填模块；
        已声明模块的设备，只有实配了模块的光口才可接线。
        """
        if self.port_type == "电口" or self.role != "business":
            return True
        if not self.module_declared:
            return True
        return bool(self.module) and self.module != "空"

    @property
    def link_speed(self) -> str:
        """链路速率 = 光模块速率 ≤ 端口速率（R2）；电口按端口速率。"""
        return self.module_speed or self.speed

    def mark_empty_module(self) -> None:
        """未实配模块：光口写「空」，电口/功能口已固化无需处理。"""
        if self.port_type == "光口" and self.role == "business" and not self.module:
            self.module = "空"
            self.module_source = "default_fallback"


@dataclass
class LinkIntent:
    """连接意图：确定性实例化的产物，一条链路两端各一个端口。"""
    local_device: str
    local_port_no: str
    peer_device: str
    peer_port_no: str
    speed: str
    relation: str                  # uplink / interconnect
    media: str                     # 单模 / 多模 / 电口
    purpose: str = ""              # 互联用途：peer_link / keepalive（空 = 普通互联或上联）
    ha_tech: str = ""              # 高可用技术 id：stack / irf / istack / css / vss / vsu / mlag / drni / vpc（空 = 未声明）
    is_offline: bool = False       # 出局链路
    source: Source = "rule"
    rule_ref: str = ""             # 依据的组网说明条目
    note: str = ""


@dataclass
class CableRow:
    """布线表一行。"""
    seq: int
    cable_name: str
    spec: str
    length_m: int | None = None      # None = 材料未提供实测长度，落表写「待确认」（v3.4）
    qty: int = 0
    from_room: str = ""
    from_cabinet: str = ""
    from_device: str = ""
    to_room: str = ""
    to_cabinet: str = ""
    to_device: str = ""
    supplier: str = ""              # 供方：材料未提供时留空，落表写「待确认」
    builder: str = ""               # 施工方：同上
    route: str = "待确认"            # 走线方式：本期不测算，落表「待确认」
    note: str = ""
    source: Source = "rule"
    length_source: Source = "default_assumption_needs_verification"


@dataclass
class MaterialRow:
    seq: int
    kind: str
    spec: str
    unit: str
    qty: int
    note: str = ""
    source: Source = "rule"
    formula: str = ""


@dataclass
class Issue:
    """校验/告警条目。"""
    level: Literal["blocking", "warning", "info"]
    code: str
    message: str
    target: str = ""
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunResult:
    devices: list[DeviceInstance] = field(default_factory=list)
    links: list[LinkIntent] = field(default_factory=list)
    port_tables: dict[str, list[Port]] = field(default_factory=dict)
    cables: list[CableRow] = field(default_factory=list)
    materials: list[MaterialRow] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    # 设备类型 → 端口表模板匹配结果（含改写项，供配置页与校验清单展示）
    template_matches: dict[str, dict] = field(default_factory=dict)
    # 设备类型 → 型号规格（物理端口结构），v3.0 新增
    spec_matches: dict[str, dict] = field(default_factory=dict)
    # 材料未提供、按缺省/待确认处理的项（v3.3 补丁：机房名称、供方、施工方、长度、走线方式）
    pending_inputs: list[dict] = field(default_factory=list)
    # 本次运行命中的高可用技术（技术 id -> 应用记录），供校验清单与配置页展示
    ha_tech: dict[str, dict] = field(default_factory=dict)
    # 连接规则来源：offline_text（组网描述文本）/ json_topology（已确认语义规则稿）/ semantic_rules（内存规则）
    topology_source: str = ""

    def blocking(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "blocking"]
