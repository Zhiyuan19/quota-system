"""设备型号规格库：型号级的**物理端口结构**（硬件事实）。

与实配光模块严格分离：
    物理端口 = 交换机端口（固定 / 由业务板卡决定）+ 端口模块（选配）
    实配为空 ≠ 交换机没有端口；无模块的物理端口照样占端口表一行，模块列写「空」。

三层分工（v3.5 起）：
    形态库（form_lib）  = 这类设备的端口**怎么排**：编号法、槽位法、功能口标配、组展开规则
    型号档案（本模块）  = 某型号**排多少**：组数、每组口数、速率、封装、起始号（+ 可覆盖形态项）
    模板库（template_lib）= 表格**长什么样**：列映射、块布局、表头、列宽

型号档案不再逐条重复「编号方式 / 槽位 / 两个功能口 / 功能口排在后面」这些形态级事实，
只登记端口组参数；加载时由 `form_lib.build_card_dicts` 补全并展开成卡片。

v3.6 端口号口径（2026-12-21 业务方）：
    统一 X/X/X 三段式（业务板卡槽位 / 子卡号 / 端口号），从 1 起：
      盒式固定端口（global）  → 整台设备视为 1 个业务槽位 0，端口号跨速率连号：0/0/1..N
      框式/插卡（per_card）    → 每个业务槽位一组，每组从 1 起、跨板卡不连号：{slot}/0/1..n
    功能口（Console）无端口号（C 列留空）；MGMT / COMBO 有号（同按 X/X/X）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .config import FORM_LIB_YAML
from .form_lib import FormSpec, build_card_dicts, get_form, load_form_library
from .models import STATUS_EMPTY, DeviceType, Port

STATUS_AVAILABLE = "available"


@dataclass
class CardSpec:
    seq: int
    name: str
    count: int
    speed: str
    port_type: str
    package: str
    start_no: int
    repeat: int = 1
    roles: list[str] = field(default_factory=list)
    module_speeds: list[str] = field(default_factory=list)
    slot: str = ""
    no_port_number: bool = False    # 功能口（Console）无端口号，真表 C 列为空
    # v3.6：多速率端口（端口可切速率档）+ 支持模块清单（{speed, package}）+ 方向 / 手册原文
    speed_modes: list[str] = field(default_factory=list)
    supported_modules: list[dict] = field(default_factory=list)
    direction: str = ""
    raw: str = ""


@dataclass
class DeviceSpec:
    vendor: str
    model: str
    form: str                       # 粗分类：cassette / chassis（由形态的编号法推出）
    numbering: str                  # global / per_card
    slot: str
    slot_capacity: int
    functional_in_table: bool
    functional_ports: list[dict]
    cards: list[CardSpec]
    status: str = "pending_business_signoff"
    form_id: str = ""               # 形态库 id，如 cassette_fixed / chassis_card
    form_label: str = ""            # 形态中文名，供配置页展示
    form_warnings: list[str] = field(default_factory=list)
    # v3.6：端口号格式与扩展硬件档案
    port_no_format: str = "X/X/X"
    port_no_start: int = 1
    continuous_across_speed: bool = True
    series: str = ""
    category: str = ""
    u_height: float | None = None
    part_numbers: list[dict] = field(default_factory=list)
    start_version: str = ""
    sort_supported: bool = False
    slot_based: bool = False
    supports_cards: list[str] = field(default_factory=list)
    supported_boards: list[dict] = field(default_factory=list)
    business_slots: list[dict] = field(default_factory=list)
    mgmt_slots: list[dict] = field(default_factory=list)
    slots: dict = field(default_factory=dict)
    power_slot_count: int | None = None
    power_modules_default: int | None = None
    power_redundancy: str = ""
    fan_slot_count: int | None = None
    fan_modules_default: int | None = None
    fan_type: str = ""
    numbering_raw: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return _norm(f"{self.vendor}{self.model}")

    @property
    def is_chassis(self) -> bool:
        """框式判定以形态的编号法为准，不靠字符串比较 form 字段。"""
        return self.numbering == "per_card"

    @property
    def total_ports(self) -> int:
        return sum(c.count * c.repeat for c in self.cards)

    def profile(self) -> dict:
        return {
            "vendor": self.vendor,
            "model": self.model,
            "form": self.form,
            "form_id": self.form_id,
            "form_label": self.form_label,
            "numbering": self.numbering,
            "port_no_format": self.port_no_format,
            "port_no_start": self.port_no_start,
            "continuous_across_speed": self.continuous_across_speed,
            "slot_capacity": self.slot_capacity,
            "functional_in_table": self.functional_in_table,
            "total_ports": self.total_ports,
            "form_warnings": self.form_warnings,
            "series": self.series,
            "category": self.category,
            "u_height": self.u_height,
            "part_numbers": self.part_numbers,
            "start_version": self.start_version,
            "slot_based": self.slot_based,
            "supports_cards": self.supports_cards,
            "supported_boards": self.supported_boards,
            "business_slots": self.business_slots,
            "mgmt_slots": self.mgmt_slots,
            "power_slot_count": self.power_slot_count,
            "power_modules_default": self.power_modules_default,
            "fan_slot_count": self.fan_slot_count,
            "fan_modules_default": self.fan_modules_default,
            "cards": [
                {
                    "seq": c.seq,
                    "name": c.name.replace("\n", "/"),
                    "count": c.count,
                    "speed": c.speed,
                    "port_type": c.port_type,
                    "package": c.package,
                    "start_no": c.start_no,
                    "repeat": c.repeat,
                    "roles": c.roles,
                    "speed_modes": c.speed_modes,
                    "supported_modules": c.supported_modules,
                    "direction": c.direction,
                    "raw": c.raw,
                }
                for c in self.cards
            ],
            "status": self.status,
        }


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "")).upper().replace("Ｈ３Ｃ", "H3C")


def _strip_vendor_prefix(model: str) -> str:
    return re.sub(r"^(H3C|HUAWEI|华为|新华三)\s*", "", str(model or "").strip(), flags=re.I)


def _as_int(v):
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _as_float(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def load_spec_library(path: str | Path, forms: dict[str, FormSpec] | None = None) -> dict:
    """读取型号规格库，返回 {规范化 key: DeviceSpec}。

    `forms` 为形态库（`form_lib.load_form_library` 的结果）。型号档案里的端口组参数
    先经形态骨架补全（编号法、槽位、功能口标配、功能口位置），再转成 CardSpec。
    不传 `forms` 时自动读取 FORM_LIB_YAML；形态库文件缺失时按 v3.2 旧格式直读 `cards`
    （降级不阻断，但会丢失形态标配的功能口，由告警提示）。
    """
    p = Path(path)
    if not p.exists():
        return {}
    if forms is None:
        forms = load_form_library(FORM_LIB_YAML)
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    defaults = raw.get("defaults") or {}
    out: dict[str, DeviceSpec] = {}
    for m in raw.get("models") or []:
        form_id_raw = str(m.get("form") or "")
        form = get_form(forms or {}, form_id_raw, fallback=str(defaults.get("form") or "cassette_fixed"))
        card_dicts, form_warnings = build_card_dicts(m, form)

        cards = [
            CardSpec(
                seq=int(c.get("seq", i + 1)),
                name=str(c.get("name") or ""),
                count=int(c.get("count") or 0),
                speed=str(c.get("speed") or ""),
                port_type=str(c.get("port_type") or "光口"),
                package=str(c.get("package") or ""),
                start_no=int(c.get("start_no", 1)),
                repeat=int(c.get("repeat", 1)),
                roles=[str(r).upper() for r in (c.get("roles") or [])],
                module_speeds=[str(s) for s in (c.get("module_speeds") or [])],
                slot=str(c.get("slot") or ""),
                no_port_number=bool(c.get("no_port_number")),
                speed_modes=[str(s) for s in (c.get("speed_modes") or [])],
                supported_modules=[
                    {"speed": str(x.get("speed") or ""), "package": str(x.get("package") or "")}
                    for x in (c.get("supported_modules") or [])
                    if isinstance(x, dict)
                ],
                direction=str(c.get("direction") or ""),
                raw=str(c.get("raw") or ""),
            )
            for i, c in enumerate(card_dicts)
        ]

        # 覆盖优先级：型号档案 > 形态骨架 > 库缺省。型号档案通常只留 form + groups，
        # 其余从形态继承；需要特例时（如某型号确有 4 个功能口）才在型号级覆盖。
        numbering = str(
            m.get("numbering")
            or (form.numbering if form else "")
            or defaults.get("numbering")
            or "global"
        )
        slot = str(m.get("slot") if m.get("slot") is not None else (form.slot if form else defaults.get("slot", "0")))
        slot_capacity = int(
            m.get("slot_capacity") if m.get("slot_capacity") is not None
            else (form.slot_capacity if form else 1)
        )
        fit = m.get("functional_in_table")
        if fit is None:
            fit = form.functional_in_table if form else True
        # 型号显式给了 functional_ports（含空列表）就用型号的，否则用形态标配
        if "functional_ports" in m:
            functional_ports = list(m.get("functional_ports") or [])
        else:
            functional_ports = list(form.functional_ports) if form else []

        power = m.get("power") or {}
        fan = m.get("fan") or {}
        pwr_default = _as_int(m.get("power_modules_default"))
        if pwr_default is None:
            pwr_default = _as_int(power.get("power_modules_default"))
        fan_default = _as_int(m.get("fan_modules_default"))
        if fan_default is None:
            fan_default = _as_int(fan.get("fan_modules_default"))
        pwr_slots = _as_int(power.get("slot_count"))
        fan_slots = _as_int(fan.get("slot_count"))

        spec = DeviceSpec(
            vendor=str(m.get("vendor") or ""),
            model=str(m.get("model") or ""),
            # 粗分类由形态编号法推出：板卡内编号 → 框式
            form="chassis" if numbering == "per_card" else "cassette",
            numbering=numbering,
            slot=slot,
            slot_capacity=slot_capacity,
            functional_in_table=bool(fit),
            functional_ports=functional_ports,
            cards=cards,
            status=str(m.get("status") or raw.get("status") or "pending_business_signoff"),
            form_id=form.id if form else "",
            form_label=form.label if form else "",
            form_warnings=form_warnings,
            port_no_format=str(m.get("port_no_format") or (form.port_no_format if form else "X/X/X")),
            port_no_start=int(m.get("port_no_start") or (form.port_no_start if form else 1)),
            continuous_across_speed=bool(
                m.get("continuous_across_speed")
                if m.get("continuous_across_speed") is not None
                else (form.continuous_across_speed if form else True)
            ),
            series=str(m.get("series") or ""),
            category=str(m.get("category") or ""),
            u_height=_as_float(m.get("u_height")),
            part_numbers=list(m.get("part_numbers") or []),
            start_version=str(m.get("start_version") or ""),
            slot_based=bool(m.get("slot_based")),
            supports_cards=[str(x) for x in (m.get("supports_cards") or [])],
            supported_boards=list(m.get("supported_boards") or []),
            business_slots=list(m.get("business_slots") or []),
            mgmt_slots=list(m.get("mgmt_slots") or []),
            slots=dict(m.get("slots") or {}),
            power_slot_count=pwr_slots,
            power_modules_default=pwr_default,
            power_redundancy=str(power.get("redundancy") or ""),
            fan_slot_count=fan_slots,
            fan_modules_default=fan_default,
            fan_type=str(fan.get("type") or ""),
            numbering_raw=str(m.get("numbering_raw") or ""),
        )
        out[spec.key] = spec
    return out


def find_spec(lib: dict, vendor: str, model: str) -> DeviceSpec | None:
    """按「厂家 + 型号」匹配；型号去厂商前缀与空格，大小写不敏感。"""
    if not lib:
        return None
    m = _strip_vendor_prefix(model)
    for key in (_norm(f"{vendor}{m}"), _norm(m), _norm(f"H3C{m}"), _norm(f"新华三{m}")):
        if key in lib:
            return lib[key]
    # 退化：只比型号
    for spec in lib.values():
        if _norm(spec.model) == _norm(m):
            return spec
    return None


def _port_display(slot: str, subcard: str, no: int) -> str:
    """端口号统一 X/X/X 三段式。"""
    return f"{slot or '0'}/{subcard or '0'}/{no}"


def physical_ports(spec: DeviceSpec, dt: DeviceType | None = None) -> tuple[list[Port], list[str]]:
    """展开型号的**全部物理端口**（模块字段留空，由 inventory 挂载）。

    行数 = 物理端口总数，与实配模块数无关。
    端口号（display_no）统一 X/X/X、从 1 起：
      盒式固定（global）：整台设备视为 1 个业务槽位 0 → 0/0/1..N（跨速率连号）
      框式/插卡（per_card）：每个业务槽位一组 → {slot}/0/1..n（跨板卡不连号）
      功能口（Console）无端口号；MGMT / COMBO 有号（X/X/X）。
    """
    ports: list[Port] = []
    notes: list[str] = []
    cursor = spec.port_no_start
    for card in spec.cards:
        for rep in range(card.repeat):
            if spec.numbering == "per_card":
                # 槽位：主控板（seq=0）不占槽位，业务板按 seq 顺延（同型号多块逐块递增）
                slot = card.slot or (str(card.seq + rep) if card.seq > 0 else spec.slot)
            else:
                slot = card.slot or spec.slot
            is_functional = bool(card.roles) or card.no_port_number
            if spec.numbering == "per_card":
                start = card.start_no
            else:
                # start_no 显式给了就用它；只有缺省/None 才接续 cursor。
                start = card.start_no if card.start_no is not None else cursor
            for i in range(card.count):
                no = start + i
                role = "business"
                if card.no_port_number:
                    disp = ""
                else:
                    disp = _port_display(slot, "0", no)
                if card.roles:
                    role_raw = card.roles[i] if i < len(card.roles) else "COMBO"
                    role = {"MGMT": "mgmt", "CONSOLE": "console", "COMBO": "combo"}.get(role_raw, "business")
                ports.append(
                    Port(
                        slot=slot,
                        card=card.name,
                        number=cursor,
                        speed=card.speed,
                        port_type=card.port_type,
                        package=card.package,
                        media="",
                        display_no=disp,
                        numbering=spec.numbering,
                        role=role,
                        status=STATUS_EMPTY,
                        source="rule",
                        note=role_raw if card.roles else "",
                        speed_modes=list(card.speed_modes),
                        supported_modules=list(card.supported_modules),
                    )
                )
                cursor += 1
            if spec.numbering == "global" and not is_functional:
                # 只有业务口卡片才接续 cursor；功能口卡片不参与连号
                cursor = start + card.count
    if spec.functional_in_table:
        # 功能口已并入主控板卡（roles 指定），此处不再重复追加
        pass
    elif spec.functional_ports:
        notes.append(
            "Console / MGMT 为固化电口，本型号不列入端口表"
            f"（{len(spec.functional_ports)} 个功能口）"
        )
    return ports, notes


def card_summary(spec: DeviceSpec) -> list[dict]:
    """板卡摘要：供配置页展示「多少口、什么形态」。"""
    return spec.profile()["cards"]


MODULE_NON_OPTICAL = ("空", "电口", "Console", "MGMT", "COMBO")


def port_profile(ports) -> dict:
    """单台设备的物理端口画像（v3.0）：物理端口 / 已配模块 / 模块「空」/ 功能口。

    物理端口 = 已配模块 + 模块「空」+ 电口固化 + 功能口，四项之和应等于物理端口总数。
    """
    return {
        "physical_ports": len(ports),
        "with_module": sum(1 for p in ports if p.module and p.module not in MODULE_NON_OPTICAL),
        "empty_module": sum(1 for p in ports if p.module == "空"),
        "copper": sum(1 for p in ports if p.module == "电口"),
        "functional": sum(1 for p in ports if p.role != "business"),
    }
