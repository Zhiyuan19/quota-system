"""组网说明解析：离线规则模式。

线上由 LLM 产出 ConnectionRule[]；离线模式下用确定性解析器处理规则式说明
（「每台设备 2*25GE 分别上联 2 台业务交换机」这类句式），两者输出同一结构。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

ALIAS = {
    "裸金属服务器": "裸金属网关服务器",
    "带外交管理交换机": "带外管理交换机",
}

CLAUSE_SPLIT = re.compile(r"[、，,；;]")
SPEC_RE = re.compile(r"(\d+)\s*\*\s*(GE|10GE|25GE|40GE|100GE|200GE)")
UPLINK_RE = re.compile(r"(\d+)\s*\*\s*(GE|10GE|25GE|40GE|100GE|200GE)\s*(?:分别)?上联\s*(\d+)?\s*台?\s*([\u4e00-\u9fa5A-Za-z（）()]+)")
INTERCONNECT_RE = re.compile(r"互联")

# 互联链路的两种用途（PL-1 / PL-2，2026-12-21 业务方确认）：
#   peer_link —— 对等链路，取设备**最高速率**业务口组；
#   keepalive —— 保活链路，取设备**最低速率**业务口组（MGMT 口保留给带外网络，不参与）。
# 组网说明显式写了「peer-link / keepalive」字样时以文本为准；否则按互联规格的速率高低自动判定：
# 多条不同速率的互联规格中，最高速率 = peer_link、最低速率 = keepalive；单一速率（如防火墙
# 「1*10GE互联」）不拆分用途，保持普通互联。
PURPOSE_PEER_LINK = "peer_link"
PURPOSE_KEEPALIVE = "keepalive"
PEER_LINK_RE = re.compile(r"peer[\s_-]?link|对等链路", re.I)
KEEPALIVE_RE = re.compile(r"keep[\s_-]?alive|保活", re.I)

_SPEED_RANK = {"GE": 1, "10GE": 10, "25GE": 25, "40GE": 40, "100GE": 100, "200GE": 200}


@dataclass
class Spec:
    count: int
    speed: str
    purpose: str = ""              # "" / peer_link / keepalive


def _assign_interconnect_purposes(specs: list[Spec], clause_text: str = "") -> None:
    """给互联规格打用途标签（PL-1 / PL-2 的解析层落点）。

    - 文本显式写了 peer-link / keepalive 字样：**按每个规格就近判定**（该规格后面、
      下一个规格之前若出现关键词，即归该关键词）；就近判不出的再按速率高低兜底；
    - 否则按速率高低：最高速率 -> peer_link，最低速率 -> keepalive；
    - 只有一种速率（或规格为空）：不拆分用途，保持空标签（普通互联，如防火墙 1*10GE 互联）。
    """
    if PEER_LINK_RE.search(clause_text) or KEEPALIVE_RE.search(clause_text):
        # 按出现位置切段：每个规格到下一个规格之间归它
        matches = list(SPEC_RE.finditer(clause_text))
        for i, sp in enumerate(specs):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(clause_text)
            seg = clause_text[matches[i].end():end] if i < len(matches) else ""
            if PEER_LINK_RE.search(seg):
                sp.purpose = sp.purpose or PURPOSE_PEER_LINK
            elif KEEPALIVE_RE.search(seg):
                sp.purpose = sp.purpose or PURPOSE_KEEPALIVE
        if all(sp.purpose for sp in specs):
            return
    ranks = sorted({_SPEED_RANK.get(sp.speed, 0) for sp in specs})
    if len(ranks) < 2:
        return
    hi, lo = ranks[-1], ranks[0]
    for sp in specs:
        r = _SPEED_RANK.get(sp.speed, 0)
        if r == hi and not sp.purpose:
            sp.purpose = PURPOSE_PEER_LINK
        elif r == lo and not sp.purpose:
            sp.purpose = PURPOSE_KEEPALIVE


@dataclass
class UplinkRule:
    specs: list[Spec]
    peer_type: str
    peer_count: int
    text: str


@dataclass
class InterconnectRule:
    specs: list[Spec]
    text: str
    # 文本只写「互联」、没给「N*速率」：数量与速率改由 PL-1 / PL-2 / PL-5 在运行期补齐
    # （PL-5：缺省 2+2，随项目配置可调；文本显式给数时以文本为准）
    unqualified: bool = False


@dataclass
class ConnectionRule:
    device_types: list[str]
    uplinks: list[UplinkRule] = field(default_factory=list)
    interconnect: InterconnectRule | None = None
    ha_tech: str = ""              # 高可用技术 id（stack/irf/istack/css/vss/vsu/mlag/drni/vpc/vrrp），空 = 未声明
    ha_members: int | None = None  # 组网说明写明的成员台数（如「3 台堆叠」）；None = 未写
    text: str = ""
    line_no: int = 0
    warnings: list[str] = field(default_factory=list)


def _norm_name(name: str) -> str:
    n = name.strip().strip("。；;")
    return ALIAS.get(n, n)


def _norm_ha_default(ha_tech_default: str, ha_lib: dict | None) -> str:
    """缺省技术名归一化：既接受 id（`mlag`），也接受别名/中文（`M-LAG`）。"""
    raw = (ha_tech_default or "").strip()
    if not raw:
        return ""
    if not ha_lib:
        return raw.lower()
    if raw.lower() in ha_lib:
        return raw.lower()
    from ..ha_lib import match_ha_tech

    return match_ha_tech(raw, ha_lib) or raw.lower()


def parse_topology_text(text: str, ha_lib: dict | None = None, ha_tech_default: str = "") -> list[ConnectionRule]:
    """解析组网说明。`ha_lib` = 高可用技术库（`cad.ha_lib.load_ha_library` 结果），
    用于识别人工写的技术名（堆叠 / IRF / iStack / M-Link→M-LAG 等）并写入 `rule.ha_tech`；
    `ha_tech_default` = 组网说明完全没写技术名时的项目级缺省技术（HA-1）。"""
    rules: list[ConnectionRule] = []
    ha_default = _norm_ha_default(ha_tech_default, ha_lib)
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        line = re.sub(r"^\d+[、.．]\s*", "", line)
        if "：" not in line and ":" not in line:
            continue
        head, rest = re.split(r"[：:]", line, maxsplit=1)
        device_types = [_norm_name(x) for x in re.split(r"[、,，]", head) if x.strip()]
        rule = ConnectionRule(device_types=device_types, text=line, line_no=line_no)
        # 高可用技术识别（HA-1）：显式技术名优先；未写则记项目缺省技术（空 = 不登记）。
        # 缺省技术只落在「有互联」的条目上——没有互联的条目（纯上联设备）本就不产生 HA 链路。
        if ha_lib:
            from ..ha_lib import detect_ha_members, match_ha_tech

            rule.ha_tech = match_ha_tech(rest, ha_lib)
            rule.ha_members = detect_ha_members(rest)
        for clause in CLAUSE_SPLIT.split(rest):
            clause = clause.strip().rstrip("。")
            if not clause:
                continue
            if INTERCONNECT_RE.search(clause):
                specs = [Spec(int(c), s) for c, s in SPEC_RE.findall(clause)]
                _assign_interconnect_purposes(specs, clause)
                rule.interconnect = InterconnectRule(specs=specs, text=clause)
                # 文本只写「互联」、未给数量/速率 → 数量与速率由运行期按 PL-1 / PL-2 / PL-5 补齐
                rule.interconnect.unqualified = not SPEC_RE.search(clause)
                continue
            m = UPLINK_RE.search(clause)
            if not m:
                continue
            count, speed, peer_n, peer = m.group(1), m.group(2), m.group(3), m.group(4)
            peer = _norm_name(peer)
            specs = [Spec(int(count), speed)]
            # 同一条款可能连写多个速率（如「2*GE、1*GE 上联…」），后续按速度补入
            rule.uplinks.append(
                UplinkRule(specs=specs, peer_type=peer, peer_count=int(peer_n or 1), text=clause)
            )
        if rule.interconnect is None and not rule.uplinks:
            rule.warnings.append("未识别出上联/互联关系")
        rules.append(rule)
    # 项目缺省高可用技术只补到「有互联」且文本未声明技术的条目上：
    # 纯上联设备（服务器 / 上游设备）没有高可用互联，不应被打上技术标签。
    if ha_default:
        for rule in rules:
            if rule.interconnect is not None and not rule.ha_tech:
                rule.ha_tech = ha_default
    return rules


def load_topology(path: str | Path, ha_lib: dict | None = None, ha_tech_default: str = "") -> list[ConnectionRule]:
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    return parse_topology_text(text, ha_lib=ha_lib, ha_tech_default=ha_tech_default)
