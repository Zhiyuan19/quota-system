# -*- coding: utf-8 -*-
"""P6 项目事实模型与上下文构建。

把 P1/P3 抽取的多源事实（方案/查勘表/工勘表/Visio 拓扑/参考图纸）+ 基线设计计划，
归一成给规划模型看的紧凑上下文：需求要点、机房/机柜占用与空闲 U 位、设备目录、
端口占用、布线/耗材命名习惯、拓扑与视觉摘要、基线冲突项。
"""
import json
import re
from collections import defaultdict
from typing import Any, Optional

from .design_plan import DesignPlan, plan_from_facts
from .generic_facts import plan_from_all_facts
from .validator import validate_plan


def _j(v: Any) -> dict:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            x = json.loads(v)
            return x if isinstance(x, dict) else {}
        except Exception:
            return {}
    return {}


def _s(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _int(v, default=None):
    try:
        return int(float(str(v).strip()))
    except Exception:
        return default


def select_baseline_file(files: list[dict], base_file_id: Optional[str] = None) -> Optional[dict]:
    """选参考图纸：显式指定 > 最新解析且 parse_meta.drawing_mode 的 xlsx；找不到时返回 None。

    返回 None 时由 collect_project_data 走「全项目结构化事实聚合」兜底（baseline_mode=aggregate），
    仍可生成非空基线计划供模板填充。
    """
    if base_file_id:
        for f in files:
            if f["id"] == base_file_id:
                return f
    cands = []
    for f in files:
        if f.get("status") != "parsed":
            continue
        meta = f.get("parse_meta") if isinstance(f.get("parse_meta"), dict) else {}
        if meta.get("drawing_mode"):
            cands.append(f)
    if not cands:
        return None
    cands.sort(key=lambda x: x.get("parsed_at") or "", reverse=True)
    return cands[0]


def collect_project_data(db, project_id: str, base_file_id: Optional[str] = None) -> dict:
    with db.session() as conn:
        proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if not proj:
            raise KeyError(f"project not found: {project_id}")
        project = dict(proj)
        frows = conn.execute("SELECT * FROM files WHERE project_id=? ORDER BY created_at", (project_id,)).fetchall()
        files = []
        for r in frows:
            d = db.row_to_dict(r)
            try:
                d["parse_meta"] = json.loads(d.get("parse_meta") or "{}") if isinstance(d.get("parse_meta"), str) else (d.get("parse_meta") or {})
            except Exception:
                d["parse_meta"] = {}
            files.append(d)
        fmap = {f["id"]: f for f in files}
        facts = []
        for r in conn.execute("SELECT * FROM facts WHERE project_id=? ORDER BY id", (project_id,)).fetchall():
            d = dict(r)
            d["filename"] = (fmap.get(d["file_id"]) or {}).get("filename", "")
            facts.append(d)
    for f in files:
        f["fact_count"] = sum(1 for x in facts if x["file_id"] == f["id"])
    base_file = select_baseline_file(files, base_file_id)
    base_facts = [x for x in facts if base_file and x["file_id"] == base_file["id"]]
    base_plan = plan_from_facts(base_facts, project.get("name") or "", [base_file["filename"]] if base_file else [])
    baseline_mode = "drawing" if base_file else "none"
    if not base_file:
        # 无标准设计图纸（例如只传了 LLD 配置清单 / PDF 设计图 / 方案 PPT）：
        # 用全项目结构化事实（device/device_spec/rack_device/rack_slot/inband_port/cable/material）
        # 构建基线计划，供模板填充；同时把参与构建的文件记入 source_refs。
        base_facts, base_plan, baseline_mode = _aggregate_baseline_facts(facts, files, project.get("name") or "")
    return {"project": project, "files": files, "facts": facts,
            "base_file": base_file, "base_facts": base_facts, "base_plan": base_plan,
            "baseline_mode": baseline_mode}


STRUCTURED_CATEGORIES = ("device", "device_spec", "rack_device", "rack_slot", "rulepack_meta",
                         "inband_port", "cable", "material")


def _aggregate_baseline_facts(facts: list[dict], files: list[dict], project_name: str):
    """全项目结构化事实聚合 → 基线计划（无标准设计图纸时的兜底）。"""
    used = [f for f in (facts or []) if (f.get("category") or "") in STRUCTURED_CATEGORIES]
    if not used:
        return [], DesignPlan(project_name=project_name or ""), "none"
    # 只取已解析成功的文件的事实
    parsed_ids = {f["id"] for f in (files or []) if f.get("status") == "parsed"}
    used = [f for f in used if f.get("file_id") in parsed_ids] if parsed_ids else used
    if not used:
        return [], DesignPlan(project_name=project_name or ""), "none"
    fn_by_id = {f["id"]: f.get("filename") or "" for f in (files or [])}
    refs = []
    for f in used:
        fn = f.get("filename") or fn_by_id.get(f.get("file_id")) or ""
        if fn and fn not in refs:
            refs.append(fn)
    # 依赖 order：device > device_spec 已在 plan_from_all_facts 内处理；这里把 cable/port 等去重
    plan = plan_from_all_facts(used, project_name, refs)
    return used, plan, "aggregate"


def _free_u_ranges(occupied: set[int], top: int = 47) -> list[tuple[int, int]]:
    free = [u for u in range(1, top + 1) if u not in occupied]
    out: list[tuple[int, int]] = []
    for u in free:
        if out and u == out[-1][1] + 1:
            out[-1] = (out[-1][0], u)
        else:
            out.append((u, u))
    return out


def _fmt_ranges(ranges: list[tuple[int, int]]) -> str:
    return ", ".join(f"{a}-{b}" if a != b else f"{a}" for a, b in ranges) or "无"


def build_fact_model(data: dict) -> dict:
    """把收集到的原始数据归一为结构化项目事实模型。"""
    project, files, facts = data["project"], data["files"], data["facts"]
    base_file, base_plan = data.get("base_file"), data.get("base_plan") or DesignPlan()

    by_cat: dict[str, list[dict]] = defaultdict(list)
    for f in facts:
        by_cat[f.get("category") or ""].append(f)

    # 1) 需求 / 查勘要点 / 机房
    requirements: list[dict] = []
    for f in by_cat.get("requirement", [])[:60]:
        txt = _s(f.get("value") or f.get("name"))
        if txt and txt not in [r["text"] for r in requirements]:
            requirements.append({"text": txt[:400], "file": f.get("filename"), "evidence": f.get("evidence")})
    survey: list[dict] = []
    _survey_facts = sorted(by_cat.get("survey_item", []),
                           key=lambda x: (0 if "查勘" in str(x.get("filename") or "") else 1))
    for f in _survey_facts[:80]:
        v = _j(f.get("value"))
        if v:
            label = _s(v.get("B") or f.get("name"))
            val = _s(v.get("C") or v.get("D") or "")
            if label and val and label != val:
                survey.append({"label": label, "value": val[:200], "file": f.get("filename")})
    sites = []
    for f in by_cat.get("site", [])[:30]:
        s = _s(f.get("value") or f.get("name"))
        if s and s not in sites and s != "机房/地点":
            sites.append(s[:80])

    # 2) 基线机柜 / 机位 / 空闲 U 段
    racks = list(base_plan.rack_order)
    rack_info: dict[str, dict] = {}
    for rack in racks:
        slots = [s for s in base_plan.rack_slots if s.rack == rack]
        occupied: set[int] = set()
        slot_lines = []
        for s in sorted(slots, key=lambda x: -(x.start_u or 0)):
            h = max(1, int(s.height_u or 1))
            if s.start_u:
                for u in range(s.start_u - h + 1, s.start_u + 1):
                    occupied.add(u)
                slot_lines.append({"u": f"{s.start_u - h + 1}-{s.start_u}" if h > 1 else str(s.start_u),
                                   "start_u": s.start_u, "height_u": h, "device": s.device,
                                   "status": s.status})
            else:
                slot_lines.append({"u": "", "start_u": None, "height_u": h, "device": s.device, "status": s.status})
        rdevs = [{"device": rd.device, "model": rd.model, "qty": rd.qty, "height_u": rd.height_u,
                  "status": rd.status} for rd in base_plan.rack_devices if rd.rack == rack]
        rack_info[rack] = {
            "rack": rack, "occupied_u": sorted(occupied),
            "free_ranges": _free_u_ranges(occupied), "slots": slot_lines, "rack_devices": rdevs,
        }

    # 3) 设备目录（汇总 + 型号）
    # 型号 → 高度/厂家提示（来自机柜设备）
    model_hint: list[tuple[str, Optional[int]]] = []
    for rd in base_plan.rack_devices:
        if rd.model and rd.height_u:
            model_hint.append((rd.model, rd.height_u))
    catalog = []
    for d in base_plan.devices:
        hu = d.height_u
        vendor = d.vendor
        if (hu is None or not vendor) and d.model:
            for m, h in model_hint:
                if d.model in m or m.split()[-1] == d.model:
                    if hu is None:
                        hu = h
                    if not vendor:
                        vendor = m.replace(d.model, "").strip()
                    break
        catalog.append({"name": d.name, "vendor": vendor, "model": d.model, "qty": d.qty,
                        "height_u": hu, "category": d.category, "config": (d.config or "")[:160]})
    # 按机柜设备补齐 catalog 里完全没有的型号（最多 6 条，避免与设备汇总重复膨胀）
    extras = 0
    for rd in base_plan.rack_devices:
        if extras >= 6:
            break
        if any(rd.device in c["name"] or c["name"] in rd.device for c in catalog):
            continue
        if any(rd.model and rd.model in c["model"] for c in catalog if c["model"]):
            continue
        catalog.append({"name": rd.device, "vendor": "", "model": rd.model, "qty": rd.qty,
                        "height_u": rd.height_u, "category": "机柜设备", "config": ""})
        extras += 1

    # 4) 端口占用
    port_usage: dict[str, list[str]] = defaultdict(list)
    port_seen: dict[tuple[str, str], int] = defaultdict(int)
    for p in base_plan.ports:
        port_usage[p.local_device].append(_s(p.local_port))
        port_seen[(p.local_device, _s(p.local_port))] += 1
    port_devices = {k: v for k, v in port_usage.items()}

    # 5) 布线 / 耗材命名习惯
    link_catalog: dict[tuple[str, str], dict] = {}
    for l in base_plan.links:
        key = (_s(l.name), _s(l.spec))
        d = link_catalog.setdefault(key, {"name": link_key_name(key), "spec": key[1], "count": 0, "samples": []})
        d["count"] += 1
        if len(d["samples"]) < 2:
            d["samples"].append(f"{l.from_rack}:{l.from_device} → {l.to_rack}:{l.to_device}")
    mat_catalog: dict[str, dict] = {}
    for m in base_plan.materials:
        cat = _s(m.category) or "其他"
        d = mat_catalog.setdefault(cat, {"category": cat, "unit": _s(m.unit), "specs": []})
        sp = _s(m.spec)
        if sp and sp not in d["specs"] and len(d["specs"]) < 6:
            d["specs"].append(sp)
    # 基线计划只映射了手工耗材；耗材表目录习惯从抽取的 material 事实补齐
    for f in by_cat.get("material", []):
        v = _j(f.get("value"))
        cat = _s(v.get("类型") or v.get("category"))
        if not cat:
            continue
        d = mat_catalog.setdefault(cat, {"category": cat, "unit": _s(v.get("单位")), "specs": []})
        sp = _s(v.get("规格"))
        if sp and sp not in d["specs"] and len(d["specs"]) < 6:
            d["specs"].append(sp)

    # 6) 拓扑 / 视觉摘要
    topology: dict[str, dict] = {}
    for cat in ("topology_node", "topology_edge"):
        for f in by_cat.get(cat, []):
            fn = f.get("filename") or "?"
            t = topology.setdefault(fn, {"file": fn, "nodes": [], "edges": [], "pages": set()})
            v = _j(f.get("value"))
            if cat == "topology_node":
                txt = _s(v.get("text") or f.get("name"))
                if txt and txt not in t["nodes"] and len(t["nodes"]) < 60:
                    t["nodes"].append(txt[:80])
                if v.get("page"):
                    t["pages"].add(str(v.get("page")))
            else:
                src = _s(v.get("src") or v.get("src_id"))
                dst = _s(v.get("dst") or v.get("dst_id"))
                label = _s(v.get("label"))
                line = f"{src} -> {dst}" + (f"（{label}）" if label else "")
                if (src or dst) and line not in t["edges"] and len(t["edges"]) < 40:
                    t["edges"].append(line)
    for t in topology.values():
        t["pages"] = sorted(t["pages"])[:8]
    vision_summaries: list[dict] = []
    for f in by_cat.get("vision_summary", []):
        v = _j(f.get("value"))
        vision_summaries.append({"file": f.get("filename"), "summary": _s(v.get("summary"))[:400],
                                 "nodes": [(_s(n.get("name") or n.get("text")) if isinstance(n, dict) else _s(n))
                                           for n in (v.get("nodes") or [])][:25],
                                 "edges": [(_s((e.get("src") or "") + "→" + (e.get("dst") or ""))
                                            if isinstance(e, dict) else _s(e)) for e in (v.get("edges") or [])][:20]})

    # 7) 基线冲突/待注意项（校验器计划级）
    baseline_checks = []
    try:
        for c in validate_plan(base_plan):
            if c.get("status") != "pass":
                baseline_checks.append({"id": c.get("id"), "status": c.get("status"),
                                        "title": c.get("title"), "message": _s(c.get("message"))[:200]})
    except Exception:
        pass

    conflicts: list[dict] = []
    for (ld, lp), cnt in port_seen.items():
        if cnt > 1:
            conflicts.append({"type": "duplicate_port", "detail": f"{ld} {lp} 在基线端口表出现 {cnt} 次"})
    for rack, ri in rack_info.items():
        occ = set()
        for s in ri["slots"]:
            if not s["start_u"]:
                continue
            h = max(1, int(s["height_u"] or 1))
            for u in range(s["start_u"] - h + 1, s["start_u"] + 1):
                if u in occ:
                    conflicts.append({"type": "slot_overlap", "detail": f"机柜 {rack} U{u} 与 {s['device'][:30]} 重叠"})
                occ.add(u)
        for s in ri["slots"]:
            if s["start_u"] and (s["start_u"] < 1 or s["start_u"] > 47):
                conflicts.append({"type": "slot_out_of_range", "detail": f"机柜 {rack} {s['device'][:30]} U{s['start_u']} 超出 1-47U"})

    baseline_mode = data.get("baseline_mode") or ("drawing" if base_file else "none")
    baseline_sources: list[str] = []
    if base_file:
        baseline_sources = [base_file.get("filename") or ""]
    elif baseline_mode == "aggregate":
        for f in data.get("base_facts") or []:
            fn = f.get("filename") or ""
            if fn and fn not in baseline_sources:
                baseline_sources.append(fn)
    return {
        "project": {"id": project.get("id"), "name": project.get("name"), "site": project.get("site")},
        "files": [{"id": f["id"], "filename": f["filename"], "kind": f.get("kind"), "ext": f.get("ext"),
                   "status": f.get("status"), "fact_count": f.get("fact_count", 0),
                   "evidence_blocks": (f.get("parse_meta") or {}).get("block_count")} for f in files],
        "baseline_file": base_file["filename"] if base_file else None,
        "baseline_mode": baseline_mode,
        "baseline_sources": baseline_sources,
        "requirements": requirements,
        "survey": survey,
        "sites": sites,
        "racks": list(rack_info.values()),
        "device_catalog": catalog,
        "port_devices": port_devices,
        "link_catalog": list(link_catalog.values()),
        "material_catalog": list(mat_catalog.values()),
        "topology": list(topology.values()),
        "vision_summaries": vision_summaries,
        "baseline_checks": baseline_checks,
        "conflicts": conflicts,
        "counts": {
            "devices": len(base_plan.devices), "rack_devices": len(base_plan.rack_devices),
            "rack_slots": len(base_plan.rack_slots), "ports": len(base_plan.ports),
            "links": len(base_plan.links), "materials": len(base_plan.materials),
            "racks": len(base_plan.rack_order),
        },
    }


def link_key_name(key: tuple[str, str]) -> str:
    return key[0]


def context_text(model: dict, max_chars: int = 14000) -> str:
    """把事实模型压成给 LLM 的中文上下文（带长度上限）。"""
    L: list[str] = []
    p = model.get("project") or {}
    L.append(f"【项目】{_s(p.get('name'))}（地市：{_s(p.get('site')) or '未填'}）")
    files = model.get("files") or []
    L.append("【输入文件清单】（citations 只能引用这些真实文件名）")
    for f in files:
        L.append(f"- {f['filename']} | {f.get('kind')}/{str(f.get('ext') or '').lstrip('.')} | {f.get('status')} | 事实 {f.get('fact_count')} 条")
    if model.get("requirements"):
        L.append("【方案/需求要点】")
        for r in model["requirements"][:30]:
            L.append(f"- {r['text']}（来源：{r.get('file') or ''} {r.get('evidence') or ''}）".strip())
    if model.get("survey"):
        L.append("【查勘/工勘要点】")
        for s in model["survey"][:30]:
            L.append(f"- {s['label']}：{s['value']}（{s.get('file') or ''}）")
    if model.get("sites"):
        L.append("【提及的机房/地点】" + "、".join(model["sites"][:15]))
    bf = model.get("baseline_file")
    c = model.get("counts") or {}
    bm = model.get("baseline_mode") or ("drawing" if bf else "none")
    if bm == "aggregate":
        srcs = "、".join(model.get("baseline_sources") or [])
        L.append(f"【基线来源】无标准设计图纸，由全项目结构化事实聚合（{srcs or '已解析文件'}）："
                 f"机柜 {c.get('racks', 0)} 个 / 设备汇总 {c.get('devices', 0)} 条 / 机柜设备 {c.get('rack_devices', 0)} / "
                 f"机位 {c.get('rack_slots', 0)} / 端口 {c.get('ports', 0)} / 布线 {c.get('links', 0)} / 耗材 {c.get('materials', 0)}")
    else:
        L.append(f"【基线图纸】{bf or '（无参考图纸，基线为空）'}：机柜 {c.get('racks', 0)} 个 / 设备汇总 {c.get('devices', 0)} 条 / 机柜设备 {c.get('rack_devices', 0)} / 机位 {c.get('rack_slots', 0)} / 端口 {c.get('ports', 0)} / 布线 {c.get('links', 0)} / 耗材 {c.get('materials', 0)}")
    for r in model.get("racks") or []:
        L.append(f"◆ 机柜 {r['rack']}：空闲U段 {_fmt_ranges(r['free_ranges'])}")
        if r["slots"]:
            parts = []
            for s in r["slots"][:20]:
                parts.append(f"U{s['u'] or '?'} {s['device'][:34]}（{s['height_u']}U{'' if s['status'] in ('沿用', '') else '·' + s['status']}）")
            L.append("  已占机位（自上而下）：" + "；".join(parts))
        rd_only = [f"{x['device']}({x['model']},{x['qty']}台/{x['height_u'] or '?'}U)" for x in r["rack_devices"][:12]]
        if rd_only:
            L.append("  机柜设备清单：" + "；".join(rd_only))
    if model.get("device_catalog"):
        L.append("【设备目录（基线汇总）】")
        for d in model["device_catalog"][:24]:
            L.append(f"- {d['name']} | 厂家 {d['vendor'] or '-'} | 型号 {d['model'] or '-'} | 数量 {d['qty']} | 高度 {d['height_u'] or '?'}U" +
                     (f" | 配置：{d['config'][:100]}" if d.get("config") else ""))
    if model.get("port_devices"):
        L.append("【带内管理端口表 本端设备与已用端口】")
        for dev, ports in list(model["port_devices"].items())[:12]:
            L.append(f"- {dev}（{len(ports)} 端口）：{', '.join(ports[:30])}{' …' if len(ports) > 30 else ''}")
    if model.get("link_catalog"):
        L.append("【布线表 已有线缆类型/规格】")
        for l in model["link_catalog"][:10]:
            L.append(f"- {l['name']} | {l['spec']} | 基线 {l['count']} 条 | 例：{'；'.join(l['samples'])}")
    if model.get("material_catalog"):
        L.append("【耗材表 类别与规格样例】")
        for m in model["material_catalog"][:12]:
            L.append(f"- {m['category']}（单位 {m['unit'] or '-'}）：{'；'.join(m['specs'][:4])}")
    for t in (model.get("topology") or [])[:4]:
        L.append(f"【矢量拓扑】{t['file']}：页面 {', '.join(t.get('pages') or []) or '-'}；节点 {len(t['nodes'])} / 连线 {len(t['edges'])}")
        if t["nodes"]:
            L.append("  节点样例：" + "；".join(t["nodes"][:28]))
        if t["edges"]:
            L.append("  连线样例：" + "；".join(t["edges"][:20]))
    for v in (model.get("vision_summaries") or [])[:4]:
        L.append(f"【视觉识图】{v['file']}：{v['summary']}")
        if v.get("nodes"):
            L.append("  识别设备/文字：" + "；".join(v["nodes"][:20]))
    if model.get("conflicts"):
        L.append("【基线已发现的冲突/待注意】")
        for x in model["conflicts"][:10]:
            L.append(f"- [{x['type']}] {x['detail']}")
    if model.get("baseline_checks"):
        L.append("【基线校验提示】")
        for x in model["baseline_checks"][:8]:
            L.append(f"- {x['title']}：{x['message']}")
    text = "\n".join(L)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n…（上下文过长已截断）"
    return text


def referenced_files_context(data: dict, file_ids: list[str], max_chars: int = 3600) -> str:
    """把用户本轮通过 @ 引用的输入文件内容压成补充上下文（优先于通用上下文供模型参考）。"""
    ids = [i for i in (file_ids or []) if i]
    if not ids:
        return ""
    files = {f["id"]: f for f in data.get("files") or []}
    facts = [x for x in (data.get("facts") or []) if x.get("file_id") in ids]
    L: list[str] = ["【用户本轮 @ 引用的输入文件（请优先依据以下内容回答/规划，citations 中引用这些文件名）】"]
    for fid in ids:
        f = files.get(fid)
        if not f:
            continue
        ffacts = [x for x in facts if x.get("file_id") == fid]
        by_cat: dict[str, list[dict]] = defaultdict(list)
        for x in ffacts:
            by_cat[x.get("category") or ""].append(x)
        L.append(f"◆ {f['filename']}（{f.get('kind')}，状态 {f.get('status')}，事实 {len(ffacts)} 条）")
        lines: list[str] = []
        for x in by_cat.get("requirement", [])[:18]:
            t = _s(x.get("value") or x.get("name"))
            if t and t not in lines:
                lines.append(f"需求：{t[:220]}")
        for x in by_cat.get("survey_item", [])[:18]:
            v = _j(x.get("value"))
            if v:
                lab = _s(v.get("B") or x.get("name"))
                val = _s(v.get("C") or v.get("D") or "")
                if lab and val and f"{lab}：{val[:160]}" not in lines:
                    lines.append(f"调查：{lab}：{val[:160]}")
        for x in by_cat.get("site", [])[:10]:
            t = _s(x.get("value") or x.get("name"))
            if t and t not in ("机房/地点",):
                lines.append(f"地点：{t[:80]}")
        for x in by_cat.get("vision_summary", [])[:2]:
            v = _j(x.get("value"))
            if v.get("summary"):
                lines.append(f"视觉摘要：{_s(v.get('summary'))[:260]}")
                if v.get("nodes"):
                    lines.append("视觉识别元素：" + "；".join(_s(n) for n in v["nodes"][:18]))
        for cat in ("topology_node",):
            names = []
            for x in by_cat.get(cat, [])[:80]:
                v = _j(x.get("value"))
                t = _s(v.get("text") or x.get("name"))
                if t and t not in names:
                    names.append(t[:60])
            if names:
                lines.append("节点：" + "；".join(names[:26]))
        edges = []
        for x in by_cat.get("topology_edge", [])[:40]:
            v = _j(x.get("value"))
            e = f"{_s(v.get('src') or v.get('src_id'))}→{_s(v.get('dst') or v.get('dst_id'))}" + (f"({_s(v.get('label'))})" if v.get("label") else "")
            if e not in edges:
                edges.append(e)
        if edges:
            lines.append("连线：" + "；".join(edges[:16]))
        for cat in ("device", "device_spec"):
            for x in by_cat.get(cat, [])[:15]:
                v = _j(x.get("value"))
                nm = v.get("设备名称") or x.get("name")
                brief = f"{nm} {v.get('厂家', '')}{v.get('型号', '')} 数量{v.get('总数量') or v.get('数量') or ''}".strip()
                if brief not in lines:
                    lines.append(f"设备：{brief[:160]}")
        for x in by_cat.get("material", [])[:10]:
            v = _j(x.get("value"))
            if v:
                lines.append(f"耗材：{_s(v.get('类型'))} {_s(v.get('规格'))} {_s(v.get('数量'))}{_s(v.get('单位'))}")
        for x in by_cat.get("cad_text", [])[:15]:
            lines.append(f"CAD文字：{_s(x.get('name'))}：{_s(x.get('value'))[:160]}")
        for x in by_cat.get("drawing_meta", [])[:3]:
            val = _j(x.get("value"))
            if val.get("summary"):
                lines.append(f"图纸摘要：{_s(val.get('summary'))[:220]}")
        lines = list(dict.fromkeys(lines))
        for ln in lines[:22]:
            L.append("  - " + ln[:260])
    text = "\n".join(L)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n…（引用文件摘要过长已截断）"
    return text
