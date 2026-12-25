# -*- coding: utf-8 -*-
"""P2 设计计划模型：输入事实 → 基线计划 → 应用 ChangeSet 变更原语。"""
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Optional


@dataclass
class DeviceSummary:
    name: str
    category: str = "网络设备"
    vendor: str = ""
    model: str = ""
    qty: int = 1
    unit: str = "台"
    height_u: Optional[int] = None
    power_w: str = ""
    config: str = ""
    remark: str = ""
    status: str = "沿用"


@dataclass
class RackDevice:
    rack: str
    device: str
    model: str = ""
    qty: int = 1
    unit: str = "台"
    height_u: Optional[int] = None
    status: str = "沿用"
    remark: str = ""
    vendor: str = ""
    config: str = ""


@dataclass
class RackSlot:
    rack: str
    device: str
    start_u: Optional[int] = None
    height_u: int = 1
    status: str = "沿用"
    remark: str = ""


@dataclass
class PortRow:
    local_device: str
    local_port: str = ""
    card: str = ""        # 板卡/槽位信息（端口表 B 列），如「24*25G SFP+」「管理口」
    port_sheet: str = ""  # 分类型端口表名，如「业务交换机端口表」；空则按本端设备名推断
    peer_rack: str = ""
    peer_device: str = ""
    peer_port: str = ""
    module: str = ""
    plane: str = ""
    vlan: str = ""
    remark: str = ""
    status: str = "新增"


@dataclass
class LinkRow:
    name: str = ""
    spec: str = ""
    qty: int = 1
    length_m: Optional[float] = None
    from_rack: str = ""
    from_device: str = ""
    to_rack: str = ""
    to_device: str = ""
    remark: str = ""
    status: str = "沿用"


@dataclass
class MaterialRow:
    category: str = ""
    spec: str = ""
    unit: str = ""
    qty: float = 0
    remark: str = ""


@dataclass
class DesignPlan:
    project_name: str = ""
    rack_order: list[str] = field(default_factory=list)
    devices: list[DeviceSummary] = field(default_factory=list)
    rack_devices: list[RackDevice] = field(default_factory=list)
    rack_slots: list[RackSlot] = field(default_factory=list)
    ports: list[PortRow] = field(default_factory=list)
    links: list[LinkRow] = field(default_factory=list)
    materials: list[MaterialRow] = field(default_factory=list)
    change_log: list[dict[str, str]] = field(default_factory=list)
    source_refs: list[str] = field(default_factory=list)

    def ensure_rack(self, rack: str):
        rack = (rack or "").strip()
        if rack and rack not in self.rack_order:
            self.rack_order.append(rack)

    def to_dict(self):
        return asdict(self)


def _json_val(v) -> dict:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            d = json.loads(v)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}
    return {}


def _int(v, default=1):
    if v is None or v == "":
        return default
    if isinstance(v, (int, float)):
        return int(v)
    m = re.search(r"-?\d+", str(v))
    return int(m.group()) if m else default


def _u(v, default=None):
    if v is None or v == "":
        return default
    m = re.search(r"\d+", str(v))
    return int(m.group()) if m else default


def plan_from_facts(facts: list[dict], project_name: str, source_refs: Optional[list[str]] = None) -> DesignPlan:
    """从已抽取事实（P1 facts 表行或 dict）重建旧项目基线计划。"""
    plan = DesignPlan(project_name=project_name or "", source_refs=list(source_refs or []))
    by_cat: dict[str, list[dict]] = {}
    for f in facts:
        f = f if isinstance(f, dict) else dict(f)
        by_cat.setdefault(f.get("category", ""), []).append(f)

    # 设备汇总清单（device 优先，退 device_spec）
    for f in by_cat.get("device", []) or by_cat.get("device_spec", []):
        v = _json_val(f.get("value"))
        name = v.get("设备名称") or f.get("name", "")
        if not name:
            continue
        plan.devices.append(DeviceSummary(
            name=name, category="服务器" if ("服务器" in name or "存储" in name) else "网络设备",
            vendor=v.get("厂家", ""), model=v.get("型号", ""), qty=_int(v.get("总数量") or v.get("数量"), 1),
            unit=v.get("单位", "台"), height_u=_u(v.get("高度U") or v.get("设备大小")),
            power_w=str(v.get("功耗W", "") or ""), config=v.get("配置要求", ""),
            remark=f"沿用 {f.get('evidence', '')}"[:200], status="沿用",
        ))

    # 机柜设备（功耗表视角）
    for f in by_cat.get("rack_device", []):
        v = _json_val(f.get("value"))
        rack = v.get("机柜编号") or v.get("rack") or ""
        dev = v.get("设备") or v.get("设备名称") or ""
        if not dev:
            continue
        model = v.get("厂家型号", "")
        plan.rack_devices.append(RackDevice(
            rack=rack, device=dev, model=model, qty=_int(v.get("数量"), 1),
            unit="台", height_u=_u(v.get("单台高度")), status="沿用",
        ))
        plan.ensure_rack(rack)

    # 机位（机柜正视图）
    for f in by_cat.get("rack_slot", []):
        v = _json_val(f.get("value"))
        rack = v.get("rack") or ""
        dev = v.get("device") or ""
        if not rack or not dev:
            continue
        plan.rack_slots.append(RackSlot(
            rack=rack, device=dev, start_u=v.get("start_u"), height_u=_int(v.get("height_u"), 1),
            status="沿用",
        ))
        plan.ensure_rack(rack)

    # 若只有 rack_slot 没有 rack_device，则用机位补出机柜设备行
    if not plan.rack_devices and plan.rack_slots:
        for s in plan.rack_slots:
            plan.rack_devices.append(RackDevice(
                rack=s.rack, device=s.device, model="", qty=1, height_u=s.height_u, status=s.status,
            ))

    # 带内管理端口表
    for f in by_cat.get("inband_port", []):
        v = _json_val(f.get("value"))
        local = v.get("local_device") or ""
        port = v.get("local_port") or ""
        if not local or not port:
            continue
        remark = v.get("remark") or ""
        # 旧图纸中的“本期占用”是上一期基线，重建新项目基线时统一视为沿用
        plan.ports.append(PortRow(
            local_device=local, local_port=port, port_sheet=v.get("port_sheet", ""),
            peer_rack=v.get("peer_rack", ""),
            peer_device=v.get("peer_device", ""), peer_port=v.get("peer_port", ""),
            module=v.get("module", ""), plane=v.get("plane", ""), vlan=v.get("vlan", ""),
            remark=remark, status="沿用",
        ))

    # 布线
    for f in by_cat.get("cable", []):
        v = _json_val(f.get("value"))
        if not (v.get("线缆名称") or v.get("规格")):
            continue
        qty = v.get("数量")
        try:
            qty_n = int(float(qty)) if qty not in (None, "") else 1
        except Exception:
            qty_n = 1
        plan.links.append(LinkRow(
            name=v.get("线缆名称", ""), spec=v.get("规格", ""), qty=max(qty_n, 1),
            length_m=None, from_rack=v.get("自机架", ""), from_device=v.get("自设备", ""),
            to_rack=v.get("至机架", ""), to_device=v.get("至设备", ""),
            remark=v.get("备注", ""), status="沿用",
        ))

    plan.change_log.append({"date": datetime.now().strftime("%Y%m%d"),
                            "summary": f"基线：由输入事实重建（设备 {len(plan.devices)}、机柜设备 {len(plan.rack_devices)}、机位 {len(plan.rack_slots)}、线缆 {len(plan.links)}）"})
    return plan


def _citation_text(op: dict) -> str:
    cites = op.get("citations") or []
    if isinstance(cites, str):
        cites = [cites]
    if not cites:
        cites = [op.get("source") or op.get("reason") or "用户指令"]
    return "；".join(str(c) for c in cites)


def _remark_with_cite(op: dict, prefix: str) -> str:
    base = op.get("remark") or ""
    cite = _citation_text(op)
    return f"{prefix} 依据：{cite}" + (f"；{base}" if base else "")


def apply_ops(plan: DesignPlan, ops: list[dict]) -> dict:
    """应用 ChangeSet 变更原语到设计计划（不直接改单元格）。返回应用统计。"""
    stats = {"applied": 0, "by_type": {}, "errors": [], "warnings": []}
    for i, raw in enumerate(ops or []):
        if not isinstance(raw, dict):
            stats["errors"].append(f"op #{i}: 不是对象")
            continue
        op = raw.get("op") or raw.get("type") or raw.get("action")
        p = raw.get("params") if isinstance(raw.get("params"), dict) else raw
        # 兼容 {"op":"add_device","device":{...}} / {"op":"add_link","links":[...]} 这类嵌套载荷
        for key in ("device", "port", "link", "material", "ports", "links"):
            if key in raw and isinstance(raw[key], (dict, list)):
                p = {**raw, **({key + "_payload": raw[key]} if isinstance(raw[key], list) else raw[key])}
                if isinstance(raw[key], list):
                    p[key] = raw[key]
                break
        reason = raw.get("reason") or p.get("remark") or ""
        try:
            if op == "add_device":
                name = p.get("name") or p.get("device") or p.get("设备名称")
                if not name:
                    raise ValueError("add_device 缺少 name/device")
                qty = _int(p.get("qty", p.get("数量", 1)), 1)
                model = p.get("model") or p.get("型号") or ""
                vendor = p.get("vendor") or p.get("厂家") or ""
                hu = _u(p.get("height_u") or p.get("u_height") or p.get("设备大小"))
                status = p.get("status", "新增")
                remark = _remark_with_cite(raw, "【新增】")
                # 汇总清单
                existing = next((d for d in plan.devices if d.name == name and d.model == model), None)
                if existing:
                    existing.qty += qty
                    existing.remark = remark
                    existing.status = status
                else:
                    plan.devices.append(DeviceSummary(
                        name=name, category=p.get("category") or ("服务器" if ("服务器" in name or "存储" in name) else "网络设备"),
                        vendor=vendor, model=model, qty=qty, unit=p.get("unit", "台"), height_u=hu,
                        power_w=str(p.get("power_w", "")), config=p.get("config", ""), remark=remark, status=status,
                    ))
                rack = p.get("rack") or p.get("机柜") or ""
                start_u = _u(p.get("start_u") or p.get("起始U"))
                if rack:
                    plan.ensure_rack(rack)
                    plan.rack_devices.append(RackDevice(
                        rack=rack, device=name, model=(vendor + " " + model).strip() or p.get("model_spec", ""),
                        qty=qty, height_u=hu, status=status, remark=remark,
                    ))
                    if start_u is not None:
                        plan.rack_slots.append(RackSlot(
                            rack=rack, device=(name + (" " + (vendor + " " + model).strip() if (vendor or model) else "")).strip(),
                            start_u=start_u, height_u=hu or 1, status=status, remark=remark,
                        ))
                plan.change_log.append({"date": datetime.now().strftime("%Y%m%d"),
                                        "summary": f"新增设备：{name} {model} ×{qty}" + (f" → {rack} {start_u}U" if rack and start_u else "") + f"（依据：{_citation_text(raw)}）"})
            elif op in ("update_device", "move_device_slot", "update_power"):
                target = p.get("name") or p.get("device") or p.get("设备") or ""
                if not target:
                    raise ValueError(f"{op} 缺少 device/name")
                matched = 0
                if op == "update_device":
                    for d in plan.devices:
                        if target in d.name:
                            matched += 1
                            for k in ("vendor", "model", "config", "unit"):
                                if p.get(k) is not None:
                                    setattr(d, k, p[k])
                            if p.get("qty") is not None:
                                d.qty = _int(p["qty"], d.qty)
                            if p.get("height_u") is not None:
                                d.height_u = _u(p["height_u"])
                            d.status = p.get("status", "改配")
                            d.remark = _remark_with_cite(raw, "【调整】")
                    if not matched:
                        stats["warnings"].append(f"update_device 未匹配到设备: {target}")
                elif op == "move_device_slot":
                    rack = p.get("rack") or p.get("机柜") or ""
                    start_u = _u(p.get("start_u") or p.get("起始U"))
                    hu = _u(p.get("height_u"))
                    for s in plan.rack_slots:
                        if target in s.device:
                            matched += 1
                            if rack:
                                s.rack = rack
                                plan.ensure_rack(rack)
                            if start_u is not None:
                                s.start_u = start_u
                            if hu:
                                s.height_u = hu
                            s.status = p.get("status", "搬迁")
                            s.remark = _remark_with_cite(raw, "【调整】")
                    if not matched and rack and start_u is not None:
                        plan.rack_slots.append(RackSlot(rack=rack, device=target, start_u=start_u, height_u=hu or 1,
                                                        status=p.get("status", "搬迁"), remark=_remark_with_cite(raw, "【调整】")))
                        plan.ensure_rack(rack)
                        matched = 1
                    for rd in plan.rack_devices:
                        if target in rd.device and rack:
                            rd.rack = rack
                    if not matched:
                        stats["warnings"].append(f"move_device_slot 未匹配到机位: {target}")
                else:  # update_power
                    for rd in plan.rack_devices:
                        if target in rd.device:
                            matched += 1
                            if p.get("power_w") is not None:
                                rd.remark = _remark_with_cite(raw, "【功耗调整】")
                    if not matched:
                        stats["warnings"].append(f"update_power 未匹配到设备: {target}")
                plan.change_log.append({"date": datetime.now().strftime("%Y%m%d"),
                                        "summary": f"{op}：{target}（依据：{_citation_text(raw)}）"})
            elif op == "remove_device":
                target = p.get("name") or p.get("device") or p.get("设备") or ""
                if not target:
                    raise ValueError("remove_device 缺少 device")
                plan.devices = [d for d in plan.devices if target not in d.name]
                plan.rack_devices = [d for d in plan.rack_devices if target not in d.device]
                plan.rack_slots = [s for s in plan.rack_slots if target not in s.device]
                plan.change_log.append({"date": datetime.now().strftime("%Y%m%d"),
                                        "summary": f"拆除设备：{target}（依据：{_citation_text(raw)}）"})
            elif op == "add_port":
                rows = p.get("ports") if isinstance(p.get("ports"), list) else [p]
                for r in rows:
                    local = r.get("local_device") or r.get("本端设备") or p.get("local_device") or ""
                    if not local:
                        continue
                    if r.get("short_remark") or p.get("short_remark"):
                        note = r.get("remark") or ""
                        port_remark = "【新增端口】" + (f" {note}" if note else "")
                    else:
                        port_remark = _remark_with_cite(raw, "【新增端口】")
                    plan.ports.append(PortRow(
                        local_device=local,
                        local_port=r.get("local_port") or r.get("本端设备端口") or "",
                        card=(r.get("card") or r.get("板卡") or r.get("板卡名称") or "").strip(),
                        port_sheet=r.get("port_sheet") or r.get("sheet") or r.get("端口表") or "",
                        peer_rack=r.get("peer_rack") or r.get("对端设备机架号") or "",
                        peer_device=r.get("peer_device") or r.get("对端设备") or "",
                        peer_port=r.get("peer_port") or r.get("对端设备端口") or "",
                        module=r.get("module") or r.get("光模块") or "",
                        plane=r.get("plane") or r.get("平面") or "",
                        vlan=str(r.get("vlan") or ""), remark=port_remark, status="新增",
                    ))
                plan.change_log.append({"date": datetime.now().strftime("%Y%m%d"),
                                        "summary": f"端口表新增/调整 {len(rows)} 条（依据：{_citation_text(raw)}）"})
            elif op == "add_link":
                rows = p.get("links") if isinstance(p.get("links"), list) else [p]
                for r in rows:
                    qty = _int(r.get("qty", r.get("数量", 1)), 1)
                    plan.links.append(LinkRow(
                        name=r.get("name") or r.get("线缆名称") or "网线",
                        spec=r.get("spec") or r.get("规格") or "",
                        qty=qty, length_m=r.get("length_m") or r.get("距离m"),
                        from_rack=r.get("from_rack") or r.get("自机架") or "",
                        from_device=r.get("from_device") or r.get("自设备") or "",
                        to_rack=r.get("to_rack") or r.get("至机架") or "",
                        to_device=r.get("to_device") or r.get("至设备") or "",
                        remark=_remark_with_cite(raw, "【新增布线】"), status="新增",
                    ))
                plan.change_log.append({"date": datetime.now().strftime("%Y%m%d"),
                                        "summary": f"布线表新增/调整 {len(rows)} 条（依据：{_citation_text(raw)}）"})
            elif op == "add_material":
                plan.materials.append(MaterialRow(
                    category=p.get("category") or p.get("类型") or "辅材",
                    spec=p.get("spec") or p.get("规格") or "",
                    unit=p.get("unit") or p.get("单位") or "个",
                    qty=float(p.get("qty") or p.get("数量") or 0),
                    remark=_remark_with_cite(raw, "【新增耗材】"),
                ))
                plan.change_log.append({"date": datetime.now().strftime("%Y%m%d"),
                                        "summary": f"耗材新增：{p.get('类型','')} {p.get('规格','')} ×{p.get('数量',0)}（依据：{_citation_text(raw)}）"})
            elif op == "annotate":
                plan.change_log.append({"date": datetime.now().strftime("%Y%m%d"),
                                        "summary": f"备注：{p.get('text') or p.get('summary') or reason}"})
            else:
                stats["errors"].append(f"op #{i}: 未知操作类型 {op}")
                continue
            stats["applied"] += 1
            stats["by_type"][op] = stats["by_type"].get(op, 0) + 1
        except Exception as e:
            stats["errors"].append(f"op #{i} ({op}): {e}")
    return stats
