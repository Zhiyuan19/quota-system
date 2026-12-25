"""配置加载：两份 YAML 是权威规则源，代码只读不写。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent


def _resolve_rulepack() -> Path | None:
    """规则资产包（C 方案）：仅当显式设置 `CAD_RULEPACK_DIR` 时启用，缺省行为不变。

    - 设了但目录/清单不全 → 启动即失败（不静默退回仓库散落文件）；
    - 包内资产优先于仓库同名文件；模板目录（templates/）在未设 CAD_TEMPLATE_DIR 时生效。
    """
    raw = os.environ.get("CAD_RULEPACK_DIR", "").strip()
    if not raw:
        return None
    rp = Path(raw).expanduser().resolve()
    if not (rp / "rulepack.yaml").exists():
        raise RuntimeError(
            f"CAD_RULEPACK_DIR 指向的目录不是规则资产包（缺 rulepack.yaml）：{rp}；"
            "请用 `python -m cad.rulepack build --out <dir>` 生成"
        )
    return rp


RULEPACK_DIR = _resolve_rulepack()


def _asset(name: str, fallback: Path) -> Path:
    """包内同名资产优先（规则包启用时），否则用仓库散落路径。"""
    if RULEPACK_DIR is not None:
        p = RULEPACK_DIR / name
        if p.exists():
            return p
    return fallback


if os.environ.get("CAD_TEMPLATE_DIR", "").strip():
    TEMPLATE_DIR = Path(os.environ["CAD_TEMPLATE_DIR"].strip())
elif RULEPACK_DIR is not None and (RULEPACK_DIR / "templates").is_dir():
    TEMPLATE_DIR = RULEPACK_DIR / "templates"
else:
    TEMPLATE_DIR = Path(r"D:\AI\engineering\AI设计-模板")
TEMPLATE_XLSX = TEMPLATE_DIR / "完整设计表.xlsx"
TOPOLOGY_TXT = TEMPLATE_DIR / "组网.txt"
MODULE_XLSX = TEMPLATE_DIR / "光模块技术参数.xlsx"
NET_DEFAULT_TPL_XLSX = TEMPLATE_DIR / "网络设备默认模板表格.xlsx"
# 型号规格库（硬件物理端口结构），放在工作区根目录，随项目版本化管理
SPEC_LIB_YAML = _asset("device_spec_library.yaml", BASE_DIR / "device_spec_library.yaml")
FORM_LIB_YAML = _asset("device_form_library.yaml", BASE_DIR / "device_form_library.yaml")
# 高可用组网技术库（IRF/iStack/CSS/VSS/VSU/M-LAG/DRNI/vPC/VRRP 的结构档案），v1.0
HA_LIB_YAML = _asset("high_availability_library.yaml", BASE_DIR / "high_availability_library.yaml")
# 其余规则/字典资产（配置视图、基线校验用；运行时加载函数也走这里解析）
MAPPING_YAML = _asset("template_mapping.yaml", BASE_DIR / "template_mapping.yaml")
GOLDEN_SPEC_YAML = _asset("golden_standard_spec.yaml", BASE_DIR / "golden_standard_spec.yaml")
GOLDEN_MANIFEST_YAML = _asset("golden/manifest.yaml", BASE_DIR / "golden" / "manifest.yaml")
GOLDEN_RULES_DIR = (RULEPACK_DIR / "golden" / "rules") if RULEPACK_DIR is not None else (BASE_DIR / "golden" / "rules")
OPTICAL_MODULE_LIB_YAML = _asset("optical_module_library.yaml", BASE_DIR / "optical_module_library.yaml")
CABLE_MEDIA_LIB_YAML = _asset("cable_media_library.yaml", BASE_DIR / "cable_media_library.yaml")

# 材料未提供信息的落表标记：不用空值、不猜值，统一写「待确认」
UNKNOWN = "待确认"


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"配置文件缺失：{path}")
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@dataclass
class ProjectInput:
    """项目级输入（一期只支持单机房单批次）。

    口径（v3.4）：
      - **输入材料里没有的字段一律不臆造**，不填就落表写「待确认」。
      - 分两组：**项目基本信息**（材料未提供、须人工补录：项目名称 / 机房名称 / 批次）；
        **项目配置项**（默认设置参数：供方 / 施工方 / 冗余系数 / 电源模块缺省）。
      - **走线方式、同机柜长度、跨机柜长度本期不处理**：前端不设配置项，落表一律「待确认」，
        下一期补「自动提取」后再接入（C4 档位规则保留，有长度值时照常生效）。
    """
    # —— 项目基本信息 ——
    project_name: str = ""
    room: str = ""                       # 机房名称：材料未提供 → 待确认
    room_source: str = "待确认"          # input（用户填 / 输入表识别）/ 待确认
    batch: str = ""                      # 批次（局内 / 出局边界）
    # —— 项目配置项（默认设置参数，有规则依据，不改动业务事实）——
    supplier: str = ""                   # 供方：材料未提供 → 待确认
    builder: str = ""                    # 施工方：材料未提供 → 待确认
    redundancy_factor: float = 1.1       # 规则参数（材料表公式）
    power_module_default: int = 2        # 规则参数（Q18 口径）
    cable_length_step_m: int = 5         # 规则参数（C4 档位），本期无长度输入，保留供下期自动提取
    # PL-5（2026-12-21）：M-LAG 互联数量默认 2+2，随项目配置可调；组网说明显式给数时以文本为准
    peer_link_count: int = 2             # peer-link 缺省条数（取业务口最高速率组）
    keepalive_count: int = 2             # keepalive 缺省条数（取业务口最低速率组）
    # HA-1（2026-12-22）：高可用技术缺省：组网说明未写技术名时按该技术打标签与收约束；空 = 只按文本识别
    ha_tech_default: str = ""

    def pending_inputs(self) -> list[dict]:
        """材料未提供、落表写「待确认」的项，供落表标注与校验清单集中呈现。"""
        out: list[dict] = []
        if not self.room:
            out.append(
                {
                    "field": "room",
                    "label": "机房名称",
                    "value": UNKNOWN,
                    "landing": "布线表「机房」列（从、到）",
                    "how": "在「项目基本信息」填写；输入表若含机房名会自动识别",
                }
            )
        if not self.supplier:
            out.append(
                {
                    "field": "supplier",
                    "label": "供方（线缆供货单位）",
                    "value": UNKNOWN,
                    "landing": "布线表「供方」列",
                    "how": "在「项目配置项」填写；属默认设置参数，不是业务事实",
                }
            )
        if not self.builder:
            out.append(
                {
                    "field": "builder",
                    "label": "施工方",
                    "value": UNKNOWN,
                    "landing": "布线表「施工方」列",
                    "how": "在「项目配置项」填写；属默认设置参数，不是业务事实",
                }
            )
        out.append(
            {
                "field": "cable_length",
                "label": "线缆长度",
                "value": UNKNOWN,
                "landing": "布线表「长度」列、材料表规格串",
                "how": "本期不做长度测算：前端不设配置项，落表写「待确认」；下一期补自动提取（机房平面图走线测算）后回填",
            }
        )
        out.append(
            {
                "field": "route_mode",
                "label": "走线方式",
                "value": UNKNOWN,
                "landing": "布线表「走线方式」列",
                "how": "本期不做走线判定：前端不设配置项，落表写「待确认」；下一期补自动提取后回填",
            }
        )
        return out

    def basic_group(self) -> list[str]:
        """项目基本信息字段（材料未提供、须人工补录）。"""
        return ["project_name", "room", "batch"]

    def config_group(self) -> list[str]:
        """项目配置项字段（默认设置参数）。"""
        return [
            "supplier", "builder", "redundancy_factor", "power_module_default",
            "peer_link_count", "keepalive_count", "ha_tech_default",
        ]


@dataclass
class RuleConfig:
    """从 template_mapping.yaml 摘出的运行时规则视图。"""
    raw: dict[str, Any]
    version: str = ""
    port_baseline: dict[str, Any] = field(default_factory=dict)
    cable_baseline: dict[str, Any] = field(default_factory=dict)
    interconnect: dict[str, Any] = field(default_factory=dict)
    uplink: dict[str, Any] = field(default_factory=dict)
    validations: dict[str, str] = field(default_factory=dict)
    # 线缆选型规则启停状态（E.5 配置页可改，默认全启用）
    cable_rule_enabled: dict[str, bool] = field(default_factory=dict)


def load_rules(mapping_path: Path | None = None) -> RuleConfig:
    path = mapping_path or MAPPING_YAML
    raw = _load_yaml(path)
    br = raw.get("business_rules", {})
    cable = br.get("cable_selection_baseline", {})
    enabled = {k: True for k in cable.get("rules", {})}
    return RuleConfig(
        raw=raw,
        version=str(raw.get("version", "")),
        port_baseline=br.get("port_allocation_baseline", {}),
        cable_baseline=cable,
        interconnect=br.get("interconnect_instantiation", {}),
        uplink=br.get("uplink_instantiation", {}),
        validations=raw.get("validation", {}) or {},
        cable_rule_enabled=enabled,
    )


def load_golden(path: Path | None = None) -> dict[str, Any]:
    return _load_yaml(path or GOLDEN_SPEC_YAML)


PROJECT_INPUT_FILE = BASE_DIR / "project_input.json"


def load_project_input(path: str | Path | None = None) -> ProjectInput:
    """读取已保存的项目基本信息（前端「项目基本信息」保存的同一份文件）。

    CLI 与 Web 共用一份：前端保存后 `run_demo.py` 也按新值出表；文件不存在则全用缺省
    （机房名称 / 供方 / 施工方落表写「待确认」）。
    """
    import json

    p = ProjectInput()
    f = Path(path) if path else PROJECT_INPUT_FILE
    if not f.exists():
        return p
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return p
    for k, v in (data or {}).items():
        if not hasattr(p, k):
            continue
        if v in (None, ""):
            # 空串 = 显式清空：文本字段置空（→ 待确认），数值字段回退缺省
            if isinstance(getattr(p, k), str):
                setattr(p, k, "")
            continue
        setattr(p, k, v)
    p.room_source = "input" if p.room else "待确认"
    return p


def ceil_redundancy(base: int, factor: float) -> int:
    """冗余后向上取整。factor=1.1 时走整数实现 (base*11+9)//10，避免浮点误差。"""
    if abs(factor - 1.1) < 1e-9:
        return (base * 11 + 9) // 10
    import math
    return math.ceil(base * factor - 1e-9)


def output_dir() -> Path:
    d = BASE_DIR / "output"
    d.mkdir(parents=True, exist_ok=True)
    return d
