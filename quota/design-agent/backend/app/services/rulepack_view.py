# -*- coding: utf-8 -*-
"""规则库只读视图：读取 cad_tool/rulepack 的 YAML 资产，供前端「规则库」页展示。"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Optional

import yaml

from ..config import CAD_TOOL_DIR

_CACHE: dict[str, tuple[float, Any]] = {}


def rulepack_dir() -> Path:
    return CAD_TOOL_DIR / "rulepack"


def _load(rel: str) -> Any:
    p = rulepack_dir() / rel
    if not p.is_file():
        return {}
    mt = p.stat().st_mtime
    hit = _CACHE.get(rel)
    if hit and hit[0] == mt:
        return hit[1]
    with p.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    _CACHE[rel] = (mt, data)
    return data


def _sha(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return ""


def summary() -> dict:
    rp = _load("rulepack.yaml")
    golden = _load("golden/manifest.yaml")
    specs = _load("device_spec_library.yaml")
    modules = _load("optical_module_library.yaml")
    forms = _load("device_form_library.yaml")
    ha = _load("high_availability_library.yaml")
    topo = _load("network_topology_rules.yaml")
    boards = _load("device_board_library.yaml")
    modeling = _load("modeling_summary.yaml")
    return {
        "name": rp.get("name", "规则资产包"),
        "rulepack_version": rp.get("rulepack_version", ""),
        "created_at": rp.get("created_at", ""),
        "status": rp.get("status", ""),
        "note": rp.get("note", ""),
        "version_binding": rp.get("version_binding", {}),
        "signoff": rp.get("signoff", {}),
        "counts": {
            "libraries": rp.get("counts", {}).get("libraries", 8),
            "forms": len(forms.get("forms", []) or []),
            "models": len(specs.get("models", []) or []),
            "optical_modules": int(modules.get("count", 0) or len(modules.get("modules", []) or [])),
            "topology_rules": _count_topo(topo),
            "boards": len(boards.get("manual_boards", []) or []),
            "modeling_deliveries": [k for k in ("h3c", "ruijie") if modeling.get(k)],
        },
        "files": _files_list(rp.get("files")),
        "golden": {
            "golden_version": golden.get("golden_version", ""),
            "versions": golden.get("versions", {}),
            "signed_off": golden.get("signed_off"),
            "business_signoff_pending": golden.get("business_signoff_pending"),
            "signer": golden.get("signer"),
            "signoff_scope": golden.get("signoff_scope", ""),
        },
        "signoff_status": {
            "engineering_release": rp.get("signoff", {}).get("engineering_release"),
            "business_signoff_pending": rp.get("signoff", {}).get("business_signoff_pending"),
        },
    }


def _files_list(files) -> list[dict]:
    """rulepack.yaml 的 files 是 {文件名: {sha256, bytes, role}} 字典（也兼容列表）。"""
    if isinstance(files, dict):
        return [{"name": k, "sha256": (v or {}).get("sha256", "") if isinstance(v, dict) else "",
                 "bytes": (v or {}).get("bytes") if isinstance(v, dict) else None,
                 "role": (v or {}).get("role", "") if isinstance(v, dict) else ""}
                for k, v in files.items()][:80]
    if isinstance(files, list):
        return [{"name": (f.get("path") or f.get("name")) if isinstance(f, dict) else str(f),
                 "sha256": f.get("sha256", "") if isinstance(f, dict) else "",
                 "bytes": f.get("bytes") if isinstance(f, dict) else None} for f in files][:80]
    return []


def _count_topo(topo: dict) -> int:
    n = 0
    for k, v in (topo or {}).items():
        if isinstance(v, list):
            n += len(v)
    return n


def rules(q: str = "") -> dict:
    """规则条文：端口占用规则 / 业务规则 / 连接器矩阵 / HA 库 / 组网规范（只读）。"""
    mapping = _load("template_mapping.yaml")
    ha = _load("high_availability_library.yaml")
    topo = _load("network_topology_rules.yaml")
    out = {
        "port_allocation": mapping.get("port_allocation_rules", {}),
        "business_rules": mapping.get("business_rules", {}),
        "enums": mapping.get("enums", {}),
        "high_availability": {"version": ha.get("ha_library_version", ""), "status": ha.get("status", ""),
                              "models": ha.get("models", [])},
        "topology_rules": {k: v for k, v in (topo or {}).items()
                           if isinstance(v, (list, dict)) and k not in ("fields",)},
        "topology_status": topo.get("status", ""),
        "topology_note": topo.get("note", "") or "尚未接入流水线，仅作规范参考",
    }
    if q:
        ql = q.lower()
        out["matches"] = _search_matches(q, mapping, ha, topo)
    return out


def _search_matches(q: str, mapping: dict, ha: dict, topo: dict) -> list[dict]:
    ql = q.lower()
    hits: list[dict] = []

    def walk(node, path: str):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
        else:
            s = str(node)
            if ql in s.lower() or ql in path.lower():
                hits.append({"path": path, "text": s[:300]})

    for name, d in (("template_mapping", mapping), ("high_availability", ha), ("topology_rules", topo)):
        walk(d, name)
    return hits[:80]


def forms() -> list[dict]:
    d = _load("device_form_library.yaml")
    return d.get("forms", []) or []


def specs(q: str = "", vendor: str = "", form: str = "") -> list[dict]:
    d = _load("device_spec_library.yaml")
    out = []
    for m in (d.get("models", []) or []):
        if q and q.lower() not in f"{m.get('vendor','')}{m.get('model','')} {m.get('series','')} {m.get('category','')}".lower():
            continue
        if vendor and m.get("vendor") != vendor:
            continue
        if form and m.get("form") != form:
            continue
        out.append({
            "vendor": m.get("vendor", ""), "model": m.get("model", ""), "form": m.get("form", ""),
            "form_label": m.get("form_label", ""), "series": m.get("series", ""),
            "category": m.get("category", ""),
            "groups": m.get("groups", []), "functional_ports": m.get("functional_ports", []),
            "power_modules_default": m.get("power_modules_default"),
            "_raw": m,
        })
    return out


def spec_detail(model: str) -> Optional[dict]:
    for m in specs():
        if m["model"].lower() == model.lower() or model.lower() in f"{m['vendor']}{m['model']}".lower():
            return m
    return None


def spec_port_profile(model: str) -> Optional[dict]:
    """调规则内核 port_profile 计算物理端口画像（只读预览，不落库）。"""
    m = spec_detail(model)
    if not m:
        return None
    try:
        from .rule_engine import _install_cad
        _install_cad()
        from cad.spec_lib import physical_ports, port_profile, load_spec_library, load_form_library
        forms_map = load_form_library(rulepack_dir() / "device_form_library.yaml")
        lib = load_spec_library(rulepack_dir() / "device_spec_library.yaml", forms=forms_map)
        raw = m["_raw"]
        vendor = raw.get("vendor", "")
        spec = None
        for k, v in (lib or {}).items():
            if getattr(v, "vendor", "") == vendor and getattr(v, "model", "") == raw.get("model"):
                spec = v
                break
        if spec is None:
            return {"model": model, "error": "型号未在规格库命中"}
        ports, notes = physical_ports(spec)
        prof = port_profile(ports)
        # 预览口径：端口画像按硬件形态分类（未挂模块的光口 = 可配模块）
        functional = sum(1 for p in ports if getattr(p, "role", "business") != "business")
        copper = sum(1 for p in ports if getattr(p, "role", "business") == "business" and getattr(p, "port_type", "") == "电口")
        optical = len(ports) - functional - copper
        prof.update({"with_module": 0, "empty_module": optical, "copper": copper, "functional": functional,
                     "profile_note": "预览按硬件形态分类：光口（可配模块）/ 电口固化 / 功能口；实际实配模块由设备清单配置决定"})
        prof.update({"model": f"{vendor}{raw.get('model','')}", "notes": notes,
                     "sample_ports": [{"port": getattr(p, "display_no", "") or getattr(p, "full_no", ""),
                                       "role": getattr(p, "role", ""), "speed": getattr(p, "speed", ""),
                                       "media": getattr(p, "media", ""), "module": getattr(p, "module", "")}
                                      for p in ports[:30]]})
        return prof
    except Exception as e:  # pragma: no cover
        return {"model": model, "error": str(e)}


def modules(series: str = "", q: str = "") -> dict:
    d = _load("optical_module_library.yaml")
    items = d.get("modules", []) or []
    out = []
    for m in items:
        if isinstance(m, dict):
            s = str(m.get("speed", "") or m.get("series", "") or "")
            if series and series != s and series.lower() not in s.lower():
                continue
            if q and q.lower() not in str(m).lower():
                continue
            out.append(m)
    return {"count": len(items), "by_speed": d.get("by_speed", {}), "modules": out}


def media() -> dict:
    return _load("cable_media_library.yaml")


def version() -> dict:
    rp = _load("rulepack.yaml")
    golden = _load("golden/manifest.yaml")
    files = []
    for rel in ("rulepack.yaml", "golden/manifest.yaml", "device_form_library.yaml",
                "device_spec_library.yaml", "device_board_library.yaml", "optical_module_library.yaml",
                "cable_media_library.yaml", "template_mapping.yaml", "high_availability_library.yaml",
                "network_topology_rules.yaml", "modeling_summary.yaml"):
        p = rulepack_dir() / rel
        files.append({"file": rel, "exists": p.is_file(),
                      "sha256": _sha(p) if p.is_file() else "", "bytes": p.stat().st_size if p.is_file() else 0})
    return {"version_binding": rp.get("version_binding", {}), "golden_versions": golden.get("versions", {}),
            "signoff": rp.get("signoff", {}), "business_signoff_pending": golden.get("business_signoff_pending"),
            "files": files}


def libraries() -> list[dict]:
    specs_d = _load("device_spec_library.yaml")
    forms_d = _load("device_form_library.yaml")
    modules_d = _load("optical_module_library.yaml")
    media_d = _load("cable_media_library.yaml")
    ha_d = _load("high_availability_library.yaml")
    topo_d = _load("network_topology_rules.yaml")
    mapping = _load("template_mapping.yaml")
    boards_d = _load("device_board_library.yaml")
    modeling_d = _load("modeling_summary.yaml")
    return [
        {"id": "template_mapping", "name": "规则总表 template_mapping", "count": len(mapping),
         "note": "列映射 / 业务规则 / 枚举 / 配置项，唯一权威规则源"},
        {"id": "device_form_library", "name": "设备形态库", "count": len(forms_d.get("forms", []) or []),
         "note": "端口怎么排（盒式固定 / 盒式插卡 / 框式板卡 / 框式多槽位）"},
        {"id": "device_spec_library", "name": "型号规格库", "count": len(specs_d.get("models", []) or []),
         "note": "端口排多少（型号级端口组 + 功能口；含华为 83 / 新华三 87 / 锐捷 30）"},
        {"id": "device_board_library", "name": "板卡规格库（锐捷单板）", "count": len(boards_d.get("manual_boards", []) or []),
         "note": "锐捷 59 块单板（LPU 34 / MPU 7 / SFU 18）；33 块 LPU 含端口组，M6220-08FC 双模待确认"},
        {"id": "optical_module_library", "name": "光模块字典", "count": int(modules_d.get("count", 0) or 0),
         "note": "光模块型号 / 封装 / 连接器 / 最大距离"},
        {"id": "cable_media_library", "name": "线缆介质库", "count": len(media_d) if isinstance(media_d, dict) else 0,
         "note": "连接器 / 介质 / 长度档"},
        {"id": "high_availability_library", "name": "高可用组网技术库", "count": len(ha_d.get("models", []) or []),
         "note": "HA-1..HA-4 技术档案"},
        {"id": "network_topology_rules", "name": "组网规范库", "count": _count_topo(topo_d),
         "note": "天翼全栈云 4.0 规范提取（未接入流水线，仅参考）"},
        {"id": "modeling_summary", "name": "厂商建模资料（H3C / 锐捷 v0.2）",
         "count": int((modeling_d.get("h3c", {}) or {}).get("shared_templates", 0) or 0) + int((modeling_d.get("ruijie", {}) or {}).get("boards_total", 0) or 0),
         "note": "H3C 136 型号 / 55 共享模板 / 15 条命名规则；锐捷 56 主机 / 59 单板 / 151 条机箱-单板适配边（原始 JSON 归档 modeling/）"},
        {"id": "golden", "name": "golden 基线真值", "count": 8, "note": "7 份基线 + manifest，逐文件哈希"},
    ]
