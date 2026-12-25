"""端口表模板库：型号模板优先，缺省用「网络设备默认模板」并按实际配置调整。

模板只提供**样式骨架**（槽位划分、板卡顺序、端口号编排、功能口位置、列结构），
端口数量与速率一律以设备清单「配置」列为准改写。

匹配二级（对应 v2.8 口径）：
  L1 型号模板  —— 模板库显式登记「厂家+型号(+配置变体)」，命中即用
  L2 默认模板  —— 按「端口形态 + 数量」最接近匹配 network_default 模板

调整规则：
  - 数量：模板高速口 8 → 配置 6，只保留 6 行；配置多出则按板卡容量续接
  - 速率：模板低速 10GE → 配置 25GE，速率与封装随配置改写（封装与速率绑定）
  - 框式：板卡数 ≤ 业务槽位数，超出阻塞；每块板卡数量、速率可不同
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter

from .models import STATUS_EMPTY, DeviceType, Port
from .parsers.devices import _package_of

SPEED_RE = re.compile(r"(\d+)\s*\*\s*(GE|10GE|25GE|40GE|100GE|200GE)")
LOW_SPEEDS = ("GE", "10GE", "25GE")
HIGH_SPEEDS = ("40GE", "100GE", "200GE")
CARD_CAPACITY = 48  # 单块业务板卡标准口数上限，超出按多块拆分

FUNCTIONAL_PAT = re.compile(r"^(console|mgmt|管理口)$", re.I)


def _s(v) -> str:
    """单元格值转字符串，0 与空串分开处理（槽位 0 不能退化成空）。"""
    if v is None:
        return ""
    return str(v).strip()


@dataclass
class CardSlot:
    """模板里的一段：一个槽位的一张板卡（或一对功能口）。"""
    slot: str
    card: str                 # 模板原始板卡名，如 "48*10GE\nSFP+"
    kind: str                 # business / functional / empty / control
    speed: str = ""
    port_type: str = ""
    package: str = ""
    count: int = 0
    sep: str = " "            # 板卡名里数量与封装的分隔符（换行或空格）
    suffix: str = ""          # 数量速率之后的封装描述，如 "SFP+" / "QSFP28" / "10/100/1000BASE-T"
    roles: list[str] = field(default_factory=list)   # 功能口的 role 序列

    def card_label(self, count: int, speed: str, port_type: str, package: str) -> str:
        """按配置的数量/速率改写板卡名；速率未变时保留模板封装描述。"""
        if self.kind != "business":
            return self.card
        suffix = self.suffix
        if speed != self.speed and port_type != "电口":
            suffix = package  # 速率变了，封装随速率走（SFP+ → SFP28）
        head = f"{count}*{speed}"
        return f"{head}{self.sep}{suffix}".rstrip() if suffix else head


@dataclass
class PortTemplate:
    """一套端口表模板：盒式一段、框式多槽位。"""
    id: str
    name: str
    form: str                      # cassette / chassis
    slots: list[CardSlot]
    columns: dict[str, str] = field(default_factory=dict)
    header_row: int = 2
    col_widths: dict[str, float] = field(default_factory=dict)
    slot_capacity: int = 0         # 框式业务槽位数，盒式为 0
    source: str = "default_template"   # model_template / default_template
    file: str = ""

    # ---- 匹配用的画像（按业务段汇总，不只看第一段）----
    @property
    def business(self) -> list[CardSlot]:
        return [s for s in self.slots if s.kind == "business"]

    def low_slots(self) -> list[CardSlot]:
        return [s for s in self.business if s.speed in LOW_SPEEDS]

    def high_slots(self) -> list[CardSlot]:
        return [s for s in self.business if s.speed in HIGH_SPEEDS]

    @property
    def low(self) -> CardSlot | None:
        """代表性低速段（用于板卡名格式改写）。"""
        ls = self.low_slots()
        return ls[0] if ls else None

    @property
    def high(self) -> CardSlot | None:
        hs = self.high_slots()
        return hs[0] if hs else None

    @property
    def functional(self) -> list[CardSlot]:
        return [s for s in self.slots if s.kind in ("functional", "control")]

    def profile(self) -> dict:
        ls, hs = self.low_slots(), self.high_slots()
        return {
            "id": self.id,
            "name": self.name,
            "form": self.form,
            "slot_capacity": self.slot_capacity,
            "low": {"count": sum(s.count for s in ls),
                    "speeds": {s.speed: s.count for s in ls},
                    "port_types": sorted({s.port_type for s in ls})} if ls else None,
            "high": {"count": sum(s.count for s in hs),
                     "speeds": {s.speed: s.count for s in hs},
                     "port_types": sorted({s.port_type for s in hs})} if hs else None,
            "functional": sorted({r for s in self.functional for r in s.roles}),
            "source": self.source,
            "file": self.file,
        }


# ---------------------------------------------------------------- 解析

def _merged(ws, row: int, col: int):
    v = ws.cell(row, col).value
    if v is not None:
        return v
    for m in ws.merged_cells.ranges:
        if m.min_row <= row <= m.max_row and m.min_col <= col <= m.max_col:
            return ws.cell(m.min_row, m.min_col).value
    return None


def _port_type_of(card: str, module_type: str, speed: str) -> str:
    if module_type and "电" in str(module_type):
        return "电口"
    text = f"{card} {module_type}"
    if "BASE-T" in text.upper() or "电口" in text:
        return "电口"
    if any(k in text.upper() for k in ("SFP", "QSFP")):
        return "光口"
    return "电口" if speed == "GE" else "光口"


def _split_card(card: str, speed: str) -> tuple[str, str]:
    """板卡名 → (数量与封装之间的分隔符, 封装描述)。"""
    m = SPEED_RE.search(card)
    if not m:
        return " ", ""
    rest = card[m.end():]
    sep = "\n" if rest.startswith("\n") else " "
    return sep, rest.strip()


def parse_template_sheet(ws, tpl_id: str, file: str = "") -> PortTemplate:
    """把一个 Sheet 解析成模板：按「槽位+板卡」连续段切分。"""
    header_row = 0
    columns: dict[str, str] = {}
    for r in range(1, min(ws.max_row, 8) + 1):
        vals = {}
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            if v is not None:
                vals[re.sub(r"\s+", "", str(v))] = get_column_letter(c)
        if "槽位" in vals:
            header_row, columns = r, vals
            break
    if not header_row:
        raise ValueError(f"{ws.title} 未找到表头行（含「槽位」）")

    def col_of(*names: str, default: str) -> str:
        return next((columns[n] for n in names if n in columns), default)

    slot_col = columns["槽位"]
    card_col = col_of("板卡名称", "板卡", default="B")
    port_col = col_of("端口号", default="C")
    mod_col = col_of("端口模块类型", "端口模块", default="D")

    def cell(r: int, letter: str):
        return _merged(ws, r, column_index_from_string(letter))

    slots: list[CardSlot] = []
    seen_empty: set[str] = set()
    cur_key: tuple[str, str] | None = None
    buf: list[tuple[int, str]] = []

    def flush():
        nonlocal buf, cur_key
        if cur_key is None:
            return
        slot_v, card_v = cur_key
        card_text = _s(card_v)
        first_row = buf[0][0] if buf else header_row + 1
        if card_text == "空":
            slots.append(CardSlot(slot=slot_v, card="空", kind="empty"))
        elif FUNCTIONAL_PAT.match(buf[0][1] if buf else "") or FUNCTIONAL_PAT.match(card_text):
            roles = []
            for _, v in buf:
                roles.append("console" if v.strip().lower() == "console" else "mgmt")
            slots.append(
                CardSlot(slot=slot_v, card=card_text,
                         kind="control" if "主控" in card_text else "functional",
                         roles=roles or ["mgmt"], count=len(roles) or 1)
            )
        else:
            m = SPEED_RE.search(card_text)
            speed = m.group(2) if m else ""
            sep, suffix = _split_card(card_text, speed)
            mod = _s(cell(first_row, mod_col))
            pt = _port_type_of(card_text, mod, speed)
            slots.append(
                CardSlot(
                    slot=slot_v,
                    card=card_text,
                    kind="business",
                    speed=speed,
                    port_type=pt,
                    package=_package_of(speed, pt) if speed else "",
                    count=len(buf),
                    sep=sep,
                    suffix=suffix,
                )
            )
        buf = []

    for r in range(header_row + 1, ws.max_row + 1):
        slot_v = _s(cell(r, slot_col))
        card_v = _s(cell(r, card_col))
        if card_v == "空" and slot_v not in seen_empty:
            seen_empty.add(slot_v)
            flush()
            cur_key = None
            slots.append(CardSlot(slot=slot_v, card="空", kind="empty"))
            continue
        port_v = cell(r, port_col)
        if port_v is None:
            continue
        key = (slot_v, card_v)
        if key != cur_key:
            flush()
            cur_key = key
        buf.append((r, str(port_v).strip()))
    flush()

    capacity = 0
    if "槽" in ws.title:
        nums = [int(s.slot) for s in slots if s.slot.isdigit()]
        capacity = max(nums) if nums else 0

    return PortTemplate(
        id=tpl_id,
        name=ws.title,
        form="chassis" if capacity else "cassette",
        slots=slots,
        columns=columns,
        header_row=header_row,
        col_widths={k: round(v.width, 2) for k, v in ws.column_dimensions.items() if getattr(v, "width", None)},
        slot_capacity=capacity,
        file=file,
    )


def load_default_templates(path: str | Path) -> list[PortTemplate]:
    """读取「网络设备默认模板表格.xlsx」：每 Sheet 一套默认模板。"""
    path = Path(path)
    if not path.exists():
        return []
    wb = openpyxl.load_workbook(path, data_only=True)
    out: list[PortTemplate] = []
    for ws in wb.worksheets:
        try:
            tpl = parse_template_sheet(ws, tpl_id=f"NET-DEF-{ws.title}", file=str(path))
        except ValueError:
            continue
        out.append(tpl)
    return out


# ---------------------------------------------------------------- 匹配

def signature(dt: DeviceType) -> dict:
    """设备配置的端口画像：低速池 + 高速池的数量与速率分布。"""
    low = {"count": 0, "port_types": set(), "speeds": {}}
    high = {"count": 0, "port_types": set(), "speeds": {}}
    for spec in dt.ports:
        bucket = high if spec.speed in HIGH_SPEEDS else low
        bucket["count"] += spec.count
        bucket["port_types"].add(spec.port_type)
        bucket["speeds"][spec.speed] = bucket["speeds"].get(spec.speed, 0) + spec.count
    return {"low": low, "high": high, "total": sum(p.count for p in dt.ports)}


def _match_score(sig: dict, tpl: PortTemplate) -> tuple[float, list[str]]:
    """分数越低越接近；返回 (分数, 说明)。按低速池/高速池汇总比对。"""
    notes: list[str] = []
    score = 0.0
    prof = tpl.profile()
    d_low, d_high = sig["low"], sig["high"]
    t_low, t_high = prof["low"], prof["high"]

    if d_low["count"] and t_low:
        if d_low["port_types"] and not (set(t_low["port_types"]) & d_low["port_types"]):
            score += 2.0  # 形态完全不符（电口 vs 光口）
            notes.append(f"低速形态不符：模板 {'、'.join(t_low['port_types'])} / 配置 {'、'.join(sorted(d_low['port_types']))}")
        score += abs(d_low["count"] - t_low["count"]) / max(t_low["count"], 1)
    elif d_low["count"] and not t_low:
        score += 1.5
        notes.append("模板无低速业务板卡")

    if d_high["count"] and t_high:
        score += abs(d_high["count"] - t_high["count"]) / max(t_high["count"], 1)
    elif d_high["count"] and not t_high:
        score += 1.5
        notes.append("模板无高速业务板卡")

    return round(score, 4), notes


def match_template(dt: DeviceType, templates: list[PortTemplate],
                   model_index: dict[str, PortTemplate] | None = None) -> dict:
    """二级匹配：型号模板 → 默认模板按配置画像最接近。"""
    sig = signature(dt)
    key = f"{dt.vendor}{re.sub(r'^(H3C|HUAWEI|华为)\s+', '', dt.model)}".replace(" ", "")
    if model_index and key in model_index:
        tpl = model_index[key]
        return {
            "level": "model_template",
            "template_id": tpl.id,
            "template_name": tpl.name,
            "score": 0.0,
            "notes": [],
            "signature": _sig_view(sig),
            "form": tpl.form,
            "slot_capacity": tpl.slot_capacity,
        }
    scored = sorted(((_match_score(sig, t)[0], _match_score(sig, t)[1], t) for t in templates),
                    key=lambda x: (x[0], x[2].name))
    if not scored:
        return {
            "level": "none",
            "template_id": "",
            "template_name": "",
            "score": None,
            "notes": ["模板库与默认模板均未登记，端口结构按配置直接展开"],
            "signature": _sig_view(sig),
            "form": "",
            "slot_capacity": 0,
        }
    score, notes, tpl = scored[0]
    overridden = _override_notes(sig, tpl)
    return {
        "level": "default_template",
        "template_id": tpl.id,
        "template_name": tpl.name,
        "score": score,
        "notes": notes,
        "overridden": overridden,
        "signature": _sig_view(sig),
        "form": tpl.form,
        "slot_capacity": tpl.slot_capacity,
    }


def _sig_view(sig: dict) -> dict:
    return {
        "low": {"count": sig["low"]["count"], "speeds": sig["low"]["speeds"],
                "port_types": sorted(sig["low"]["port_types"])},
        "high": {"count": sig["high"]["count"], "speeds": sig["high"]["speeds"],
                 "port_types": sorted(sig["high"]["port_types"])},
        "total": sig["total"],
    }


def _override_notes(sig: dict, tpl: PortTemplate) -> list[str]:
    """模板与配置不一致、需按配置改写的项，逐条列明（模板仅供参考）。"""
    out: list[str] = []
    prof = tpl.profile()
    for label, d, t in (("低速", sig["low"], prof["low"]), ("高速", sig["high"], prof["high"])):
        if not t or not d["count"]:
            continue
        for speed, n in sorted(d["speeds"].items()):
            t_n = t["speeds"].get(speed, 0)
            if not t_n:
                out.append(f"{label}速率新增 {speed}（{n} 口，模板未含）")
            elif t_n != n:
                out.append(f"{label} {speed} 端口数 {t_n}→{n}")
        for speed, t_n in sorted(t["speeds"].items()):
            if speed not in d["speeds"]:
                out.append(f"{label}速率 {speed}（{t_n} 口）模板有、配置未声明")
    return out


# ---------------------------------------------------------------- 实例化

def _cassette_display(slot: str, no: int) -> str:
    """盒式固定端口号：整台设备视为 1 个业务槽位（0），从 1 起跨速率连号 → 0/0/N。"""
    return f"{slot or '0'}/0/{no}"


def build_ports_from_template(dt: DeviceType, tpl: PortTemplate) -> tuple[list[Port], list[str]]:
    """按模板骨架 + 配置数量/速率生成端口清单。返回 (端口列表, 说明)。"""
    notes: list[str] = []
    ports: list[Port] = []
    cursor = 1
    has_high = any(s.speed in HIGH_SPEEDS for s in dt.ports)
    low_specs = [s for s in dt.ports if s.speed not in HIGH_SPEEDS]
    high_specs = [s for s in dt.ports if s.speed in HIGH_SPEEDS]

    if tpl.form == "chassis":
        # 框式：主控板（功能口）+ 业务槽位
        control = next((s for s in tpl.slots if s.kind == "control"), None)
        ctrl_card = control.card if control else "主控板"
        # 双主控各有一套 console/MGMT，端口表只列一套并注明
        ctrl_roles = sorted(set(control.roles)) if control else ["console", "mgmt"]
        for role in sorted(ctrl_roles, key=lambda r: 0 if r == "console" else 1):
            # v3.6：功能口无端口号（C 列留空），模块列按角色写 Console / MGMT
            ports.append(Port(slot="", card=ctrl_card, number=cursor, speed="", port_type="",
                              package="", media="", display_no="",
                              role=role, status=STATUS_EMPTY,
                              note="主控板管理口（双主控各一套，此处列一套）", source="rule"))
            cursor += 1
        boards = _chassis_boards(dt)
        if len(boards) > tpl.slot_capacity:
            notes.append(f"业务板卡 {len(boards)} 块 > 槽位数 {tpl.slot_capacity}，须人工确认（不自动裁剪）")
        for i, spec in enumerate(boards):
            slot = str(i + 1)
            label = f"{spec.count}*{spec.speed} {spec.package}".strip()
            for n in range(1, spec.count + 1):
                # v3.6：每块业务板卡内从 1 起独立编号 {slot}/0/{n}，跨板卡不连号
                ports.append(Port(slot=slot, card=label, number=cursor, speed=spec.speed,
                                  port_type=spec.port_type, package=spec.package, media=spec.media,
                                  display_no=f"{slot}/0/{n}", status=STATUS_EMPTY, source="rule"))
                cursor += 1
        return ports, notes

    # 盒式：低速卡（按速率拆）→ 高速卡 → 功能口
    t_low, t_high = tpl.low, tpl.high
    for spec in low_specs:
        base = t_low or CardSlot(slot="0", card="", kind="business", speed=spec.speed,
                                 port_type=spec.port_type, package=spec.package, count=spec.count)
        label = base.card_label(spec.count, spec.speed, spec.port_type, spec.package)
        slot = base.slot or "0"
        for _ in range(spec.count):
            ports.append(Port(slot=slot, card=label, number=cursor, speed=spec.speed,
                              port_type=spec.port_type, package=spec.package, media=spec.media,
                              display_no=_cassette_display(slot, cursor), status=STATUS_EMPTY, source="rule"))
            cursor += 1
    for spec in high_specs:
        base = t_high or CardSlot(slot="0", card="", kind="business", speed=spec.speed,
                                  port_type=spec.port_type, package=spec.package, count=spec.count)
        label = base.card_label(spec.count, spec.speed, spec.port_type, spec.package)
        slot = base.slot or "0"
        for _ in range(spec.count):
            ports.append(Port(slot=slot, card=label, number=cursor, speed=spec.speed,
                              port_type=spec.port_type, package=spec.package, media=spec.media,
                              display_no=_cassette_display(slot, cursor), status=STATUS_EMPTY, source="rule"))
            cursor += 1

    for fs in tpl.functional:
        for role in fs.roles:
            # v3.6：功能口无端口号（C 列留空），模块列按角色写 Console / MGMT
            ports.append(Port(slot=fs.slot or "0", card=fs.card, number=cursor, speed="", port_type="",
                              package="", media="", display_no="",
                              role=role, status=STATUS_EMPTY, note="功能端口", source="rule"))
            cursor += 1
    if not has_high and t_high:
        notes.append("配置未声明高速端口，模板高速板卡未实例化")
    return ports, notes


def _chassis_boards(dt: DeviceType) -> list:
    """框式：按配置逐板卡拆分，单块超过标准口数则续接多块。"""
    out: list = []
    for spec in dt.ports:
        remain = spec.count
        while remain > 0:
            take = min(remain, CARD_CAPACITY)
            out.append(type(spec)(speed=spec.speed, port_type=spec.port_type, package=spec.package,
                                  media=spec.media, count=take))
            remain -= take
    return out


def export_layout(tpl: PortTemplate | None) -> dict | None:
    """模板的列结构摘要，供配置页与校验清单展示。"""
    if not tpl:
        return None
    return {
        "id": tpl.id,
        "name": tpl.name,
        "form": tpl.form,
        "slot_capacity": tpl.slot_capacity,
        "columns": tpl.columns,
        "col_widths": tpl.col_widths,
        "cards": [
            {"slot": s.slot, "card": s.card, "kind": s.kind, "speed": s.speed,
             "port_type": s.port_type, "count": s.count, "roles": s.roles}
            for s in tpl.slots
        ],
    }
