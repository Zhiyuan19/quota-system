"""设备形态库：端口构造成骨架（v3.6）。

分工（三层，不可混用）：
    形态库（本模块）  = 这类设备的端口**怎么排**：编号法、槽位法、功能口标配、组展开规则
    型号档案          = 某型号**排多少**：组数、每组口数、速率、封装、起始号
    端口表模板库      = 表格**长什么样**：列映射、块布局、表头、列宽

本模块只做一件事：把「形态骨架 + 型号参数」展开成**端口组卡片字典**，
交给 `spec_lib` 转成 `CardSpec` 并由 `physical_ports` 逐口展开。
不 import spec_lib，避免循环依赖；卡片仍是 dict，字段与 v3.2 型号档案一致。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

# 功能口位置
POSITION_BEFORE = "before_business"
POSITION_AFTER = "after_business"


@dataclass
class FunctionalPortGroup:
    """形态标配的功能口组（Console / MGMT / COMBO 等固化电口）。"""

    role: str
    name: str
    count: int
    port_type: str = "电口"
    package: str = "RJ45"
    start_no: int = 0
    no_port_number: bool = False

    def to_card(self) -> dict:
        return {
            "seq": 0,
            "name": self.name,
            "count": self.count,
            "speed": "",
            "port_type": self.port_type,
            "package": self.package,
            "start_no": self.start_no,
            "repeat": 1,
            "roles": [self.role] * self.count,
            "module_speeds": [],
            "no_port_number": self.no_port_number,
        }


@dataclass
class FormSpec:
    """一种设备形态：决定端口如何从「组」展开成「口」。"""

    id: str
    label: str
    numbering: str = "global"            # global / per_card
    slot: str = "0"
    slot_capacity: int = 1
    functional_in_table: bool = True
    functional_position: str = POSITION_AFTER
    functional_ports: list[FunctionalPortGroup] = field(default_factory=list)
    group_expansion: str = "sequential"   # sequential / per_card_repeat
    group_defaults: dict = field(default_factory=dict)
    applies_to: str = ""
    invariants: list[str] = field(default_factory=list)
    # v3.6：端口号统一 X/X/X 三段式（业务槽位/子卡/端口号），从 1 起
    port_no_format: str = "X/X/X"
    port_no_start: int = 1
    continuous_across_speed: bool = True

    def profile(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "applies_to": self.applies_to,
            "numbering": self.numbering,
            "port_no_format": self.port_no_format,
            "port_no_start": self.port_no_start,
            "continuous_across_speed": self.continuous_across_speed,
            "slot": self.slot,
            "slot_capacity": self.slot_capacity,
            "functional_in_table": self.functional_in_table,
            "functional_position": self.functional_position,
            "functional_ports": [
                {
                    "role": f.role,
                    "name": f.name,
                    "count": f.count,
                    "port_type": f.port_type,
                    "package": f.package,
                    "no_port_number": f.no_port_number,
                }
                for f in self.functional_ports
            ],
            "group_expansion": self.group_expansion,
            "group_defaults": self.group_defaults,
            "invariants": self.invariants,
        }


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "")).lower()


def _parse_functional(items: list | None) -> list[FunctionalPortGroup]:
    out: list[FunctionalPortGroup] = []
    for it in items or []:
        role = str(it.get("role") or "").upper()
        if not role:
            continue
        count = int(it.get("count") or 1)
        out.append(
            FunctionalPortGroup(
                role=role,
                name=str(it.get("name") or ""),
                count=count,
                port_type=str(it.get("port_type") or "电口"),
                package=str(it.get("package") or "RJ45"),
                start_no=int(it.get("start_no") or 0),
                no_port_number=bool(it.get("no_port_number")),
            )
        )
    return out


def load_form_library(path: str | Path) -> dict[str, FormSpec]:
    """读取形态库，返回 {形态 id: FormSpec}。文件不存在时返回空字典（由调用方兜底）。"""
    p = Path(path)
    if not p.exists():
        return {}
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    out: dict[str, FormSpec] = {}
    for f in raw.get("forms") or []:
        fid = str(f.get("id") or "").strip()
        if not fid:
            continue
        out[_norm(fid)] = FormSpec(
            id=fid,
            label=str(f.get("label") or fid),
            numbering=str(f.get("numbering") or "global"),
            slot=str(f.get("slot") if f.get("slot") is not None else "0"),
            slot_capacity=int(f.get("slot_capacity") or 1),
            functional_in_table=bool(f.get("functional_in_table", True)),
            functional_position=str(f.get("functional_position") or POSITION_AFTER),
            functional_ports=_parse_functional(f.get("functional_ports")),
            group_expansion=str(f.get("group_expansion") or "sequential"),
            group_defaults=dict(f.get("group_defaults") or {}),
            applies_to=str(f.get("applies_to") or ""),
            invariants=[str(x) for x in (f.get("invariants") or [])],
            port_no_format=str(f.get("port_no_format") or "X/X/X"),
            port_no_start=int(f.get("port_no_start") or 1),
            continuous_across_speed=bool(f.get("continuous_across_speed", True)),
        )
    return out


def form_defaults(path: str | Path) -> dict:
    """形态库的全局缺省（形态缺省、编号法、槽位等）。"""
    p = Path(path)
    if not p.exists():
        return {}
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return dict(raw.get("defaults") or {})


def get_form(forms: dict[str, FormSpec], form_id: str | None, fallback: str = "cassette_fixed") -> FormSpec | None:
    """按 id 取形态；找不到时退回缺省形态，再找不到返回 None。"""
    if not forms:
        return None
    for key in (_norm(form_id or ""), _norm(fallback)):
        if key and key in forms:
            return forms[key]
    # 退化：取第一个已登记形态，保证不因配置笔误而算不出端口
    return next(iter(forms.values()))


def build_card_dicts(model_raw: dict, form: FormSpec | None) -> tuple[list[dict], list[str]]:
    """按形态规则把型号的端口组参数展开成卡片字典列表。

    三件事：
      1. 业务组补 group_defaults（repeat / port_type 等），`groups` 字段优先于旧版 `cards`
      2. 功能口：型号显式给了 `functional_ports` 就用型号的（含显式空列表），否则用形态标配
      3. 顺序：形态声明功能口在前（框式主控板）或其后（盒式），不改各组的内部顺序

    返回 (cards, warnings)。warnings 为形态约束告警（不阻断，交由上层判定）。
    """
    warnings: list[str] = []
    gd = dict(form.group_defaults) if form else {}

    raw_groups = model_raw.get("groups")
    if raw_groups is None:
        raw_groups = model_raw.get("cards") or []      # 兼容 v3.2 旧档案格式
    business: list[dict] = []
    for g in raw_groups:
        card = {
            "seq": int(g.get("seq", 1)),
            "name": str(g.get("name") or ""),
            "count": int(g.get("count") or 0),
            "speed": str(g.get("speed") or ""),
            "port_type": str(g.get("port_type") or gd.get("port_type") or "光口"),
            "package": str(g.get("package") or ""),
            "start_no": int(g.get("start_no", 1)),
            "repeat": int(g.get("repeat", gd.get("repeat", 1))),
            "roles": [str(r).upper() for r in (g.get("roles") or [])],
            "module_speeds": [str(s) for s in (g.get("module_speeds") or [])],
            "speed_modes": [str(s) for s in (g.get("speed_modes") or [])],
            "supported_modules": [
                {"speed": str(x.get("speed") or ""), "package": str(x.get("package") or "")}
                for x in (g.get("supported_modules") or [])
                if isinstance(x, dict)
            ],
            "slot": str(g.get("slot") or ""),
            "no_port_number": bool(g.get("no_port_number")),
        }
        business.append(card)

    # 功能口来源：型号显式声明优先（`functional_ports: []` 表示本型号确无功能口）
    if "functional_ports" in model_raw:
        func_groups = _parse_functional(model_raw.get("functional_ports"))
    else:
        func_groups = list(form.functional_ports) if form else []
    functional = [f.to_card() for f in func_groups]

    if form and form.group_expansion == "per_card_repeat":
        slots = sum(c["repeat"] for c in business)
        if slots > form.slot_capacity:
            warnings.append(
                f"业务板卡 {slots} 块 > 形态「{form.label}」槽位容量 {form.slot_capacity}（超限）"
            )

    if form and form.functional_position == POSITION_BEFORE:
        return functional + business, warnings
    return business + functional, warnings


def form_profile(form: FormSpec, models: list[dict]) -> dict:
    """形态视图：骨架 + 挂载的型号 + 端口数汇总，供配置页展示。"""
    return {
        **form.profile(),
        "models": models,
        "model_count": len(models),
    }
