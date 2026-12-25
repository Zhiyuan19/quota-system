"""线缆选型：v2.6 / v2.7 五条可配置基线（C1–C5）。

C1 连接器类型与两端端口模块类型匹配，光/电两类，电连接器 = RJ45；
   两端形态必须同类（电↔电 / 光↔光），电口接光口物理不成立，一律阻断不生成线缆
C2 光连接器 LC / MPO（设备侧）、FC / SC / ST（ODF 侧）；两端自由搭配，MPO 必须同质（MPO-MPO），
   且 **MPO 两端芯数必须一致**（MPO-12↔MPO-12、MPO-16↔MPO-16）；不一致阻断该行。
   字典未声明芯数（裸 MPO）时不臆造，规格串写「芯数待确认」并告警。
C3 单模 / 多模，多模默认 OM3
C4 长度 5m 一档 ceil(L/5)*5，上限 = min(两端模块最大传输距离)
   v3.4：本期不做长度测算，`length_m=None` 表示「待确认」——不取档位、不判上限，落表写「待确认」
C5 光模块参数字典驱动；型号未命中不猜测
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..models import Issue
from ..parsers.modules import ModuleEntry, select

FIBER_COLOR = {"单模": "黄色", "多模": "天蓝色"}
ACTIVE_PAIRS = {"LC-LC", "LC-FC", "LC-SC", "MPO-MPO", "RJ45-RJ45"}
FORBIDDEN_PREFIX = "MPO"


@dataclass
class CableDecision:
    cable_name: str = ""
    spec: str = ""
    length_m: int | None = None
    media: str = ""
    connector_pair: str = ""
    qty_cores: int | None = 2   # None = 字典未声明芯数，规格串写「芯数待确认」，不臆造
    issues: list[Issue] = field(default_factory=list)
    length_limit_m: int | None = None
    module_local: str = ""
    module_peer: str = ""
    rule_refs: list[str] = field(default_factory=list)
    blocked: bool = False          # 形态/介质不成立：阻断且不生成布线行，不污染材料统计


def _normalize_connector(c: str) -> str:
    c = (c or "").upper()
    if c.startswith("MPO"):
        return "MPO"
    for key in ("LC", "FC", "SC", "ST"):
        if key in c:
            return key
    return ""


def mpo_core_count(connector: str) -> int | None:
    """从连接器字段解析 MPO 芯数：MPO-12 → 12、MPO-16 → 16；裸 MPO / 非 MPO → None。

    字典原文即权威：未写芯数就是不掌握，不按 12 芯兜底（v2.7 只定同质，芯数写法留待确认）。
    """
    m = re.fullmatch(r"MPO\s*[-_]?\s*(\d+)", (connector or "").strip(), re.IGNORECASE)
    return int(m.group(1)) if m else None


def ceil_length(length_m: int, step: int = 5) -> int:
    return ((int(length_m) + step - 1) // step) * step


def same_pair(connector_a: str, connector_b: str) -> str:
    a, b = _normalize_connector(connector_a), _normalize_connector(connector_b)
    return f"{a}-{b}"


def decide(
    *,
    speed: str,
    media_local: str,
    media_peer: str,
    connector_local: str = "",
    connector_peer: str = "",
    length_m: int | None = None,
    step: int = 5,
    module_local: ModuleEntry | None = None,
    module_peer: ModuleEntry | None = None,
    enabled: dict[str, bool] | None = None,
) -> CableDecision:
    """选型判定。`length_m=None` = 材料未提供实测长度（v3.4 本期口径）：
    不取档位、不判上限，布线表 / 材料表该列写「待确认」；有值时按 C4 档位取整并判上限。
    """
    d = CableDecision()
    enabled = enabled or {}

    # C1-a 两端形态一致性：电口只能接电口，光口只能接光口
    local_elec = media_local == "电口"
    peer_elec = media_peer == "电口"
    if local_elec != peer_elec:
        d.blocked = True
        d.media = "电口" if local_elec else "光口"
        local_txt = "电口" if local_elec else "光口"
        peer_txt = "电口" if peer_elec else "光口"
        d.issues.append(
            Issue(
                "blocking",
                "C1_ENDPOINT_TYPE_MISMATCH",
                f"链路两端接口形态不一致：本端 {local_txt}、对端 {peer_txt}，电口与光口不能直连"
                f"（{speed} 链路），本条不生成线缆，须改配端口或调整组网",
                detail={"speed": speed, "local": local_txt, "peer": peer_txt},
            )
        )
        d.rule_refs.append("C1")
        return d

    # 电口：C1 电连接器 RJ45
    if local_elec and peer_elec:
        d.media = "电口"
        d.cable_name = "管理网线"
        d.connector_pair = "RJ45-RJ45"
        d.spec = "六类网线，灰色"
        # 长度本期不测算：None → 落表「待确认」；有值时按档位向上取整（与光纤一致）
        d.length_m = ceil_length(length_m, step) if length_m else None
        d.rule_refs.append("C1")
        return d

    media = media_local if media_local in ("单模", "多模") else (media_peer if media_peer in ("单模", "多模") else "单模")
    if media_local == "未知" and media_peer == "未知":
        d.issues.append(
            Issue("warning", "C3_MEDIA_UNRESOLVED", f"{speed} 链路两端介质未声明，按单模暂定，须人工确认")
        )
        d.rule_refs.append("C3")
    d.media = media

    # C2 连接器组合 + MPO 同质性
    cl = connector_local or (module_local.connector if module_local else "")
    cp = connector_peer or (module_peer.connector if module_peer else "")
    pair = same_pair(cl, cp) if (cl or cp) else "LC-LC"
    if not cl or not cp:
        pair = "LC-LC"
        d.issues.append(Issue("info", "C2_CONNECTOR_DEFAULTED", "连接器类型未取到，按 LC-LC 暂定"))
    if _normalize_connector(cl) == FORBIDDEN_PREFIX or _normalize_connector(cp) == FORBIDDEN_PREFIX:
        if _normalize_connector(cl) != _normalize_connector(cp):
            d.issues.append(
                Issue("blocking", "C2_MPO_MIXED_PAIR", f"MPO 与非 MPO 混接被禁用：{pair}", detail={"pair": pair})
            )
    if pair not in ACTIVE_PAIRS:
        d.issues.append(Issue("blocking", "C2_PAIR_NOT_ACTIVE", f"连接器组合 {pair} 不在本期生效清单内"))
    d.connector_pair = pair
    d.qty_cores = 12 if pair == "MPO-MPO" else 2

    # C2 芯数一致性：芯数取自两端连接器字段（字典原文），不硬编码 12。
    # 两端都声明且不等 → 阻断该行；任一端未声明 → 不臆造，写「芯数待确认」并告警。
    if pair == "MPO-MPO":
        core_l, core_p = mpo_core_count(cl), mpo_core_count(cp)
        if core_l is not None and core_p is not None:
            d.qty_cores = core_l
            if enabled.get("C2_optical_connectors", True) and core_l != core_p:
                d.blocked = True
                d.issues.append(
                    Issue(
                        "blocking",
                        "C2_MPO_CORE_COUNT_MISMATCH",
                        f"MPO 两端芯数不一致：本端 {core_l} 芯（{cl}）、对端 {core_p} 芯（{cp}）；"
                        "MPO 固定线缆须两端同芯数，本条不生成线缆，须改配光模块",
                        detail={"local_connector": cl, "peer_connector": cp,
                                "local_core": core_l, "peer_core": core_p},
                    )
                )
                d.rule_refs.append("C2")
                return d
        else:
            d.qty_cores = None
            d.issues.append(
                Issue(
                    "warning",
                    "C2_MPO_CORE_COUNT_UNRESOLVED",
                    f"MPO 芯数未在字典声明（本端 {cl or '空'}、对端 {cp or '空'}），"
                    "规格串写「芯数待确认」，须人工确认",
                    detail={"local_connector": cl, "peer_connector": cp},
                )
            )

    d.cable_name = "单模光纤" if media == "单模" else "多模光纤"
    prefix = "OM3," if media == "多模" else ""
    core_text = f"{d.qty_cores}芯" if d.qty_cores is not None else "芯数待确认"
    d.spec = f"{pair},{prefix}{core_text},{FIBER_COLOR[media]}"

    # C4 长度档位与上限（本期无长度输入：只记规则引用，不取档位、不判上限）
    d.length_m = ceil_length(length_m, step) if length_m else None
    limits = [m.max_distance_m for m in (module_local, module_peer) if m and m.max_distance_m]
    d.length_limit_m = min(limits) if limits else None
    d.module_local = module_local.model if module_local else ""
    d.module_peer = module_peer.model if module_peer else ""
    d.rule_refs.extend(["C1", "C2", "C3", "C4"])
    if d.length_m is not None and d.length_limit_m and d.length_m > d.length_limit_m:
        d.issues.append(
            Issue(
                "blocking",
                "C4_LENGTH_EXCEEDS_MODULE_LIMIT",
                f"线缆长度 {d.length_m}m 超过模块最大传输距离 {d.length_limit_m}m",
                detail={"length": d.length_m, "limit": d.length_limit_m},
            )
        )
    if not (module_local and module_peer):
        d.issues.append(Issue("warning", "C5_MODULE_NOT_RESOLVED", f"{speed}/{media} 未在光模块字典命中，型号待人工确认"))
    return d


def resolve_modules(entries: list[ModuleEntry], speed: str, media: str) -> ModuleEntry | None:
    return select(entries, speed, media)
