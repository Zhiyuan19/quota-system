# -*- coding: utf-8 -*-
"""通用结构化事实抽取的集成入口 + 基线兜底计划。

* ``generic_extract_facts(path, ext)``：对任意支持格式做内容驱动的结构化表抽取
  （与文件名 / sheet 名无关），返回 ``(tables_summary, facts)``。
* ``merge_facts(*groups)``：多来源事实去重合并（同 category+name+value 保留高置信度）。
* ``plan_from_all_facts(facts, project_name, source_refs)``：无标准设计图纸时，
  用全项目结构化事实（device/device_spec/rack_device/rack_slot/inband_port/cable/material）
  构建基线 ``DesignPlan`` 的兜底口径，与 ``plan_from_facts`` 共用同一套字段约定。
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Iterable, Optional

from .design_plan import DesignPlan, plan_from_facts
from .facts import FactDraft
from .table_extract import extract_generic_tables


def generic_extract_facts(path: Path | str, ext: str) -> tuple[list[dict], list[FactDraft]]:
    """对任意文件做通用结构化表抽取：返回 (tables 摘要 list[dict], facts list[FactDraft])。"""
    tables, facts = extract_generic_tables(Path(path), (ext or "").lower())
    summary = [
        {
            "source": t.source, "title": (t.title or "")[:80], "rows": len(t.rows),
            "header": [str(h)[:40] for h in (t.header or [])[:12]],
        }
        for t in tables
    ]
    return summary, facts


def merge_facts(*groups: Iterable[FactDraft]) -> list[FactDraft]:
    """合并多组事实并去重：同 (category, name, value) 保留置信度更高者，保持首次出现顺序。"""
    seen: dict[tuple[str, str, str], FactDraft] = {}
    out: list[FactDraft] = []
    for group in groups:
        for f in group or []:
            key = (f.category, f.name, f.value)
            if key in seen:
                if f.confidence > seen[key].confidence:
                    seen[key].confidence = f.confidence
                continue
            seen[key] = f
            out.append(f)
    return out


def dedup_fact_dicts(facts: Iterable[dict]) -> list[dict]:
    """对 dict 形式的事实（DB 行）按 (category, name, value) 去重。"""
    seen: set[tuple[str, str, str]] = set()
    out: list[dict] = []
    for f in facts or []:
        key = (f.get("category") or "", f.get("name") or "", f.get("value") or "")
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
    return out


# 基线兜底会用到的结构化事实类别（与 extract_drawing_facts / table_extract 同构）
BASELINE_CATEGORIES = (
    "device", "device_spec", "rack_device", "rack_slot",
    "inband_port", "cable", "material",
)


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


def _norm_rack(r) -> str:
    return (r or "").strip()


# 旧版/外部事实里混入的物料型 device_spec（硬盘/网卡/内存/光模块/线缆/许可）不应当成整机设备。
# 只依赖单位、产品名主体（去掉括号内参数）与通用型号特征，不针对具体厂商 SKU：
# 例如「C36E(AC/240VDC, 4U 36盘位, 32G内存…)」去括号后只剩 C36E，不会被「内存」误判成组件。
_SPEC_COMPONENT_DESC_RE = re.compile(
    r"(硬盘|磁盘|SSD|HDD|NVMe|内存|DDR|网卡|接口卡|扩展卡|板卡|光模块|光跳线|跳线|尾纤|电缆|线缆"
    r"|电源模块|风扇|双口卡|单口卡|模块$)")
_SPEC_LICENSE_RE = re.compile(r"(软件|license|授权|许可)", re.I)
_SPEC_LICENSE_MODEL_RE = re.compile(r"(?i)(^|[^a-z])lic([^a-z]|$)")


def _spec_desc_base(desc: str) -> str:
    """产品名主体：去掉括号内的规格参数（尺寸/容量/内存数等），避免整机描述被物料关键词误伤。"""
    return re.sub(r"\([^)]*\)|（[^）]*）", " ", desc or "").strip()


def _spec_is_whole_device(v: dict) -> bool:
    unit = str(v.get("单位") or "").strip()
    if unit in ("块", "条", "个", "根", "片", "只", "对"):
        return False
    model = str(v.get("型号") or "")
    desc = str(v.get("配置要求") or v.get("产品描述") or "")
    return not _spec_is_misc_text(model, desc)


def _spec_is_misc_text(model: str, desc: str) -> bool:
    # 只判产品描述本体：BOM 解析会把组件汇总追加成「；单台配置：…硬盘×27、光模块×4」，
    # 整机带上这段不能被「硬盘/光模块」误判成物料
    head = (desc or "").split("；单台配置")[0]
    base = _spec_desc_base(head)
    if _SPEC_LICENSE_RE.search(base) or _SPEC_LICENSE_MODEL_RE.search(model or ""):
        return True
    if _SPEC_COMPONENT_DESC_RE.search(base):
        return True
    return False


def _default_height_u(name: str, model: str) -> int:
    t = f"{name or ''} {model or ''}"
    if re.search(r"(交换机|switch|路由|防火墙)", t, re.I):
        return 1
    return 2


def _guess_category(name: str, model: str = "", desc: str = "") -> str:
    txt = f"{name or ''} {model or ''}"
    if re.search(r"(交换机|路由|防火墙|网关|switch|router)", txt, re.I):
        return "网络设备"
    if re.search(r"(服务器|存储|节点|主机|server|storage)", f"{txt} {desc or ''}", re.I):
        return "服务器"
    return "网络设备"


def _spec_matches_rack(spec_model: str, spec_desc: str, rd_model: str) -> bool:
    """配置清单里的整机型号/描述能否对上机柜设备型号（如 C36E 出现在 C36E(...) 描述里）。"""
    rm = (rd_model or "").strip().lower()
    if not rm:
        return False
    sm = (spec_model or "").strip().lower()
    if sm and sm == rm:
        return True
    desc = (spec_desc or "").lower()
    if re.search(r"(^|[^a-z0-9_\-.])" + re.escape(rm) + r"([^a-z0-9_\-.]|$)", desc):
        return True
    return False


def _s(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _dev_num(name: str) -> str:
    m = re.search(r"-(\d+)$", (name or "").strip())
    return m.group(1) if m else ""


def _model_token(model: str) -> str:
    parts = re.split(r"[-/ ]", (model or "").strip())
    return (parts[0] if parts else "").lower()


def _same_device_family(name_a: str, model_a: str, name_b: str, model_b: str) -> bool:
    """判断两条设备记录是否同一台（安装表名 vs 立面图名，如 存储型机架服务器-6 vs 存储节点-6）。"""
    a, b = (name_a or "").strip(), (name_b or "").strip()
    if not a or not b:
        return False
    if a == b:
        return True
    na, nb = _dev_num(a), _dev_num(b)
    if not na or na != nb:
        return False
    ma, mb = (model_a or "").strip().lower(), (model_b or "").strip().lower()
    if ma and mb and (ma == mb or _model_token(ma) == _model_token(mb)):
        return True
    ka = re.sub(r"-\d+$", "", a)
    kb = re.sub(r"-\d+$", "", b)
    return bool(ka and kb and (ka in kb or kb in ka))


def _clean_cable_spec(spec: str) -> str:
    s = str(spec or "").strip()
    s = re.sub(r"^.*?(?:布缆表|布线表|光缆表)\s*", "", s)
    s = re.sub(r"\s*([×xX\-])\s*", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


_CABLE_FIBER_SPECS = {
    ("多模", "LC-LC"): "LC-LC,OM4,2芯,天蓝色",
    ("多模", "LC-FC"): "LC-FC,2芯,黄色",
    ("多模", "LC-SC"): "LC-SC,2芯,黄色",
    ("单模", "LC-LC"): "LC-LC,2芯,黄色",
    ("单模", "LC-FC"): "LC-FC,2芯,黄色",
    ("单模", "LC-SC"): "LC-SC,2芯,黄色",
}


def _norm_cable_catalog(v: dict) -> Optional[dict]:
    """把布缆表线缆归一成标准图纸「耗材表」目录里的 类型/规格/长度；目录外的返回 None。

    耗材表 SUMIFS 按 布线表!B(线缆名称=类型) + 布线表!C(规格) + 布线表!E(距离) 统计数量，
    因此必须落到目录词表上：多模光纤/单模光纤/管理网线 + 目录规格文本 + 5/10/…/55m。
    """
    name = _s(v.get("线缆名称"))
    spec = _s(v.get("规格"))
    remark = _s(v.get("备注"))
    text = f"{name} {spec} {remark}"
    length = v.get("距离m") if isinstance(v.get("距离m"), (int, float)) else None
    if length is None:
        m = re.search(r"\*\s*(\d+(?:\.\d+)?)", spec)
        if m:
            length = float(m.group(1))
    if length is None and re.fullmatch(r"\d+(?:\.\d+)?", spec):
        length = float(spec)
    try:
        length = int(math.ceil(float(length or 0) / 5.0) * 5) if length else 5
    except Exception:
        length = 5
    length = max(5, min(55, length))
    if any(k in text for k in ("光纤", "尾纤", "多模", "单模")):
        single = "单模" in text and "多模" not in text
        conn = "LC-LC"
        flat = text.replace(" ", "")
        for c in ("LC-FC", "LC-SC", "LC-LC"):
            if c in flat:
                conn = c
                break
        typ = "单模光纤" if single else "多模光纤"
        sp = _CABLE_FIBER_SPECS.get(("单模" if single else "多模", conn),
                                    "LC-LC,2芯,黄色" if single else "LC-LC,OM4,2芯,天蓝色")
        if not single and "OM3" in text:
            sp = sp.replace("OM4", "OM3")
        return {"type": typ, "spec": sp, "length": length}
    if any(k in text for k in ("网线", "五类", "六类", "双绞")):
        sp = "六类网线，灰色（全反线）" if "全反" in text else "六类网线，灰色"
        return {"type": "管理网线", "spec": sp, "length": length}
    return None


def _resolve_link_device(raw: str, plan: DesignPlan) -> Optional[str]:
    """布线表里的设备写法（CE6855-1 / C36E--存储节点-6 / CE5855-2 1/0/17 …）→ 引用表里的设备名。"""
    s = _s(raw)
    if not s:
        return None
    names = [rd.device for rd in plan.rack_devices]
    if s in names:
        return s
    token = s.split()[0] if s.split() else s
    token = re.sub(r"[（(].*$", "", token).strip()
    if token in names:
        return token
    m = re.search(r"-(\d+)$", token)
    if not m:
        return None
    n = m.group(1)
    cands = [rd for rd in plan.rack_devices if re.search(rf"-{n}$", rd.device)]
    if not cands:
        return None
    if len(cands) == 1:
        return cands[0].device
    low = s.lower()
    scored: list[tuple[int, str]] = []
    for rd in cands:
        md = (rd.model or "").lower()
        score = 0
        if md and md in low:
            score += 5
        tok = _model_token(md)
        if tok and tok in low:
            score += 3
        if rd.device and rd.device in s:
            score += 5
        scored.append((score, rd.device))
    scored.sort(key=lambda x: -x[0])
    if scored and scored[0][0] > 0 and (len(scored) == 1 or scored[0][0] > scored[1][0]):
        return scored[0][1]
    return None


def _synth_rack_slots(plan: DesignPlan, racks: Optional[list[str]] = None) -> None:
    """源文件没有 U 位数据时，按机柜内设备安装顺序与机框高度（4U/2U/1U）从 1U 起自下而上排布推算机位。

    注意口径：``start_u`` 是设备占用的最高 U（顶 U），高度 h 向下延伸到 start_u-h+1。
    """
    from .design_plan import RackSlot
    for rack in (racks if racks is not None else plan.rack_order):
        low_u = 1  # 当前最低可用 U（下一台设备的底 U）
        for rd in [x for x in plan.rack_devices if _norm_rack(x.rack) == rack]:
            h = int(rd.height_u or _default_height_u(rd.device, rd.model))
            h = max(1, min(h, 47))
            if low_u + h - 1 > 47:
                break
            plan.rack_slots.append(RackSlot(
                rack=rack, device=rd.device, start_u=low_u + h - 1, height_u=h,
                status=rd.status or "沿用", remark="机位按设备安装顺序推算（源文件未提供U位）",
            ))
            low_u += h


def plan_from_all_facts(facts: list[dict], project_name: str,
                        source_refs: Optional[list[str]] = None) -> DesignPlan:
    """用全项目结构化事实构建基线计划（无 drawing_mode 文件时的兜底）。

    - 优先 ``device``（旧标准图纸口径），没有时才用 ``device_spec``（通用清单口径）；
      ``device_spec`` 只收整机设备（组件已折进「配置要求」，License/安装材料不进设备清单）。
    - ``rack_device``：剔除机柜本体行（综合机柜…架），只保留设备；组件信息在备注里。
    - ``rack_slot``：没有机位事实时按机柜设备顺序 + 机框高度推算，保证机柜正视图有内容。
    - 设备汇总 = 机柜设备（逐台）+ 未被机柜设备吸收的配置清单整机（按型号/描述匹配且数量一致才合并）。
    - ``inband_port`` 按 (本端设备, 端口) 去重。
    - ``cable`` 归一：自/至 若只有机架号而缺设备，用机架号回填设备避免空值。
    - ``material`` 只保留数量 > 0 且类型/规格非空的。
    """
    device_facts = [f for f in facts if (f.get("category") or "") == "device"]
    spec_facts = [f for f in facts if (f.get("category") or "") == "device_spec"]
    # device / device_spec 归并：device 优先，device_spec 仅补不同 (设备名, 型号)
    merged: list[dict] = []
    seen: dict[tuple[str, str], int] = {}  # (名, 型号) → merged 下标
    for f in device_facts:
        v = _json_val(f.get("value"))
        nm = str(v.get("设备名称") or f.get("name") or "").strip()
        md = str(v.get("型号") or "").strip()
        if not nm and not md:
            continue
        if (nm, md) in seen:
            continue
        seen[(nm, md)] = len(merged)
        merged.append(f)
    for f in spec_facts:
        v = _json_val(f.get("value"))
        nm = str(v.get("设备名称") or f.get("name") or "").strip()
        md = str(v.get("型号") or "").strip()
        if not nm and not md:
            continue
        if not _spec_is_whole_device(v):
            continue  # 物料/组件/耗材不当作整机设备
        key = (nm, md)
        if key in seen:
            idx = seen[key]
            prev = merged[idx]
            # 同 (名, 型) 重复行：仅当原项也来自 device_spec 时把数量相加
            if (prev.get("category") or "") == "device_spec":
                pv = dict(_json_val(prev.get("value")))
                try:
                    q_prev = float(pv.get("总数量") or pv.get("数量") or 0)
                    q_new = float(v.get("总数量") or v.get("数量") or 0)
                except Exception:
                    q_prev = q_new = 0.0
                if q_new > 0:
                    total = q_prev + q_new
                    pv["总数量"] = int(total) if float(total).is_integer() else total
                    new_prev = dict(prev)
                    new_prev["value"] = json.dumps(pv, ensure_ascii=False)
                    merged[idx] = new_prev
            continue
        seen[key] = len(merged)
        merged.append(f)

    plan = DesignPlan(project_name=project_name or "", source_refs=list(source_refs or []))
    from .design_plan import RackDevice, RackSlot, PortRow, LinkRow, MaterialRow, _u, _int

    # 1) 机柜设备（rack_device）：先建机柜设备，设备汇总要复用它们
    seen_rd: set[tuple[str, str]] = set()
    for f in facts:
        if (f.get("category") or "") != "rack_device":
            continue
        v = _json_val(f.get("value"))
        if str(v.get("来源") or "") == "设备面板图":
            continue  # 立面图设备在下面单独合并/追加
        rack = str(v.get("机柜编号") or v.get("rack") or "").strip()
        dev = str(v.get("设备") or v.get("设备名称") or "").strip()
        if not dev:
            continue
        model = str(v.get("厂家型号") or v.get("型号") or "").strip()
        unit = str(v.get("单位") or "台").strip() or "台"
        # 机柜本体（综合机柜 2000×600×1200 架）不是设备，不能进功耗表/引用表
        if unit == "架" or dev.endswith("机柜"):
            plan.ensure_rack(rack)
            continue
        key = (rack, dev)
        if key in seen_rd:
            for rd in plan.rack_devices:
                if rd.rack == rack and rd.device == dev:
                    if model and not rd.model:
                        rd.model = model
                    if not rd.remark and v.get("备注"):
                        rd.remark = str(v.get("备注"))
                    break
            continue
        seen_rd.add(key)
        try:
            qty = int(float(v.get("数量") or 1))
        except Exception:
            qty = 1
        comps = v.get("组件") if isinstance(v.get("组件"), list) else []
        remark = str(v.get("备注") or "")
        if comps and "含" not in remark:
            remark = (remark + "；" if remark else "") + "含" + "、".join(
                f"{c.get('名称', '')}{c.get('数量', '')}{c.get('单位', '')}" for c in comps if isinstance(c, dict))
        plan.rack_devices.append(RackDevice(
            rack=rack, device=dev, model=model,
            qty=max(qty, 1), unit=unit,
            height_u=_u(v.get("单台高度") or v.get("高度U")),
            status="新增", remark=remark[:300],
        ))
        plan.ensure_rack(rack)

    # 1.1) 机柜立面图（设备面板图）设备：真实 U 位所在；与安装表同机柜同设备合并（安装表名称优先），
    #      其余按「原有设备 / 相关设备」保留，供功耗表/引用表/机柜正视图按真实立面渲染
    name_alias: dict[tuple[str, str], str] = {}
    install_devices = list(plan.rack_devices)  # 只与「安装表设备」对齐，避免立面图里的原有设备互相误并
    new_tokens = {_model_token(rd.model) for rd in plan.rack_devices if _model_token(rd.model)}
    for f in facts:
        if (f.get("category") or "") != "rack_device":
            continue
        v = _json_val(f.get("value"))
        if str(v.get("来源") or "") != "设备面板图":
            continue
        rack = str(v.get("机柜编号") or "").strip()
        dev = str(v.get("设备") or "").strip()
        model = str(v.get("厂家型号") or "").strip()
        if not rack or not dev:
            continue
        plan.ensure_rack(rack)
        merged_name = None
        for rd in install_devices:
            if _norm_rack(rd.rack) == rack and _same_device_family(dev, model, rd.device, rd.model):
                merged_name = rd.device
                if model and not rd.model:
                    rd.model = model
                break
        if merged_name:
            name_alias[(rack, dev)] = merged_name
            continue
        tok = _model_token(model)
        is_related = bool(tok and tok in new_tokens)
        try:
            qty = int(float(v.get("数量") or 1))
        except Exception:
            qty = 1
        plan.rack_devices.append(RackDevice(
            rack=rack, device=dev, model=model, qty=max(qty, 1), unit=str(v.get("单位") or "台"),
            height_u=_u(v.get("单台高度") or v.get("高度U")),
            status="相关" if is_related else "原有",
            remark="相关设备" if is_related else "原有设备",
        ))

    # 2) 配置清单整机（device_spec）与机柜设备对齐：同型号/描述命中且数量一致 → 合并为同一台设备，
    #    配置要求补到机柜设备上；对不上的（如只列在 LLD 里的交换机）作为独立设备保留。
    specs: list[tuple[dict, dict, str, str, str]] = []
    for f in merged:
        v = _json_val(f.get("value"))
        name = str(v.get("设备名称") or f.get("name") or "").strip()
        model = str(v.get("型号") or v.get("产品型号") or "").strip()
        vendor = str(v.get("厂家") or v.get("厂商") or "").strip()
        specs.append((f, v, name, model, vendor))
    consumed: set[int] = set()
    for si, (sf, sv, sname, smodel, svendor) in enumerate(specs):
        if not sname and not smodel:
            continue
        sconfig = str(sv.get("配置要求") or sv.get("产品描述") or "").strip()
        stry = float(sv.get("总数量") or sv.get("数量") or 0) if str(sv.get("总数量") or sv.get("数量") or "").replace(".", "", 1).isdigit() else 0.0
        matches = [rd for rd in plan.rack_devices
                   if rd.status not in ("原有", "相关") and _spec_matches_rack(smodel, sconfig, rd.model)]
        sheight = _u(sv.get("高度U") or sv.get("设备大小"))
        # 命中且数量一致：视为同一批设备（覆盖清单与安装表描述的是同一批机器）
        if matches and stry and int(stry) == len(matches):
            for rd in matches:
                if sconfig and not rd.config:
                    rd.config = sconfig
                if svendor and not rd.vendor:
                    rd.vendor = svendor
                if sheight and not rd.height_u:
                    rd.height_u = sheight
            consumed.add(si)
            continue
        # 型号家族一致但数量不一致（如 LLD 列 2 台交换机、安装表列 4 台）：不合并，
        # 但把描述里的机框高度/厂家作为提示补到对应机柜设备
        for rd in matches:
            if sheight and not rd.height_u:
                rd.height_u = sheight
            if svendor and not rd.vendor:
                rd.vendor = svendor

    # 同型号家族的描述提示：型号对得上但数量不一致的清单整机（如 LLD 列 2 台、安装表列 4 台），
    # 只借它的「产品描述」本体补到机柜设备的配置要求，不搬它的单台组件配置
    for rd in plan.rack_devices:
        if rd.config:
            continue
        for sf, sv, sname, smodel, svendor in specs:
            sdesc = str(sv.get("配置要求") or sv.get("产品描述") or "")
            base = sdesc.split("；单台配置")[0].strip()
            if base and _spec_matches_rack(smodel, base, rd.model):
                rd.config = base[:800]
                break

    # 机框高度兜底：清单/描述都没给 U 数的按设备类型取默认（交换机 1U、服务器 2U）
    for rd in plan.rack_devices:
        if not rd.height_u:
            rd.height_u = _default_height_u(rd.device, rd.model)

    # 3) 机位（rack_slot 事实），没有时按机柜设备顺序推算
    for f in facts:
        if (f.get("category") or "") != "rack_slot":
            continue
        v = _json_val(f.get("value"))
        rack = str(v.get("rack") or v.get("机柜编号") or "").strip()
        dev = str(v.get("device") or v.get("设备") or "").strip()
        if not rack or not dev:
            continue
        dev = name_alias.get((rack, dev), dev)
        try:
            start_u = int(v.get("start_u")) if v.get("start_u") not in (None, "") else None
        except Exception:
            start_u = None
        h = _int(v.get("height_u"), 1)
        status = "沿用"
        for rd in plan.rack_devices:
            if _norm_rack(rd.rack) == rack and rd.device == dev:
                status = rd.status or status
                if h <= 1 and rd.height_u:
                    h = int(rd.height_u)
                break
        plan.rack_slots.append(RackSlot(
            rack=rack, device=dev, start_u=start_u, height_u=h, status=status,
        ))
        plan.ensure_rack(rack)

    # 没有立面图机位的机柜才退回「按安装顺序推算」，有真实 U 位的不动
    racks_with_slots = {_norm_rack(x.rack) for x in plan.rack_slots}
    missing_racks = [r for r in plan.rack_order
                     if r not in racks_with_slots and any(_norm_rack(x.rack) == r for x in plan.rack_devices)]
    if missing_racks:
        _synth_rack_slots(plan, missing_racks)
        plan.change_log.append({
            "date": __import__("datetime").datetime.now().strftime("%Y%m%d"),
            "summary": (f"机柜正视图机位：{','.join(missing_racks)} 源文件未提供 U 位，"
                        f"按设备安装顺序与机框高度（1/2/4U）从 1U 起推算排布"),
        })

    # 只有机位没有机柜设备时，用机位补出机柜设备行
    if not plan.rack_devices and plan.rack_slots:
        for s in plan.rack_slots:
            plan.rack_devices.append(RackDevice(
                rack=s.rack, device=s.device, model="", qty=1, height_u=s.height_u, status=s.status,
            ))

    # 4) 设备汇总：本期新增/改配的机柜设备（逐台）+ 未被吸收的清单整机；
    #    立面图里的原有设备 / 相关设备只进功耗表·引用表·正视图，不进设备清单
    #    规则内核输入表（运行demo / 完整设计表）：设备清单按「设备类型」列示（型号/厂家/数量/配置），
    #    不把逐台实例重复塞进设备清单
    _type_level = any(
        (f.get("category") or "") == "rulepack_meta"
        and str(_json_val(f.get("value")).get("device_listing") or "") == "type_level"
        for f in facts
    )
    if _type_level:
        seen_tl: set[str] = set()
        for f in device_facts:
            v = _json_val(f.get("value"))
            name = str(v.get("设备名称") or f.get("name") or "").strip()
            if not name or name in seen_tl:
                continue
            seen_tl.add(name)
            plan.devices.append(_device_summary(name, v, f))
    else:
        for rd in plan.rack_devices:
            if rd.status in ("原有", "相关") or "原有设备" in (rd.remark or "") or "相关设备" in (rd.remark or ""):
                continue
            plan.devices.append(_device_from_rack(rd))
        seen_dev = {(d.name, d.model) for d in plan.devices}
        for si, (sf, sv, sname, smodel, svendor) in enumerate(specs):
            if si in consumed:
                continue
            name = sname or smodel
            if not name:
                continue
            if (name, smodel) in seen_dev:
                continue
            seen_dev.add((name, smodel))
            plan.devices.append(_device_summary(name, sv, sf))
    # 设备清单分组顺序：服务器在前、网络设备在后（与标准图纸口径一致）
    _rank = {"服务器": 0, "网络设备": 1}
    plan.devices.sort(key=lambda d: _rank.get(d.category, 2))

    # 5) 端口（去重：同本端设备 + 端口只保留第一条）
    seen_ports: set[tuple[str, str]] = set()
    for f in facts:
        if (f.get("category") or "") != "inband_port":
            continue
        v = _json_val(f.get("value"))
        local = str(v.get("local_device") or "").strip()
        port = str(v.get("local_port") or "").strip()
        if not local or not port:
            continue
        key = (local, port.lower())
        if key in seen_ports:
            continue
        seen_ports.add(key)
        plan.ports.append(PortRow(
            local_device=local, local_port=port,
            peer_rack=str(v.get("peer_rack") or ""), peer_device=str(v.get("peer_device") or ""),
            peer_port=str(v.get("peer_port") or ""), module=str(v.get("module") or ""),
            plane=str(v.get("plane") or ""), vlan=str(v.get("vlan") or ""),
            remark=str(v.get("remark") or ""), status="沿用",
        ))
        # 端口表里出现的对端机架（如 72 芯 ODF 所在的 01-02）也纳入机柜清单，
        # 仅作机架占位（不伪造机柜设备行）；只收「XX-XX」这类真实机架编号，
        # 避免把 0101 这种机房号/机柜号口径混入
        prk = str(v.get("peer_rack") or "").strip()
        if re.fullmatch(r"[A-Za-z]?\d{1,3}-\d{1,3}", prk):
            plan.ensure_rack(prk)

    # 6) 布线：设备名对齐引用表（XLOOKUP 才能命中），线缆名称/规格/长度对齐耗材表目录
    #    （SUMIFS 按 布线表!B/C/E 匹配 耗材表!B/I/H 统计数量）；目录外线缆（如接地线）转耗材，
    #    否则布线表会出 #N/A 且耗材表算不出数量
    extra_materials: dict[tuple[str, str], MaterialRow] = {}
    skipped_links = 0
    for f in facts:
        if (f.get("category") or "") != "cable":
            continue
        v = _json_val(f.get("value"))
        if not (v.get("线缆名称") or v.get("规格")):
            continue
        try:
            qty_n = int(float(v.get("数量"))) if v.get("数量") not in (None, "") else 1
        except Exception:
            qty_n = 1
        if qty_n <= 0:
            continue
        norm = _norm_cable_catalog(v)
        if norm is None:
            cat = str(v.get("线缆名称") or "线缆").strip() or "线缆"
            spec = _clean_cable_spec(str(v.get("规格") or v.get("线缆名称") or ""))
            key = (cat, spec)
            cur = extra_materials.get(key)
            if cur is not None:
                cur.qty += qty_n
            else:
                extra_materials[key] = MaterialRow(
                    category=cat, spec=spec or cat, unit="条", qty=qty_n,
                    remark=str(v.get("备注") or "")[:300],
                )
            continue
        from_rack = str(v.get("自机架") or "").strip()
        to_rack = str(v.get("至机架") or "").strip()
        from_dev_raw = str(v.get("自设备") or "").strip() or from_rack
        to_dev_raw = str(v.get("至设备") or "").strip() or to_rack
        from_dev = _resolve_link_device(from_dev_raw, plan)
        to_dev = _resolve_link_device(to_dev_raw, plan)
        if not from_dev or not to_dev:
            skipped_links += 1
            continue
        for rd in plan.rack_devices:
            if rd.device == from_dev:
                from_rack = from_rack or rd.rack
            if rd.device == to_dev:
                to_rack = to_rack or rd.rack
        plan.links.append(LinkRow(
            name=norm["type"], spec=norm["spec"], qty=qty_n, length_m=norm["length"],
            from_rack=from_rack, from_device=from_dev,
            to_rack=to_rack, to_device=to_dev,
            remark=str(v.get("备注") or ""), status="沿用",
        ))
    for m in extra_materials.values():
        plan.materials.append(m)
    if skipped_links:
        plan.change_log.append({
            "date": __import__("datetime").datetime.now().strftime("%Y%m%d"),
            "summary": f"布线表：{skipped_links} 条线缆的端设备在引用表中无对应设备，未写入布线表",
        })

    # 7) 耗材（基线耗材表本身由模板公式带出；这里只保留数量/类型/规格齐全的额外耗材，
    #    避免把模板已覆盖的目录项重复追加到耗材表末尾）
    for f in facts:
        if (f.get("category") or "") != "material":
            continue
        v = _json_val(f.get("value"))
        try:
            q = float(v.get("数量") or 0)
        except Exception:
            q = 0.0
        cat = str(v.get("类型") or "").strip()
        spec = str(v.get("规格") or "").strip()
        if q <= 0 or not (cat and spec):
            continue
        plan.materials.append(MaterialRow(
            category=cat or "辅料", spec=spec, unit=str(v.get("单位") or ""),
            qty=q, remark=str(v.get("备注") or "")[:300],
        ))

    total_dev = len(plan.devices)
    plan.change_log.append({
        "date": __import__("datetime").datetime.now().strftime("%Y%m%d"),
        "summary": (f"基线：由全项目结构化事实重建（设备 {total_dev}、机柜设备 {len(plan.rack_devices)}、"
                    f"机位 {len(plan.rack_slots)}、端口 {len(plan.ports)}、线缆 {len(plan.links)}、"
                    f"耗材 {len(plan.materials)}）"),
    })
    return plan


def _device_from_rack(rd):
    """机柜设备 → 设备汇总（设备清单/设备规格逐台列出，配置要求来自清单整机对齐结果）。"""
    from .design_plan import DeviceSummary
    return DeviceSummary(
        name=rd.device,
        category=_guess_category(rd.device, rd.model, getattr(rd, "config", "")),
        vendor=getattr(rd, "vendor", "") or "",
        model=rd.model,
        qty=rd.qty or 1,
        unit=rd.unit or "台",
        height_u=rd.height_u,
        config=getattr(rd, "config", "") or "",
        remark=f"沿用 机柜 {rd.rack}"[:200],
        status=rd.status or "沿用",
    )


def _device_summary(name: str, v: dict, f: dict):
    """由 device/device_spec 事实构造 DeviceSummary（字段名兼容两种口径）。"""
    from .design_plan import DeviceSummary, _int, _u
    try:
        qv = _int(v.get("总数量") or v.get("数量"), 1)
    except Exception:
        qv = 1
    model = str(v.get("型号") or v.get("产品型号") or "")
    config = str(v.get("配置要求") or v.get("产品描述") or "")
    return DeviceSummary(
        name=name,
        category=_guess_category(name, model, config),
        vendor=str(v.get("厂家") or v.get("厂商") or ""),
        model=model,
        qty=max(qv, 1),
        unit=str(v.get("单位") or "台"),
        height_u=_u(v.get("高度U") or v.get("设备大小")),
        power_w=str(v.get("功耗W") or v.get("功耗") or ""),
        config=config,
        remark=f"沿用 {f.get('evidence', '')}"[:200], status="沿用",
    )
