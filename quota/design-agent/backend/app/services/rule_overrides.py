# -*- coding: utf-8 -*-
"""用户特殊自然语言要求 → 覆盖项目里规则默认值（规则默认值 < 用户显式要求）。

流程：
  自然语言 → parse_overrides（LLM 优先，失败/未配置时退回确定性句式解析）
          → 人工确认落入 rule_overrides 表（项目级生效）
          → rulegen 每次先用规则内核生成默认值，再 apply_overrides 覆盖
          → 返回 overridden 清单（rule_value / user_value / 依据），可删除覆盖恢复规则值
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from .rule_engine import catalog_specs, normalize_rack

ALLOWED_OPS = {"override_link", "remove_link", "add_link", "override_port", "remove_port"}


def _device_names(plan) -> list[str]:
    names = [rd.device for rd in (getattr(plan, "rack_devices", []) or []) if rd.device]
    names += [d.name for d in (getattr(plan, "devices", []) or []) if d.name]
    seen = []
    for n in names:
        if n not in seen:
            seen.append(n)
    return seen


def _spec_catalog(template_path=None) -> tuple[list[str], dict[str, str]]:
    cat = catalog_specs(template_path)
    specs = []
    spec_to_type: dict[str, str] = {}
    for (typ, spec), _v in cat.items():
        if spec not in specs:
            specs.append(spec)
        spec_to_type.setdefault(spec, typ)
    return specs, spec_to_type


def _clean_op(op: dict) -> Optional[dict]:
    if not isinstance(op, dict):
        return None
    name = op.get("op")
    if name not in ALLOWED_OPS:
        return None
    out: dict[str, Any] = {"op": name}
    for k in ("match", "set"):
        if isinstance(op.get(k), dict):
            out[k] = {kk: vv for kk, vv in op[k].items() if vv not in (None, "")}
    for k in ("from_device", "to_device", "name", "spec", "qty", "local_device", "local_port",
              "peer_device", "peer_port", "module", "reason"):
        if op.get(k) not in (None, ""):
            out[k] = op[k]
    if name in ("override_link", "remove_link"):
        m = out.get("match") or {}
        if not (m.get("from_device") or m.get("to_device") or m.get("spec")):
            return None
    if name == "add_link":
        if not (out.get("from_device") and out.get("to_device") and (out.get("spec") or out.get("name"))):
            return None
    if name == "override_port":
        m = out.get("match") or {}
        if not (m.get("local_device") or m.get("peer_device")):
            return None
        if not (out.get("set") or {}).get("module") and not (out.get("set") or {}).get("peer_device") and not (out.get("set") or {}).get("local_port"):
            return None
    if name == "remove_port":
        m = out.get("match") or {}
        if not (m.get("local_device") and m.get("local_port")):
            return None
    return out


def _fallback_parse(text: str, devices: list[str], specs: list[str], spec_to_type: dict[str, str]) -> list[dict]:
    """确定性中文句式解析（LLM 不可用时的兜底，覆盖最常见几类特殊要求）。"""
    t = (text or "").strip()
    ops: list[dict] = []
    spec_alt = "|".join(re.escape(s) for s in sorted(specs, key=len, reverse=True)[:80])

    # 设备名匹配：优先完整设备名
    def find_dev(seg: str) -> str:
        seg = seg.strip()
        for d in sorted(devices, key=len, reverse=True):
            if d in seg:
                return d
        return seg

    # 1) 覆盖/删除链路：把 A 到 B 的链路 改为 <spec> / 删掉
    m = re.search(r"(?:把|将)?\s*([^，。；]|[,，])*?(?:到|至|->|→)\s*([^，。；]*?)\s*的?链路\s*(.*)", t)
    if m:
        left, right, tail = m.group(1), m.group(2), m.group(3)
        # 从 "把..." 里切 from：取最后一个「把/将」之后到「到/至」之前
        fm = re.search(r"(?:把|将)\s*(.+?)\s*(?:到|至|->|→)", t)
        from_seg = fm.group(1) if fm else left
        to_m = re.search(r"(?:到|至|->|→)\s*([^\s，。；]+)\s*(?:的?链路|的|$)", t)
        to_seg = to_m.group(1) if to_m else right
        from_dev, to_dev = find_dev(from_seg), find_dev(to_seg)
        if from_dev and to_dev:
            if re.search(r"(删除|去掉|删掉|去除|不要|不生成|取消)", tail):
                ops.append({"op": "remove_link", "match": {"from_device": from_dev, "to_device": to_dev},
                            "reason": text})
                return ops
            sm = re.search(rf"({spec_alt})", tail) or re.search(rf"({spec_alt})", t)
            qm = re.search(r"(\d+)\s*(?:条|根)", tail)
            if sm or qm:
                st: dict[str, Any] = {}
                if sm:
                    st["spec"] = sm.group(1)
                    if sm.group(1) in spec_to_type:
                        st["name"] = spec_to_type[sm.group(1)]
                if qm:
                    st["qty"] = int(qm.group(1))
                ops.append({"op": "override_link", "match": {"from_device": from_dev, "to_device": to_dev},
                            "set": st, "reason": text})
                return ops

    # 2) 新增链路：新增 A 到 B 的 <spec> 链路 N 条
    m = re.search(r"(?:新增|增加|添加|加)\s*(?:一条|1条)?\s*(.+?)\s*(?:到|至|->|→)\s*([^\s，。；]+)", t)
    if m and not ops:
        from_dev, to_dev = find_dev(m.group(1)), find_dev(m.group(2))
        sm = re.search(rf"({spec_alt})", t)
        qm = re.search(r"(\d+)\s*(?:条|根)", t)
        if from_dev and to_dev and sm:
            op = {"op": "add_link", "from_device": from_dev, "to_device": to_dev, "spec": sm.group(1),
                  "qty": int(qm.group(1)) if qm else 1, "reason": text}
            if sm.group(1) in spec_to_type:
                op["name"] = spec_to_type[sm.group(1)]
            ops.append(op)
            return ops

    # 3) 覆盖端口：把 <dev> 端口 <port> 的(光)模块改为 <module>
    m = re.search(r"(.+?)\s*(?:端口|口)?\s*([0-9A-Za-z/]+)\s*(?:的)?(?:光)?模块\s*(?:改为|改成|换成|改为|设为|使用)\s*([A-Za-z0-9\u4e00-\u9fa5]+)", t)
    if m and not ops:
        dev = find_dev(m.group(1).replace("把", "").replace("将", ""))
        port, module = m.group(2), m.group(3)
        if dev:
            ops.append({"op": "override_port",
                        "match": {"local_device": dev, "local_port": port},
                        "set": {"module": module}, "reason": text})
            return ops

    # 4) 删除端口
    m = re.search(r"(?:删除|去掉|删掉)\s*(.+?)\s*(?:端口|口)\s*([0-9A-Za-z/]+)", t)
    if m and not ops:
        dev = find_dev(m.group(1))
        if dev:
            ops.append({"op": "remove_port", "match": {"local_device": dev, "local_port": m.group(2)},
                        "reason": text})
            return ops
    return ops


def _llm_parse(text: str, devices: list[str], specs: list[str], plan) -> Optional[dict]:
    """LLM 解析自然语言 → JSON ops（模型只做语义理解，不产出端口分配/数量计算）。"""
    try:
        from .llm import chat_json, llm_info
        if not llm_info().get("available"):
            return None
        sys_prompt = (
            "你是通信工程设计规则覆盖解析器。用户提出「特殊自然语言要求」，需要覆盖系统按规则生成的默认值。"
            "只输出 JSON：{\"ops\":[...],\"reply\":\"一句中文说明\"}。可用 op：\n"
            "override_link: {\"op\":\"override_link\",\"match\":{\"from_device\":\"设备A\",\"to_device\":\"设备B\"},\"set\":{\"spec\":\"线缆规格\",\"qty\":2},\"reason\":\"用户原文\"}\n"
            "remove_link: {\"op\":\"remove_link\",\"match\":{\"from_device\":\"设备A\",\"to_device\":\"设备B\"}}\n"
            "add_link: {\"op\":\"add_link\",\"from_device\":\"设备A\",\"to_device\":\"设备B\",\"spec\":\"规格\",\"name\":\"线缆名称\",\"qty\":1}\n"
            "override_port: {\"op\":\"override_port\",\"match\":{\"local_device\":\"设备A\",\"local_port\":\"0/0/3\"},\"set\":{\"module\":\"10GE单模\"}}\n"
            "remove_port: {\"op\":\"remove_port\",\"match\":{\"local_device\":\"设备A\",\"local_port\":\"0/0/3\"}}\n"
            "约束：设备名必须从给定设备列表中选择；线缆规格尽量从给定规格目录选择；不确定就不输出该 op；不要编造端口号或数量。"
        )
        user = (f"项目设备列表：{json.dumps(devices[:120], ensure_ascii=False)}\n"
                f"线缆规格目录（可用 spec/name）：{json.dumps(specs[:80], ensure_ascii=False)}\n"
                f"用户特殊要求：{text}")
        res = chat_json(sys_prompt, user, temperature=0.1)
        if not res.get("ok"):
            return None
        data = res.get("data") or {}
        ops = [_clean_op(o) for o in (data.get("ops") or [])]
        ops = [o for o in ops if o]
        return {"ops": ops, "reply": str(data.get("reply") or ""), "engine": "llm"}
    except Exception:
        return None


def parse_overrides(text: str, plan, template_path=None, use_llm: bool = True) -> dict:
    """自然语言 → 覆盖 ops（未确认前不生效、不落库）。"""
    devices = _device_names(plan)
    specs, spec_to_type = _spec_catalog(template_path)
    out = None
    if use_llm:
        out = _llm_parse(text, devices, specs, plan)
    if not out or not out.get("ops"):
        ops = _fallback_parse(text, devices, specs, spec_to_type)
        out = {"ops": ops, "reply": ("已解析为 %d 条覆盖" % len(ops)) if ops else "未识别到可覆盖的规则项，请写明设备名/端口/线缆规格", "engine": "rules"}
    out["raw_text"] = text
    # 规格校验（目录里没有的规格 → 提醒，不阻止，落表校验会报未收录）
    cat = set(specs)
    warns = []
    for o in out["ops"]:
        sp = (o.get("set") or {}).get("spec") if isinstance(o.get("set"), dict) else o.get("spec")
        if sp and sp not in cat:
            warns.append(f"规格「{sp}」不在耗材表规格目录中，布线可写入但耗材 SUMIFS 不会计入")
    out["warnings"] = warns
    return out


def _match_dev(dev: str, pat: str) -> bool:
    if not pat:
        return True
    return pat == dev or pat in dev or dev in pat


def _match_link(l: dict, m: dict) -> bool:
    """链路匹配：支持 A→B 与 B→A 双向（用户口述方向可能与规则生成方向相反）。"""
    f, t = l.get("from_device", ""), l.get("to_device", "")
    mf, mt = m.get("from_device"), m.get("to_device")
    if mf and mt:
        return (_match_dev(f, mf) and _match_dev(t, mt)) or (_match_dev(f, mt) and _match_dev(t, mf))
    if mf:
        return _match_dev(f, mf) or _match_dev(t, mf)
    if mt:
        return _match_dev(f, mt) or _match_dev(t, mt)
    return True


def apply_overrides(conv: dict, overrides: list[dict], plan=None) -> dict:
    """把已确认的覆盖 ops 应用到规则生成的 conv（ops 列表），返回 overridden 记录。

    规则默认值由规则内核算出；用户显式要求优先，冲突时记录被覆盖的规则值以便回退。
    """
    ops = conv.get("ops", [])
    applied: list[dict] = []
    port_ops = [o for o in ops if o.get("op") == "add_port"]
    link_ops = [o for o in ops if o.get("op") == "add_link"]
    port_rows = [r for o in port_ops for r in o.get("ports", [])]
    links = [l for o in link_ops for l in o.get("links", [])]
    _, spec_to_type = _spec_catalog()

    for ov in overrides or []:
        op = ov.get("op")
        reason = ov.get("reason") or ov.get("raw_text") or "用户特殊要求"
        if op == "override_link":
            m = ov.get("match") or {}
            st = ov.get("set") or {}
            for l in links:
                if _match_link(l, m):
                    before = {"spec": l.get("spec"), "name": l.get("name"), "qty": l.get("qty")}
                    if st.get("spec"):
                        l["spec"] = st["spec"]
                        if st["spec"] in spec_to_type:
                            l["name"] = spec_to_type[st["spec"]]
                    if st.get("name"):
                        l["name"] = st["name"]
                    if st.get("qty"):
                        l["qty"] = int(st["qty"])
                    l["remark"] = f"【规则生成·用户覆盖】{reason}"
                    applied.append({"op": op, "target": f"{l['from_device']}→{l['to_device']}",
                                    "rule_value": before, "user_value": {"spec": l["spec"], "name": l["name"], "qty": l["qty"]},
                                    "reason": reason})
        elif op == "remove_link":
            m = ov.get("match") or {}
            keep = []
            for l in links:
                if _match_link(l, m):
                    applied.append({"op": op, "target": f"{l['from_device']}→{l['to_device']}",
                                    "rule_value": {"spec": l.get("spec"), "qty": l.get("qty")}, "user_value": None, "reason": reason})
                else:
                    keep.append(l)
            links[:] = keep
        elif op == "add_link":
            if not (ov.get("from_device") and ov.get("to_device")):
                continue
            spec = ov.get("spec") or ""
            def _rack_of(dev: str) -> str:
                for rd in (getattr(plan, "rack_devices", []) or []):
                    if rd.device == dev or dev in (rd.device or "") or (rd.device or "") in dev:
                        return normalize_rack(rd.rack)
                return ""
            new = {"name": ov.get("name") or spec_to_type.get(spec, "网线"), "spec": spec,
                   "qty": int(ov.get("qty") or 1), "from_device": ov["from_device"], "to_device": ov["to_device"],
                   "from_rack": _rack_of(ov["from_device"]), "to_rack": _rack_of(ov["to_device"]),
                   "remark": f"【用户要求新增】{reason}", "status": "新增"}
            links.append(new)
            applied.append({"op": op, "target": f"{new['from_device']}→{new['to_device']}",
                            "rule_value": None, "user_value": {"spec": spec, "qty": new["qty"]}, "reason": reason})
        elif op == "override_port":
            m = ov.get("match") or {}
            st = ov.get("set") or {}
            for r in port_rows:
                if not _match_dev(r.get("local_device", ""), m.get("local_device")):
                    continue
                if m.get("local_port") and str(r.get("local_port", "")).lower() != str(m["local_port"]).lower():
                    continue
                if m.get("peer_device") and not _match_dev(r.get("peer_device", ""), m["peer_device"]):
                    continue
                before = {"module": r.get("module"), "peer_device": r.get("peer_device"),
                          "peer_port": r.get("peer_port"), "local_port": r.get("local_port")}
                for k in ("module", "peer_device", "peer_port", "local_port"):
                    if st.get(k):
                        r[k] = st[k]
                r["remark"] = f"【规则生成·用户覆盖】{reason}"
                applied.append({"op": op, "target": f"{r.get('local_device')} {r.get('local_port')}",
                                "rule_value": before,
                                "user_value": {"module": r.get("module"), "peer_device": r.get("peer_device"),
                                               "peer_port": r.get("peer_port"), "local_port": r.get("local_port")},
                                "reason": reason})
        elif op == "remove_port":
            m = ov.get("match") or {}
            rem = [r for r in port_rows
                   if _match_dev(r.get("local_device", ""), m.get("local_device"))
                   and str(r.get("local_port", "")).lower() == str(m.get("local_port", "")).lower()]
            for r in rem:
                applied.append({"op": op, "target": f"{r.get('local_device')} {r.get('local_port')}",
                                "rule_value": {"module": r.get("module"), "peer_device": r.get("peer_device")},
                                "user_value": None, "reason": reason})
                port_rows.remove(r)
    # 回写 ops 结构
    if port_ops:
        port_ops[0]["ports"] = port_rows
        ops[:] = [o for o in ops if o.get("op") != "add_port" or o is port_ops[0]]
        # 按端口表重算统计
        by_sheet: dict[str, int] = {}
        for r in port_rows:
            sh = r.get("port_sheet") or ""
            by_sheet[sh] = by_sheet.get(sh, 0) + 1
        conv["ports_by_sheet"] = {k: v for k, v in by_sheet.items() if v}
    if link_ops:
        link_ops[0]["links"] = links
        ops[:] = [o for o in ops if o.get("op") != "add_link" or o is link_ops[0]]
    elif links:
        ops.append({"op": "add_link", "citations": ["用户特殊要求"], "links": links})
    conv["overrides_applied"] = applied
    conv["ops"] = ops
    return conv
