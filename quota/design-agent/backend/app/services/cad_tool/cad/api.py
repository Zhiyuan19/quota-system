"""FastAPI 服务：四模块前端页面 + 配置读取/启停、干跑、一键生成、结果查询。"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import (
    CABLE_MEDIA_LIB_YAML,
    FORM_LIB_YAML,
    GOLDEN_MANIFEST_YAML,
    GOLDEN_RULES_DIR,
    HA_LIB_YAML,
    MODULE_XLSX,
    NET_DEFAULT_TPL_XLSX,
    OPTICAL_MODULE_LIB_YAML,
    PROJECT_INPUT_FILE,
    SPEC_LIB_YAML,
    TEMPLATE_XLSX,
    TOPOLOGY_TXT,
    ProjectInput,
    load_rules,
    output_dir,
)
from .export import export
from .form_lib import load_form_library
from .ha_lib import load_ha_library
from .generation.semantic import default_adapter, review_topology_draft
from .golden import compare_materials
from .parsers.modules import load_dictionary
from .pipeline import run
from .rules import cable as cable_rules
from .rules.compiler import compile_with_gates
from .rules.registry import RuleRegistry
from .spec_lib import load_spec_library, port_profile
from .template_lib import export_layout, load_default_templates

BASE = Path(__file__).resolve().parent.parent
WEB = BASE / "web"
PROJECT_FILE = PROJECT_INPUT_FILE


PORT_RULE_LABELS = {
    "R1_capacity": ("容量硬约束", "按用途分池核算：剩余端口 ≥ 本期所需端口；不足即阻塞告警，不跨池挪用。"),
    "R1a_pool_partition": ("用途分区", "先分区再分配：速率分组 / 端口区间 / 板卡三种形态；高速池仅上联、互联，不可下联。"),
    "R2_rate_chain": ("速率链", "链路速率 = 光模块速率 ≤ 端口速率；三字段独立校验，不自动降速换模块。"),
    "R3_package_match": ("封装匹配", "光模块封装必须与设备端口封装一致（SFP+ 口配 SFP+ 模块），与速率维度正交。"),
    "R4_functional_ports": ("功能端口", "带外管理接 mgmt/ipmi、串口接 console；无独立口时降级用最后一个 GE 电口并标 default_fallback；无剩余 GE 电口则不降级（不跨速率、不用光口），阻断待人工。"),
    "R5_business_port_order": ("业务端口顺序", "池内按号升序、按设备类型连续分块不交叉；框式按板卡 + 类型升序，同一对端多端口跨板卡同端口号。"),
}

CABLE_RULE_LABELS = {
    "C1_connector_module_match": ("连接器与两端模块匹配", "线缆连接器类型必须与两端设备端口模块类型匹配；分光/电两类，电连接器为 RJ45。"),
    "C2_optical_connectors": ("光连接器组合、MPO 同质与芯数一致", "LC/MPO 用于设备侧、FC/SC/ST 用于 ODF；两端自由搭配，MPO 端点必须 MPO（MPO-LC 等混接阻断）；MPO-MPO 两端芯数须一致，不一致阻断，字典未声明芯数写待确认。"),
    "C3_fiber_medium": ("光纤介质与等级", "单模 / 多模；多模默认 OM3，OM4/OM5 本期延后；两端不得单多模混接。"),
    "C4_length_tier_and_limit": ("长度档位与上限", "长度按 5m 一档向上取整；上限 = 两端模块最大传输距离的较小值，超限告警不静默截断。"),
    "C5_dictionary_driven": ("参数字典驱动", "封装/连接器/介质/距离全部由光模块技术参数字典驱动，不硬编码；型号未命中不猜测。"),
}

app = FastAPI(title="通信工程设计辅助工具 · P0", version="0.1.0")

_state: dict[str, Any] = {"rules": load_rules(), "last": None, "project": {}}

if PROJECT_FILE.exists():
    try:
        _state["project"] = json.loads(PROJECT_FILE.read_text(encoding="utf-8"))
    except Exception:
        _state["project"] = {}


class ToggleBody(BaseModel):
    enabled: bool


class GenerateBody(BaseModel):
    project_name: str | None = None
    room: str | None = None
    batch: str | None = None
    supplier: str | None = None
    builder: str | None = None
    redundancy_factor: float | None = None
    power_module_default: int | None = None
    cable_length_step_m: int | None = None
    peer_link_count: int | None = None
    keepalive_count: int | None = None
    ha_tech_default: str | None = None
    # C 方案：使用已确认的语义规则稿（output/topology_drafts/confirmed_rules.json）替代组网描述文本
    use_semantic_rules: bool = False


class SemanticRulesBody(BaseModel):
    """语义规则草稿审阅与确认（宿主 LLM / agent 产出的 ConnectionRule JSON）。"""

    rules: list[dict] | None = None   # 省略 = 重审 output/topology_drafts/draft_rules.json
    confirmed: bool = False           # 只有 True 才生效（人工确认闸门）
    source: str = ""


class UploadItem(BaseModel):
    name: str = ""
    data_b64: str = ""      # xlsx 用 base64
    text: str = ""          # 纯文本（组网描述）直接传文本


class UploadBody(BaseModel):
    devices: UploadItem | None = None    # 设备清单 xlsx
    rack: UploadItem | None = None       # 机架正视 xlsx（可与设备清单同一文件）
    topology: UploadItem | None = None   # 组网描述 txt（或含「组网描述」sheet 的 xlsx）


# 项目基本信息：材料未提供、须人工补录的字段
BASIC_FIELDS = [
    {"id": "room", "label": "机房名称", "required": True, "type": "text",
     "group": "basic", "landing": "布线表「机房」列（从 / 到）", "provided_by": "输入材料未提供",
     "hint": "机架正视只有机柜号，机房名称须人工填写；不填则全表写「待确认」"},
    {"id": "project_name", "label": "项目名称", "required": False, "type": "text",
     "group": "basic", "landing": "输出文件标题、校验清单", "provided_by": "输入材料未提供",
     "hint": "不填按输入文件名"},
    {"id": "batch", "label": "批次 / 范围", "required": False, "type": "text",
     "group": "basic", "landing": "校验清单", "provided_by": "输入材料未提供",
     "hint": "如「一期第一批」，用于局内 / 出局边界说明"},
]

# 项目配置项：默认设置参数（不是业务事实，有规则依据，可改）
CONFIG_FIELDS = [
    {"id": "supplier", "label": "供方（线缆供货单位）", "required": False, "type": "text",
     "group": "config", "landing": "布线表「供方」列", "provided_by": "默认设置参数",
     "hint": "不填写「待确认」"},
    {"id": "builder", "label": "施工方", "required": False, "type": "text",
     "group": "config", "landing": "布线表「施工方」列", "provided_by": "默认设置参数",
     "hint": "不填写「待确认」"},
    {"id": "redundancy_factor", "label": "材料冗余系数", "required": False, "type": "number",
     "default": 1.1, "step": 0.05,
     "group": "config", "landing": "材料表 设备标签 / 线缆标签 / 扎带", "provided_by": "规则参数",
     "hint": "ceil(base × 系数)，缺省 1.1"},
    {"id": "power_module_default", "label": "电源模块缺省数量（个/台）", "required": False, "type": "number",
     "default": 2, "group": "config", "landing": "材料表「电源线」条数", "provided_by": "规则参数（Q18 口径）",
     "hint": "清单未写明电源模块时按此值计，并标「待核实」"},
    {"id": "peer_link_count", "label": "peer-link 条数（每对，PL-5）", "required": False, "type": "number",
     "default": 2, "group": "config", "landing": "互联链路（MX-LAG 对等链路，取最高速率业务口组）",
     "provided_by": "规则参数（PL-5）",
     "hint": "缺省 2；组网说明显式写了数量时以文本为准，本项只在只写「互联」未给数时生效"},
    {"id": "keepalive_count", "label": "keepalive 条数（每对，PL-5）", "required": False, "type": "number",
     "default": 2, "group": "config", "landing": "互联链路（保活链路，取最低速率业务口组）",
     "provided_by": "规则参数（PL-5）",
     "hint": "缺省 2；占用业务口且优先于服务器接入预扣（PL-6），MGMT 口保留给带外网络"},
    {"id": "ha_tech_default", "label": "缺省高可用技术（HA-1）", "required": False, "type": "text",
     "default": "", "group": "config", "landing": "互联链路用途标签（校验清单「高可用技术」列）",
     "provided_by": "规则参数（HA-1，技术库 high_availability_library.yaml）",
     "hint": "留空 = 只按组网说明识别；组网说明未写技术名时按此值统一打标签。可填 stack / irf / istack / css / vss / vsu / mlag / drni / vpc，不填不改链路数量；文字优先，组网说明写了技术名以文字为准"},
]

PROJECT_FIELDS = BASIC_FIELDS + CONFIG_FIELDS


def _project_view(p: ProjectInput) -> list[dict]:
    saved = _state.get("project") or {}
    out = []
    for f in PROJECT_FIELDS:
        val = getattr(p, f["id"], "")
        filled = saved.get(f["id"]) not in (None, "")
        out.append(
            {
                **f,
                "value": val,
                "filled": filled,
                "status": "已填" if filled else ("待确认" if f["required"] else "缺省"),
            }
        )
    return out


# ---------------- 输入材料上传 ----------------
UPLOAD_DIR = BASE / "output" / "uploads"
SOURCE_KEYS = {
    "devices": "设备清单",
    "rack": "机架正视",
    "topology": "组网描述",
}


def _sources() -> dict:
    return _state.get("sources") or {}


def _sources_view() -> list[dict]:
    src = _sources()
    out = []
    for key, label in SOURCE_KEYS.items():
        item = src.get(key)
        out.append(
            {
                "key": key,
                "label": label,
                "uploaded": bool(item),
                "file": Path(item["path"]).name if item else "",
                "size": item.get("size", 0) if item else 0,
                "required": key != "rack",
                "hint": {
                    "devices": "xlsx，须含「设备清单」sheet（设备名称 / 型号 / 数量 / 配置）",
                    "rack": "xlsx，须含「机架正视」sheet（机柜号 + U 位）。不传则从设备清单同一文件里读",
                    "topology": "txt 逐行组网规则；或含「组网描述」sheet 的 xlsx",
                }[key],
            }
        )
    return out


def _decode(item: "UploadItem", suffix: str, path: Path) -> int:
    import base64

    raw = item.data_b64.split(",", 1)[-1] if item.data_b64 else ""
    data = base64.b64decode(raw) if raw else b""
    path.write_bytes(data)
    return len(data)


def _topology_text_from_xlsx(path: Path) -> str:
    """从 xlsx 的「组网描述 / 组网说明」sheet 抽每行首列文本。"""
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    name = next((n for n in wb.sheetnames if "组网" in n), None)
    if not name:
        raise HTTPException(400, f"{path.name} 内没有「组网描述」sheet")
    lines: list[str] = []
    for row in wb[name].iter_rows(values_only=True):
        for cell in row:
            if cell and str(cell).strip():
                lines.append(str(cell).strip())
                break
    return "\n".join(lines) + "\n"


@app.post("/api/upload")
def upload(body: UploadBody) -> dict:
    """接收三样输入材料（设备清单 / 机架正视 / 组网描述），落到 output/uploads/。

    xlsx 走 base64（不引第三方 multipart 依赖），组网描述可直接传文本。
    """
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    src = dict(_sources())
    got: list[str] = []
    for key, item in (("devices", body.devices), ("rack", body.rack), ("topology", body.topology)):
        if item is None:
            continue
        label = SOURCE_KEYS[key]
        name = (item.name or "").strip() or f"{label}.xlsx"
        safe = re.sub(r"[^\w.\-\u4e00-\u9fff]", "_", Path(name).name)
        suffix = Path(safe).suffix.lower()
        # 组网描述：纯文本直接落盘；xlsx 先解密再抽文本
        if key == "topology" and (item.text or suffix in ("", ".txt", ".md")):
            path = UPLOAD_DIR / f"topology{suffix or '.txt'}"
            path.write_text(item.text or "", encoding="utf-8")
            size = len((item.text or "").encode("utf-8"))
        else:
            path = UPLOAD_DIR / f"{key}_{safe}"
            size = _decode(item, suffix, path)
            if key == "topology":
                txt = UPLOAD_DIR / "topology_from_xlsx.txt"
                txt.write_text(_topology_text_from_xlsx(path), encoding="utf-8")
                path = txt
        src[key] = {"path": str(path), "name": name, "size": size}
        got.append(label)
    _state["sources"] = src
    return {
        "uploaded": got,
        "sources": _sources_view(),
        "ready": bool(src.get("devices") and src.get("topology")),
        "note": "设备清单与组网描述为必需项；机架正视不传则与设备清单同一文件",
    }


@app.post("/api/upload/clear")
def clear_upload() -> dict:
    _state["sources"] = {}
    return {"cleared": True, "sources": _sources_view()}


@app.get("/api/sources")
def get_sources() -> dict:
    src = _sources()
    return {
        "sources": _sources_view(),
        "ready": bool(src.get("devices") and src.get("topology")),
    }


def _run_paths() -> tuple[Path, Path | None, Path, str]:
    """本次运行的三样输入：设备清单 / 机架正视 / 组网描述 + 显示名。"""
    src = _sources()
    if src.get("devices") and src.get("topology"):
        dev = Path(src["devices"]["path"])
        rack = Path(src["rack"]["path"]) if src.get("rack") else None
        topo = Path(src["topology"]["path"])
        return dev, rack, topo, Path(src["devices"].get("name") or dev.name).stem
    return Path(TEMPLATE_XLSX), None, Path(TOPOLOGY_TXT), "设计输出_Demo"


@app.get("/api/output/preview")
def output_preview(limit: int = 300, sheet: str | None = None) -> dict:
    """产物在线预览：返回工作簿各 Sheet 的二维表（限行数，避免前端卡顿）。"""
    import openpyxl

    path = _state.get("output_path")
    if not path or not Path(path).exists():
        raise HTTPException(404, "尚未生成设计表")
    wb = openpyxl.load_workbook(path, data_only=True)
    names = [sheet] if sheet and sheet in wb.sheetnames else wb.sheetnames
    sheets = []
    for n in names:
        ws = wb[n]
        rows = []
        for r in range(1, min(ws.max_row, limit) + 1):
            row = []
            for c in range(1, min(ws.max_column, 20) + 1):
                v = ws.cell(r, c).value
                row.append("" if v is None else str(v))
            if any(x.strip() for x in row):
                rows.append(row)
        sheets.append(
            {
                "name": n,
                "rows": rows,
                "total_rows": ws.max_row,
                "truncated": ws.max_row > limit,
            }
        )
    return {
        "file": Path(path).name,
        "sheets": sheets,
        "sheet_names": wb.sheetnames,
        "limit": limit,
    }


@app.get("/api/output/download")
def output_download(kind: str = "xlsx") -> FileResponse:
    """下载产物：kind=xlsx 设计表 / kind=json 校验清单。"""
    if kind == "json":
        path = _state.get("issues_path")
        filename = "校验清单.json"
        media = "application/json"
    else:
        path = _state.get("output_path")
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename = Path(path).name if path else "设计表.xlsx"
    if not path or not Path(path).exists():
        raise HTTPException(404, "尚未生成，无可下载文件")
    return FileResponse(path, media_type=media, filename=filename)


def _cable_rule_view() -> list[dict]:
    baseline = _state["rules"].cable_baseline
    out = []
    for rule_id, body in baseline.get("rules", {}).items():
        out.append(
            {
                "id": rule_id,
                "name": CABLE_RULE_LABELS.get(rule_id, (body.get("name", rule_id), ""))[0],
                "statement": CABLE_RULE_LABELS.get(rule_id, ("", ""))[1],
                "enabled": _state["rules"].cable_rule_enabled.get(rule_id, True),
                "toggleable": True,
                "editable_fields": body.get("configurable", []),
            }
        )
    return out


# ---------------- 四模块前端页面 ----------------
@app.get("/")
def index() -> FileResponse:
    """入口：模块① 输入解析 · 推理生成。"""
    return FileResponse(WEB / "index.html")


@app.get("/index.html")
def page_ingestion() -> FileResponse:
    return FileResponse(WEB / "index.html")


@app.get("/templates.html")
def page_templates() -> FileResponse:
    return FileResponse(WEB / "templates.html")


@app.get("/rules.html")
def page_rules() -> FileResponse:
    return FileResponse(WEB / "rules.html")


@app.get("/settings.html")
def page_settings() -> FileResponse:
    return FileResponse(WEB / "settings.html")


@app.get("/config.html")
def page_legacy_config() -> FileResponse:
    """旧单页版保留兼容，不再作为默认入口。"""
    return FileResponse(WEB / "config.html")


app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")


@app.get("/api/config")
def get_config() -> dict:
    rules = _state["rules"]
    port_rules = rules.port_baseline.get("rules", {})
    cable = rules.cable_baseline
    c2 = cable.get("rules", {}).get("C2_optical_connectors", {})
    c4 = cable.get("rules", {}).get("C4_length_tier_and_limit", {})
    return {
        "version": rules.version,
        "port_rules": [
            {
                "id": k,
                "name": PORT_RULE_LABELS.get(k, (v.get("name", k), ""))[0],
                "statement": PORT_RULE_LABELS.get(k, ("", v.get("check", "")))[1],
                "enabled": True,
                "toggleable": False,
                "reason": "核心硬规则，不可关闭",
            }
            for k, v in port_rules.items()
        ],
        "cable_rules": _cable_rule_view(),
        "connector_matrix": {
            "active": c2.get("active_combinations", []),
            "forbidden": c2.get("forbidden_combinations", []),
            "mpo_rule": c2.get("mpo_pairing_rule", ""),
            "note": "MPO 必须同质配对：MPO-MPO 生效，MPO 与非 MPO 混接阻断；两端芯数须一致（v3.6），未声明写待确认",
        },
        "length": {
            "step_m": c4.get("tier_step_m", 5),
            "formula": c4.get("tier_formula", "L_tier = ceil(L/5)*5"),
            "limit_rule": c4.get("limit_rule", "min(两端模块最大传输距离)"),
            "options": [5, 10, 15, 20, 25, 30, 40, 50],
        },
        "media": [
            {"id": "SM", "name": "单模", "grades": ["OS2"], "default": "OS2", "color": "黄色"},
            {"id": "MM", "name": "多模", "grades": ["OM3", "OM4", "OM5"], "default": "OM3", "color": "天蓝色",
             "note": "OM4/OM5 本期延后，仅展示"},
            {"id": "CU", "name": "电口", "grades": ["Cat6"], "default": "六类", "color": "灰色"},
        ],
        "ports_rule_summary": [
            {"label": "端口类型", "values": ["电口", "光口"]},
            {"label": "速率", "values": ["GE", "10GE", "25GE", "40GE", "100GE", "200GE"]},
            {"label": "封装", "values": ["RJ45", "SFP", "SFP+", "SFP28", "QSFP+", "QSFP28"]},
        ],
    }


@app.get("/api/templates")
def get_templates() -> dict:
    """端口表模板库：默认模板明细 + 每类网络设备的匹配结果。"""
    tpls = load_default_templates(NET_DEFAULT_TPL_XLSX)
    rules = _state["rules"]
    lib = rules.raw.get("business_rules", {}).get("port_table_template_library", {})
    matches: dict = {}
    if _state.get("last"):
        matches = _state["last"]["result"].template_matches
    return {
        "library_version": lib.get("library_version", ""),
        "file": lib.get("default_template_file", str(NET_DEFAULT_TPL_XLSX)),
        "matching": lib.get("matching", {}),
        "adjustment": lib.get("adjustment", {}),
        "chassis": lib.get("chassis", {}),
        "templates": [export_layout(t) for t in tpls],
        "matches": matches,
    }


@app.get("/api/forms")
def get_forms() -> dict:
    """设备形态库（v3.5）：端口构造骨架 + 挂载型号，供配置页查看。

    结构改动只改 YAML 并升版本/重新签字；接口只读，不提供在线改写入口。
    """
    forms = load_form_library(FORM_LIB_YAML)
    raw = yaml.safe_load(FORM_LIB_YAML.read_text(encoding="utf-8")) or {}
    lib = load_spec_library(SPEC_LIB_YAML, forms=forms)
    by_form: dict[str, list[str]] = {}
    for spec in lib.values():
        by_form.setdefault(spec.form_id, []).append(f"{spec.vendor} {spec.model}")
    rows = []
    for form in forms.values():
        row = form.profile()
        row["models"] = by_form.get(form.id, [])
        rows.append(row)
    return {
        "library_version": raw.get("form_library_version", ""),
        "status": raw.get("status", ""),
        "file": str(FORM_LIB_YAML),
        "forms": rows,
        "deferred": raw.get("deferred", []),
        "signoff": raw.get("signoff", {}),
    }


@app.get("/api/ha")
def get_ha() -> dict:
    """高可用组网技术库（HA-1）：堆叠 / IRF / iStack / CSS / VSS / VSU / M-LAG / DRNI / vPC / VRRP 的结构档案。

    只读视图：技术档案只登记结构（控制面、成员上限、链路称呼、双主检测方式、是否额外占口），
    不决定链路数量（数量仍由 PL-5 与组网说明文本判定）；链路用途沿用 peer_link / keepalive。
    """
    lib = load_ha_library(HA_LIB_YAML)
    raw = yaml.safe_load(HA_LIB_YAML.read_text(encoding="utf-8")) or {}
    last = (_state.get("last") or {}).get("result")
    return {
        "library_version": raw.get("ha_library_version", ""),
        "status": raw.get("status", ""),
        "file": str(HA_LIB_YAML),
        "scope": raw.get("scope", {}),
        "models": [m.profile() for m in lib.values()],
        "applied": getattr(last, "ha_tech", {}) if last is not None else {},
        "note": "技术档案只登记结构、不改链路数量；本期实例化只做双机成对（Q19），成员上限只为容量告警",
    }


@app.get("/api/specs")
def get_specs() -> dict:
    """设备型号规格库：型号物理端口结构 + 每类设备的物理端口画像（v3.0）。"""
    lib = load_spec_library(SPEC_LIB_YAML)
    rules = _state["rules"]
    conf = rules.raw.get("business_rules", {}).get("device_spec_library", {})
    matches: dict = {}
    if _state.get("last"):
        matches = _state["last"]["result"].spec_matches
    rows: dict = {}
    if _state.get("last"):
        for dev, ports in _state["last"]["result"].port_tables.items():
            rows[dev] = port_profile(ports)
    return {
        "library_version": conf.get("library_version", ""),
        "file": conf.get("file", str(SPEC_LIB_YAML)),
        "port_model": conf.get("port_model", {}),
        "module_attachment": conf.get("module_attachment", {}),
        "models": [s.profile() for s in lib.values()],
        "matches": matches,
        "device_rows": rows,
    }


@app.get("/api/modules")
def get_modules() -> dict:
    entries = load_dictionary(MODULE_XLSX)
    rows = [
        {
            "series": e.series,
            "speed": e.speed,
            "package": e.package,
            "model": e.model,
            "connector": e.connector,
            "media": e.media,
            "max_distance_m": e.max_distance_m,
            "max_distance_text": e.max_distance_text,
            "mpo": e.is_mpo,
        }
        for e in entries
    ]
    return {"total": len(rows), "entries": rows}


@app.get("/api/project")
def get_project() -> dict:
    """项目基本信息 + 项目配置项：字段定义 + 当前值 + 待确认清单。"""
    p = _project()
    view = _project_view(p)
    return {
        "basic_fields": [f for f in view if f["group"] == "basic"],
        "config_fields": [f for f in view if f["group"] == "config"],
        "fields": view,
        "pending_inputs": p.pending_inputs(),
        "saved": bool(_state.get("project")),
        "note": "材料里没有的不臆造：基本信息与配置项未填即「待确认」；走线方式与线缆长度本期不采集，落表一律「待确认」",
    }


@app.post("/api/project")
def save_project(body: GenerateBody) -> dict:
    """保存基本信息与配置项（持久化到 project_input.json，重启不丢）。"""
    cur = dict(_state.get("project") or {})
    for k in (
        "project_name", "room", "batch", "supplier", "builder",
        "redundancy_factor", "power_module_default", "cable_length_step_m",
        "peer_link_count", "keepalive_count", "ha_tech_default",
    ):
        v = getattr(body, k, None)
        if v is not None:
            cur[k] = v
    _state["project"] = cur
    PROJECT_FILE.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"saved": True, "file": str(PROJECT_FILE), "project": cur, "fields": _project_view(_project())}


@app.post("/api/config/cable/{rule_id}/toggle")
def toggle_cable_rule(rule_id: str, body: ToggleBody) -> dict:
    rules = _state["rules"]
    if rule_id not in rules.cable_rule_enabled:
        raise HTTPException(404, f"未知的线缆选型规则：{rule_id}")
    rules.cable_rule_enabled[rule_id] = body.enabled
    return {
        "id": rule_id,
        "enabled": body.enabled,
        "note": "关闭后须干跑预览 + 人工确认 + 版本发布；关闭行将标注 disabled_by_user 并进复核清单",
    }


@app.post("/api/dry-run")
def dry_run(body: GenerateBody) -> dict:
    dev, rack, topo, _ = _run_paths()
    result = run(project=_project(body), rules=_state["rules"], template=dev, rack=rack, topology=topo)
    _state["last"] = {"result": result, "report": None, "compare": None}
    return {
        "stats": result.stats,
        "issues": [i.__dict__ for i in result.issues],
        "pending_inputs": result.pending_inputs,
        "template_matches": result.template_matches,
        "spec_matches": result.spec_matches,
        "port_preview": {
            name: [
                {
                    "端口号": p.display_no,
                    "模块类型": p.module or ("电口" if p.port_type == "电口" else "空"),
                    # 与导出表口径一致：业务端口未接线 → 「预留」；功能口不写
                    "对端": p.peer_name or ("预留" if p.role == "business" else ""),
                    "状态": p.status,
                }
                for p in ports[:10]
            ]
            for name, ports in list(result.port_tables.items())[:3]
        },
    }


@app.post("/api/generate")
def generate(body: GenerateBody) -> dict:
    from datetime import datetime

    project = _project(body)
    dev, rack, topo, stem = _run_paths()
    if body.use_semantic_rules:
        confirmed = output_dir() / "topology_drafts" / "confirmed_rules.json"
        if not confirmed.exists():
            raise HTTPException(
                409,
                "尚无已确认的语义规则稿：请先 POST /api/topology/review（confirmed=true）走完人工确认闸门",
            )
        topo = confirmed
    result = run(project=project, rules=_state["rules"], template=dev, rack=rack, topology=topo)
    out = output_dir() / "设计输出_Demo.xlsx"
    report = export(
        result, TEMPLATE_XLSX, out, project.room,
        default_template=NET_DEFAULT_TPL_XLSX, inventory_source=dev,
    )
    # 导出可能因文件被占用另存时间戳文件，以 report 里的实际路径为准
    out_path = Path(report.get("output") or out)
    cmp = compare_materials(result, TEMPLATE_XLSX) if stem == "设计输出_Demo" else None

    stamp = datetime.now().strftime("%H%M%S")
    issues_path = output_dir() / f"校验清单_{stamp}.json"
    payload = {
        "project": {
            "project_name": project.project_name,
            "room": project.room or "待确认",
            "batch": project.batch,
            "supplier": project.supplier or "待确认",
            "builder": project.builder or "待确认",
            "redundancy_factor": project.redundancy_factor,
            "power_module_default": project.power_module_default,
        },
        "inputs": {
            "devices": str(dev),
            "rack": str(rack) if rack else str(dev),
            "topology": str(topo),
        },
        "stats": result.stats,
        "pending_inputs": result.pending_inputs,
        "ha_tech": getattr(result, "ha_tech", {}),
        "issues": [i.__dict__ for i in result.issues],
        "export": report,
        "output": str(out_path),
    }
    issues_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    _state["last"] = {"result": result, "report": report, "compare": cmp}
    _state["output_path"] = out_path
    _state["issues_path"] = issues_path
    import openpyxl

    try:
        sheet_names = openpyxl.load_workbook(out_path, read_only=True).sheetnames
    except Exception:
        sheet_names = []
    return {
        "output": str(out_path),
        "output_name": out_path.name,
        "issues_file": issues_path.name,
        "stats": result.stats,
        "export": report,
        "pending_inputs": result.pending_inputs,
        "template_matches": result.template_matches,
        "golden_materials": cmp,
        "cables": [c.__dict__ for c in result.cables],
        "materials": [m.__dict__ for m in result.materials],
        "sheet_names": sheet_names,
        "preview_ready": True,
    }


@app.get("/api/last")
def last_run() -> JSONResponse:
    if not _state["last"]:
        raise HTTPException(404, "尚未执行生成")
    return JSONResponse(
        {
            "stats": _state["last"]["result"].stats,
            "export": _state["last"]["report"],
            "template_matches": _state["last"]["result"].template_matches,
            "golden_materials": _state["last"]["compare"],
        }
    )


def _project(body: GenerateBody | None = None) -> ProjectInput:
    """合并顺序：内置缺省 ← 已保存的基本信息 ← 本次请求体。"""
    p = ProjectInput()
    for k, v in (_state.get("project") or {}).items():
        if not hasattr(p, k):
            continue
        if v in (None, ""):
            # 空串 = 显式清空：文本字段置空（落表「待确认」），数值字段回退内置缺省
            if isinstance(getattr(p, k), str):
                setattr(p, k, "")
            continue
        setattr(p, k, v)
    if body is not None:
        for k in (
            "project_name", "room", "batch", "supplier", "builder",
            "redundancy_factor", "power_module_default", "cable_length_step_m",
            "peer_link_count", "keepalive_count", "ha_tech_default",
        ):
            v = getattr(body, k, None)
            if v is not None:
                setattr(p, k, v)
    # 用户显式填过的项，来源标 input
    p.room_source = "input" if p.room else "待确认"
    return p


# ---------------- 四模块新增接口（只读视图 + 编译工具，不改运行时规则） ----------------
class CompileBody(BaseModel):
    text: str = ""
    rule_id: str = "R001"
    conflict_group: str | None = None
    confirmed: bool = False
    version: str = "1"


def _yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _manifest() -> dict:
    return _yaml(GOLDEN_MANIFEST_YAML)


def _baseline_ok(m: dict) -> tuple[list[dict], bool]:
    """逐份比对 manifest 记录哈希与当前生效真值文件实际哈希（规则包启用时指向包内）。"""
    rows = []
    for name, recorded in (m.get("source_sha256", {}).get("rules") or {}).items():
        path = GOLDEN_RULES_DIR / name
        actual = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""
        rows.append({"name": name, "recorded": recorded, "actual": actual, "ok": actual == recorded})
    return rows, all(r["ok"] for r in rows)


@app.get("/api/libraries")
def get_libraries() -> dict:
    """数据模板模块：两个版本化数据库的只读视图（不替代运行时数据源）。"""
    optical = _yaml(OPTICAL_MODULE_LIB_YAML)
    media = _yaml(CABLE_MEDIA_LIB_YAML)
    _, hashes_ok = _baseline_ok(_manifest())
    fiber = (media.get("media") or {})
    connector = (media.get("connector") or {})
    return {
        "optical": {
            "version": optical.get("optical_module_lib_version", ""),
            "status": optical.get("status", ""),
            "count": optical.get("count", 0),
            "by_speed": optical.get("by_speed", {}),
            "source_sha256_xlsx": optical.get("source_sha256_xlsx", ""),
        },
        "media": {
            "version": media.get("cable_media_lib_version", ""),
            "status": media.get("status", ""),
            "active_pairs": connector.get("active_pairs", []),
            "mpo_homogeneous_only": connector.get("mpo_homogeneous_only", False),
            "mpo_core_pattern": connector.get("mpo_core_pattern", ""),
            "fiber_color": fiber.get("fiber_color", {}),
            "multimode_default_grade": fiber.get("multimode_default_grade", ""),
            "measure_this_phase": (media.get("length") or {}).get("measure_this_phase", None),
        },
        "hashes_ok": hashes_ok,
        "note": "两库为受控快照与一致性锚点；运行时仍读原 xlsx / 代码常量，输出零变化。",
    }


@app.get("/api/rules/registry")
def get_rule_registry() -> dict:
    """规则引擎模块：规则元数据统一注册表视图。"""
    reg = RuleRegistry(_state["rules"])
    rows = [
        {
            "rule_id": m.rule_id,
            "name": m.name,
            "category": m.category,
            "baseline_version": m.baseline_version,
            "can_disable": m.can_disable,
            "enabled": reg.is_enabled(m.rule_id),
            "source": m.source,
        }
        for m in reg.all()
    ]
    return {**reg.summary(), "rules": rows}


@app.post("/api/rules/compile")
def compile_rule(body: CompileBody) -> dict:
    """自然语言 → 受限 DSL + 五道闸门。只产出草稿数据，不改运行时规则、不入库。"""
    comp = compile_with_gates(
        body.text,
        rule_id=body.rule_id,
        conflict_group=body.conflict_group,
        confirmed=body.confirmed,
        version=body.version,
    )
    result = {
        "draft": comp.draft,
        "gates": [{"gate": g.gate, "passed": g.passed, "detail": g.detail} for g in comp.gates],
        "effective": comp.effective,
        "draft_path": "",
        "note": "编译产物是声明式 DSL 数据，不是可执行代码；草稿不生效，须人工审核后另行入库。",
    }
    if comp.effective:
        drafts = output_dir() / "rule_drafts"
        drafts.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^\w.\-\u4e00-\u9fff]", "_", body.rule_id)
        path = drafts / f"{safe}_{re.sub(r'[^\\w.\\-]', '_', body.version)}.yaml"
        path.write_text(
            yaml.safe_dump(
                {
                    "status": "draft_pending_human_review",
                    "draft": comp.draft,
                    "gates": result["gates"],
                    "note": "待人工审核；本文件不参与运行时规则加载。",
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        result["draft_path"] = str(path)
    return result


@app.post("/api/topology/review")
def review_topology(body: SemanticRulesBody) -> dict:
    """语义规则稿三道闸门：schema → 结构 → 人工确认（C 方案）。

    - `rules` 省略时重审已有草稿 `output/topology_drafts/draft_rules.json`；
    - 只有 `confirmed=true` 才写 `confirmed_rules.json` 并生效；草稿不生效、不出表；
    - 本接口只校验 / 确认 ConnectionRule 数据，不执行模型产出、不生成任何表值。
    """
    if body.rules is not None:
        payload: dict[str, Any] = {"source": body.source, "rules": body.rules}
    else:
        draft = output_dir() / "topology_drafts" / "draft_rules.json"
        if not draft.exists():
            raise HTTPException(404, "尚无语义规则草稿：请在 rules 字段提交 ConnectionRule 数组")
        payload = json.loads(draft.read_text(encoding="utf-8"))
    review = review_topology_draft(
        payload,
        confirmed=body.confirmed,
        confirmed_by="api:POST /api/topology/review" if body.confirmed else "",
    )
    return {
        "effective": review["effective"],
        "status": review["status"],
        "gates": review["gates"],
        "rules_count": review["rules_count"],
        "draft_path": review["draft_path"],
        "confirmed_path": review["confirmed_path"],
        "note": "语义适配层只产出 ConnectionRule 草稿；未确认不生效、不出表；模型不参与任何出值。",
    }


@app.get("/api/intents")
def get_intents() -> dict:
    """推理生成模块：语义适配层状态 + 连接意图（来自最近一次运行）。"""
    adapter = default_adapter()
    last = (_state.get("last") or {}).get("result")
    intents = []
    if last is not None:
        for link in getattr(last, "links", [])[:200]:
            intents.append(
                {
                    "local_device": link.local_device,
                    "local_port_no": link.local_port_no,
                    "peer_device": link.peer_device,
                    "peer_port_no": link.peer_port_no,
                    "speed": link.speed,
                    "relation": link.relation,
                    "purpose": link.purpose,
                    "ha_tech": link.ha_tech,
                    "media": link.media,
                    "is_offline": link.is_offline,
                    "source": link.source,
                    "rule_ref": link.rule_ref,
                    "note": link.note,
                }
            )
    total = len(getattr(last, "links", [])) if last is not None else 0
    return {
        "adapter": adapter.name,
        "adapter_note": "本期空实现，不产出语义输入" if adapter.name == "null" else "模型语义适配",
        "total": total,
        "intents": intents,
        "redline": "模型只做语义理解，不参与端口分配、线缆选型、材料计算与出值。",
    }


@app.get("/api/output/last_report")
def get_last_report() -> dict:
    """最近一次生成的完整校验清单（供系统设置页读取 issues / export）。"""
    path = _state.get("issues_path")
    if not path or not Path(path).exists():
        raise HTTPException(404, "尚无校验清单，请先生成设计表")
    return json.loads(Path(path).read_text(encoding="utf-8"))


@app.get("/api/system")
def get_system() -> dict:
    """系统设置：版本绑定、签字状态、基线哈希一致性与硬约定。"""
    m = _manifest()
    rows, hashes_ok = _baseline_ok(m)
    return {
        "golden_version": m.get("golden_version", ""),
        "signed_off": m.get("signed_off", False),
        "signoff_mode": m.get("signoff_mode", ""),
        "signer": m.get("signer", ""),
        "sign_date": m.get("sign_date", ""),
        "signed_off_at": m.get("signed_off_at", ""),
        "business_signoff_pending": m.get("business_signoff_pending", True),
        "source_file": m.get("source_sha256", {}).get("source_file", ""),
        "source_sha256": m.get("source_sha256", {}).get("source", ""),
        "versions": m.get("versions", {}),
        "comparable_when": m.get("comparable_when", []),
        "signoff_scope": m.get("signoff_scope", []),
        "baselines": rows,
        "hashes_ok": hashes_ok,
        "module_arch": "3.7",
        "contract": [
            {"title": "LLM 只做语义理解", "detail": "把自然语言/拓扑转成连接规则，绝不端到端生成表格数值。"},
            {"title": "分配 / BOM / 校验全确定性", "detail": "端口分配、线缆匹配、材料计算与校验均由确定性规则执行。"},
            {"title": "自然语言禁编译为代码", "detail": "只编译为受限 DSL 数据，经五道闸门与人工审核后入库，不生成可执行代码。"},
            {"title": "来源标记 + 人工确认闸门", "detail": "每格带来源标记，缺省与待确认项落表显式写出，不臆造。"},
            {"title": "导出只写值不重建表样", "detail": "openpyxl 打开原模板仅写值，版式保真断言 44/44。"},
            {"title": "材料里没有的不编值", "detail": "未提供字段落「待确认」，走线方式与线缆长度本期不测算。"},
        ],
    }
