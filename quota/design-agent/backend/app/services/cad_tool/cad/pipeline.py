"""离线规则流水线：设备清单 + 组网说明 → LinkIntent → 端口表 → 布线表 → 材料表。

全程确定性、可复现，不调用任何模型。
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .config import (
    HA_LIB_YAML,
    MODULE_XLSX,
    NET_DEFAULT_TPL_XLSX,
    SPEC_LIB_YAML,
    TEMPLATE_XLSX,
    TOPOLOGY_TXT,
    UNKNOWN,
    ProjectInput,
    RuleConfig,
    ceil_redundancy,
    load_rules,
)
from .ha_lib import load_ha_library
from .inventory import build_ports, pools
from .models import (
    STATUS_EMPTY,
    STATUS_OCCUPIED,
    STATUS_RESERVED,
    CableRow,
    DeviceInstance,
    DeviceType,
    Issue,
    LinkIntent,
    MaterialRow,
    Port,
    RunResult,
)
from .parsers.devices import detect_room, instantiate, parse_cabinets, parse_device_list
from .parsers.modules import ModuleEntry, load_dictionary
from .parsers.topology import ConnectionRule, Spec, load_topology
from .rules import cable as cable_rules
from .rules.port_alloc import Allocator, _peer_port_text
from .spec_lib import find_spec, load_spec_library
from .template_lib import load_default_templates, match_template


@dataclass
class PhysicalLink:
    """一条物理链路（两端端口对象），布线表与端口表共用。"""
    a: Port
    b: Port
    dev_a: str
    dev_b: str
    cab_a: str
    cab_b: str
    speed: str
    relation: str
    purpose: str = ""               # 互联用途：peer_link / keepalive（空 = 普通互联或上联）
    ha_tech: str = ""               # 高可用技术 id（stack/irf/istack/css/vss/vsu/mlag/drni/vpc）；空 = 未声明


def _module_text(port: Port) -> str:
    """端口模块类型列的显示值：实配模块描述 / 空 / 电口 / 功能口角色。"""
    if port.module:
        return port.module
    if port.port_type == "电口":
        return "电口"
    return "空"


_SPEED_ORDER = {
    "GE": 1, "10GE": 10, "25GE": 25, "40GE": 40, "50GE": 50,
    "100GE": 100, "200GE": 200, "400GE": 400, "800GE": 800,
}


def _min_speed(a: str, b: str) -> str:
    """链路速率取两端较低者（R2：链路速率 = 光模块速率 ≤ 端口速率）。"""
    if not b:
        return a
    return a if _SPEED_ORDER.get(a, 999) <= _SPEED_ORDER.get(b, 999) else b


def _resolve_media(dev_type: DeviceType | None, port: Port) -> str:
    if port.port_type == "电口":
        return "电口"
    if port.module_media in ("单模", "多模"):
        return port.module_media
    if port.media in ("单模", "多模"):
        return port.media
    if dev_type:
        same = [m for m in dev_type.modules if m.speed == port.speed]
        if same:
            return same[0].media
    # 兜底：25GE/40GE 常见多模、10GE/100GE 常见单模，标待确认
    return "多模" if port.speed in ("25GE", "40GE") else "单模"



def spec_speed_of(rule) -> str:
    return rule.specs[0].speed if rule.specs else ""


def _virtual_port(speed: str) -> Port:
    """终端设备侧端口占位（不计入端口表，仅用于链路两端信息）。"""
    is_copper = speed == "GE"
    return Port(
        slot="",
        card="",
        number=0,
        speed=speed,
        port_type="电口" if is_copper else "光口",
        package="RJ45" if is_copper else "",
        media="电口" if is_copper else "多模",
        module="电口" if is_copper else f"{speed}多模",
        module_speed="" if is_copper else speed,
        module_media="电口" if is_copper else "多模",
        display_no="待确认",
        status=STATUS_OCCUPIED,
        source="default_assumption_needs_verification",
        note="服务器网卡端口号待厂商字典",
    )


def _bind_terminal(lp: list[Port], pp: list[Port], inst, pa: Allocator, links: list, res: RunResult) -> None:
    """终端设备（服务器等）侧不建端口表，对端端口号统一标「待确认」（v2.8 口径）。"""
    for x, y in zip(lp, pp):
        x.peer_name, x.peer_location, x.peer_model = pa.device.name, pa.device.cabinet, pa.device.model
        x.peer_port = _peer_port_text(y, True)
        y.peer_name, y.peer_location, y.peer_model = inst.name, inst.cabinet, inst.model
        y.peer_port = "待确认"
        y.note = "上联"
        links.append(
            PhysicalLink(
                a=x,
                b=y,
                dev_a=inst.name,
                dev_b=pa.device.name,
                cab_a=inst.cabinet,
                cab_b=pa.device.cabinet,
                speed=x.speed,
                relation="上联",
            )
        )

def group_materials(cables) -> list[tuple[str, str, int | None, int]]:
    """材料表线缆类归并：**统一按长度分行**（v3.4 定稿）。

    归并键 = 线缆类型 + 规格 + 长度，三元组不同即分行。
    长度为 None 表示本期未测算，这些链路全部归入同一组、规格串长度位写「长度待确认」，
    因此当前每个「类型 + 规格」只有一行；下一期部分链路回填实测长度后，
    同规格会自然裂成「…，10m」与「…，长度待确认」两行，**无需改归并逻辑**。

    返回按（类型, 长度, 规格）排序的 (kind, spec_text, length, qty)；长度待确认排在最后。
    """
    groups: dict[tuple[str, str, int | None], int] = defaultdict(int)
    for c in cables:
        kind = "六类网线成品线" if c.cable_name == "管理网线" else c.cable_name
        groups[(kind, c.spec, c.length_m)] += c.qty
    ordered = sorted(
        groups.items(),
        key=lambda kv: (kv[0][0], kv[0][2] if kv[0][2] is not None else 10**6, kv[0][1]),
    )
    return [
        (kind, f"{spec}，{length}m" if length else f"{spec}，长度{UNKNOWN}", length, qty)
        for (kind, spec, length), qty in ordered
    ]


def run(
    template: str | Path = TEMPLATE_XLSX,
    topology: str | Path | list[ConnectionRule] = TOPOLOGY_TXT,
    module_xlsx: str | Path = MODULE_XLSX,
    project: ProjectInput | None = None,
    rules: RuleConfig | None = None,
    rack: str | Path | None = None,
) -> RunResult:
    """跑完整流程。

    `template` = 设备清单来源；`rack` = 机架正视来源（None 表示与设备清单同一个文件）；
    `topology` = 组网描述文本（.txt，离线解析）/ 已确认语义规则稿（.json，过闸门）/
    `ConnectionRule[]`（宿主已确认的内存规则）。三样可以来自三个独立上传的文件。
    """
    project = project or ProjectInput()
    rules = rules or load_rules()
    res = RunResult()
    rack_src = Path(rack) if rack else template
    # 高可用组网技术库（技术档案）：缺失时降级为「不识别技术名」，不阻断主流程
    ha_lib = load_ha_library(HA_LIB_YAML)
    if not ha_lib:
        res.issues.append(
            Issue(
                "warning",
                "HA_LIBRARY_MISSING",
                f"未读到高可用组网技术库：{HA_LIB_YAML}，高可用技术标签与约束校验退回不识别",
                str(HA_LIB_YAML),
            )
        )

    # 机房名称：用户没填就先从输入表里找；找不到保持空 → 落表「待确认」
    if not project.room:
        detected, src = detect_room(template)
        if detected:
            project.room, project.room_source = detected, src
            res.issues.append(
                Issue("info", "ROOM_DETECTED_FROM_INPUT", f"机房名称从输入表识别为「{detected}」，可在「项目基本信息」改为实际值", detected)
            )
        else:
            res.issues.append(
                Issue(
                    "warning",
                    "ROOM_NOT_PROVIDED",
                    "输入材料未提供机房名称（机架正视只有机柜号），布线表「机房」列写「待确认」，请在前端「项目基本信息」填写",
                    "room",
                )
            )
    if not project.supplier or not project.builder:
        res.issues.append(
            Issue(
                "info",
                "SUPPLY_INFO_NOT_PROVIDED",
                "输入材料未提供供方 / 施工方，布线表对应列写「待确认」，可在「项目基本信息」填写",
                "supplier",
            )
        )

    types = parse_device_list(template)
    type_map = {t.name: t for t in types}
    cabinets = parse_cabinets(rack_src)
    devices = instantiate(types, cabinets, project.room)
    res.devices = devices
    by_type: dict[str, list[DeviceInstance]] = defaultdict(list)
    for d in devices:
        by_type[d.type_name].append(d)

    dictionary = load_dictionary(module_xlsx)

    # ---------- 型号规格库（物理端口结构，v3.0 新增，优先于模板库）----------
    spec_lib = load_spec_library(SPEC_LIB_YAML)
    spec_of_type: dict[str, object] = {}
    if not spec_lib:
        res.issues.append(
            Issue(
                "warning",
                "SPEC_LIBRARY_MISSING",
                f"未读到型号规格库：{SPEC_LIB_YAML}，物理端口结构退回模板库 / 配置声明",
                str(SPEC_LIB_YAML),
            )
        )
    for t in types:
        if not t.is_network:
            continue
        sp = find_spec(spec_lib, t.vendor, t.model)
        spec_of_type[t.name] = sp
        if sp is not None:
            res.spec_matches[t.name] = sp.profile()
            # v3.6 口径 5：清单未写实配电源数量时，缺省 = 型号电源模块槽位数（型号档案 power_modules_default）
            if t.power_module_source != "input" and getattr(sp, "power_modules_default", None) is not None:
                t.power_modules = int(sp.power_modules_default)
                if "电源模块数量待核实" in "；".join(t.notes):
                    t.notes = [n for n in t.notes if "电源模块数量待核实" not in n]
                    t.notes.append(
                        f"电源模块数量待核实（缺省按型号电源槽位数 {t.power_modules} 个）"
                    )
        else:
            res.issues.append(
                Issue(
                    "warning",
                    "SPEC_MODEL_UNMATCHED",
                    f"{t.name}（{t.vendor}{t.model}）未登记型号规格，物理端口数按模板/配置推断，"
                    f"须补登型号规格库后复核端口表行数",
                    t.name,
                )
            )

    # ---------- 端口表模板匹配（v2.8：型号模板优先 → 默认模板按配置匹配）----------
    default_templates = load_default_templates(NET_DEFAULT_TPL_XLSX)
    if not default_templates:
        res.issues.append(
            Issue(
                "warning",
                "NET_DEFAULT_TEMPLATE_MISSING",
                f"未读到网络设备默认模板：{NET_DEFAULT_TPL_XLSX}，端口结构退回内置归并逻辑",
                str(NET_DEFAULT_TPL_XLSX),
            )
        )
    tpl_of_type = {}
    for t in types:
        if not t.is_network:
            continue
        m = match_template(t, default_templates)
        m["device_model"] = f"{t.vendor}{t.model}"
        m["structure_source"] = "spec_library" if spec_of_type.get(t.name) else "template_or_config"
        tpl_of_type[t.name] = next((x for x in default_templates if x.id == m["template_id"]), None)
        res.template_matches[t.name] = m

    # 同型号多配置变体：共用同一套模板样式，端口数量与速率随配置不同（须人工确认口径）
    by_model: dict[str, list[str]] = defaultdict(list)
    for t in types:
        if t.is_network:
            by_model[f"{t.vendor}{t.model}".replace(" ", "")].append(t.name)
    for model, names in by_model.items():
        if len(names) < 2:
            continue
        tpl_ids = {res.template_matches[n]["template_id"] for n in names}
        details = {n: res.template_matches[n]["signature"] for n in names}
        if len(tpl_ids) == 1:
            res.issues.append(
                Issue(
                    "info",
                    "SAME_MODEL_SHARED_TEMPLATE",
                    f"{model} 下 {len(names)} 类设备共用模板「{res.template_matches[names[0]]['template_name']}」，"
                    f"端口数量与速率按各自配置改写："
                    + "；".join(
                        f"{n} 低速{d['low']['count']}口/高速{d['high']['count']}口" for n, d in details.items()
                    ),
                    model,
                    {"devices": names, "template_id": list(tpl_ids)[0]},
                )
            )
        else:
            res.issues.append(
                Issue(
                    "warning",
                    "SAME_MODEL_DIFFERENT_TEMPLATE",
                    f"{model} 下同型号设备命中了不同模板（{sorted(tpl_ids)}），须人工确认是否应统一",
                    model,
                    {"devices": names, "template_ids": sorted(tpl_ids)},
                )
            )

    # ---------- 端口清单（只对网络设备建端口表）----------
    allocators: dict[str, Allocator] = {}
    seen_layout_notes: set[tuple[str, str]] = set()
    for d in devices:
        if not d.is_network:
            continue
        dt = type_map[d.type_name]
        tpl = tpl_of_type.get(d.type_name)
        sp = spec_of_type.get(d.type_name)
        ports, notes = build_ports(dt, spec=sp, template=tpl)
        fit = getattr(sp, "functional_in_table", True) if sp is not None else True
        allocators[d.name] = Allocator(device=d, ports=ports, functional_in_table=fit)
        form = getattr(sp, "form", None) or (tpl.form if tpl else "cassette")
        cap = getattr(sp, "slot_capacity", 0) or (tpl.slot_capacity if tpl else 0)
        if form == "chassis" and len(ports) > 0 and cap:
            # 业务板卡数 = 有业务端口（非功能口）的槽位去重数；功能口挂在主控板上，不计入业务槽位
            business_cards = {p.slot for p in ports if p.slot and p.role == "business"}
            if len(business_cards) > cap:
                res.issues.append(
                    Issue(
                        "blocking",
                        "CHASSIS_SLOT_OVERFLOW",
                        f"{d.type_name} 实配业务板卡 {len(business_cards)} 块 > 槽位数 {cap}，"
                        f"须调整为 ≤{cap} 块",
                        d.type_name,
                        {"cards": len(business_cards), "capacity": cap},
                    )
                )
        for note in notes:
            if not note or "槽位" in note:  # 槽位超限已由 CHASSIS_SLOT_OVERFLOW 统一报出
                continue
            key = (d.type_name, note)
            if key in seen_layout_notes:
                continue
            seen_layout_notes.add(key)
            res.issues.append(Issue("info", "PORT_LAYOUT_NOTE", f"{d.type_name}：{note}", d.type_name))
    res.issues.extend(i for a in allocators.values() for i in a.issues)

    # ---------- 互联配对（9.3.1：按类型分组、实例编号相邻两两配对）----------
    pair_map: dict[str, list[tuple[DeviceInstance, DeviceInstance]]] = {}
    for name, insts in by_type.items():
        if not insts or not insts[0].is_network or len(insts) < 2:
            continue
        ordered = sorted(insts, key=lambda x: x.index)
        pairs = [(ordered[i], ordered[i + 1]) for i in range(0, len(ordered) - 1, 2)]
        pair_map[name] = pairs
        if len(ordered) % 2:
            res.issues.append(
                Issue("warning", "INTERCONNECT_ODD_COUNT", f"{name} 共 {len(ordered)} 台，余出单台未配对，须人工确认", name)
            )

    # ---------- 组网说明 → 连接规则（离线文本 / 已确认语义稿 / 内存规则）----------
    # 语义通道（C 方案）：JSON 必须已过人工确认闸门，未确认/不合规由适配器抛 TopologyGateError，
    # 不静默降级为离线解析，也不出表；离线 .txt 路径行为完全不变。
    topology_source = "offline_text"
    if isinstance(topology, (list, tuple)):
        conn_rules: list[ConnectionRule] = list(topology)
        topology_source = "semantic_rules"
    elif str(topology).lower().endswith(".json"):
        from .generation.semantic import JsonTopologyAdapter

        conn_rules = JsonTopologyAdapter().parse(topology)
        topology_source = JsonTopologyAdapter.name
    else:
        conn_rules = load_topology(topology, ha_lib=ha_lib, ha_tech_default=project.ha_tech_default)
    res.topology_source = topology_source
    links: list[PhysicalLink] = []

    def alloc(dev_name: str) -> Allocator | None:
        return allocators.get(dev_name)

    def bind(lp: Port, pp: Port, la: Allocator, pa: Allocator, relation: str, purpose: str = "", ha_tech: str = "") -> None:
        lp.peer_name, lp.peer_location, lp.peer_model = pa.device.name, pa.device.cabinet, pa.device.model
        lp.peer_port = _peer_port_text(pp, pa.device.is_network)
        pp.peer_name, pp.peer_location, pp.peer_model = la.device.name, la.device.cabinet, la.device.model
        pp.peer_port = _peer_port_text(lp, la.device.is_network)
        lp.note = relation
        pp.note = relation
        links.append(
            PhysicalLink(
                a=lp,
                b=pp,
                dev_a=la.device.name,
                dev_b=pa.device.name,
                cab_a=la.device.cabinet,
                cab_b=pa.device.cabinet,
                speed=lp.link_speed,
                relation=relation,
                purpose=purpose,
                ha_tech=ha_tech,
            )
        )

    # ---------- 互联预扣（PL-6，2026-12-21 业务方确认）----------
    # 分配次序：peer-link → keepalive → 上联 → 服务器接入。
    # 互联链路（含 peer-link / keepalive）**先于任何上联（含服务器接入）实例化**，
    # 提前占住端口；否则组网说明里排在后面的互联会拿到被服务器先占掉的位置，
    # 「keepalive 从服务器接入可用口扣除」不成立。上联随后按组网说明文件顺序处理。
    def _resolve_interconnect_specs(la: Allocator, rule: ConnectionRule) -> list[Spec]:
        """组网说明只写「互联」未写数量时，按 PL-1 / PL-2 / PL-4 / PL-5 补齐规格。

        - PL-1 peer-link 取业务口**最高速率**组；PL-2 keepalive 取**最低速率**组（MGMT 口不参与）；
        - PL-5 数量缺省 2+2（随项目配置可调）；文本显式给数时以文本为准（不走本函数）；
        - PL-4 单速率组（如纯 48×GE）：peer-link 与 keepalive 共用同组、端口互异。
        - HA-1（高可用技术库）：技术声明了 keepalive 模式时按其收口——
          `required`（M-LAG / DRNI / vPC）照补；`optional`（堆叠族：IRF/iStack/CSS/VSS/VSU/堆叠）
          只补主用链路、不凭空补保活；`excluded`（VRRP / HSRP）不产生链路。
        """
        ic = rule.interconnect
        if not ic or ic.specs or not ic.unqualified:
            return ic.specs if ic else []
        model = ha_lib.get(rule.ha_tech) if rule.ha_tech else None
        if model is not None and not model.generates_links:
            return []
        business = [p for p in la.ports if p.role == "business"]
        speeds = sorted({p.speed for p in business}, key=lambda s: _SPEED_ORDER.get(s, 0))
        if not speeds:
            return []
        n_peer = max(0, int(getattr(project, "peer_link_count", 2) or 0))
        n_keep = max(0, int(getattr(project, "keepalive_count", 2) or 0))
        # 技术明确声明「保活链路可选 / 排除」时，只写「互联」不补 keepalive；
        # 未声明技术（空）或声明 required（M-LAG 族）仍按 PL-5 缺省 2+2 补齐。
        if model is not None and model.keepalive_mode in ("optional", "excluded"):
            n_keep = 0
        if len(speeds) == 1:
            out = []
            if n_peer:
                out.append(Spec(n_peer, speeds[0], purpose="peer_link"))
            if n_keep:
                out.append(Spec(n_keep, speeds[0], purpose="keepalive"))
            return out
        hi, lo = speeds[-1], speeds[0]
        out = []
        if n_peer:
            out.append(Spec(n_peer, hi, purpose="peer_link"))
        if n_keep:
            out.append(Spec(n_keep, lo, purpose="keepalive"))
        return out

    def _check_ha_rule(rule: ConnectionRule, type_name: str, local_insts: list[DeviceInstance]) -> None:
        """高可用技术约束校验（HA-2）：成员上限 + 多成员不自动成链 + 应用留痕。"""
        model = ha_lib.get(rule.ha_tech) if rule.ha_tech else None
        if model is None:
            return
        rec = res.ha_tech.setdefault(
            model.id,
            {"name": model.name, "control_plane": model.control_plane, "types": [], "links": 0},
        )
        if model.id not in rec["types"]:
            rec["types"].append(type_name)
        if not model.generates_links:
            res.issues.append(
                Issue(
                    "info",
                    "HA_TECH_NO_LINKS",
                    f"{type_name} 声明 {model.name}：属三层网关冗余、不新增设备间物理链路，本次不实例化互联链路",
                    type_name,
                )
            )
            return
        declared = rule.ha_members
        actual = len(local_insts)
        if declared is not None and model.members_max is not None and declared > model.members_max:
            res.issues.append(
                Issue(
                    "blocking",
                    "HA_MEMBER_LIMIT_EXCEEDED",
                    f"{type_name} 声明 {model.name} 成员 {declared} 台，超过该技术成员上限 {model.members_max} 台，"
                    f"须改为 ≤{model.members_max} 台或更换技术",
                    type_name,
                    {"tech": model.id, "declared": declared, "max": model.members_max},
                )
            )
        multi = (declared or actual) > 2 if declared else actual > 2
        if multi:
            res.issues.append(
                Issue(
                    "warning",
                    "HA_MULTI_MEMBER_UNSUPPORTED",
                    f"{type_name} 共 {actual} 台（声明 {declared or '未写'} 台）按 {model.name}："
                    f"本期实例化只做双机成对（Q19 两两互联），不自动成链/成环，多台成员须人工确认拓扑",
                    type_name,
                    {"tech": model.id, "devices": actual, "declared": declared},
                )
            )
        res.issues.append(
            Issue(
                "info",
                "HA_TECH_APPLIED",
                f"{type_name}：按 {model.name} 建模（控制面{'统一' if model.control_plane == 'unified' else '独立'}；"
                f"主用链路 = {model.primary_label or '互联链路'}；保活 = {'必需' if model.keepalive_mode == 'required' else ('可选' if model.keepalive_mode == 'optional' else '不适用')}；"
                f"双主检测缺省 = {model.mad_default or '无'}）",
                type_name,
                {"tech": model.id, "keepalive_mode": model.keepalive_mode, "mad": model.mad_default},
            )
        )

    def instantiate_interconnect(rule: ConnectionRule, type_name: str, local_insts: list[DeviceInstance]) -> None:
        if not rule.interconnect or type_name not in pair_map:
            return
        for a, b in pair_map[type_name]:
            la, pa = alloc(a.name), alloc(b.name)
            if not la or not pa:
                continue
            specs = _resolve_interconnect_specs(la, rule)
            for spec in specs:
                lp = la.take(spec.speed, spec.count, f"interconnect:{spec.purpose or 'interconnect'}")
                pp = pa.take(spec.speed, spec.count, f"interconnect:{spec.purpose or 'interconnect'}")
                if not lp or not pp:
                    continue
                for x, y in zip(lp, pp):
                    bind(x, y, la, pa, "互联", purpose=spec.purpose, ha_tech=rule.ha_tech)
                if rule.ha_tech and rule.ha_tech in res.ha_tech:
                    res.ha_tech[rule.ha_tech]["links"] += len(lp)
                if [p.number for p in lp] != [p.number for p in pp]:
                    res.issues.append(
                        Issue(
                            "warning",
                            "INTERCONNECT_PORT_ASYMMETRY",
                            f"{a.name}↔{b.name} 两端互联端口号不一致，偏离「相同端口」口径，须人工确认",
                            a.name,
                        )
                    )

    # 第一遍：预扣全部互联（peer-link / keepalive），并做高可用技术约束校验
    for rule in conn_rules:
        for type_name in rule.device_types:
            local_insts = sorted(by_type.get(type_name, []), key=lambda x: x.index)
            if not local_insts:
                continue
            _check_ha_rule(rule, type_name, local_insts)
            instantiate_interconnect(rule, type_name, local_insts)

    # ---------- 组网说明实例化（按文件顺序：上联 / 服务器接入）----------
    for rule in conn_rules:
        for type_name in rule.device_types:
            local_insts = sorted(by_type.get(type_name, []), key=lambda x: x.index)
            if not local_insts:
                res.issues.append(
                    Issue("warning", "TOPOLOGY_TYPE_UNKNOWN", f"组网说明提到的设备类型「{type_name}」不在清单内", type_name)
                )
                continue
            # 上联
            for up in rule.uplinks:
                peers = sorted(by_type.get(up.peer_type, []), key=lambda x: x.index)
                if not peers:
                    res.issues.append(
                        Issue("warning", "UPLINK_PEER_UNKNOWN", f"上联对端「{up.peer_type}」不在清单内", up.peer_type)
                    )
                    continue
                if up.peer_count == 1:
                    targets = peers[:1]
                elif up.peer_count == 2 and up.peer_type in pair_map:
                    targets = list(pair_map[up.peer_type][0])
                else:
                    targets = peers[: up.peer_count]
                if len(targets) < up.peer_count:
                    res.issues.append(
                        Issue("warning", "UPLINK_PEER_INSUFFICIENT", f"上联需要 {up.peer_count} 台 {up.peer_type}，实际只有 {len(targets)} 台")
                    )
                is_mgmt = up.peer_type == "带外管理交换机" and spec_speed_of(up) == "GE"
                for spec in up.specs:
                    for inst in local_insts:
                        la = alloc(inst.name)
                        base, rem = divmod(spec.count, len(targets))
                        plan = [base + (1 if i < rem else 0) for i in range(len(targets))]
                        for peer, n in zip(targets, plan):
                            if n == 0:
                                continue
                            pa = alloc(peer.name)
                            if not pa:
                                continue
                            pp = pa.take(spec.speed, n, f"uplink<-{inst.name}")
                            if not pp:
                                continue
                            if la is None:
                                # 服务器等终端设备不建端口表：只在对端出现，端口号待厂商字典
                                lp = [_virtual_port(spec.speed) for _ in range(len(pp))]
                                _bind_terminal(lp, pp, inst, pa, links, res)
                                continue
                            if is_mgmt and up.peer_count == 1:
                                got = la.take_functional("mgmt")
                                lp = [got] if got else []
                            else:
                                lp = la.take(spec.speed, n, f"uplink->{up.peer_type}")
                            if not lp or len(lp) != len(pp):
                                continue
                            for x, y in zip(lp, pp):
                                bind(x, y, la, pa, "上联")

    # ---------- 未声明实配模块的设备：接线端口按链路回填模块（不臆造数量）----------
    peer_of: dict[int, Port] = {}
    for lk in links:
        peer_of[id(lk.a)] = lk.b
        peer_of[id(lk.b)] = lk.a
    undeclared_reported: set[str] = set()
    for name, a in allocators.items():
        dt = type_map[a.device.type_name]
        if dt.modules:
            continue
        for p in a.ports:
            if p.port_type != "光口" or p.role != "business" or p.status != STATUS_OCCUPIED:
                continue
            other = peer_of.get(id(p))
            media = ""
            if other is not None and other.module_media in ("单模", "多模"):
                media = other.module_media
            if not media:
                media = _resolve_media(dt, p)
            speed = _min_speed(p.speed, other.link_speed if other else "")
            p.module = f"{speed}{media}" if media else speed
            p.module_speed = speed
            p.module_media = media
            p.module_source = "rule"
        if dt.name not in undeclared_reported:
            undeclared_reported.add(dt.name)
            res.issues.append(
                Issue(
                    "info",
                    "MODULE_COUNT_UNDECLARED",
                    f"{dt.name} 清单未声明实配光模块数量，接线端口已按链路回填模块，"
                    f"未接线口标「空」，须人工核实实际实配数量",
                    dt.name,
                )
            )

    # ---------- 有模块但未接线 → 预留（供统计复用率，端口表不写状态）----------
    for name, a in allocators.items():
        for p in a.ports:
            if (
                p.status == STATUS_EMPTY
                and p.port_type == "光口"
                and p.role == "business"
                and p.module_declared
                and p.module not in ("", "空")
            ):
                p.status = STATUS_RESERVED

    # ---------- 端口表 ----------
    for name, a in allocators.items():
        res.port_tables[name] = sorted(a.ports, key=lambda p: p.number)
    dev_issues: list[Issue] = []
    for a in allocators.values():
        dev_issues.extend(a.issues)
    # R4 降级：只用最后一个 GE 电口；无剩余 GE 电口时不降级，单台设备各报一条阻断
    for i in dev_issues:
        if i not in res.issues:
            res.issues.append(i)

    # 链路清单（供接口与校验清单使用）
    res.links = [
        LinkIntent(
            local_device=lk.dev_a,
            local_port_no=lk.a.display_no,
            peer_device=lk.dev_b,
            peer_port_no=lk.b.display_no,
            speed=lk.speed,
            relation="uplink" if lk.relation == "上联" else "interconnect",
            media=lk.a.module_media or ("电口" if lk.a.port_type == "电口" else ""),
            purpose=lk.purpose,
            ha_tech=lk.ha_tech,
            source="rule",
        )
        for lk in links
    ]

    # ---------- 布线表 ----------
    module_cache: dict[tuple[str, str], ModuleEntry | None] = {}
    grouped: dict[tuple, list[PhysicalLink]] = defaultdict(list)
    seen_cable_issues: set[tuple[str, str]] = set()
    name_to_type = {d.name: d.type_name for d in devices}
    for link in links:
        dt_a = type_map.get(name_to_type.get(link.dev_a, ""))
        dt_b = type_map.get(name_to_type.get(link.dev_b, ""))
        media_a = _resolve_media(dt_a, link.a)
        media_b = _resolve_media(dt_b, link.b)
        media_key = media_a if media_a == media_b else ("单模" if "单模" in (media_a, media_b) else media_a)
        key_cache = (link.speed, media_key)
        if key_cache not in module_cache:
            module_cache[key_cache] = cable_rules.resolve_modules(dictionary, *key_cache) if media_key != "电口" else None
        mod_a = module_cache[key_cache]
        decision = cable_rules.decide(
            speed=link.speed,
            media_local=media_a,
            media_peer=media_b,
            connector_local=mod_a.connector if mod_a else "",
            connector_peer=mod_a.connector if mod_a else "",
            # 本期不做长度测算：传 None → 布线表写「待确认」，材料表按不含长度的规格归并
            length_m=None,
            step=project.cable_length_step_m,
            module_local=mod_a,
            module_peer=mod_a,
            enabled=rules.cable_rule_enabled,
        )
        for iss in decision.issues:
            key = (iss.code, iss.message)
            if key in seen_cable_issues:
                continue
            seen_cable_issues.add(key)
            res.issues.append(iss)
        if decision.blocked:
            # 两端形态不成立：不生成布线行，避免把光-电混接算成网线污染材料统计
            continue
        # 媒体回填：端口介质未声明时用选型结果回填，保证端口表显示「25GE多模」
        for pt, m in ((link.a, media_a), (link.b, media_b)):
            if pt.port_type == "光口" and pt.media not in ("单模", "多模"):
                pt.media = decision.media
        grouped[(link.dev_a, link.dev_b, decision.cable_name, decision.spec, decision.length_m)].append(link)

    seq = 0
    room = project.room or UNKNOWN
    for (dev_a, dev_b, cable_name, spec, length), group in sorted(grouped.items()):
        seq += 1
        first = group[0]
        notes: list[str] = []
        if first.relation == "offline":
            notes.append("出局链路")
        # 本期未测算的两项：材料未提供、也暂无自动提取能力
        notes.append("长度、走线方式本期未测算，待确认")
        res.cables.append(
            CableRow(
                seq=seq,
                cable_name=cable_name,
                spec=spec,
                length_m=length,
                qty=len(group),
                from_room=room,
                from_cabinet=first.cab_a,
                from_device=dev_a,
                to_room=room,
                to_cabinet=first.cab_b,
                to_device=dev_b,
                supplier=project.supplier or UNKNOWN,
                builder=project.builder or UNKNOWN,
                route=UNKNOWN,
                note="；".join(notes),
                length_source="待确认",
            )
        )

    # ---------- 材料表 ----------
    seq = 0
    for kind, spec_text, length, qty in group_materials(res.cables):
        seq += 1
        res.materials.append(
            MaterialRow(
                seq=seq,
                kind=kind,
                spec=spec_text,
                unit="条",
                qty=qty,
                source="rule",
                note="" if length else "长度待确认",
                formula="sum(布线表同类型同规格同长度线缆数量)",
            )
        )

    fiber = sum(c.qty for c in res.cables if "光纤" in c.cable_name)
    copper = sum(c.qty for c in res.cables if c.cable_name == "管理网线")
    power = sum(t.power_modules * t.qty for t in types)
    device_total = len(devices)
    for label, base, formula in (
        ("设备标签", device_total, "ceil(设备总数 × 1.1)"),
        ("线缆标签", power + fiber * 2 + copper * 2, "ceil((电源线 + 光纤×2 + 网线×2) × 1.1)"),
        ("扎带", power * 2 + fiber * 3 + copper * 3, "ceil((电源线×2 + 光纤×3 + 网线×3) × 1.1)"),
    ):
        seq += 1
        qty = ceil_redundancy(base, project.redundancy_factor)
        res.materials.append(MaterialRow(seq=seq, kind=label, spec="", unit="个" if "标签" in label else "条",
                                         qty=qty, source="rule", formula=formula))

    # ---------- 输入一致性：清单有、机架正视没有的设备 ----------
    for d in devices:
        if not d.cabinet:
            res.issues.append(
                Issue(
                    "warning",
                    "DEVICE_NOT_ON_RACK",
                    f"{d.name} 在设备清单内但机架正视未布置，机柜号待确认（对端位置将为空）",
                    d.name,
                )
            )

    # ---------- 统计与缺口 ----------
    for t in types:
        if t.power_module_source != "input":
            res.issues.append(
                Issue(
                    "warning",
                    "POWER_MODULE_DEFAULTED",
                    f"{t.name} 配置列未写明电源模块数量，缺省按 {t.power_modules} 个计"
                    f"（型号电源槽位数优先，无型号档案时按缺省 {project.power_module_default}），"
                    f"标注「电源模块数量待核实」",
                    t.name,
                    {"qty": t.qty, "modules": t.power_modules},
                )
            )
    res.stats = {
        "device_types": len(types),
        "devices": device_total,
        "network_devices": len(allocators),
        "links": len(links),
        "cables": len(res.cables),
        "fiber_cables": fiber,
        "copper_cables": copper,
        "power_cords": power,
        "blocking": len(res.blocking()),
        "warnings": len([i for i in res.issues if i.level == "warning"]),
        "materials": len(res.materials),
        "pending_inputs": len(project.pending_inputs()),
    }
    # ---------- 材料未提供的信息：集中列出，供落表标注与前端提示 ----------
    res.pending_inputs = project.pending_inputs()
    return res
