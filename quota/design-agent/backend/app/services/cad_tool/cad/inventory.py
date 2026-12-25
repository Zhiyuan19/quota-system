"""端口清单：物理端口全量 + 实配模块挂载。

口径（v3.0）：
    物理端口 = 交换机端口（固定 / 由业务板卡决定）+ 端口模块（选配）
    实配为空 ≠ 交换机没有端口。无模块的物理端口照样占端口表一行，模块列写「空」。

来源优先级：
    型号规格库（物理端口结构）> 端口表模板库（样式骨架）> 配置声明形态（兜底）
"""
from __future__ import annotations

from .models import STATUS_EMPTY, DeviceType, Port

LOW_SPEEDS = ("10GE", "25GE")
_SPEED_RANK = {
    "GE": 1, "10GE": 10, "25GE": 25, "40GE": 40, "50GE": 50,
    "100GE": 100, "200GE": 200, "400GE": 400, "800GE": 800,
}
_ROLE_LABEL = {"mgmt": "MGMT", "console": "Console", "combo": "COMBO"}


def _rank(speed: str) -> int:
    return _SPEED_RANK.get(speed, 999)


def _group_banks(dt: DeviceType) -> list[dict]:
    """把端口形态归并为连续板卡：低速光口合并到同一张 SFP 卡。"""
    banks: list[dict] = []
    for spec in dt.ports:
        if spec.port_type == "光口" and spec.speed in LOW_SPEEDS:
            if banks and banks[-1]["kind"] == "sfp":
                banks[-1]["specs"].append(spec)
            else:
                banks.append({"kind": "sfp", "specs": [spec]})
        elif spec.port_type == "电口":
            banks.append({"kind": "copper", "specs": [spec]})
        else:
            banks.append({"kind": "high", "specs": [spec]})
    return banks


def _bank_label(bank: dict, low_total: int) -> tuple[str, int]:
    specs = bank["specs"]
    declared = sum(s.count for s in specs)
    if bank["kind"] == "copper":
        return f"{declared}以太网端口", declared
    if bank["kind"] == "high":
        s = specs[0]
        suffix = "QSFP+" if s.speed == "100GE" else "QSFP"
        return f"{declared}*{s.speed[:-2] if s.speed.endswith('GE') else s.speed}G {suffix}", declared
    capacity = 48 if low_total >= 48 else (24 if low_total > 16 else low_total)
    family = "25G" if any(s.speed == "25GE" for s in specs) else "10G"
    return f"{capacity}*{family}/SFP+", capacity


def build_ports(dt: DeviceType, spec=None, template=None) -> tuple[list[Port], list[str]]:
    """生成**物理端口全量**清单，并挂载清单声明的实配模块。

    返回 (端口列表, 说明)。
    """
    if spec is not None:
        from .spec_lib import physical_ports

        ports, notes = physical_ports(spec, dt)
    elif template is not None:
        from .template_lib import build_ports_from_template

        ports, notes = build_ports_from_template(dt, template)
    else:
        ports, notes = _build_from_config(dt)
    notes.extend(attach_declared_modules(ports, dt))
    return ports, notes


def _build_from_config(dt: DeviceType) -> tuple[list[Port], list[str]]:
    """型号规格库与模板库都缺失时的兜底：按配置声明的端口形态展开。"""
    low_total = sum(p.count for p in dt.ports if p.port_type == "光口" and p.speed in LOW_SPEEDS)
    ports: list[Port] = []
    cursor = 1
    for bank in _group_banks(dt):
        card, capacity = _bank_label(bank, low_total)
        for spec in bank["specs"]:
            for _ in range(spec.count):
                ports.append(
                    Port(
                        slot="0",
                        card=card,
                        number=cursor,
                        speed=spec.speed,
                        port_type=spec.port_type,
                        package=spec.package,
                        media=spec.media,
                        display_no=f"0/0/{cursor}",
                        status=STATUS_EMPTY,
                    )
                )
                cursor += 1
    notes = ["型号规格库与模板库均未命中，端口数按配置声明展开（须人工确认物理容量）"] if ports else []
    return ports, notes


def _family(package: str) -> str:
    """封装族：SFP 系列与 QSFP 系列物理不互通，只有同族内可降速。"""
    p = str(package or "").upper()
    if p.startswith("QSFP"):
        return "QSFP"
    if p.startswith("SFP"):
        return "SFP"
    return p


def _compatible(module, port: Port) -> bool:
    """模块能否插进该端口（v3.6）：

    1. 端口登记了 `supported_modules`（型号档案给出的可插模块清单）→ 以清单为准；
    2. 否则沿用旧口径：同速率；或同封装族且模块速率更低（R2/R3）。
    """
    if port.port_type != "光口" or port.role != "business":
        return False
    if port.supported_modules:
        m_speed = str(module.speed or "").upper()
        m_pkg = _norm_pkg(module.package)
        if not m_pkg:
            # 清单只有速率没给封装时（少见）：按速率判定是否在支持档内
            return any(str(x.get("speed") or "").upper() == m_speed for x in port.supported_modules)
        return any(
            str(x.get("speed") or "").upper() == m_speed and _norm_pkg(x.get("package")) == m_pkg
            for x in port.supported_modules
        )
    if module.speed == port.speed:
        return True
    if port.speed_modes and module.speed in port.speed_modes:
        return True
    return _rank(module.speed) < _rank(port.speed) and _family(module.package) == _family(port.package)


def _norm_pkg(pkg) -> str:
    """封装名归一：OSFP800 与 OSFP 视为同一封装族名。"""
    p = str(pkg or "").upper()
    return "OSFP" if p.startswith("OSFP") else p


def attach_declared_modules(ports: list[Port], dt: DeviceType) -> list[str]:
    """把清单声明的实配光模块按规则挂到物理端口上。

    规则：
      1. 电口固化 → 模块列「电口」，无需模块
      2. 功能口（MGMT / Console / COMBO）固化电口 → 直接标角色
      3. 光口**按清单声明顺序**、端口号升序填模块（同速率优先，允许同封装族内降速）
      4. 无模块可填 → 模块列「空」（端口仍然存在、仍然占一行）
    """
    notes: list[str] = []
    for p in ports:
        if p.port_type == "电口" and p.role != "business":
            p.module = _ROLE_LABEL.get(p.role, str(p.note or "MGMT"))
            p.module_source = "rule"
        elif p.port_type == "电口":
            p.module = "电口"
            p.module_source = "rule"
        elif p.role != "business":
            p.module = _ROLE_LABEL.get(p.role, str(p.note or "MGMT"))
            p.module_source = "rule"

    optical = [p for p in ports if p.port_type == "光口" and p.role == "business"]

    if not dt.modules:
        for p in ports:
            p.mark_empty_module()
            if p.port_type == "光口" and p.role == "business":
                # 清单只写了端口规格、没写实配模块数：数量未知，端口按可接线处理，
                # 接线后按链路回填模块；未接线的口按「未实配」呈现。
                p.module_declared = False
        if optical_count := sum(1 for p in ports if p.port_type == "光口" and p.role == "business"):
            notes.append(
                f"清单未声明实配光模块，{optical_count} 个光口模块数量未知："
                "接线端口按链路回填，未接线口标「空」，须人工核实实配数量"
            )
        return notes

    # 按清单声明顺序填：先 10GE 段、再 25GE 段、最后 100GE 段，段内按端口号升序
    leftovers: list[tuple] = []
    for m in dt.modules:
        remain = m.count
        for p in optical:
            if remain <= 0:
                break
            if p.module or not _compatible(m, p):
                continue
            p.module = f"{m.speed}{m.media}" if m.media else m.speed
            p.module_speed = m.speed
            p.module_media = m.media
            p.module_distance_m = m.max_distance_m
            p.module_source = "input"
            remain -= 1
        if remain > 0:
            leftovers.append((m, remain))

    for m, remain in leftovers:
        notes.append(
            f"清单声明的 {remain} 个 {m.speed}{m.media} 光模块无兼容空闲端口可插"
            "（端口速率/封装不匹配或端口已被占满），须人工确认"
        )
    for p in optical:
        if not p.module:
            p.mark_empty_module()
    empty = sum(1 for p in optical if p.module == "空")
    if empty:
        notes.append(f"{empty} 个光口未实配模块（端口表照样占行，模块列写「空」）")
    return notes


def pools(ports: list[Port]) -> dict[str, list[Port]]:
    """按链路速率分池：容量硬约束在池内核算，不跨池挪用。

    链路速率 = 光模块速率（无模块的光口不入池，接了线也没有模块可插）。
    """
    out: dict[str, list[Port]] = {}
    for p in ports:
        if not p.link_speed or not p.has_module():
            continue
        out.setdefault(p.link_speed, []).append(p)
    for v in out.values():
        v.sort(key=lambda p: p.number)
    return out
