# -*- coding: utf-8 -*-
"""内容驱动的通用结构化抽取（与文件名 / sheet 名无关）。

不论上传的是标准设计图纸、LLD 详细设计、方案 PPT、查勘表还是厂商配置清单，只要文件里
存在「表头语义明确 + 数据行」的表格，就抽取成统一的事实类别（与
``extract_drawing_facts`` 同构，可被 ``plan_from_facts`` 直接消费）：

  - device_spec          : 设备/物料配置清单（产品型号、产品描述、数量、单位、厂家…）
  - rack_device          : 按机柜列出的设备（机柜编号 / 机架号 + 设备 + 数量 + 高度）
  - rack_slot            : 机柜正视图（机柜/机架 + 设备 + U 位）
  - inband_port          : 交换机端口表 / 带内管理端口表（本端设备/端口 → 对端设备/端口）
  - cable                : 布线表 / 布缆表（从/到、规格、数量、长度…）
  - material             : 耗材表（类型/规格/数量）

识别完全依据表头文字（别名集合）与数据形态，不依赖 sheet 名或 manifest 角色。
PDF 另外支持 ``find_tables``（真实划线表格）与「按行聚类 + 表头分组文本网格」两种还原方式，
可处理并排两张表、合并表头单元格（如「条/组 米/条」）等情况。
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .facts import FactDraft

# --------------------------------------------------------------------------- 文本工具
NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
NUM_ALL_RE = re.compile(r"\d+(?:\.\d+)?")
TAIL_SPEC_RE = re.compile(r"^\s*(\d+)\s*[*×xX]\s*(\d+(?:\.\d+)?)\s*$")
HEIGHT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*U", re.I)
# 设计图纸布线表里由公式/辅助计算产生的列（列1(自)、列2(至)、行1(自)、列差、纵向(m)…），
# 不是语义列，列定位时跳过
_AUX_HEADER_RE = re.compile(r"^(?:列|行)\s*\d+(?:\([^)]*\))?$|^(?:列差|行差|纵向|横向|合计)\(m\)?$|^(?:纵向|横向|列差|行差)$|^高度\(m\)$")


def _s(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).replace("\r", "").replace("\n", " ")
    return re.sub(r"\s+", " ", s).strip()


def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = NUMBER_RE.search(str(v).replace(",", ""))
    return float(m.group()) if m else None


def _nums(v: Any) -> list[float]:
    if v is None:
        return []
    if isinstance(v, (int, float)):
        return [float(v)]
    return [float(x) for x in NUM_ALL_RE.findall(str(v).replace(",", ""))]


def _int(v: Any, default: Optional[int] = None) -> Optional[int]:
    n = _num(v)
    return int(round(n)) if n is not None else default


def _is_empty_row(cells: list[str]) -> bool:
    return not any(str(c or "").strip() for c in cells)


def _clean_header(h: Any) -> str:
    s = _s(h).lower()
    s = s.replace(" ", "").replace("\t", "").replace("\u3000", "")
    s = s.replace("（", "(").replace("）", ")")
    return s


@dataclass
class TableData:
    """统一的表格表示（xlsx/docx/pptx/pdf 都归一到这个结构）。"""

    source: str                      # 定位前缀：sheet:xxx / table:1 / page:4/table:1 / page:4
    sheet_or_page: str = ""
    title: str = ""
    header: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    header_row: int = 1
    meta: dict = field(default_factory=dict)
    score: float = 1.0               # 同类表冲突时的优先级（find_tables > 文本网格）

    def col(self, *aliases: str, after: int = -1) -> Optional[int]:
        """按别名顺序在表头里找列（别名顺序即优先级）：先全等，再包含。

        ``after`` 可跳过表头前 ``after`` 列（用于重复列名，如「自/至」两组都有「机架编号/设备」）。
        设计图纸布线表里的辅助列（``列1(自)``/``列2(至)``/``行1(自)``/``列差``…）不是语义列，
        匹配时跳过，避免「自/至」被包含匹配误命中辅助列。
        """
        norm = [_clean_header(h) for h in self.header]
        start = max(0, int(after))
        for alias in aliases:
            a = _clean_header(alias)
            if not a:
                continue
            for i, h in enumerate(norm):
                if i < start or _AUX_HEADER_RE.match(h or ""):
                    continue
                if h == a:
                    return i
        for alias in aliases:
            a = _clean_header(alias)
            if not a:
                continue
            for i, h in enumerate(norm):
                if i < start or _AUX_HEADER_RE.match(h or ""):
                    continue
                if a in h:
                    return i
        return None

    def cell(self, row: list[str], idx: Optional[int]) -> str:
        if idx is None or idx >= len(row):
            return ""
        return _s(row[idx])


# --------------------------------------------------------------------------- 表头识别
# 每一列的别名（用于：表头行判定 + 列定位）
COLUMN_ALIASES: list[tuple[str, ...]] = [
    # 端口表
    ("本端设备", "本端设备名称"), ("本端设备端口", "本端端口", "本端设备端口号"),
    ("对端设备端口", "对端端口", "对端设备端口号"), ("对端设备机架号", "对端机架"),
    ("对端设备", "对端设备名称"), ("光模块",), ("平面", "网络平面", "业务平面"), ("vlan",),
    # 布线表
    ("线缆名称",), ("线缆规格", "线缆 规格"), ("规格",), ("型号",), ("描述",), ("产品描述",),
    ("配置要求",), ("配置信息",), ("类型",), ("类别",), ("名称",), ("物料",), ("耗材",),
    ("数量", "总数量", "新增数量", "合计数量", "现有数量", "配置数量", "用量"),
    ("单位",), ("备注", "备注1", "说明"), ("距离",), ("长度",), ("米/条",), ("条/组",),
    ("组数",), ("尾纤",), ("超五类线",), ("光缆",), ("线型",), ("是否同机柜",), ("提供方",), ("实施方",),
    ("自", "自机架", "自设备", "起点"), ("至", "至机架", "至设备", "终点"),
    ("从", "从机架", "从设备"), ("到", "到机架", "到设备"),
    # 设备/物料
    ("设备名称", "产品名称", "设备名"), ("设备",), ("设备型号",), ("厂家", "厂商", "品牌", "供应商"),
    ("产品型号",), ("bom", "bom编码", "物料编码", "编码"),
    # 机柜/机架
    ("机柜编号", "机柜号", "机柜", "机列号", "列号", "机列"), ("机架号", "机架编号", "机架"),
    ("u位", "起始u", "起始u位", "所在u", "位置u", "机位", "位置", "slot"),
    ("高度", "u高", "单台高度", "设备大小", "高度u", "占用u数"), ("功耗", "功率", "实耗功率"),
    ("单位",), ("序号",), ("编号",), ("名称",), ("电源", "供电类型"),
    # 其它常见列（页面标题/说明，用于表头判定时排除）
    ("功能",), ("网口",), ("地址",), ("ipv4地址", "ipv6地址"), ("起始ip",), ("结束ip",),
    ("网关",), ("工作环节",), ("安全风险点",), ("处置方案",),
]
_ALL_ALIASES = sorted({_clean_header(a) for group in COLUMN_ALIASES for a in group if a}, key=len, reverse=True)
_DATA_PATTERNS = [
    re.compile(r"^\s*L\d+\s*$", re.I),            # 序号 L1
    re.compile(r"^\s*\d+(\.\d+)?\s*$"),           # 纯数字
    re.compile(r"^\s*\d+\s*[/\\]\s*\d+"),         # 1/0/24
    re.compile(r"^\s*interface\b", re.I),
    re.compile(r"^\s*\d+-\d+\s*$"),               # 01-01
    re.compile(r"^\s*\d+(\.\d+)?\s*[*×xX]\s*\d+"),  # 2*10
]


_HEADER_BLACKLIST = ("负责人", "审核", "审定", "批准", "签名", "图签", "设计", "校对", "日期", "比例",
                     "工程名称", "图号", "阶段", "版本")


def _is_header_label(text: Any) -> bool:
    """判断一个单元格文本是否像「表头列名」：短、无数字、命中列名字典。"""
    s = _s(text)
    if not s or len(s) > 26:
        return False
    if not re.search(r"[\u4e00-\u9fa5A-Za-z]", s):
        return False
    if re.search(r"\d", s):
        return False
    if any(p.search(s) for p in _DATA_PATTERNS):
        return False
    if any(w in s for w in _HEADER_BLACKLIST):
        return False
    low = _clean_header(s)
    if any(a in low for a in _ALL_ALIASES):
        return True
    # 兼容「从(机架编号*设备/端口)」「到(机架编号/设备端口)」这类长表头
    if re.search(r"(机架编号|设备|端口|机柜|机架|线缆)", s) and len(s) <= 26:
        return True
    return False


def _looks_like_table_header(vals: list[str]) -> bool:
    """表头行判定：至少 2 个单元格像列名，且不含数字/数据型单元格。"""
    labels = [v for v in vals if _is_header_label(v)]
    if len(labels) < 2:
        return False
    data_like = 0
    for v in vals:
        s = _s(v)
        if not s:
            continue
        if re.search(r"\d", s) and not _is_header_label(v):
            data_like += 1
    return data_like <= max(1, len(labels) // 3)


def _header_groups(items: list[tuple[float, float, str]]) -> list[list[tuple[float, float, str]]]:
    """把一行 words 按「首列表头」切分成多个并排表头组（用于 PDF 一行两张表）。"""
    first_col_re = re.compile(r"^(本端|布缆|序号|从|自|机列|机柜|机架|设备名称|名称|类型|产品|线缆|编号|配置|项目|物料)")
    groups: list[list[tuple[float, float, str]]] = []
    cur: list[tuple[float, float, str]] = []
    for it in items:
        x0, x1, txt = it[0], it[1], it[-1]
        s = _s(txt)
        if not _is_header_label(s):
            if cur:
                groups.append(cur)
                cur = []
            continue
        if cur and len(cur) >= 2 and first_col_re.search(s):
            groups.append(cur)
            cur = []
        cur.append((x0, x1, s))
    if cur:
        groups.append(cur)
    return [g for g in groups if len(g) >= 2]


# --------------------------------------------------------------------------- 角色识别
ROLE_REQUIRED: dict[str, list[tuple[str, ...]]] = {
    "inband_port": [
        ("本端设备", "本端设备名称", "本端"),
        ("本端设备端口", "本端端口", "本端设备端口号", "端口", "端口号"),
        ("对端设备", "对端设备名称", "对端", "对端机架", "对端设备机架号"),
    ],
    "cable": [
        ("自机架", "从机架", "自(机架", "从(机架", "自/机架", "从/机架", "机架编号*设备", "自设备", "从设备", "从", "自"),
        ("至机架", "到机架", "至(机架", "到(机架", "至/机架", "到/机架", "至设备", "到设备", "到(机架编号", "至", "到"),
    ],
    "rack_device": [
        ("机柜编号", "机柜号", "机架号", "机架编号", "机柜", "机架", "机列号", "机列", "rack"),
        ("设备名称", "设备", "设备型号", "型号", "device"),
    ],
    "rack_slot": [
        ("u位", "起始u", "起始u位", "所在u", "位置u", "机位", "位置", "slot"),
        ("设备名称", "设备", "设备名", "device"),
    ],
    "material": [
        ("类型", "类别", "名称", "物料", "耗材"),
        ("规格", "型号", "规格要求", "描述"),
        ("数量", "用量"),
    ],
}
ROLE_ORDER = ["inband_port", "cable", "rack_device", "rack_slot", "material"]
PORT_HINTS = ("端口", "port", "接口", "interface")


def _exact_col(t: "TableData", *aliases: str, after: int = -1) -> Optional[int]:
    """只在表头里找「列名完全等于别名」的列（跳过辅助列），不做包含匹配。"""
    norm = [_clean_header(h) for h in t.header or []]
    start = max(0, int(after))
    for alias in aliases:
        a = _clean_header(alias)
        if not a:
            continue
        for i, h in enumerate(norm):
            if i < start or _AUX_HEADER_RE.match(h or ""):
                continue
            if h == a:
                return i
    return None


# 复合/带属性前缀的表头不是「通用语义列」：如「磁盘大小/数量」「型号,千兆网口*数量」「CPU型号」
# 「内存类型」「HDD数量」——它们描述的是工勘/统计指标，不是耗材或设备的名称/规格/数量列。
_COMPOSITE_HEADER_RE = re.compile(r"[/,，*×、或]")
_ATTR_PREFIXES = ("cpu", "内存", "磁盘", "硬盘", "hdd", "ssd", "nvme", "raid", "网口", "端口", "槽位",
                  "板卡", "光模块", "显存", "gpu", "显卡", "电源", "风扇", "峰值", "平均")
_NOTE_TAIL_RE = re.compile(r"^(?:\([^)]*\)|（[^）]*）)+$")


def _simple_col(t: "TableData", *aliases: str, after: int = -1) -> Optional[int]:
    """语义列定位（比 ``col`` 严格，避免复合表头误命中）：

    1. 先精确等于别名；
    2. 再允许「别名 + 括号注释」（如 ``数量（台）``、``设备名称(必填)``）；
    3. 拒绝复合表头（含 ``/ , *`` 等分隔）与带属性前缀的指标列（``磁盘型号``/``CPU型号``/``HDD数量``）。
    """
    idx = _exact_col(t, *aliases, after=after)
    if idx is not None:
        return idx
    norm = [_clean_header(h) for h in t.header or []]
    start = max(0, int(after))
    for alias in aliases:
        a = _clean_header(alias)
        if not a:
            continue
        for i, h in enumerate(norm):
            if i < start or _AUX_HEADER_RE.match(h or ""):
                continue
            if not h or _COMPOSITE_HEADER_RE.search(h) or h.startswith(_ATTR_PREFIXES):
                continue
            if h.startswith(a) and _NOTE_TAIL_RE.match(h[len(a):] or ""):
                return i
    return None


def score_table_roles(t: TableData) -> dict[str, int]:
    scores: dict[str, int] = {}
    if len(t.header) < 2 or not t.rows:
        return scores
    hdr_join = " ".join(_clean_header(h) for h in t.header)
    for role, groups in ROLE_REQUIRED.items():
        if role in ("material", "rack_slot"):
            # 耗材/机位表要求「通用语义列」命中，拒绝工勘汇总类复合列（磁盘型号/磁盘大小/数量/机架位置）
            hit = sum(1 for aliases in groups if _simple_col(t, *aliases) is not None)
        else:
            hit = sum(1 for aliases in groups if t.col(*aliases) is not None)
        if hit < len(groups):
            continue
        if role == "inband_port" and not any(k in hdr_join for k in PORT_HINTS):
            continue
        if role == "cable" and not (t.col("自", "从", "from") is not None or t.col("至", "到", "to") is not None):
            continue
        if role == "rack_device":
            if t.col("数量", "qty") is None and t.col("设备", "device") is None:
                continue
        scores[role] = hit
    return scores


def pick_role(t: TableData) -> Optional[str]:
    scores = score_table_roles(t)
    if not scores:
        return None
    # 配置清单/设备清单（自带「型号/设备名称 + 数量/总数量」）优先归为 device_spec，
    # 避免被泛化的 material 规则抢走（material 只在没有设备/型号语义时才算）
    hdr_labels = [_clean_header(h) for h in t.header or []]
    has_dev = any(h in ("设备名称", "设备", "设备型号", "产品型号", "产品描述", "配置要求") for h in hdr_labels)
    has_mat = any(h in ("类型", "类别", "耗材类型", "物料名称") for h in hdr_labels)
    if scores.get("material") and has_dev and not has_mat:
        scores.pop("material", None)
    # 「机柜/机架 + 设备」两组之外，若表头还同时含「机房/局点/地市/地址」等且没有任何数量/高度列，
    # 多半是机房清单/查勘清单（机架空列 + 服务器类型/交换机列是备注描述），不是机柜设备表
    if scores.get("rack_device"):
        qty_hit = t.col("数量", "qty", "台数") is not None
        place_hit = any(k in " ".join(hdr_labels) for k in ("机房", "局点", "地市", "地址", "位置"))
        if place_hit and not qty_hit:
            scores.pop("rack_device", None)
    if not scores:
        return None
    for role in ROLE_ORDER:
        if scores.get(role):
            return role
    return None


# --------------------------------------------------------------------------- 端口表
def _norm_port(port: str) -> str:
    return _s(port)


def _strip_serial(text: str) -> str:
    """去掉布缆序号前缀：「L1 01-06*xxx」「L1 01-01*CE5855-1 1/0/17」→ 去掉 "L1 "。"""
    s = _s(text)
    s = re.sub(r"^L\d+\s+", "", s, flags=re.I)
    s = re.sub(r"^\d{1,3}\s+(?=\d{1,3}[-_/]\d{1,3}\s*[*×xX])", "", s)
    return s.strip()


def _split_rack_device(text: str) -> tuple[str, str]:
    """从「01-06*C36E--存储节点-6 SLOT4-1」「0101机柜 C36E--存储节点1」拆出 (机架号, 设备名)。"""
    s = _strip_serial(text)
    if not s:
        return "", ""
    m = re.match(r"^([A-Za-z]?\d{1,3}[-_/]\d{1,3}(?:[-/]\d{1,3})?)\s*[*×xX]\s*(.+)$", s)
    if m:
        return m.group(1), m.group(2).strip()
    m = re.match(r"^([A-Za-z]?\d{1,3}[-_/]?\d{0,3})\s*机柜\s*[-—*]?\s*(.+)$", s)
    if m:
        return m.group(1), m.group(2).strip()
    m = re.match(r"^机柜\s*([A-Za-z]?\d{1,3}[-_/]\d{1,3})\s*[*×xX\-\s]*(.+)$", s)
    if m:
        return m.group(1), m.group(2).strip()
    return "", s


def _trailing_port(text: str) -> str:
    """从对端设备名尾部拆出端口口径：SLOT4-1 / 1/0/24 / mgmt / ETH / 1口。"""
    s = _s(text)
    if not s:
        return ""
    m = re.search(r"\s+((?:SLOT|slot)\s*\d+[-/]\d+)\s*$", s)
    if m:
        return m.group(1)
    m = re.search(r"\s+(\d+/\d+/\d+(?:（[^）]+）)?)\s*$", s)
    if m:
        return m.group(1)
    m = re.search(r"\s+(mgmt|MGMT|Mgmt|ETH|eth)\s*$", s)
    if m:
        return m.group(1)
    m = re.search(r"\s+([A-Za-z][A-Za-z0-9/.\-]*\d[A-Za-z0-9/.\-]*)\s*$", s)
    if m and not re.search(r"[\u4e00-\u9fa5]", m.group(1)):
        return m.group(1)
    return ""


def _port_rows(t: TableData) -> list[dict]:
    li = t.col("本端设备", "本端设备名称", "本端", "localdevice")
    if li is None:
        li = t.col("设备名称", "设备")
    lp = t.col("本端设备端口", "本端端口", "本端设备端口号", "端口", "端口号", "localport")
    pr = t.col("对端设备机架号", "对端机架", "peerrack")
    pd = t.col("对端设备", "对端设备名称", "对端", "peerevice", "peerdevice")
    if pd is None:
        pd = pr
    pp = t.col("对端设备端口", "对端端口", "对端端口号", "peerport")
    mod = t.col("光模块", "模块", "module")
    plane = t.col("平面", "网络平面", "业务平面", "plane")
    vlan = t.col("vlan", "vlan号")
    remark = t.col("备注", "说明", "remark")
    out: list[dict] = []
    last_local = ""
    header_words = {"本端设备", "本端设备端口", "对端设备", "对端设备机架号", "对端设备端口",
                    "光模块", "平面", "vlan", "备注", "序号", "编号"}
    for ri, row in enumerate(t.rows):
        cells = [_s(c) for c in row]
        if _is_empty_row(cells):
            continue
        raw_local = t.cell(row, li)
        if raw_local and raw_local not in header_words and not re.fullmatch(r"\d+(\.\d+)*", raw_local):
            last_local = raw_local
        local_port = t.cell(row, lp)
        if not local_port or not last_local or last_local in header_words or local_port in header_words:
            continue
        if any(x in local_port for x in ("…", "...", "省略", "示例")):
            continue
        if not re.search(r"\d", local_port):
            continue
        raw_peer = t.cell(row, pd)
        peer_rack = t.cell(row, pr)
        peer_port = t.cell(row, pp)
        peer_rack_raw, peer_dev = _split_rack_device(raw_peer)
        if (not peer_rack) or peer_rack == raw_peer:
            peer_rack = peer_rack_raw
        elif peer_rack and not peer_dev:
            peer_dev = peer_rack
        if not peer_dev:
            peer_dev = raw_peer
        if not peer_port:
            tail = _trailing_port(peer_dev)
            if tail:
                peer_port = tail
                peer_dev = peer_dev[: -len(tail)].strip(" -—、,，")
        if not (peer_dev or peer_rack or peer_port):
            continue
        vals = {
            "local_device": last_local, "local_port": _norm_port(local_port),
            "peer_rack": peer_rack, "peer_device": peer_dev.removesuffix(" 口").strip(),
            "peer_port": peer_port, "module": t.cell(row, mod),
            "plane": t.cell(row, plane), "vlan": t.cell(row, vlan),
            "remark": t.cell(row, remark),
        }
        if not vals["peer_device"] and vals["peer_rack"]:
            vals["peer_device"] = vals["peer_rack"]
        out.append({"vals": vals, "row": ri + 1})
    return out


# --------------------------------------------------------------------------- 布线 / 布缆表
def _split_endpoint(cell: str) -> tuple[str, str]:
    """「01-06*C36E--存储节点-6 SLOT4-1」→ ("01-06", "C36E--存储节点-6 SLOT4-1")。"""
    s = _s(cell)
    if not s:
        return "", ""
    return _split_rack_device(s)


def _cable_name_default(t: TableData) -> str:
    title = t.title or ""
    joined_header = " ".join(t.header or [])
    for kw in ("地线", "光缆", "尾纤", "网线", "跳线"):
        if kw in title:
            return kw
    for kw in ("尾纤", "超五类线", "光缆", "六类", "网线", "跳线"):
        if t.col(kw) is not None:
            return kw
    # 规格列里出现 ZRVV/BV/黄绿双色 → 地线
    if re.search(r"(ZRVV|BVR|BV\b|黄绿双色|接地)", title + " " + joined_header):
        return "地线"
    return "线缆"


def _is_serial_only(text: str) -> bool:
    """单元格是否只是布缆序号（L1 / 1 / 序号 / 布缆 序号）。"""
    s = _s(text)
    return bool(re.fullmatch(r"(?i)L?\d{1,3}|序号|布缆\s*序号|布缆", s))


def _split_port_device(text: str) -> tuple[str, str]:
    """「1/0/17 01-06*C36E--存储节点-6 mgmt」→ ("1/0/17", "01-06*C36E--存储节点-6 mgmt")。"""
    s = _s(text)
    if not s:
        return "", ""
    s = _strip_serial(s)
    m = re.match(r"^(\d+/\d+/\d+(?:（[^）]+）)?)\s+(.+)$", s)
    if m:
        return m.group(1), m.group(2).strip()
    m = re.match(r"^(.+?)\s+(\d+/\d+/\d+(?:（[^）]+）)?)$", s)
    if m:
        return m.group(2), m.group(1).strip()
    return "", s


def _cable_rows(t: TableData) -> list[dict]:
    name = t.col("线缆名称", "线缆")
    spec = t.col("线缆规格", "线缆 规格", "规格", "型号", "线型")
    qty = t.col("数量", "数量(条)", "(条)")
    group_n = t.col("组数")
    per_group = t.col("条/组")
    length = t.col("距离", "(m)", "米/条", "长度")
    tail = t.col("尾纤", "超五类线", "光缆")
    from_col = t.col("自机架", "从(机架编号*设备/端口)", "从(机架编号*设备/端口)", "自 / 机架编号",
                     "从 / 机架编号", "自(机架", "从(机架", "起点", "从机架", "从", "自")
    to_col = t.col("至机架", "到(机架编号/设备端口)", "到(机架编号", "至 / 机架编号",
                   "到 / 机架编号", "至(机架", "到(机架", "终点", "到机架", "至", "到")
    # 两行表头合并后（自/至 组头 → 机架编号/设备 各两列）：按「机架编号/机架号」两次出现定位
    if from_col is None:
        from_col = t.col("自机架编号", "自机架号", "从机架编号", "从机架号",
                         "机架编号", "机架号", "机柜编号", "机柜号", "机架", "机柜")
    if to_col is None:
        if from_col is not None:
            to_col = t.col("至机架编号", "至机架号", "到机架编号", "到机架号",
                           "机架编号", "机架号", "机柜编号", "机柜号", "机架", "机柜",
                           after=from_col + 1)
        else:
            to_col = t.col("至机架编号", "至机架号", "到机架编号", "到机架号",
                           "机架编号", "机架号", "机柜编号", "机柜号", "机架", "机柜")
    from_dev = t.col("自设备", "自 / 设备", "始端设备", "源设备")
    if from_dev is None and from_col is not None:
        # 两行表头合并后，「自」组的「设备」列：紧邻「自」机架列之后（仅接受纯设备名列）
        cand = t.col("设备", "设备名称", after=from_col + 1)
        if cand is not None and _clean_header(t.header[cand] or "") in ("设备", "设备名称", "自设备", "从设备"):
            from_dev = cand
    to_dev = t.col("至设备", "至 / 设备", "对端设备", "末端设备", "目标设备")
    if to_dev is None and to_col is not None:
        cand = t.col("设备", "设备名称", after=to_col + 1)
        if cand is not None and _clean_header(t.header[cand] or "") in ("设备", "设备名称", "至设备", "到设备"):
            to_dev = cand
    # 设计图纸式布线表的「自 / 至」往往分别是「机架号」与「设备名」两列：这里记下设备列，
    # 后面按值是否为机架号在 机架/设备 之间归位
    from_dev_col = from_dev if from_dev is not None and _clean_header(t.header[from_dev] or "") in (
        "设备", "设备名称", "自设备", "从设备") else None
    to_dev_col = to_dev if to_dev is not None and _clean_header(t.header[to_dev] or "") in (
        "设备", "设备名称", "至设备", "到设备") else None
    remark = t.col("备注", "备注1", "说明", "remark")
    if from_col is None and to_col is None:
        return []
    default_name = _cable_name_default(t)
    # 规格列的折叠表头（如「ZRVV 1KV-」）被识别成 title 时，从 title 里取规格
    title_spec = ""
    if t.title and re.search(r"(ZRVV|BVR|ZR-|RVV|RVVP|KV-|mm2|mm²|×\d)", t.title, re.I):
        title_spec = _s(t.title)
    for h in (t.header or []):
        if h and re.search(r"(ZRVV|BVR|ZR-|RVV|RVVP|KV-|mm2|mm²|×\d)", h, re.I):
            title_spec = _s(t.title + " " + h) if t.title and t.title not in h else _s(h)
            break
    out: list[dict] = []
    for ri, row in enumerate(t.rows):
        cells = [_s(c) for c in row]
        if _is_empty_row(cells):
            continue
        joined = " ".join(x for x in cells if x)
        if any(w in joined for w in ("布缆序号", "布缆 序号", "合计", "小计", "总计", "设计总负责人",
                                     "单项负责人", "项目负责人", "审核", "审定", "图签",
                                     "广东南方电信规划", "序号")):
            if not (re.search(r"\d+/\d+", joined) and re.search(r"\d+-\d+", joined)):
                continue
        seq = t.cell(row, from_col)
        tgt = t.cell(row, to_col)
        if not seq and not tgt:
            continue
        # 只要一侧有数据时「到」列可能只有设备，仍尝试拆分；序号列必须像端点（含机架号或设备）
        if not seq or _is_serial_only(seq):
            if not tgt:
                continue
            seq, tgt = tgt, seq
        if not seq:
            continue
        # 自侧：「L1 01-01*CE5855-1 1/0/17」可能把端口挤在同一列
        src = _strip_serial(seq)
        f_port, src_rest = _split_port_device(src)
        if f_port:
            src = src_rest
        f_rack, f_dev = _split_endpoint(src)
        # 至侧：「1/0/17 01-06*C36E--存储节点-6 mgmt」端口在前
        dst = _strip_serial(tgt)
        t_port, dst_rest = _split_port_device(dst)
        if t_port:
            dst = dst_rest
        t_rack, t_dev = _split_endpoint(dst)
        # 独立两列（自机架编号 / 自设备、至机架编号 / 至设备）：机架列只写机架号（如 5-2、01-01），
        # 设备列只写设备名，这里把机架列的值认作机架
        if from_dev_col is not None and from_col is not None and from_dev_col != from_col:
            if re.fullmatch(r"[A-Za-z]?\d{1,3}[-_/]\d{1,3}(?:[-_/]\d{1,3})?", src):
                f_rack, f_dev = src, ""
        if to_dev_col is not None and to_col is not None and to_dev_col != to_col:
            if re.fullmatch(r"[A-Za-z]?\d{1,3}[-_/]\d{1,3}(?:[-_/]\d{1,3})?", dst):
                t_rack, t_dev = dst, ""
        dev_hint = ""
        if from_dev is not None:
            v = t.cell(row, from_dev)
            if v:
                f_dev = v.strip()
                if from_dev_col is not None and from_col is not None and from_dev_col != from_col:
                    # 独立的「自机架编号 / 自设备」两列：机架号列已给 f_rack，设备列不再做机架拆分
                    if re.fullmatch(r"[A-Za-z]?\d{1,3}[-_/]\d{1,3}", f_dev) and not f_rack:
                        f_rack, f_dev = f_dev, ""
                else:
                    # 设备列可能仍带机架号前缀/序号（"01-01*CE6855-1 1/0/24"）
                    hr, hd = _split_endpoint(f_dev)
                    if hr and not f_rack:
                        f_rack = hr
                    if hd and hd != f_dev:
                        f_dev = hd
                # 设备列里混入的端口移到 f_port（拼回设备名尾部）
                mp, rest = _split_port_device(f_dev)
                if mp:
                    if not f_port:
                        f_port = mp
                    if rest:
                        f_dev = rest
            if from_dev_col is not None and from_col is not None and from_dev_col != from_col:
                # 「自」列是机架号、「设备」列是设备名：机架号从值里补到 f_rack
                if re.fullmatch(r"[A-Za-z]?\d{1,3}[-_/]\d{1,3}", f_dev or ""):
                    f_rack = f_dev
                    f_dev = ""
                elif f_rack and f_rack == f_dev:
                    f_rack, f_dev = f_rack, ""
        if to_dev is not None:
            v = t.cell(row, to_dev)
            if v:
                t_dev = v.strip()
                hr, hd = _split_endpoint(t_dev)
                if hr and not t_rack:
                    t_rack = hr
                if hd and hd != t_dev:
                    t_dev = hd
                tp, rest = _split_port_device(t_dev)
                if tp:
                    dev_hint = tp
                    t_dev = rest
            if to_dev_col is not None and to_col is not None and to_dev_col != to_col:
                if re.fullmatch(r"[A-Za-z]?\d{1,3}[-_/]\d{1,3}", t_dev or ""):
                    t_rack = t_dev
                    t_dev = ""
                elif t_rack and t_rack == t_dev:
                    t_dev = ""
        if f_port:
            f_dev = (f_dev + " " + f_port).strip()
        if t_port:
            t_dev = (t_dev + " " + t_port).strip()
        elif dev_hint and dev_hint not in t_dev:
            t_dev = (t_dev + " " + dev_hint).strip()
        if not f_dev and not t_dev:
            continue
        if not f_rack and not t_rack and not re.search(r"\d", f_dev + t_dev):
            continue
        # 数量 / 长度：优先 组数×条/组、米/条；合并表头单元格（"2 5"）拆两数
        q, ln = _num(t.cell(row, qty)), _num(t.cell(row, length)) if qty != length else None
        gn = _num(t.cell(row, group_n)) if group_n is not None else None
        pg_cell = t.cell(row, per_group)
        pg_nums = _nums(pg_cell) if per_group is not None else []
        pg = pg_nums[0] if pg_nums else None
        if length is not None and length == per_group and len(pg_nums) >= 2:
            # 表头「条/组 米/条」被合并成一列：单元格内容形如 "2 5"
            pg, ln = pg_nums[0], pg_nums[1]
        elif length is not None and length == per_group and len(pg_nums) == 1:
            ln = None
        tail_v = t.cell(row, tail) if tail is not None else ""
        m_tail = TAIL_SPEC_RE.match(tail_v) if tail_v else None
        if m_tail:
            n_tail, m_tail_len = float(m_tail.group(1)), float(m_tail.group(2))
            if ln is None:
                ln = m_tail_len
            if q is None:
                q = (gn or 1) * n_tail if gn else n_tail
        if q is None and gn is not None and pg is not None:
            q = gn * pg
        if q is None and gn is not None:
            q = gn
        if q is None:
            q = 1
        if q <= 0:
            continue
        spec_v = t.cell(row, spec) if spec is not None else ""
        if spec is not None and _clean_header(t.header[spec]) in ("米/条", "条/组") or (
                spec is not None and re.search(r"(米/条|条/组|长度|距离)", t.header[spec] or "")):
            spec_v = ""  # 规格列其实是长度/数量列，不是线缆规格
        tail_or_remark = tail_v or t.cell(row, remark)
        if not spec_v and title_spec:
            spec_v = title_spec
        # 「多模,LC-LC」「黄绿双色」之类接续线材类型写在备注/尾纤列 → 作为规格
        if (not spec_v or spec_v == tail_v) and tail_or_remark and re.search(r"(多模|单模|LC|SC|FC|双色|超五类|六类|阻燃)", tail_or_remark):
            spec_v = tail_or_remark
        elif not spec_v:
            spec_v = tail_v
        name_v = t.cell(row, name) if name is not None else ""
        if not name_v:
            name_v = default_name
        vals = {
            "线缆名称": name_v, "规格": spec_v,
            "数量": int(q) if float(q).is_integer() else q,
            "距离m": ln,
            "自机架": f_rack, "自设备": f_dev, "至机架": t_rack, "至设备": t_dev,
            "备注": t.cell(row, remark),
        }
        out.append({"vals": vals, "row": ri + 1})
    return out


# --------------------------------------------------------------------------- 机柜设备 / 设备清单 / 耗材 / 机位
def _rack_device_rows(t: TableData) -> list[dict]:
    rack = t.col("机柜编号", "机柜号", "机架号", "机架编号", "机柜", "机架", "机列号", "机列", "rack")
    dev = t.col("设备名称", "设备", "设备型号", "型号", "device")
    model = t.col("厂家型号", "型号", "设备型号", "规格", "model")
    qty = t.col("数量", "数量(台)", "台数", "qty")
    unit = t.col("单位", "unit")
    height = t.col("单台高度", "高度", "u高", "设备大小", "u位", "height")
    remark = t.col("备注", "remark", "说明")
    # 「机架编号」会包含匹配到「机架编号(自)」之类的分组列；真正的 rack_device 表里
    # 机柜号/机架号是精确列名，prefer 精确列（列名完全等于别名之一）
    rack = _exact_col(t, "机柜编号", "机柜号", "机架号", "机架编号", "机柜", "机架", "机列号", "机列", "rack")
    if rack is None:
        rack = t.col("机柜编号", "机柜号", "机架号", "机架编号", "机柜", "机架", "机列号", "机列", "rack")
    if rack is None or dev is None:
        return []
    raw: list[dict] = []
    last_rack = ""
    for ri, row in enumerate(t.rows):
        cells = [_s(c) for c in row]
        if _is_empty_row(cells):
            continue
        r = t.cell(row, rack)
        if r:
            last_rack = r
        d = t.cell(row, dev)
        if not d:
            continue
        joined = " ".join(cells)
        if any(w in joined for w in ("合计", "小计", "总计", "以下空白")):
            continue
        if d in ("设备", "设备名称", "设备型号", "型号") or (r and d == r):
            continue
        m = t.cell(row, model) if model is not None else ""
        qty_v = _num(t.cell(row, qty)) if qty is not None else None
        h_v = _num(t.cell(row, height)) if height is not None else None
        vals = {
            "机柜编号": last_rack, "设备": d,
            "厂家型号": m if m != d else "",
            "数量": int(qty_v) if qty_v else 1,
            "单位": t.cell(row, unit) or "台",
            "单台高度": h_v,
            "备注": t.cell(row, remark),
        }
        raw.append({"vals": vals, "row": ri + 1})
    # 开头的空机柜（机柜列合并、首行未标）用后面第一个非空机柜回填
    first_rack = next((x["vals"]["机柜编号"] for x in raw if x["vals"]["机柜编号"]), "")
    for x in raw:
        if not x["vals"]["机柜编号"]:
            x["vals"]["机柜编号"] = first_rack
    return _fold_rack_components(raw)


_COMPONENT_UNITS = {"块", "个", "条", "根", "片", "只", "对", "米", "盒", "路", "张", "粒"}
_COMPONENT_SPEC_RE = re.compile(r"(硬盘|SSD|HDD|内存|网卡|接口卡|板卡|光模块|跳线|电缆|线缆|电源模块|风扇)")


def _rack_row_is_body(v: dict) -> bool:
    """机柜本体行（综合机柜 2000×600×1200 架）不是设备，不能进功耗表/引用表。"""
    d = _s(v.get("设备"))
    u = _s(v.get("单位"))
    m = _s(v.get("厂家型号"))
    if u == "架":
        return True
    if re.search(r"机柜$", d):
        return True
    return False


def _rack_row_is_component(v: dict) -> bool:
    """设备安装表里挂在整机下的物料行（硬盘/内存等，单位为块/条…）。"""
    u = _s(v.get("单位"))
    m = _s(v.get("厂家型号"))
    if u in _COMPONENT_UNITS:
        return True
    if m and _COMPONENT_SPEC_RE.search(m) and u not in ("台", "套", ""):
        return True
    return False


def _fold_rack_components(raw: list[dict]) -> list[dict]:
    """把「整机 + 其下若干物料子行」折叠成一条机柜设备：物料进 组件 列表、汇总进备注。"""
    out: list[dict] = []
    for item in raw:
        v = item["vals"]
        if _rack_row_is_body(v):
            continue
        prev = out[-1] if out else None
        same = (prev is not None
                and _s(prev["vals"].get("机柜编号")) == _s(v.get("机柜编号"))
                and _s(prev["vals"].get("设备")) == _s(v.get("设备")))
        if same and _rack_row_is_component(v):
            comps = prev["vals"].setdefault("组件", [])
            comps.append({
                "名称": _s(v.get("厂家型号")), "数量": v.get("数量"),
                "单位": _s(v.get("单位")) or "个", "备注": _s(v.get("备注")),
            })
            continue
        if same:
            # 同名整机重复行：合并数量（同机柜同设备）
            try:
                prev["vals"]["数量"] = int(prev["vals"].get("数量") or 0) + int(v.get("数量") or 0)
            except Exception:
                pass
            continue
        out.append({"vals": dict(v), "row": item["row"]})
    for row in out:
        comps = row["vals"].get("组件") or []
        if comps:
            parts = []
            for c in comps:
                note = f"（{c['备注']}）" if c.get("备注") else ""
                parts.append(f"{c['名称']}{c.get('数量', '')}{c.get('单位', '')}{note}")
            summary = "含" + "、".join(parts)
            old = _s(row["vals"].get("备注"))
            row["vals"]["备注"] = (f"{old}；{summary}" if old else summary)[:300]
    return out


# --------------------------------------------------------------------------- 配置清单 BOM 层级
_BOM_LICENSE_RE = re.compile(r"(软件|license|licensing|授权|许可)", re.I)
_BOM_MATERIAL_PATH_RE = re.compile(r"(安装材料|辅材|线缆材料|光跳线|电缆|尾纤)")
_BOM_COMPONENT_PATH_RE = re.compile(r"(硬盘|磁盘|内存|接口卡|板卡|网卡|光模块|电源|风扇|配件)")
_BOM_COMPONENT_DESC_RE = re.compile(
    r"^(光模块|硬盘|SSD|HDD|NVMe|内存|DDR|网卡|接口卡|扩展卡|板卡|光跳线|高速电缆|电缆|电源|风扇|模块)", re.I)
_BOM_GENERIC_SECTION_RE = re.compile(r"(及其组件|组件|配件|材料)$")


def _fmt_qty(x) -> str:
    try:
        f = float(x)
    except Exception:
        return str(x)
    return str(int(round(f))) if abs(f - round(f)) < 0.01 else f"{f:.2f}".rstrip("0").rstrip(".")


def _short_spec(desc: str, limit: int = 60) -> str:
    s = re.sub(r"\([^)]*\)|（[^）]*）", "", _s(desc)).strip()
    return (s or _s(desc))[:limit]


def _bom_device_name(leaf: dict) -> str:
    sg = _s(leaf.get("subgroup"))
    if sg and re.search(r"(节点|服务器|交换机|存储器)", sg) and not _BOM_GENERIC_SECTION_RE.search(sg):
        return sg
    for sec in reversed(leaf.get("numbered") or []):
        if _BOM_GENERIC_SECTION_RE.search(sec):
            continue
        clean = re.sub(r"\(V\d+R\d+[^)]*\)|（V\d+R\d+[^）]*）", "", sec).strip()
        m = re.match(r"^(.*?)交换机\(([^()]*?交换机)\)$", clean)
        if m:
            clean = (m.group(1) + m.group(2)).strip()
        if clean and len(clean) <= 24:
            return clean
    return _s(leaf.get("model"))[:40]


def _classify_bom_leaf(leaf: dict) -> str:
    """按 BOM 的层级/描述判断物料性质：整机 / 组件 / 软件许可 / 安装材料。"""
    path_join = " ".join(leaf.get("path") or [])
    desc = _s(leaf.get("desc"))
    model = _s(leaf.get("model"))
    if _BOM_LICENSE_RE.search(path_join) or re.search(r"(?i)(^|[^a-z])lic([^a-z]|$)", model):
        return "license"
    if _BOM_MATERIAL_PATH_RE.search(path_join) or re.match(r"^(光跳线|高速电缆|电缆|跳线|尾纤)", desc):
        return "material"
    if _BOM_COMPONENT_PATH_RE.search(path_join) or _BOM_COMPONENT_DESC_RE.match(desc):
        return "component"
    return "device"


def _bom_leaves(t: TableData) -> Optional[list[dict]]:
    """把层级式配置清单（序号 1.1/1.1.1 + 分组行 + 叶子物料行）解析成带路径的叶子列表。"""
    seq = _simple_col(t, "序号", "层级", "项次")
    bom = _simple_col(t, "bom", "bom编码", "物料编码", "编码")
    model = _simple_col(t, "产品型号", "型号", "设备型号", "规格", "model")
    desc = _simple_col(t, "产品描述", "配置要求", "配置信息", "描述", "config")
    qty = _simple_col(t, "新增数量", "数量", "总数量", "合计数量", "配置数量", "qty")
    unit = _simple_col(t, "单位", "unit")
    vendor = _simple_col(t, "厂家", "厂商", "品牌", "供应商", "vendor")
    if seq is None or model is None or qty is None:
        return None
    def _bom_cell(r) -> str:
        return t.cell(r, bom) if bom is not None else ""
    has_nested = any(re.fullmatch(r"\d+(\.\d+)+", t.cell(r, seq)) for r in t.rows)
    group_rows = [r for r in t.rows
                  if t.cell(r, model) and not _bom_cell(r) and _num(t.cell(r, qty)) is None and not t.cell(r, desc)]
    if not (has_nested or len(group_rows) >= 2):
        return None
    stack: list[dict] = []
    leaves: list[dict] = []
    for ri, row in enumerate(t.rows):
        if _is_empty_row([_s(c) for c in row]):
            continue
        joined = " ".join(_s(c) for c in row)
        if any(w in joined for w in ("合计", "小计", "总计")):
            continue
        seq_v = t.cell(row, seq)
        bom_v = _bom_cell(row)
        model_v = t.cell(row, model)
        desc_v = t.cell(row, desc)
        q_v = _num(t.cell(row, qty))
        if seq_v and re.fullmatch(r"\d+(\.\d+)*", seq_v):
            label = model_v or desc_v
            if not label:
                continue
            while stack and not stack[-1].get("numbered"):
                stack.pop()
            depth = len(seq_v.split("."))
            while stack and stack[-1]["depth"] >= depth:
                stack.pop()
            stack.append({"depth": depth, "label": label, "numbered": True})
            continue
        if model_v and not bom_v and not desc_v and q_v is None:
            # 无序号的分组行：C36E 节点 / 硬盘 / 可扩展接口卡 / 内存 …
            while stack and not stack[-1].get("numbered"):
                stack.pop()
            depth = stack[-1]["depth"] if stack else 1
            stack.append({"depth": depth, "label": model_v, "numbered": False})
            continue
        if not model_v or q_v is None or q_v <= 0:
            continue
        subgroup = ""
        for s in reversed(stack):
            if not s.get("numbered"):
                subgroup = s["label"]
                break
        leaf = {
            "row": ri + 1, "seq": seq_v, "bom": bom_v, "model": model_v,
            "desc": (desc_v or "")[:400], "qty": int(q_v) if float(q_v).is_integer() else q_v,
            "path": [s["label"] for s in stack],
            "numbered": [s["label"] for s in stack if s.get("numbered")],
            "subgroup": subgroup,
            "vendor": t.cell(row, vendor) if vendor is not None else "",
            "unit": (t.cell(row, unit) if unit is not None else "") or "",
        }
        leaf["rule_role"] = _classify_bom_leaf(leaf)
        leaves.append(leaf)
    return leaves or None


def _bom_rows(t: TableData) -> Optional[list[dict]]:
    """配置清单 → 整机设备 device_spec（组件折进「配置要求」，License / 安装材料分流）。"""
    leaves = _bom_leaves(t)
    if not leaves:
        return None
    n = len(leaves)
    roles = [lf["rule_role"] for lf in leaves]
    parents: list[Optional[int]] = [None] * n
    llm_note = ""
    try:
        from . import llm_struct
        res = llm_struct.classify_bom(leaves)
    except Exception:
        res = None
    if res:
        llm_note = res.get("note") or "llm"
        r_roles, r_parents = res.get("roles"), res.get("parents")
        if (isinstance(r_roles, list) and len(r_roles) == n and isinstance(r_parents, list) and len(r_parents) == n):
            roles = r_roles
            parents = r_parents
    # 组件默认归属：同一顶层章节内最近一台整机
    last_dev: dict[str, int] = {}
    for i, lf in enumerate(leaves):
        root = (lf.get("numbered") or lf.get("path") or ["_"])[0]
        if roles[i] == "component":
            if parents[i] is None or parents[i] >= n or roles[parents[i]] != "device":
                parents[i] = last_dev.get(root)
        elif roles[i] == "device":
            last_dev[root] = i
    items: list[dict] = []
    for i, lf in enumerate(leaves):
        q = lf["qty"]
        if roles[i] == "device":
            comps = [leaves[j] for j in range(n) if roles[j] == "component" and parents[j] == i]
            per: list[str] = []
            for c in comps:
                try:
                    cu = float(c["qty"]) / float(q) if q else c["qty"]
                except Exception:
                    cu = c["qty"]
                per.append(f"{_short_spec(c['desc'] or c['model'])}×{_fmt_qty(cu)}")
            cfg = _s(lf.get("desc"))
            if per:
                cfg = (cfg + "；单台配置：" + "、".join(per)) if cfg else ("单台配置：" + "、".join(per))
            vals = {
                "设备名称": _bom_device_name(lf), "型号": lf["model"], "厂家": lf.get("vendor") or "",
                "总数量": q, "单位": "台", "配置要求": cfg[:800], "BOM编码": lf["bom"],
                "_kind": "device",
            }
            mh = HEIGHT_RE.search(lf.get("desc") or "")
            if mh:
                vals["高度U"] = mh.group(1)
            item = {"vals": vals, "row": lf["row"]}
            if comps:
                item["llm_used"] = bool(llm_note)
            items.append(item)
        elif roles[i] == "license":
            items.append({"vals": {
                "类型": "License", "名称": lf["model"], "规格": f"{lf['model']} {_short_spec(lf.get('desc'))}".strip()[:200],
                "单位": "套", "数量": q, "备注": " / ".join(lf.get("path") or [])[:200], "_kind": "license",
            }, "row": lf["row"]})
        elif roles[i] == "material":
            items.append({"vals": {
                "类型": "安装材料", "规格": f"{_short_spec(lf.get('desc'))}（{lf['model']}）"[:200],
                "单位": "个", "数量": q, "备注": " / ".join(lf.get("path") or [])[:200], "_kind": "material",
            }, "row": lf["row"]})
        elif roles[i] == "component" and parents[i] is not None:
            continue  # 已折进所属整机的「配置要求」
        else:  # 组件未能归属任何整机 → 作为配件耗材单列，避免整机行混入物料
            items.append({"vals": {
                "类型": "组件", "规格": f"{_short_spec(lf.get('desc'))}（{lf['model']}）"[:200],
                "单位": lf.get("unit") or "个", "数量": q, "备注": " / ".join(lf.get("path") or [])[:200],
                "_kind": "material",
            }, "row": lf["row"]})
    return items


def _device_spec_rows(t: TableData) -> list[dict]:
    # 层级式配置清单（序号 1.1/1.1.1 + BOM 编码 + 产品型号）走 BOM 解析：
    # 整机才进设备清单，组件折进「配置要求」，License / 安装材料分流
    if os.environ.get("DESIGN_AGENT_BOM_LAYER", "1") not in ("0", "false", "False"):
        bom_items = _bom_rows(t)
        if bom_items is not None:
            return bom_items
    # 严格语义列：工勘汇总类表（CPU型号/磁盘型号/内存类型/磁盘大小/数量）不应被抽成设备规格
    name = _simple_col(t, "设备名称", "产品名称", "设备名", "名称", "device")
    model = _simple_col(t, "产品型号", "型号", "设备型号", "规格", "model")
    desc = _simple_col(t, "产品描述", "配置要求", "配置信息", "描述", "说明", "config")
    qty = _simple_col(t, "新增数量", "总数量", "数量", "合计数量", "配置数量", "qty")
    unit = _simple_col(t, "单位", "unit")
    vendor = _simple_col(t, "厂家", "厂商", "品牌", "供应商", "vendor")
    height = _simple_col(t, "设备大小", "高度", "u", "u数", "高度u")
    power = _simple_col(t, "功耗", "功率", "功耗w", "实配运行功耗")
    bom = _simple_col(t, "bom", "bom编码", "物料编码", "编码")
    if model is None and name is None:
        return []
    if qty is None:
        return []
    out: list[dict] = []
    for ri, row in enumerate(t.rows):
        cells = [_s(c) for c in row]
        if _is_empty_row(cells):
            continue
        nm = t.cell(row, name) if name is not None else ""
        md = t.cell(row, model) if model is not None else ""
        ds = t.cell(row, desc) if desc is not None else ""
        qv_raw = t.cell(row, qty)
        if not (nm or md):
            continue
        if nm and not md and not ds and not qv_raw:
            continue
        joined = " ".join(cells)
        if any(w in joined for w in ("合计", "小计", "总计")):
            continue
        qv = _num(qv_raw)
        if qv is None or qv <= 0:
            continue
        if md and not nm:
            nm = md
        vals = {
            "设备名称": nm, "型号": md, "厂家": t.cell(row, vendor),
            "总数量": int(qv) if float(qv).is_integer() else qv,
            "单位": t.cell(row, unit) or "台",
            "配置要求": (ds or "")[:300],
        }
        if height is not None:
            v = t.cell(row, height)
            if v:
                vals["高度U"] = v
        elif ds:
            mh = HEIGHT_RE.search(ds)
            if mh:
                vals["高度U"] = mh.group(1)
        if power is not None:
            v = t.cell(row, power)
            if v:
                vals["功耗W"] = v
        if bom is not None:
            v = t.cell(row, bom)
            if v:
                vals["BOM编码"] = v
        out.append({"vals": vals, "row": ri + 1})
    return out


def _material_rows(t: TableData) -> list[dict]:
    # 耗材表用严格语义列：拒绝「磁盘类型/磁盘型号/磁盘大小/数量」「型号,千兆网口*数量」等工勘/统计指标列
    cat = _simple_col(t, "类型", "类别", "耗材类型", "物料名称")
    if cat is None:
        cat = _simple_col(t, "名称", "物料", "耗材")
    spec = _simple_col(t, "规格", "规格要求", "规格型号", "型号")
    unit = _simple_col(t, "单位", "unit")
    qty = _simple_col(t, "数量", "用量", "qty")
    if (cat is None and spec is None) or qty is None:
        return []
    rmk = t.col("备注", "备注1", "说明")
    out: list[dict] = []
    for ri, row in enumerate(t.rows):
        cells = [_s(c) for c in row]
        if _is_empty_row(cells):
            continue
        c = t.cell(row, cat) if cat is not None else ""
        sp = t.cell(row, spec) if spec is not None else ""
        q = _num(t.cell(row, qty))
        if q is None or q <= 0:
            continue
        if not (c or sp):
            continue
        joined = " ".join(cells)
        if any(w in joined for w in ("合计", "小计", "总计")):
            continue
        out.append({"vals": {"类型": c or "耗材", "规格": sp, "单位": t.cell(row, unit) or "个",
                             "数量": q, "备注": t.cell(row, rmk)},
                    "row": ri + 1})
    return out


def _rack_slot_rows(t: TableData) -> list[dict]:
    rack = _simple_col(t, "机柜编号", "机柜号", "机架号", "机架编号", "机柜", "机架", "rack")
    dev = _simple_col(t, "设备名称", "设备", "设备名", "device")
    start_u = _simple_col(t, "起始u", "起始u位", "u位", "所在u", "位置u", "起始位置", "位置", "startu", "slot")
    height = t.col("高度u", "高度", "u高", "高度/u", "占用u数", "height")
    if dev is None or start_u is None:
        return []
    out: list[dict] = []
    last_rack = ""
    for ri, row in enumerate(t.rows):
        cells = [_s(c) for c in row]
        if _is_empty_row(cells):
            continue
        r = t.cell(row, rack) if rack is not None else ""
        if r:
            last_rack = r
        d = t.cell(row, dev)
        if not d:
            continue
        m = re.search(r"(\d{1,2})", t.cell(row, start_u))
        if not m:
            continue
        h_raw = t.cell(row, height) if height is not None else ""
        hm = HEIGHT_RE.search(h_raw or "")
        vals = {"rack": last_rack, "device": d, "start_u": int(m.group(1)),
                "height_u": int(hm.group(1)) if hm else 1}
        out.append({"vals": vals, "row": ri + 1})
    return out


# --------------------------------------------------------------------------- 表格 → 事实
def extract_from_tables(tables: list[TableData]) -> list[FactDraft]:
    facts: list[FactDraft] = []
    for t in tables:
        if not t.header or not t.rows:
            continue
        role = pick_role(t)
        if role == "inband_port":
            for item in _port_rows(t):
                v = item["vals"]
                facts.append(FactDraft(
                    category="inband_port", name=f"{v['local_device']} {v['local_port']}"[:120],
                    value=json.dumps(v, ensure_ascii=False),
                    evidence=f"{t.source}!r{item['row']}", confidence=0.8 * t.score,
                ))
        elif role == "cable":
            for item in _cable_rows(t):
                v = item["vals"]
                nm = f"{v.get('线缆名称', '')} {v.get('规格', '')}".strip()[:120]
                facts.append(FactDraft(
                    category="cable", name=nm or "线缆", value=json.dumps(v, ensure_ascii=False),
                    evidence=f"{t.source}!r{item['row']}", confidence=0.8 * t.score,
                ))
        elif role == "rack_device":
            for item in _rack_device_rows(t):
                v = item["vals"]
                facts.append(FactDraft(
                    category="rack_device", name=f"{v.get('机柜编号', '')} {v.get('设备', '')}".strip()[:120],
                    value=json.dumps(v, ensure_ascii=False),
                    evidence=f"{t.source}!r{item['row']}", confidence=0.8 * t.score,
                ))
        elif role == "rack_slot":
            for item in _rack_slot_rows(t):
                v = item["vals"]
                facts.append(FactDraft(
                    category="rack_slot", name=f"{v['rack']} {v['device']}"[:120],
                    value=json.dumps(v, ensure_ascii=False),
                    evidence=f"{t.source}!r{item['row']}", confidence=0.75 * t.score,
                ))
        elif role == "material":
            for item in _material_rows(t):
                v = item["vals"]
                facts.append(FactDraft(
                    category="material", name=f"{v.get('类型', '')} {v.get('规格', '')}".strip()[:120],
                    value=json.dumps(v, ensure_ascii=False),
                    evidence=f"{t.source}!r{item['row']}", confidence=0.75 * t.score,
                ))
    return facts


def extract_device_specs(tables: list[TableData]) -> list[FactDraft]:
    """设备/物料配置清单（表头含型号 + 数量，且不属于端口/布线/机柜设备表）。"""
    facts: list[FactDraft] = []
    for t in tables:
        if not t.header or not t.rows:
            continue
        if pick_role(t) in ("inband_port", "cable", "rack_device"):
            continue
        for item in _device_spec_rows(t):
            v = dict(item["vals"])
            kind = v.pop("_kind", "device") or "device"
            ev = f"{t.source}!r{item['row']}"
            if kind == "license":
                facts.append(FactDraft(
                    category="license", name=f"{v.get('名称', '')}".strip()[:120] or "License",
                    value=json.dumps(v, ensure_ascii=False), evidence=ev, confidence=0.72 * t.score,
                ))
            elif kind == "material":
                facts.append(FactDraft(
                    category="material", name=f"{v.get('类型', '')} {v.get('规格', '')}".strip()[:120],
                    value=json.dumps(v, ensure_ascii=False), evidence=ev, confidence=0.6 * t.score,
                ))
            else:
                facts.append(FactDraft(
                    category="device_spec",
                    name=f"{v.get('设备名称', '')} {v.get('型号', '')}".strip()[:120],
                    value=json.dumps(v, ensure_ascii=False), evidence=ev, confidence=0.72 * t.score,
                ))
    return facts


def _dedup_facts(facts: list[FactDraft]) -> list[FactDraft]:
    seen: dict[tuple[str, str, str], FactDraft] = {}
    out: list[FactDraft] = []
    for f in facts:
        key = (f.category, f.name, f.value)
        if key in seen:
            if f.confidence > seen[key].confidence:
                seen[key].confidence = f.confidence
            continue
        seen[key] = f
        out.append(f)
    return out


# --------------------------------------------------------------------------- xlsx / docx / pptx
def tables_from_spreadsheet(path: Path, max_rows: int = 800, max_cols: int = 80) -> list[TableData]:
    """从 xlsx 读可见 sheet 的表格（跳过隐藏 sheet / 隐藏行 / 隐藏列，与 parsers 口径一致）。"""
    import openpyxl
    from openpyxl.utils import get_column_letter

    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    except Exception:
        return []
    tables: list[TableData] = []
    try:
        for ws in wb.worksheets:
            if ws.sheet_state != "visible":
                continue
            hidden_cols = {k.upper() for k, dim in ws.column_dimensions.items() if dim.hidden}
            hidden_rows = {int(k) for k, dim in ws.row_dimensions.items() if dim.hidden}
            max_row = min(ws.max_row, max_rows)
            max_col = min(ws.max_column, max_cols)
            raw: list[tuple[int, list[str]]] = []
            for r in range(1, max_row + 1):
                if r in hidden_rows:
                    continue
                vals = []
                for c in range(1, max_col + 1):
                    col = get_column_letter(c)
                    vals.append("" if col in hidden_cols else _s(ws.cell(r, c).value))
                if any(vals):
                    raw.append((r, vals))
            if not raw:
                continue
            # 表头扫描放宽到前 30 行：标题行/清单抬头（如「1.1 配置清单」含数字，不是表头）
            # 之后仍能找到真正的表头；但含数字的标题行不当作表头
            header_idx = None
            for i, (r, vals) in enumerate(raw[:30]):
                if _looks_like_table_header(vals):
                    header_idx = i
                    break
            if header_idx is None:
                continue
            hr, hvals = raw[header_idx]
            header = [hvals[i] if i < len(hvals) else "" for i in range(max_col)]
            # 两行表头合并：下一行是纯文本列名且当前表头空缺/脏值（如合并单元格带出的编号）
            # 或当前表头是分组头（自/至/从/到，合并单元格首列），用下一行的细列名替换
            body_start = header_idx + 1
            if header_idx + 1 < len(raw):
                nr, nvals = raw[header_idx + 1]
                cont = [(i, v) for i, v in enumerate(nvals) if v]
                def _hdr_like(v: str) -> bool:
                    if _is_header_label(v):
                        return True
                    s = _s(v)
                    if not s or len(s) > 10:
                        return False
                    # 设计图纸布线表的辅助/计算列（列1(自)、行2(至)、纵向(m)、5m档…）
                    if _AUX_HEADER_RE.match(_clean_header(s)):
                        return True
                    if re.match(r"^(?:列|行)\s*\d\s*(?:\([^)]*\))?$", s):
                        return True
                    if re.match(r"^\d+[A-Za-z\u4e00-\u9fa5]{1,3}$", s):
                        return True
                    return False
                if cont and sum(1 for _, v in cont if _hdr_like(v)) >= max(2, int(len(cont) * 0.6)):
                    orig = list(header)
                    group_re = re.compile(r"(?i)^(自|至|从|到|from|to)$")

                    def _group_of(i: int) -> str:
                        """列 i 所属的分组头（自/至/从/到）：左侧最近的非空表头是分组头才成立。"""
                        for j in range(i, -1, -1):
                            txt = _s(orig[j])
                            if not txt:
                                continue
                            return txt if group_re.match(txt) else ""
                        return ""

                    for i, v in cont:
                        if i >= len(header):
                            continue
                        cur = _s(orig[i])
                        if not (not cur or re.search(r"\d", cur) or group_re.match(cur)):
                            continue
                        g = _group_of(i)
                        header[i] = f"{g}{v}" if (g and not _s(v).startswith(g)) else v
                    body_start = header_idx + 2
            title = ""
            for r, vals in reversed(raw[:header_idx]):
                txt = " ".join(v for v in vals if v)
                if txt and len(txt) <= 80:
                    title = txt
                    break
            body_rows = []
            for r, vals in raw[body_start:]:
                row = list(vals) + [""] * max(0, len(header) - len(vals))
                body_rows.append(row[: len(header)])
            if not body_rows:
                continue
            tables.append(TableData(
                source=f"sheet:{ws.title}", sheet_or_page=ws.title, title=title or ws.title,
                header=header, rows=body_rows, header_row=hr,
                meta={"sheet": ws.title, "header_row": hr, "dimension": ws.dimensions},
            ))
    finally:
        try:
            wb.close()
        except Exception:
            pass
    return tables


def tables_from_docx(path: Path) -> list[TableData]:
    try:
        from docx import Document
        d = Document(str(path))
    except Exception:
        return []
    out: list[TableData] = []
    for ti, table in enumerate(d.tables, 1):
        rows = [[_s(c.text) for c in row.cells] for row in table.rows]
        if len(rows) < 2:
            continue
        header = rows[0]
        if not _looks_like_table_header(header):
            continue
        out.append(TableData(source=f"table:{ti}", sheet_or_page=f"table:{ti}", header=header,
                             rows=rows[1:], header_row=1, meta={"table": ti}))
    return out


def _walk_shapes(shapes):
    for sh in shapes:
        yield sh
        if getattr(sh, "shape_type", None) is not None and hasattr(sh, "shapes"):
            try:
                yield from _walk_shapes(sh.shapes)
            except Exception:
                pass


def tables_from_pptx(path: Path) -> list[TableData]:
    try:
        from pptx import Presentation
        prs = Presentation(str(path))
    except Exception:
        return []
    out: list[TableData] = []
    for si, slide in enumerate(prs.slides, 1):
        tno = 0
        for sh in _walk_shapes(slide.shapes):
            if not getattr(sh, "has_table", False):
                continue
            try:
                tbl = sh.table
            except Exception:
                continue
            rows = [[_s(c.text) for c in r.cells] for r in tbl.rows]
            if len(rows) < 2 or not _looks_like_table_header(rows[0]):
                continue
            tno += 1
            title = ""
            try:
                if slide.shapes.title is not None:
                    title = _s(slide.shapes.title.text)
            except Exception:
                pass
            out.append(TableData(source=f"slide:{si}/table:{tno}", sheet_or_page=f"slide:{si}",
                                 title=title, header=rows[0], rows=rows[1:], header_row=1,
                                 meta={"slide": si, "table": tno}))
    return out


# --------------------------------------------------------------------------- PDF
def _cluster_lines(page, y_tol: float = 3.0) -> list[tuple[float, float, list[tuple[float, float, float, str]]]]:
    """按 y 坐标把页面 word 聚成文本行：返回 [(y, x_min, [(x0, x1, xc, text), ...])]。"""
    words = page.get_text("words")  # x0,y0,x1,y1,word,block,line,word_no
    buckets: list[list[tuple[float, float, float, str]]] = []
    for w in words:
        x0, y0, x1, y1, txt = w[0], w[1], w[2], w[3], w[4]
        if not txt.strip():
            continue
        yc = (y0 + y1) / 2.0
        placed = False
        for b in buckets:
            if abs(b[0][0] - yc) <= y_tol:
                b.append((yc, x0, x1, txt))
                placed = True
                break
        if not placed:
            buckets.append([(yc, x0, x1, txt)])
    buckets.sort(key=lambda b: sum(x[0] for x in b) / len(b))
    lines = []
    for b in buckets:
        b.sort(key=lambda x: x[1])
        y = round(sum(x[0] for x in b) / len(b), 1)
        lines.append((y, b[0][1], [(x[1], x[2], (x[1] + x[2]) / 2.0, x[3]) for x in b]))
    return lines


def _split_columns(items: list[tuple[float, float, str]], centers: list[float], max_dist: float = 90.0) -> list[str]:
    cols = [""] * len(centers)
    for x, txt in items:
        best, bestd = 0, 1e9
        for i, c in enumerate(centers):
            d = abs(x - c)
            if d < bestd:
                bestd, best = d, i
        if bestd <= max_dist:
            cols[best] = (cols[best] + " " + txt).strip() if cols[best] else txt
    return cols


def _in_bbox(x: float, y: float, bboxes: list[tuple[float, float, float, float]], margin: float = 2.0) -> bool:
    for x0, y0, x1, y1 in bboxes:
        if x0 - margin <= x <= x1 + margin and y0 - margin <= y <= y1 + margin:
            return True
    return False


# --------------------------------------------------------------------------- PDF 矢量线网格（合并单元格还原）
def _pdf_line_segments(page):
    """收集 PDF 矢量绘图里的水平/垂直线段：h=(x0,x1,y)，v=(x,y0,y1)。"""
    hs: list[tuple[float, float, float]] = []
    vs: list[tuple[float, float, float]] = []
    try:
        drawings = page.get_drawings()
    except Exception:
        return hs, vs
    for it in drawings:
        try:
            items = it.get("items", [])
        except Exception:
            continue
        for item in items:
            try:
                if item[0] == "l":
                    a, b = item[1], item[2]
                    if abs(a.y - b.y) <= 1.0 and abs(a.x - b.x) >= 2:
                        hs.append((min(a.x, b.x), max(a.x, b.x), (a.y + b.y) / 2.0))
                    elif abs(a.x - b.x) <= 1.0 and abs(a.y - b.y) >= 2:
                        vs.append(((a.x + b.x) / 2.0, min(a.y, b.y), max(a.y, b.y)))
                elif item[0] == "re":
                    r = item[1]
                    hs.append((r.x0, r.x1, r.y0))
                    hs.append((r.x0, r.x1, r.y1))
                    vs.append((r.x0, r.y0, r.y1))
                    vs.append((r.x1, r.y0, r.y1))
            except Exception:
                continue
    return hs, vs


def _cluster_vals(vals: list[float], tol: float = 2.0) -> list[float]:
    out: list[list[float]] = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


class _UnionFind:
    def __init__(self, n: int):
        self.p = list(range(n))

    def find(self, x: int) -> int:
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


def _grid_cell_rows(xs: list[float], ys: list[float], hh: list[tuple[float, float, float]],
                    words: list) -> list[list[str]]:
    """按「列 c 的行间横线是否覆盖该列」还原合并单元格，并把跨行文本填充到合并区每一行。"""
    ncol, nrow = len(xs) - 1, len(ys) - 1
    if ncol <= 0 or nrow <= 0:
        return []
    border = [[False] * ncol for _ in range(len(ys))]
    for k in range(len(ys)):
        segs = [h for h in hh if abs(h[2] - ys[k]) <= 2.0]
        for c in range(ncol):
            cx0, cx1 = xs[c], xs[c + 1]
            cov = 0.0
            for x0, x1, _y in segs:
                cov = max(cov, min(x1, cx1) - max(x0, cx0))
            if cov >= 0.6 * (cx1 - cx0):
                border[k][c] = True
    cell_id = [[0] * nrow for _ in range(ncol)]
    spans: list[list[int]] = []
    for c in range(ncol):
        cur = -1
        for r in range(nrow):
            if r == 0 or border[r][c]:
                cur = len(spans)
                spans.append([c, r, r])
            else:
                spans[cur][2] = r
            cell_id[c][r] = cur
    buckets: dict[int, list[tuple[float, float, str]]] = {}
    x0, y0, x1, y1 = xs[0], ys[0], xs[-1], ys[-1]
    for w in words:
        try:
            wx0, wy0, wx1, wy1, txt = w[0], w[1], w[2], w[3], w[4]
        except Exception:
            continue
        xc, yc = (wx0 + wx1) / 2.0, (wy0 + wy1) / 2.0
        if not (x0 - 1 <= xc <= x1 + 1 and y0 - 1 <= yc <= y1 + 1):
            continue
        c = r = None
        for i in range(ncol):
            if xs[i] - 1 <= xc < xs[i + 1] + 1:
                c = i
                break
        for i in range(nrow):
            if ys[i] - 1 <= yc < ys[i + 1] + 1:
                r = i
                break
        if c is None or r is None:
            continue
        buckets.setdefault(cell_id[c][r], []).append((wy0, wx0, str(txt)))
    span_text: dict[int, str] = {}
    for sid, ws in buckets.items():
        ws.sort(key=lambda t: (round(t[0] / 3.0), t[1]))
        span_text[sid] = _s(" ".join(t[2] for t in ws))
    rows: list[list[str]] = []
    for r in range(nrow):
        row = [span_text.get(cell_id[c][r], "") for c in range(ncol)]
        if any(row):
            rows.append(row)
    return rows


def _pdf_ruled_grids(page) -> list[dict]:
    """把页面上由矢量线围成的表格还原成网格（含合并单元格填平）。"""
    hs, vs = _pdf_line_segments(page)
    hs = [h for h in hs if h[1] - h[0] >= 20]
    vs = [v for v in vs if v[2] - v[1] >= 12]
    if len(hs) < 2 or len(vs) < 2:
        return []
    nodes = [("h", *h) for h in hs] + [("v", *v) for v in vs]
    if len(nodes) > 4000:  # 超大 CAD 页面线段过多时放弃网格还原，回退文字行聚类，避免 O(n²) 拖慢解析
        return []
    uf = _UnionFind(len(nodes))
    for i in range(len(nodes)):
        ki, *ai = nodes[i]
        for j in range(i + 1, len(nodes)):
            kj, *aj = nodes[j]
            if ki == "h" and kj == "h":
                if abs(ai[2] - aj[2]) <= 2 and ai[1] >= aj[0] - 3 and aj[1] >= ai[0] - 3:
                    uf.union(i, j)
            elif ki == "v" and kj == "v":
                if abs(ai[0] - aj[0]) <= 2 and ai[2] >= aj[1] - 3 and aj[2] >= ai[1] - 3:
                    uf.union(i, j)
            elif ki != kj:
                h = ai if ki == "h" else aj
                v = aj if ki == "h" else ai
                if h[0] - 3 <= v[0] <= h[1] + 3 and v[1] - 3 <= h[2] <= v[2] + 3:
                    uf.union(i, j)
    groups: dict[int, list[tuple]] = {}
    for i in range(len(nodes)):
        groups.setdefault(uf.find(i), []).append(nodes[i])
    try:
        words = [w for w in page.get_text("words") if str(w[4]).strip()]
    except Exception:
        words = []
    grids: list[dict] = []
    for g in groups.values():
        hh = [x[1:] for x in g if x[0] == "h"]
        vv = [x[1:] for x in g if x[0] == "v"]
        xs = _cluster_vals([x[0] for x in vv])
        ys = _cluster_vals([x[2] for x in hh])
        if len(xs) < 3 or len(ys) < 3:
            continue
        if xs[-1] - xs[0] < 100 or ys[-1] - ys[0] < 40:
            continue
        rows = _grid_cell_rows(xs, ys, hh, words)
        if rows:
            grids.append({"xs": xs, "ys": ys, "bbox": (xs[0], ys[0], xs[-1], ys[-1]), "rows": rows})
    return grids


def _split_grid_header(rows: list[list[str]]) -> Optional[tuple[str, list[str], list[list[str]]]]:
    """从网格行里找表头（支持二阶表头合并）与标题；找不到表头返回 None。"""
    hi = None
    for i, r in enumerate(rows[:4]):
        if _looks_like_table_header(r):
            hi = i
            break
    if hi is None:
        return None
    header = [_s(c) for c in rows[hi]]
    j = hi + 1
    while j < len(rows) and j <= hi + 2 and _looks_like_table_header(rows[j]):
        sub = rows[j]
        for c in range(min(len(header), len(sub))):
            top, low = _s(header[c]), _s(sub[c])
            if not low:
                continue
            if not top:
                header[c] = low
            elif _clean_header(low) != _clean_header(top):
                header[c] = f"{top} {low}"
        j += 1
    body = rows[j:]
    if not any(any(_s(c) for c in r) for r in body):
        return None
    title = ""
    for r in reversed(rows[:hi]):
        txt = " ".join(_s(c) for c in r if _s(c))
        if txt and len(txt) <= 100:
            title = txt
            break
    return title, header, body


def _bbox_overlap(a, b) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    iy = max(0.0, min(ay1, by1) - max(ay0, by0))
    if ix <= 0 or iy <= 0:
        return 0.0
    inter = ix * iy
    area = min(max(1e-6, (ax1 - ax0) * (ay1 - ay0)), max(1e-6, (bx1 - bx0) * (by1 - by0)))
    return inter / area


def _pdf_ruled_tables(page, page_no: int, bboxes: list[tuple[float, float, float, float]]):
    """矢量线网格 → TableData（与 find_tables 结果重叠时跳过，避免重复）。"""
    out: list[tuple[TableData, tuple[float, float, float, float]]] = []
    try:
        grids = _pdf_ruled_grids(page)
    except Exception:
        grids = []
    for gi, g in enumerate(grids):
        bb = g["bbox"]
        if any(_bbox_overlap(bb, b) >= 0.4 for b in bboxes):
            continue
        parsed = _split_grid_header(g["rows"])
        if parsed is None:
            continue
        title, header, body = parsed
        out.append((
            TableData(source=f"page:{page_no}/grid:{gi + 1}", sheet_or_page=f"page:{page_no}",
                      title=title or f"第{page_no}页表{gi + 1}", header=header, rows=body,
                      header_row=1, meta={"page": page_no, "ruled_grid": True}, score=1.0),
            bb,
        ))
    return out


def _text_grid_fragmented(t: TableData) -> bool:
    """文字行聚类表是否被切碎：机柜列大量空行（合并单元格的归属丢失）。"""
    if not t.rows:
        return False
    try:
        role = pick_role(t)
    except Exception:
        role = None
    if role not in ("rack_device", "rack_slot"):
        return False
    rack = _exact_col(t, "机柜编号", "机柜号", "机架号", "机架编号", "机柜", "机架", "机列号", "机列", "rack") \
        if role == "rack_device" else None
    if rack is None:
        rack = 0
    empties = 0
    for r in t.rows:
        if not r or rack >= len(r) or not _s(r[rack]):
            empties += 1
    return empties / max(1, len(t.rows)) >= 0.25


_CODE_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/\-]{4,}")


def _llm_rows_grounded(rows: list[list[str]], page_text: str) -> bool:
    """防幻觉：模型输出的型号/编码类 token（含字母和数字、长度≥5）必须能在页面原文里找到。"""
    flat = re.sub(r"\s+", "", page_text or "").lower()
    if not flat:
        return False
    for row in rows or []:
        for cell in row or []:
            for tok in _CODE_TOKEN_RE.findall(str(cell or "")):
                if (re.search(r"[A-Za-z]", tok) and re.search(r"\d", tok)) and tok.lower() not in flat:
                    return False
    return True


def _maybe_llm_repair_table(page, t: TableData, clip=None) -> TableData:
    """B 层兜底：文字网格切碎时，用视觉模型按表头把整张表重建成规整行列（裁剪表格区域 + 原文校验）。"""
    if os.environ.get("DESIGN_AGENT_LLM_PARSE", "1") in ("0", "false", "False", "off"):
        return t
    if not (t.meta or {}).get("text_grid"):
        return t
    try:
        if not _text_grid_fragmented(t):
            return t
        from . import llm_struct
        pix = page.get_pixmap(clip=clip, dpi=200) if clip else page.get_pixmap(dpi=150)
        png = pix.tobytes("png")
        res = llm_struct.vision_repair_table(png, t.header, t.title)
    except Exception:
        return t
    if not res or not res.get("rows"):
        return t
    try:
        page_text = page.get_text("text") or ""
    except Exception:
        page_text = ""
    if not _llm_rows_grounded(res["rows"], page_text):
        return t  # 有原文里找不到的型号/编码：拒绝整表，回退规则抽取结果
    return TableData(
        source=t.source, sheet_or_page=t.sheet_or_page, title=t.title,
        header=list(res.get("header") or t.header), rows=res["rows"], header_row=t.header_row,
        meta={**(t.meta or {}), "llm_repaired": True}, score=max(t.score, 0.9),
    )


def tables_from_pdf_page(page, page_no: int) -> list[TableData]:
    """从一个 PDF 页面还原表格：find_tables（划线表）+ 表头分组的文本网格（无框线/并排表）。"""
    out: list[TableData] = []
    bboxes: list[tuple[float, float, float, float]] = []
    # 1) find_tables
    try:
        tf = page.find_tables()
        for ti, tb in enumerate(tf.tables, 1):
            rows = [[_s((c or "").replace("\n", " ")) for c in r] for r in tb.extract()]
            rows = [r for r in rows if any(r)]
            if len(rows) < 2:
                continue
            hi = None
            for i, r in enumerate(rows[:4]):
                if _looks_like_table_header(r):
                    hi = i
                    break
            if hi is None:
                continue
            title = ""
            for r in rows[:hi]:
                joined = " ".join(x for x in r if x)
                if joined and len(joined) <= 100:
                    title = joined
            header = rows[hi]
            body = rows[hi + 1:]
            if not body:
                continue
            try:
                bb = tuple(float(v) for v in tb.bbox)
                bboxes.append(bb)  # type: ignore[arg-type]
            except Exception:
                pass
            out.append(TableData(source=f"page:{page_no}/table:{ti}", sheet_or_page=f"page:{page_no}",
                                 title=title or f"第{page_no}页表{ti}", header=header, rows=body,
                                 header_row=hi + 1, meta={"page": page_no, "table": ti}, score=1.0))
    except Exception:
        pass
    # 1.5) 矢量线网格：工程图纸里带框线的表（常含纵向合并的机列号/设备名称）优先按网格还原，
    #      合并单元格按「某列内部无横线」判定并向下填充，避免文字行聚类把归属切错。
    if os.environ.get("DESIGN_AGENT_PDF_GRID", "1") not in ("0", "false", "False"):
        try:
            for _t, _bb in _pdf_ruled_tables(page, page_no, bboxes):
                out.append(_t)
                bboxes.append(_bb)  # 已按网格还原的区域，文本网格不再重复扫描
        except Exception:
            pass
    # 2) 文本网格（表头分组，支持并排多表）
    try:
        lines = _cluster_lines(page)
    except Exception:
        lines = []
    if not lines:
        return out
    # 给每一行做表头分组，记录 header 块
    headers: list[dict] = []
    for idx, (y, xmin, items) in enumerate(lines):
        for g in _header_groups(items):
            x0 = min(a for a, _, _ in g)
            x1 = max(b for _, b, _ in g)
            if x1 - x0 < 30:
                continue
            headers.append({"line": idx, "y": y, "x0": x0, "x1": x1, "items": g})
    if not headers:
        return out
    headers.sort(key=lambda h: (h["line"], h["x0"]))
    used_lines: set[int] = {h["line"] for h in headers}
    for hi_idx, h in enumerate(headers):
        if _in_bbox((h["x0"] + h["x1"]) / 2, h["y"], bboxes):
            continue
        # 列定义来自表头文字本身（每段文字即一列的 x 区间）
        cols: list[dict] = [{"x0": a, "x1": b, "label": t} for a, b, t in h["items"]]
        # 合并紧邻行的表头碎片：「布缆」/「序号」、「米/」/「条」这类竖排/折行表头
        for adj in (h["line"] - 1, h["line"] + 1):
            if adj < 0 or adj >= len(lines) or adj in used_lines:
                continue
            ay, _, aitems = lines[adj]
            if not aitems:
                continue
            sel = [(a, b, t) for a, b, _c, t in aitems
                   if h["x0"] - 30 <= (a + b) / 2 <= h["x1"] + 30]
            if not sel or len(sel) != len(aitems):
                continue
            if any(re.search(r"\d", t) or len(t) > 12 or re.search(r"(表|图|清单|明细|一览)", t)
                   for _, _, t in sel):
                continue
            for a, b, t in sel:
                xc = (a + b) / 2
                hit = None
                for c in cols:
                    if c["x0"] - 4 <= xc <= c["x1"] + 4:
                        hit = c
                        break
                if hit is not None:
                    hit["label"] = (hit["label"] + " " + t).strip()
                    hit["x0"] = min(hit["x0"], a)
                    hit["x1"] = max(hit["x1"], b)
                else:
                    # 未落在任何列表头下的文字（如夹在列间的折叠规格列「ZRVV 1KV- 1×4mm2」）
                    near = None
                    for c in cols:
                        if a <= c["x1"] + 14 and b >= c["x0"] - 14:
                            near = c
                            break
                    if near is not None and near.get("extra"):
                        near["label"] = (near["label"] + " " + t).strip()
                        near["x0"] = min(near["x0"], a)
                        near["x1"] = max(near["x1"], b)
                    else:
                        cols.append({"x0": a, "x1": b, "label": t, "extra": True})
            used_lines.add(adj)
        cols.sort(key=lambda c: c["x0"])
        header = [c["label"] for c in cols]
        # 列边界 = 相邻列表头文字区间的中点；数据 words 按中心落列
        bounds: list[tuple[float, float]] = []
        for i, c in enumerate(cols):
            left = (cols[i - 1]["x1"] + c["x0"]) / 2.0 if i > 0 else c["x0"] - 90
            right = (c["x1"] + cols[i + 1]["x0"]) / 2.0 if i + 1 < len(cols) else c["x1"] + 90
            bounds.append((left, max(left + 1.0, right)))
        hx0 = cols[0]["x0"] - 30
        hx1 = cols[-1]["x1"] + 30
        # 下一个同 x 区的表头行号
        end_line = len(lines)
        for other in headers[hi_idx + 1:]:
            if other["x0"] < h["x1"] + 20 and other["x1"] > h["x0"] - 20:
                end_line = other["line"]
                break
        body_rows: list[list[str]] = []
        last_body_y = h["y"]
        for li in range(h["line"] + 1, end_line):
            if li in used_lines:
                continue  # 已被合并的表头碎片行
            y, xmin, items = lines[li]
            sel = [(xc, t) for a, b, xc, t in items if hx0 <= xc <= hx1]
            if not sel:
                continue
            if any(_in_bbox(xc, y, bboxes) for xc, _ in sel):
                continue
            row = [""] * len(cols)
            for xc, t in sel:
                ci = None
                for i, (left, right) in enumerate(bounds):
                    if left <= xc < right:
                        ci = i
                        break
                if ci is None:
                    best, bestd = None, 1e9
                    for i, c in enumerate(cols):
                        d = abs(xc - (c["x0"] + c["x1"]) / 2.0)
                        if d < bestd:
                            bestd, best = d, i
                    if best is not None and bestd <= 120:
                        ci = best
                if ci is None:
                    continue
                row[ci] = (row[ci] + " " + t).strip() if row[ci] else t
            if not any(row):
                continue
            nonempty = [x for x in row if x]
            # 下一张表的标题行夹在正文里：终止本表
            if len(nonempty) == 1 and len(nonempty[0]) <= 60 and re.search(
                    r"(表（|表\(|一览表|布缆表|安装表|端口表|清单|示意图|平面图)", nonempty[0]):
                break
            body_rows.append(row)
            last_body_y = y
        if not body_rows:
            continue
        title = ""
        for back in range(1, 4):
            if h["line"] - back < 0:
                break
            py, pxmin, pitems = lines[h["line"] - back]
            if (h["line"] - back) in used_lines:
                continue
            psel = [(a, b, xc, t) for a, b, xc, t in pitems if hx0 <= xc <= hx1]
            if not psel or any(_in_bbox(xc, py, bboxes) for _, _, xc, _t in psel):
                continue
            tprev = " ".join(t for _, _, _, t in psel).strip()
            if not tprev or len(tprev) > 100:
                continue
            if re.search(r"(表|图|清单|明细|一览)", tprev) and not _looks_like_table_header([t for *_, t in psel]):
                title = tprev
                break
            if not title and back == 1 and not _looks_like_table_header([t for *_, t in psel]) \
                    and not re.search(r"\d{3,}", tprev):
                title = tprev
        _tbl = TableData(source=f"page:{page_no}", sheet_or_page=f"page:{page_no}",
                         title=title or f"第{page_no}页", header=header, rows=body_rows,
                         header_row=h["line"] + 1, meta={"page": page_no, "text_grid": True}, score=0.85)
        _tbl = _maybe_llm_repair_table(page, _tbl, clip=(hx0 - 8, h["y"] - 16, hx1 + 8, last_body_y + 16))
        out.append(_tbl)
    return out


def tables_from_pdf(path: Path, max_pages: int = 120) -> list[TableData]:
    try:
        import pymupdf as _pdf_mod
    except Exception:
        try:
            import fitz as _pdf_mod  # type: ignore
        except Exception:
            return []
    try:
        pdf = _pdf_mod.open(str(path))
    except Exception:
        return []
    out: list[TableData] = []
    try:
        for i in range(min(pdf.page_count, max_pages)):
            page = pdf.load_page(i)
            try:
                out.extend(tables_from_pdf_page(page, i + 1))
            except Exception:
                continue
    finally:
        try:
            pdf.close()
        except Exception:
            pass
    return out


# --------------------------------------------------------------------------- 统一入口
def extract_generic_tables(path: Path, ext: str) -> tuple[list[TableData], list[FactDraft]]:
    """对任意支持格式做内容驱动的结构化表抽取；返回 (全部表格, 抽取到的事实)。"""
    ext = (ext or "").lower()
    tables: list[TableData] = []
    try:
        if ext in (".xlsx", ".xls"):
            tables = tables_from_spreadsheet(Path(path))
        elif ext == ".docx":
            tables = tables_from_docx(Path(path))
        elif ext == ".pptx":
            tables = tables_from_pptx(Path(path))
        elif ext == ".pdf":
            tables = tables_from_pdf(Path(path))
    except Exception:
        tables = []
    if not tables:
        return [], []
    facts = _dedup_facts(extract_from_tables(tables) + extract_device_specs(tables))
    return tables, facts
