# -*- coding: utf-8 -*-
"""P4 语义差异：基线设计计划 vs 变更后设计计划。

比较对象是设计计划的语义行（设备汇总/机柜设备/机位/端口/布线/耗材/变更日志），
不依赖单元格坐标，因此不受模板列顺序调整影响；每个差异项都带变更依据（citations）。
"""
import re
from typing import Any, Optional

BASELINE_STATUSES = {"", "沿用", "现状", "原有", "模板"}


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _cite(remark: str, default: str = "") -> list[str]:
    s = str(remark or "")
    if "依据：" in s:
        tail = s.split("依据：", 1)[1]
        # 依据通常在最前；后面可能跟“；备注”
        tail = tail.split("；", 1)[0]
        return [x.strip() for x in re.split(r"[；;、]", tail) if x.strip()][:6]
    return [default] if default else []


def _row_cites(item, default: str = "") -> list[str]:
    cites = _cite(getattr(item, "remark", ""), "")
    return cites or ([default] if default else [])


def _item(kind: str, title: str, status: str, key: str, changed: Optional[list[dict]] = None,
          citations: Optional[list[str]] = None, summary: str = "") -> dict:
    return {
        "kind": kind, "title": title, "status": status, "key": key,
        "changed": changed or [], "citations": citations or [], "summary": summary,
    }


def _diff_collection(olds: list, news: list, kind: str, key_fn, title_fn, fields: list[str],
                     labels: dict[str, str], baseline_cite: Optional[list[str]] = None) -> dict:
    baseline_cite = baseline_cite or []
    old_map = {key_fn(x): x for x in olds}
    new_map = {key_fn(x): x for x in news}
    added, removed, changed = [], [], []
    for k, n in new_map.items():
        if k not in old_map:
            added.append(_item(kind, title_fn(n), "added", str(k), citations=_row_cites(n, "用户指令")))
            continue
        o = old_map[k]
        diffs = []
        for f in fields:
            ov, nv = getattr(o, f, None), getattr(n, f, None)
            if isinstance(ov, float) and ov.is_integer():
                ov = int(ov)
            if isinstance(nv, float) and nv.is_integer():
                nv = int(nv)
            if ov != nv:
                diffs.append({"field": f, "label": labels.get(f, f), "old": ov, "new": nv})
        if diffs:
            changed.append(_item(kind, title_fn(n), "changed", str(k), changed=diffs,
                                 citations=_row_cites(n, "") or (_row_cites(o, "") or []),
                                 summary="；".join(f"{d['label']}：{d['old']} → {d['new']}" for d in diffs)))
    for k, o in old_map.items():
        if k not in new_map:
            removed.append(_item(kind, title_fn(o), "removed", str(k),
                                 citations=_row_cites(o, "") or baseline_cite))
    return {
        "kind": kind,
        "added": added, "removed": removed, "changed": changed,
        "counts": {"added": len(added), "removed": len(removed), "changed": len(changed)},
    }


def diff_plans(base, new) -> dict:
    """返回结构化差异（前端/接口直接展示）。"""
    default_cite = list(getattr(new, "source_refs", []) or [])[:2] or ["基线图纸"]

    groups = []
    groups.append(_diff_collection(
        base.devices, new.devices, "device_summary",
        lambda d: _norm(d.name),
        lambda d: f"{d.name} {d.model}".strip(),
        ["vendor", "model", "qty", "unit", "height_u", "config", "status", "remark"],
        {"vendor": "厂家", "model": "型号", "qty": "数量", "unit": "单位", "height_u": "高度U",
         "config": "配置要求", "status": "状态", "remark": "备注"},
        default_cite,
    ))
    groups.append(_diff_collection(
        base.rack_devices, new.rack_devices, "rack_device",
        lambda d: (_norm(d.rack), _norm(d.device)),
        lambda d: f"{d.rack} · {d.device}",
        ["model", "qty", "unit", "height_u", "status", "remark"],
        {"model": "厂家型号", "qty": "数量", "unit": "单位", "height_u": "高度U", "status": "状态", "remark": "备注"},
        default_cite,
    ))
    groups.append(_diff_collection(
        base.rack_slots, new.rack_slots, "rack_slot",
        lambda s: _norm(s.device),
        lambda s: f"{s.rack} · {s.start_u}U · {s.device}"[:90],
        ["rack", "start_u", "height_u", "status", "remark"],
        {"rack": "机柜", "start_u": "起始U", "height_u": "高度U", "status": "状态", "remark": "备注"},
        default_cite,
    ))
    groups.append(_diff_collection(
        base.ports, new.ports, "port",
        lambda p: (_norm(p.local_device), _norm(p.local_port)),
        lambda p: f"{p.local_device} · {p.local_port} → {p.peer_device or '?'}:{p.peer_port or '?'}"[:110],
        ["peer_rack", "peer_device", "peer_port", "module", "plane", "vlan", "remark", "status"],
        {"peer_rack": "对端机架", "peer_device": "对端设备", "peer_port": "对端端口",
         "module": "光模块", "plane": "平面", "vlan": "VLAN", "remark": "备注", "status": "状态"},
        default_cite,
    ))
    groups.append(_diff_collection(
        base.links, new.links, "link",
        lambda l: (_norm(l.name), _norm(l.spec), _norm(l.from_device), _norm(l.to_device), int(l.qty or 0)),
        lambda l: f"{l.name} {l.spec} · {l.from_device} → {l.to_device}"[:110],
        ["qty", "length_m", "from_rack", "to_rack", "remark", "status"],
        {"qty": "数量", "length_m": "长度m", "from_rack": "自机架", "to_rack": "至机架",
         "remark": "备注", "status": "状态"},
        default_cite,
    ))
    groups.append(_diff_collection(
        base.materials, new.materials, "material",
        lambda m: (_norm(m.category), _norm(m.spec), _norm(m.unit), float(m.qty or 0)),
        lambda m: f"{m.category} · {m.spec} ×{m.qty}{m.unit}",
        ["remark"],
        {"remark": "备注"},
        default_cite,
    ))

    base_log_n = len(base.change_log or [])
    new_logs = list(new.change_log or [])[base_log_n:]
    log_items = []
    for e in new_logs:
        s = str(e.get("summary", ""))
        if s.startswith("基线："):
            continue
        log_items.append({"date": e.get("date", ""), "summary": s, "citations": _cite(s, "")})
    if log_items:
        groups.append({
            "kind": "change_log", "added": log_items, "removed": [], "changed": [],
            "counts": {"added": len(log_items), "removed": 0, "changed": 0},
        })

    totals = {"added": 0, "removed": 0, "changed": 0}
    for g in groups:
        if g["kind"] == "change_log":
            continue  # 日志单独统计，不混入语义新增/修改计数
        for k in totals:
            totals[k] += g["counts"][k]
    totals["log_entries"] = len(log_items)
    return {
        "has_changes": any(totals[k] > 0 for k in ("added", "removed", "changed")) or bool(log_items),
        "totals": totals,
        "groups": [g for g in groups if any(g["counts"].values())],
        "baseline": {
            "devices": len(base.devices), "rack_devices": len(base.rack_devices),
            "rack_slots": len(base.rack_slots), "ports": len(base.ports),
            "links": len(base.links), "racks": list(base.rack_order or []),
        },
        "current": {
            "devices": len(new.devices), "rack_devices": len(new.rack_devices),
            "rack_slots": len(new.rack_slots), "ports": len(new.ports),
            "links": len(new.links), "racks": list(new.rack_order or []),
        },
    }
