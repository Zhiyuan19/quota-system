# -*- coding: utf-8 -*-
"""P6 变更规划器：自然语言 / 需求 → 受约束的 ChangeSet ops（模型只做规划，落表仍由确定性引擎完成）。"""
import copy
import json
import re
import time
from typing import Any, Optional

from . import llm
from .design_plan import DesignPlan, apply_ops, plan_from_facts
from .diff import diff_plans
from .validator import summarize_checks, validate_plan

PLANNER_SYSTEM = """你是通信机房工程「设计图纸变更规划助手」。你的唯一任务：阅读项目上下文与用户的新项目要求，输出一个**严格合法的 JSON 对象**（UTF-8），不要输出 markdown 代码块、不要输出 JSON 以外的任何解释文字。

JSON 结构：
{
  "reply": "给用户看的中文说明（2-4 句）：做了什么变更、放在哪个机柜哪个 U 位/端口、依据哪些输入文件；若没有可执行变更，就直接回答用户的问题或说明缺什么。",
  "assumptions": ["需求不明确但你按此执行的假设，没有则空数组"],
  "questions": ["需要用户补充确认的问题，没有则空数组"],
  "ops": [ 变更操作对象，数组 ]
}

可用 op 类型（字段名必须严格一致，不要发明新字段）：
1. 新增设备 add_device
   {"op":"add_device","device":{"name":"设备名称","vendor":"厂家","model":"型号","qty":1,"height_u":4,"rack":"机柜号如 4-15","start_u":31,"config":"配置要求(可省略)","remark":"备注(可省略)"},"citations":["输入文件名"],"reason":"依据说明"}
   - start_u 是设备占用的**最高 U 位**（机柜 1-47U，自上而下编号）；高 height_u U 的设备占用 U(start_u-height_u+1) ~ U(start_u)。
     例：4U 设备放在 start_u=47 表示占用 U44-47；放在 start_u=31 表示占用 U28-31。
   - 机位必须落在上下文给出的该机柜「空闲U段」内，且不得与已占用 U 位重叠。
   - 新设备通常要同时配一条带内管理端口（add_port）和一条管理网线（add_link）。
2. 新增端口 add_port
   {"op":"add_port","port":{"local_device":"本端设备名（必须与上下文中端口表本端设备名完全一致）","local_port":"interface GE1/0/24","peer_rack":"对端机架（参照基线写法，可写 机柜号 或 完整机房*机柜）","peer_device":"对端设备名","peer_port":"NIC1","module":"光模块(可空)","plane":"管理","vlan":"200"},"citations":["输入文件名"]}
   - 多条端口可用 {"op":"add_port","ports":[{...},{...}],"citations":[...]}
   - 端口号必须避开该本端设备已用端口（上下文已列出全部已用端口），按最大号往后排。
3. 新增布线 add_link
   {"op":"add_link","link":{"name":"管理网线","spec":"六类网线，灰色","qty":1,"from_rack":"5-2","from_device":"本端设备名","to_rack":"4-15","to_device":"对端设备名"},"citations":["输入文件名"]}
   - 多条可用 "links":[...]。线缆名称/规格沿用上下文布线表已有写法。
4. 新增耗材 add_material
   {"op":"add_material","material":{"类型":"标签","规格":"设备标签","单位":"张","数量":10},"citations":["输入文件名"]}
5. 调整设备 update_device
   {"op":"update_device","device":"设备名关键字","qty":2,"model":"新型号","vendor":"厂家","config":"配置","height_u":4,"citations":["输入文件名"]}
6. 调整机位 move_device_slot
   {"op":"move_device_slot","device":"设备名关键字","rack":"4-15","start_u":27,"height_u":4,"citations":["输入文件名"]}
7. 拆除设备 remove_device
   {"op":"remove_device","device":"设备名关键字","citations":["输入文件名"]}
8. 纯说明 annotate
   {"op":"annotate","text":"无法结构化但需记录的说明","citations":["输入文件名"]}

规则（必须遵守）：
- 机柜号只能使用上下文【基线图纸】里列出的机柜；设备名、型号、高度优先沿用基线设备目录/机柜已有设备；新设备编号接着已有最大序号。
- 每台新增设备只要涉及端口/布线，就要成组给出 add_device + add_port + add_link（新增管理交换机则只给它加端口/布线不需要没必要的设备记录——若用户明确要新增交换机，仍给 add_device）。
- citations 必填且只能填写【输入文件清单】中真实存在的文件名（可用多个，用数组）；不得编造不存在的文件名、页码或数据。
- 不要编造基线里不存在的机柜、设备型号或端口占用。需求没写清的细节按最小合理假设补齐，并写入 assumptions；关键信息缺失导致无法规划的，ops 留空并在 questions 中提问。
- 用户只是提问/查询时，ops 返回空数组，在 reply 里基于上下文直接回答。
- 所有数值（qty、height_u、start_u、端口号）必须是整数；字符串不要带多余空格。
- 输出前自检：JSON 可被解析、op 字段拼写正确、机位不重叠、端口不重复。
只输出这个 JSON 对象本身。"""


def _clean_citations(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = re.split(r"[；;、,，\n]+", raw)
    elif isinstance(raw, (list, tuple)):
        parts = [str(x) for x in raw]
    else:
        parts = [str(raw)]
    return [p.strip() for p in parts if str(p).strip()][:8]


def _normalize_parsed(parsed: dict) -> dict:
    ops = parsed.get("ops")
    if not isinstance(ops, list):
        # 兼容模型直接输出单个 op 数组或 {"op": ...} 根对象
        if isinstance(parsed.get("op"), str):
            ops = [{k: v for k, v in parsed.items() if k not in ("reply", "assumptions", "questions")}]
        else:
            ops = []
    clean_ops = []
    for o in ops:
        if not isinstance(o, dict):
            continue
        o = dict(o)
        if "op" not in o:
            o["op"] = o.get("type") or o.get("action")
        if "citations" in o:
            o["citations"] = _clean_citations(o.get("citations"))
        clean_ops.append(o)

    def _str_list(x) -> list[str]:
        if isinstance(x, str):
            return [x] if x.strip() else []
        if isinstance(x, list):
            return [str(i).strip() for i in x if str(i).strip()][:10]
        return []

    reply = parsed.get("reply") or parsed.get("summary") or parsed.get("message") or ""
    return {
        "reply": str(reply).strip(),
        "assumptions": _str_list(parsed.get("assumptions")),
        "questions": _str_list(parsed.get("questions")),
        "ops": clean_ops,
    }


def _norm_name(s: str) -> str:
    return re.sub(r"[\s\-_/\\()（）【】\[\]：:，,。.;；'\"“”]+", "", str(s or "")).lower()


def _strip_rack_prefix(s: str) -> str:
    return re.sub(r"^\s*\d+-\d+\s*机柜\s*", "", str(s or "")).strip()


def _canon_device(raw: str, candidates: list[str]) -> str:
    """把模型给出的设备名对齐到基线/新建设备的标准名（端口表本端名 / 引用表设备名）。"""
    raw_s = str(raw or "").strip()
    if not raw_s or not candidates:
        return raw_s
    nr = _norm_name(raw_s)
    nrs = _norm_name(_strip_rack_prefix(raw_s))
    best = None
    best_len = 0
    for c in candidates:
        if not c:
            continue
        nc = _norm_name(c)
        ncs = _norm_name(_strip_rack_prefix(c))
        if nr == nc or (nrs and nrs == ncs):
            return c
        if nr and (nr in nc or nc in nr) or (nrs and ncs and (nrs in ncs or ncs in nrs)):
            # 取最长（最具体）的候选，避免 "交换机-1" 这类短名误配
            if len(c) > best_len:
                best, best_len = c, len(c)
    return best or raw_s


def normalize_ops(ops: list[dict], base_plan: DesignPlan) -> list[dict]:
    """规范化 ops 里的设备名引用：端口本端名对齐基线端口表本端设备名，设备名对齐引用表设备名。"""
    out = copy.deepcopy(ops or [])
    port_names = []
    ref_names = []
    for p in base_plan.ports:
        if p.local_device and p.local_device not in port_names:
            port_names.append(p.local_device)
    for d in base_plan.devices:
        if d.name and d.name not in ref_names:
            ref_names.append(d.name)
    for rd in base_plan.rack_devices:
        if rd.device and rd.device not in ref_names:
            ref_names.append(rd.device)
    # 本轮新建设备名也加入合法候选
    for o in out:
        if not isinstance(o, dict) or (o.get("op") or o.get("type")) != "add_device":
            continue
        dev = o.get("device") if isinstance(o.get("device"), dict) else o
        nm = dev.get("name") or dev.get("device")
        if nm and nm not in ref_names:
            ref_names.append(str(nm))
    for o in out:
        if not isinstance(o, dict):
            continue
        op = o.get("op") or o.get("type")
        if op == "add_port":
            rows = o.get("ports") if isinstance(o.get("ports"), list) else [o.get("port") if isinstance(o.get("port"), dict) else o]
            for r in rows:
                if not isinstance(r, dict):
                    continue
                if r.get("local_device"):
                    r["local_device"] = _canon_device(r["local_device"], port_names)
                if r.get("peer_device"):
                    r["peer_device"] = _canon_device(r["peer_device"], ref_names)
        elif op == "add_link":
            rows = o.get("links") if isinstance(o.get("links"), list) else [o.get("link") if isinstance(o.get("link"), dict) else o]
            for r in rows:
                if not isinstance(r, dict):
                    continue
                if r.get("from_device"):
                    r["from_device"] = _canon_device(r["from_device"], ref_names)
                if r.get("to_device"):
                    r["to_device"] = _canon_device(r["to_device"], ref_names)
    return out


def citation_warnings(ops: list[dict], filenames: list[str]) -> list[str]:
    """校验所有 citations 是否都能匹配到项目里真实上传的文件名（宽松包含匹配）。"""
    warns: list[str] = []
    fns = [f for f in filenames if f]
    def _match(c: str) -> bool:
        cl = c.lower().strip()
        if not cl:
            return False
        for fn in fns:
            f = fn.lower()
            stem = re.sub(r"\.[a-z0-9]{2,5}$", "", f)
            if cl == f or cl == stem or cl in f or f in cl or cl in stem or stem in cl:
                return True
        return False
    for i, o in enumerate(ops):
        cites = o.get("citations") or []
        if isinstance(cites, str):
            cites = [cites]
        if not cites:
            warns.append(f"ops[{i}] {o.get('op')} 缺少 citations（依据文件）")
            continue
        for c in cites:
            if not _match(str(c)):
                warns.append(f"ops[{i}] {o.get('op')} 引用了未在项目中的文件：{c}")
    return warns[:30]


def _diff_compact(d: dict) -> dict:
    groups = []
    for g in d.get("groups") or []:
        titles = []
        for bucket in ("added", "changed", "removed"):
            for it in (g.get(bucket) or [])[:6]:
                t = it.get("title") or it.get("summary") or ""
                if bucket == "changed" and it.get("changed"):
                    t += "（" + "；".join(f"{c.get('label')}:{c.get('old')}→{c.get('new')}" for c in it["changed"][:3]) + "）"
                if t:
                    titles.append(t)
        groups.append({"kind": g.get("kind"), "counts": g.get("counts"), "titles": titles[:10]})
    return {"totals": d.get("totals"), "has_changes": d.get("has_changes"), "groups": groups}


def _eval_ops(base_plan: DesignPlan, ops: list[dict]) -> tuple[DesignPlan, dict, dict, dict]:
    plan = copy.deepcopy(base_plan)
    stats = apply_ops(plan, ops)
    val = summarize_checks(validate_plan(plan))
    diff = diff_plans(base_plan, plan)
    return plan, stats, val, diff


def _fail_items(val: dict) -> list[str]:
    out = []
    for c in val.get("checks") or []:
        if c.get("status") == "fail":
            for d in (c.get("details") or [])[:6]:
                out.append(f"{c.get('title')}: {d}")
            if not c.get("details"):
                out.append(f"{c.get('title')}: {c.get('message')}")
    return out[:12]


def evaluate_ops(base_plan: DesignPlan, ops: list[dict], filenames: list[str]) -> dict:
    """预演用户已确认的 ops（不调用模型）：应用统计 + 计划校验 + 紧凑 Diff + 引用校验。"""
    ops = normalize_ops(ops, base_plan)
    plan, stats, val, diff = _eval_ops(base_plan, ops)
    warns = citation_warnings(ops, filenames)
    issues: list[str] = []
    for e in stats.get("errors") or []:
        issues.append(f"应用错误：{e}")
    issues.extend(_fail_items(val))
    issues.extend(warns)
    return {
        "ok": True, "ops": ops, "apply_stats": stats, "plan_validation": val,
        "diff": _diff_compact(diff), "citation_warnings": warns,
        "preflight_issues": issues[:20],
        "plan_summary": {
            "device_summaries": len(plan.devices), "rack_devices": len(plan.rack_devices),
            "rack_slots": len(plan.rack_slots), "ports": len(plan.ports),
            "links": len(plan.links), "materials": len(plan.materials),
        },
    }


def plan_changes(instruction: str, context: str, base_plan: DesignPlan, filenames: list[str],
                 model: Optional[str] = None, max_repair: int = 1,
                 temperature: float = 0.15, max_tokens: int = 9000,
                 chat_fn=None, history: Optional[list[dict]] = None,
                 extra_context: Optional[str] = None) -> dict[str, Any]:
    """把自然语言要求规划成 ChangeSet ops；模型只产出结构化建议，校验与落表由确定性代码负责。
    history: [{"role":"user"/"assistant","content": "..."}] 最近几轮对话；extra_context: 本轮 @ 引用文件的内容摘要。"""
    chat_fn = chat_fn or llm.chat
    t0 = time.time()
    instruction = (instruction or "").strip()
    if not instruction:
        return {"ok": False, "error": "instruction 不能为空"}

    extra = (extra_context or "").strip()
    user_msg = (
        f"{context}\n\n"
        + (f"{extra}\n\n" if extra else "")
        + f"【用户的新项目要求（自然语言 / 任务书）】\n{instruction}\n\n"
        "请基于以上上下文输出变更规划 JSON。"
    )
    messages: list[dict] = [{"role": "system", "content": PLANNER_SYSTEM}]
    for h in (history or [])[-10:]:
        role = h.get("role")
        content = str(h.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content[:3000]})
    messages.append({"role": "user", "content": user_msg})
    usage_total = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    elapsed_llm = 0.0
    repair_rounds = 0
    parse_error = None
    data = None
    last_raw = ""
    model_used = model or llm.llm_config().get("model")

    for attempt in range(max_repair + 1):
        res = chat_fn(messages, model=model, temperature=temperature, max_tokens=max_tokens)
        elapsed_llm += float(res.get("elapsed") or 0)
        if not res.get("ok"):
            return {"ok": False, "error": res.get("error") or "LLM 调用失败",
                    "model": res.get("model") or model_used, "elapsed": round(time.time() - t0, 2)}
        u = res.get("usage") or {}
        for k in usage_total:
            usage_total[k] += int(u.get(k) or 0)
        raw = res.get("content") or ""
        model_used = res.get("model") or model_used
        parsed = llm.extract_json_object(raw) or llm.extract_json_object(res.get("reasoning"))
        if parsed is None:
            parse_error = "模型输出不是合法 JSON： " + raw[:200]
            last_raw = raw
            if attempt < max_repair:
                repair_rounds += 1
                messages.append({"role": "assistant", "content": raw[:4000] or "（空）"})
                messages.append({"role": "user", "content":
                    "你上一次的输出无法解析为 JSON（" + parse_error + "）。请只输出一个严格合法的 JSON 对象，"
                    "包含 reply/assumptions/questions/ops 四个字段，不要输出任何其他文字或代码块标记。"})
                continue
            break
        data = _normalize_parsed(parsed)
        # 校验/落表预演
        plan, stats, val, diff = _eval_ops(base_plan, data["ops"])
        problems: list[str] = []
        problems.extend(stats.get("errors") or [])
        problems.extend(_fail_items(val))
        if problems and data["ops"] and attempt < max_repair:
            repair_rounds += 1
            messages.append({"role": "assistant", "content": raw[:6000]})
            messages.append({"role": "user", "content":
                "你上一次给出的 ops 应用后存在以下问题：\n- " + "\n- ".join(problems[:12]) +
                "\n请修正这些机位/端口/字段问题（不要丢失原本正确的操作），重新输出完整的严格 JSON 对象。"})
            continue
        break

    if data is None:
        return {"ok": False, "error": parse_error or "模型未返回可解析的 JSON",
                "model": model_used, "elapsed": round(time.time() - t0, 2),
                "usage": usage_total, "repair_rounds": repair_rounds, "raw_excerpt": last_raw[:500]}

    data["ops"] = normalize_ops(data["ops"], base_plan)
    plan, stats, val, diff = _eval_ops(base_plan, data["ops"])
    warns = citation_warnings(data["ops"], filenames)
    # 合并预演问题供前端展示
    preflight_issues: list[str] = []
    for e in stats.get("errors") or []:
        preflight_issues.append(f"应用错误：{e}")
    preflight_issues.extend(_fail_items(val))
    preflight_issues.extend(warns)
    return {
        "ok": True,
        "reply": data["reply"],
        "assumptions": data["assumptions"],
        "questions": data["questions"],
        "ops": data["ops"],
        "apply_stats": stats,
        "plan_validation": val,
        "diff": _diff_compact(diff),
        "citation_warnings": warns,
        "preflight_issues": preflight_issues[:20],
        "plan_summary": {
            "device_summaries": len(plan.devices), "rack_devices": len(plan.rack_devices),
            "rack_slots": len(plan.rack_slots), "ports": len(plan.ports),
            "links": len(plan.links), "materials": len(plan.materials),
        },
        "model": model_used,
        "usage": usage_total,
        "elapsed": round(time.time() - t0, 2),
        "llm_elapsed": round(elapsed_llm, 2),
        "repair_rounds": repair_rounds,
    }
