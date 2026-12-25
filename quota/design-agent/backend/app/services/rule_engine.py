# -*- coding: utf-8 -*-
"""规则内核桥接：把 design-agent 的 DesignPlan 喂给通信工程设计辅助工具规则内核（cad_tool），
把 RunResult 转成确定性 ChangeSet ops（分类型端口表 / 布线表 / 耗材由 SUMIFS 自动汇总）。

规则内核来源：backend/app/services/cad_tool（cad/ + rulepack/，离线、确定性、不调模型）。
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import openpyxl
import yaml

from ..config import CAD_TOOL_DIR
from .port_sheets import infer_port_type, sheet_for_type

_CAD_INSTALLED = False


def _install_cad() -> None:
    """把 cad_tool 加入 sys.path 并设置 CAD_RULEPACK_DIR（cad.config 在 import 时读取）。"""
    global _CAD_INSTALLED
    if _CAD_INSTALLED:
        return
    cad_dir = CAD_TOOL_DIR / "cad"
    rulepack_dir = CAD_TOOL_DIR / "rulepack"
    if not cad_dir.is_dir() or not rulepack_dir.is_dir():
        raise RuntimeError(f"规则内核缺失：{CAD_TOOL_DIR}")
    os.environ.setdefault("CAD_RULEPACK_DIR", str(rulepack_dir))
    if str(CAD_TOOL_DIR) not in sys.path:
        sys.path.insert(0, str(CAD_TOOL_DIR))
    _CAD_INSTALLED = True


def normalize_rack(rack: str) -> str:
    """机架号规范成 `两位列-两位行`（如 4-8 → 04-08），模板 P..S 公式依赖 `数字-数字`。"""
    raw = (rack or "").strip()
    m = re.fullmatch(r"(\d{1,2})\s*[-－]\s*(\d{1,2})", raw)
    if m:
        return f"{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    return raw


def rack_is_valid(rack: str) -> bool:
    return bool(re.fullmatch(r"\d{1,2}-\d{1,2}", normalize_rack(rack)))


def catalog_specs(template_path: Path | str | None = None) -> dict[str, dict]:
    """读取 design-agent 模板耗材表规格目录：{(线缆类型, 规格): {lengths: set, row: r}}。"""
    from ..config import DEFAULT_TEMPLATE
    path = Path(template_path or DEFAULT_TEMPLATE)
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    ws = wb["耗材表"]
    out: dict[str, dict] = {}
    for r in range(3, 141):
        b = ws.cell(r, 2).value
        c = ws.cell(r, 3).value
        h = ws.cell(r, 8).value
        i = ws.cell(r, 9).value
        if not (b and i):
            continue
        # C = I&","&H&"m" 是公式；data_only 下模板无缓存值为 None，规格名取 I 列、长度取 H 列
        key = (str(b).strip(), str(i).strip())
        entry = out.setdefault(key, {"type": key[0], "spec": key[1], "lengths": set()})
        if h not in (None, ""):
            try:
                entry["lengths"].add(int(float(h)))
            except Exception:
                pass
    wb.close()
    return out


def _build_input_xlsx(plan, out_path: Path) -> dict:
    """把 DesignPlan（设备清单 + 机柜设备/机位）写成规则内核要求的 设备清单.xlsx（含 机架正视）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "设备清单"
    headers = ["序号", "采购方式", "设备名称", "厂家", "型号", "单位", "总数", "配置", "增配配件", "功耗预估", "备注"]
    ws.append(headers)

    devices = list(getattr(plan, "devices", []) or [])
    # 聚合基线会把机柜设备实例（业务交换机-1 等）也并入设备汇总；规则内核需要的是「类型级」设备行，
    # 实例行由 机架正视/机柜设备 反推，这里过滤掉与机柜设备同名的实例行，避免类型重复展开
    rd_names = {rd.device for rd in (getattr(plan, "rack_devices", []) or []) if rd.device}
    if rd_names:
        type_like = [d for d in devices if d.name not in rd_names]
        if type_like:
            devices = type_like
    if not devices:
        # 没有设备汇总时，从机柜设备反推设备类型
        counter: dict[str, int] = Counter()
        first: dict[str, Any] = {}
        for rd in getattr(plan, "rack_devices", []) or []:
            tname = re.sub(r"[-－]\d+$", "", rd.device or "").strip()
            if not tname:
                continue
            counter[tname] += 1
            first.setdefault(tname, rd)
        from .design_plan import DeviceSummary
        for tname, n in counter.items():
            rd = first[tname]
            model = (rd.model or "").strip()
            vendor = (getattr(rd, "vendor", "") or "").strip()
            if not vendor and " " in model:
                vendor, model = model.split(" ", 1)
            devices.append(DeviceSummary(name=tname, vendor=vendor, model=model, qty=n))

    NET_KW = ("交换机", "防火墙", "路由器", "负载均衡")
    servers = [d for d in devices if not any(k in d.name for k in NET_KW)]
    nets = [d for d in devices if any(k in d.name for k in NET_KW)]
    seq = 0

    def _write_group(label: str):
        ws.append([label])

    def _write_dev(d):
        nonlocal seq
        seq += 1
        ws.append([seq, "", d.name, getattr(d, "vendor", "") or "", getattr(d, "model", "") or "",
                   getattr(d, "unit", "") or "台", getattr(d, "qty", 0) or 0,
                   getattr(d, "config", "") or "", "", getattr(d, "power_w", "") or "", ""])

    if servers:
        _write_group("服务器")
        for d in servers:
            _write_dev(d)
    if nets:
        _write_group("网络设备")
        for d in nets:
            _write_dev(d)

    # 机架正视：一行机架头（两位列-两位行）+ 下面列设备名\n型号
    ws2 = wb.create_sheet("机架正视")
    racks = list(dict.fromkeys(
        [normalize_rack(r) for r in (getattr(plan, "rack_order", []) or []) if r] +
        [normalize_rack(rd.rack) for rd in (getattr(plan, "rack_devices", []) or []) if rd.rack]
    ))
    col = 3
    name_by_rack: dict[str, list[str]] = defaultdict(list)
    for rd in (getattr(plan, "rack_devices", []) or []):
        name_by_rack[normalize_rack(rd.rack)].append(rd.device)
    for r in getattr(plan, "rack_slots", []) or []:
        rk = normalize_rack(r.rack)
        if r.device and r.device not in name_by_rack[rk]:
            name_by_rack[rk].append(r.device)
    for rk in racks:
        ws2.cell(2, col).value = rk
        row = 3
        for dev in name_by_rack.get(rk, []):
            if dev:
                ws2.cell(row, col).value = f"{dev}\n"
                row += 1
        col += 3
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return {"devices": len(devices), "servers": len(servers), "network": len(nets), "racks": racks}


def run_rules(plan, topology_text: str | None = None, topology_path: str | None = None,
              room: str = "", supplier: str = "", builder: str = "") -> dict:
    """对 DesignPlan 运行规则内核，返回 {run_result, context}。"""
    _install_cad()
    from cad.config import ProjectInput
    from cad.pipeline import run as cad_run

    work = Path(tempfile.mkdtemp(prefix="rulegen_"))
    inp = work / "设备清单.xlsx"
    ctx = _build_input_xlsx(plan, inp)
    ctx["input_xlsx"] = str(inp)
    proj = ProjectInput(project_name=getattr(plan, "project_name", "") or "",
                        room=room or "", supplier=supplier or "", builder=builder or "")
    topo_arg = None
    if topology_text and topology_text.strip():
        tp = work / "组网说明.txt"
        tp.write_text(topology_text, encoding="utf-8")
        topo_arg = tp
        ctx["topology_source"] = "user_text"
    elif topology_path:
        topo_arg = topology_path
        ctx["topology_source"] = "file"
    else:
        ctx["topology_source"] = "rulepack_default"
    res = cad_run(template=inp, topology=topo_arg, project=proj) if topo_arg else cad_run(template=inp, project=proj)
    return {"result": res, "context": ctx, "workdir": str(work)}


def _issue_dict(i) -> dict:
    return {"level": getattr(i, "level", "info"), "code": getattr(i, "code", ""),
            "message": getattr(i, "message", ""), "target": getattr(i, "target", "")}


def result_to_ops(plan, res, template_path: Path | str | None = None) -> dict:
    """RunResult → ChangeSet ops（add_device 缺失设备 + add_port 分类型端口表 + add_link 布线表）。"""
    known_devices = {d.name for d in (getattr(plan, "devices", []) or [])}
    known_rack_devices = {rd.device for rd in (getattr(plan, "rack_devices", []) or [])}
    # 规则设备名 → 设计表已有设备名（精确优先，其次包含匹配）
    name_map: dict[str, str] = {}
    for d in res.devices:
        n = d.name
        if n in known_devices or n in known_rack_devices:
            name_map[n] = n
            continue
        hit = next((k for k in list(known_rack_devices) + list(known_devices) if k == n or k.startswith(n + "（") or k.startswith(n + "(")), None)
        if hit is None:
            # 去掉机柜前缀等噪音后再比
            hit = next((k for k in known_rack_devices if n in k), None)
        name_map[n] = hit or n

    def map_name(n: str) -> str:
        return name_map.get(n, n)

    ops: list[dict] = []
    # 1) 缺失设备补 add_device（让引用表有行，布线表 XLOOKUP 才取得到机架号）
    existing_all = known_devices | known_rack_devices
    added_dev = set()
    for d in res.devices:
        mapped = map_name(d.name)
        if mapped in existing_all or mapped in added_dev:
            continue
        rack = normalize_rack(d.cabinet)
        if not rack_is_valid(rack):
            continue
        ops.append({
            "op": "add_device",
            "citations": ["规则内核:设备清单/机架正视"],
            "device": {
                "name": mapped, "model": d.model or "", "vendor": d.vendor or "",
                "qty": 1, "unit": "台", "height_u": None,
                "category": "网络设备" if d.is_network else "服务器",
                "rack": rack, "status": "新增",
            },
        })
        added_dev.add(mapped)

    # 2) 分类型端口表：一种网络设备一张表
    type_of_device = {d.name: d.type_name for d in res.devices}
    by_sheet: dict[str, list[dict]] = {}
    for dev_name, ports in (res.port_tables or {}).items():
        mapped = map_name(dev_name)
        tname = type_of_device.get(dev_name, re.sub(r"[-－]\d+$", "", dev_name))
        sheet = sheet_for_type(tname) or infer_port_type(mapped)
        for p in ports:
            local_port = p.display_no or {"mgmt": "MGMT", "console": "Console", "combo": "COMBO"}.get(p.role, "")
            module = p.module or ("电口" if p.port_type == "电口" else "")
            peer_name = map_name(p.peer_name) if p.peer_name else ""
            peer_rack = normalize_rack(p.peer_location) if p.peer_location and p.peer_location != "待确认" else ""
            if peer_rack and not rack_is_valid(peer_rack):
                peer_rack = ""
            by_sheet.setdefault(sheet, []).append({
                "local_device": mapped, "local_port": local_port,
                "card": (p.card or "").replace(chr(10), " ").strip(),
                "port_sheet": sheet, "peer_rack": peer_rack,
                "peer_device": peer_name, "peer_port": p.peer_port or "",
                "module": module, "plane": "", "vlan": "",
                "remark": (p.note or "").strip(),
                "short_remark": True,
                "status": "新增",
            })
    for sheet, rows in by_sheet.items():
        ops.append({"op": "add_port", "citations": [f"规则内核:端口表({sheet})"], "ports": rows})

    # 3) 布线表（长度不写：由模板几何公式 CEILING(Y,5) 用机架号自动算）
    links = []
    for c in res.cables:
        links.append({
            "name": c.cable_name, "spec": c.spec, "qty": c.qty,
            "from_device": map_name(c.from_device), "to_device": map_name(c.to_device),
            "from_rack": normalize_rack(c.from_cabinet), "to_rack": normalize_rack(c.to_cabinet),
            "remark": "【规则生成】" + ("" if c.qty and c.qty > 0 else ""),
            "status": "新增",
        })
    if links:
        ops.append({"op": "add_link", "citations": ["规则内核:布线表"], "links": links})

    # 4) 复核清单：未定位链路 / 规格未收录 / 阻断 / 告警 / 待确认
    ref_names = existing_all | {d["device"]["name"] for d in ops if d.get("op") == "add_device"}
    unlocated = []
    for c in res.cables:
        ok = True
        for dev, rack in ((c.from_device, c.from_cabinet), (c.to_device, c.to_cabinet)):
            md = map_name(dev)
            if md not in ref_names or not rack_is_valid(normalize_rack(rack)):
                ok = False
        if not ok:
            unlocated.append({"from": map_name(c.from_device), "to": map_name(c.to_device),
                              "spec": c.spec, "reason": "设备不在引用表或机架号缺失/格式不符"})
    cat = catalog_specs(template_path)
    cat_spec_only = {v["spec"] for v in cat.values()}
    spec_counter = Counter()
    for c in res.cables:
        if c.spec not in cat_spec_only:
            spec_counter[c.spec] += 1
    unmapped_specs = [{"spec": k, "count": v} for k, v in spec_counter.items()]
    issues = [_issue_dict(i) for i in res.issues]
    checklist = {
        "blocking": [x for x in issues if x["level"] == "blocking"],
        "warnings": [x for x in issues if x["level"] == "warning"],
        "info": [x for x in issues if x["level"] == "info"],
        "pending": list(getattr(res, "pending_inputs", []) or []),
        "unlocated_links": unlocated,
        "unmapped_specs": unmapped_specs,
        "issues": issues,
    }
    return {"ops": ops, "checklist": checklist, "ports_by_sheet": {k: len(v) for k, v in by_sheet.items()}}


def rulegen(plan, topology_text: str | None = None, topology_path: str | None = None,
            template_path: Path | str | None = None, overrides: list[dict] | None = None,
            **proj_kw) -> dict:
    """一步到位：跑规则内核 → 转换 ops（再应用用户覆盖层）→ 复核清单 + 统计。"""
    out = run_rules(plan, topology_text=topology_text, topology_path=topology_path, **proj_kw)
    res = out["result"]
    conv = result_to_ops(plan, res, template_path=template_path)
    overridden: list[dict] = []
    if overrides:
        from .rule_overrides import apply_overrides
        conv = apply_overrides(conv, overrides, plan=plan)
        overridden = conv.get("overrides_applied") or []
        # 覆盖后重新核对 ops 统计
        conv["ops_summary"] = {
            "add_device": sum(1 for o in conv["ops"] if o.get("op") == "add_device"),
            "add_port_rows": sum(len(o.get("ports", [])) for o in conv["ops"] if o.get("op") == "add_port"),
            "add_link_rows": sum(len(o.get("links", [])) for o in conv["ops"] if o.get("op") == "add_link"),
        }
    stats = dict(getattr(res, "stats", {}) or {})
    return {
        "stats": stats,
        "context": out["context"],
        "ops": conv["ops"],
        "checklist": conv["checklist"],
        "ports_by_sheet": conv["ports_by_sheet"],
        "ops_summary": {
            "add_device": sum(1 for o in conv["ops"] if o.get("op") == "add_device"),
            "add_port_rows": sum(len(o.get("ports", [])) for o in conv["ops"] if o.get("op") == "add_port"),
            "add_link_rows": sum(len(o.get("links", [])) for o in conv["ops"] if o.get("op") == "add_link"),
        },
        "overrides_applied": overridden,
        "topology_source": getattr(res, "topology_source", ""),
    }
