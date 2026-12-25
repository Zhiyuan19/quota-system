"""高可用组网技术库：设备间高可用互联的「技术档案」加载与匹配（v1.0）。

与本项目核心原则的关系：
    · 技术档案只登记结构事实（控制面、成员上限、链路称呼、双主检测方式、是否额外占口），
      不决定链路数量——数量仍由 PL-5（缺省 2+2 可配）与组网说明文本判定（文本优先）；
    · 只做「双机成对」（Q19 两两互联），成员上限只是容量事实，超出即告警、不自动成环；
    · 未取得权威规格的字段写 None + pending，不臆造。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .config import BASE_DIR, HA_LIB_YAML


@dataclass
class HaModel:
    """一种交换机高可用技术（堆叠 / IRF / iStack / CSS / VSS / VSU / M-LAG / DRNI / vPC / VRRP）。"""

    id: str
    name: str
    aliases: list[str] = field(default_factory=list)
    vendors: list[str] = field(default_factory=list)
    control_plane: str = ""              # unified / independent / gateway
    members_min: int = 2
    members_max: int | None = None
    members_pending: bool = False
    port_source: str = "business_highest"
    primary_label: str = ""              # 主用链路在该技术里的称呼（校验清单展示）
    keepalive_mode: str = "optional"     # required / optional / excluded
    keepalive_label: str = ""
    link_purposes: tuple[str, str] = ("", "")   # (主用, keepalive) 映射到的 LinkIntent.purpose
    mad_default: str = ""
    mad_modes: list[str] = field(default_factory=list)
    mad_occupies_port: bool = False
    instantiation: str = "pairwise"      # pairwise / excluded
    note: str = ""
    sources: list[str] = field(default_factory=list)

    @property
    def generates_links(self) -> bool:
        """是否为「设备间存在物理互连链路」的技术（网关冗余类为 False）。"""
        return self.instantiation != "excluded"

    def profile(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "aliases": self.aliases,
            "vendors": self.vendors,
            "control_plane": self.control_plane,
            "members": {
                "min": self.members_min,
                "max": self.members_max,
                "pending": self.members_pending,
            },
            "ports": {"source": self.port_source},
            "links": {
                "primary": {"tech_name": self.primary_label, "purpose": self.link_purposes[0]},
                "keepalive": {"tech_name": self.keepalive_label, "mode": self.keepalive_mode,
                              "purpose": self.link_purposes[1]},
            },
            "mad": {"default": self.mad_default, "modes": self.mad_modes,
                    "occupies_port": self.mad_occupies_port},
            "instantiation": self.instantiation,
            "note": self.note,
            "sources": self.sources,
        }


def load_ha_library(path: str | Path | None = None) -> dict[str, HaModel]:
    """读取技术档案库，返回 {技术 id: HaModel}；文件缺失返回 {}（不阻断，由调用方降级）。"""
    p = Path(path) if path else HA_LIB_YAML
    if not p.exists():
        return {}
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    out: dict[str, HaModel] = {}
    for m in raw.get("models") or []:
        mid = str(m.get("id") or "").strip().lower()
        if not mid:
            continue
        members = m.get("members") or {}
        ports = m.get("ports") or {}
        links = m.get("links") or {}
        primary = links.get("primary") or {}
        keep = links.get("keepalive") or {}
        mad = m.get("mad") or {}
        out[mid] = HaModel(
            id=mid,
            name=str(m.get("name") or mid),
            aliases=[str(a) for a in (m.get("aliases") or [])],
            vendors=[str(v) for v in (m.get("vendors") or [])],
            control_plane=str(m.get("control_plane") or ""),
            members_min=int(members.get("min") or 2),
            members_max=(int(members["max"]) if members.get("max") is not None else None),
            members_pending=bool(members.get("pending")),
            port_source=str(ports.get("source") or "business_highest"),
            primary_label=str(primary.get("tech_name") or ""),
            keepalive_mode=str(keep.get("mode") or "optional"),
            keepalive_label=str(keep.get("tech_name") or ""),
            link_purposes=(str(primary.get("purpose") or ""), str(keep.get("purpose") or "")),
            mad_default=str(mad.get("default") or ""),
            mad_modes=[str(x) for x in (mad.get("modes") or [])],
            mad_occupies_port=bool(mad.get("occupies_port")),
            instantiation=str(m.get("instantiation") or "pairwise"),
            note=str(m.get("note") or ""),
            sources=[str(s) for s in (m.get("sources") or [])],
        )
    return out


def _compile_alias(alias: str) -> re.Pattern:
    """别名匹配：英文按整词边界（避免 vPC 里的 pc 误命中），中文按原样子串。"""
    a = alias.strip()
    if not a:
        return re.compile(r"(?!)")
    if re.fullmatch(r"[A-Za-z0-9 _\-]+", a):
        return re.compile(r"(?<![A-Za-z0-9])" + re.escape(a).replace(r"\ ", r"[\s_-]?") + r"(?![A-Za-z0-9])", re.I)
    return re.compile(re.escape(a), re.I)


def match_ha_tech(text: str, lib: dict[str, HaModel]) -> str:
    """从一段说明文本里识别高可用技术，返回技术 id（未命中返回空串）。

    多个命中时取**别名最长**的那个，避免泛称「堆叠」压过「iStack / IRF」这类具体技术；
    同长度取库中配置顺序靠前者。
    """
    if not text or not lib:
        return ""
    hits: list[tuple[int, int, str]] = []
    for order, (mid, model) in enumerate(lib.items()):
        for alias in [model.name, *model.aliases, model.id]:
            if not alias:
                continue
            if _compile_alias(alias).search(text):
                hits.append((len(alias), -order, mid))
    if not hits:
        return ""
    hits.sort(reverse=True)
    return hits[0][2]


_TECH_WORD = r"(?:堆叠|IRF|iStack|CSS|VSS|VSU|M-?LAG|DRNI|vPC)"
# 成员台数必须紧邻技术词，避免把「上联 2 台业务交换机」的**对端台数**误读成堆叠成员数
_MEMBER_PATTERNS = (
    re.compile(r"(\d+)\s*台[^，,；;。]{0,10}?" + _TECH_WORD, re.I),
    re.compile(_TECH_WORD + r"[^，,；;。]{0,8}?(\d+)\s*台", re.I),
)


def detect_ha_members(text: str) -> int | None:
    """从文本里识别高可用成员台数（如「3 台堆叠」「IRF 共 4 台」）；未写返回 None。"""
    if not text:
        return None
    for pat in _MEMBER_PATTERNS:
        m = pat.search(text)
        if m:
            return int(m.group(1))
    return None
