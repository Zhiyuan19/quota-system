# -*- coding: utf-8 -*-
"""B 层：LLM 语义识别（规则抽取之后的语义判定/兜底）。

职责边界：
  * ``classify_bom``      —— 配置清单叶子行的语义定性（整机 / 组件 / 软件许可 / 安装材料）
                             及组件归属哪台整机；规则层有确定性规则，LLM 结果需通过结构校验，
                             校验不过或调用失败一律返回 None，调用方回退规则结果。
  * ``vision_repair_table`` —— PDF 无框线表格被文字行聚类切碎时，用整页渲染图让视觉模型
                             按给定表头重建行列（含合并单元格下的归属）。
所有结果带磁盘缓存（按 prompt 哈希），同一输入重复解析不重复计费。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

from .llm import chat_json, extract_json_object, llm_config, vision_chat

_ROLES = ("device", "component", "license", "material")
_BOM_SYSTEM = """你是通信工程设备清单解析器。输入是一份配置清单(BOM)的叶子物料行，每行有：\
序号i、所属章节路径 path、分组 subgroup、型号 model、描述 desc、数量 qty。
请判断每行物料的性质：
- device：可独立部署的整机设备（服务器、存储节点、交换机、防火墙等硬件设备本体）
- component：整机上的组件/配件（硬盘、内存、网卡、接口卡、光模块、模块、电源、风扇等），必须给出所属整机的序号 i
- license：软件包 / License / 授权（型号含 LIC/License 或描述为软件、功能授权）
- material：安装材料/施工辅材（跳线、尾纤、电缆等线缆类）
注意：章节/分组标题只表示层级，不代表该行就是整机；有的分组下同时列整机和它的配件，
判断依据是型号+描述本身。每条物料必须且只能给一个 role；component 必须有 parent（指向 device 的 i），
其余 role 的 parent 为 null。
只输出 JSON，不要解释：{"items":[{"i":0,"role":"device","parent":null}]}"""

_VISION_SYSTEM = """这是一张工程图纸页面截图。请只提取标题/主题为「{title}」的表格，还原成 JSON：
{{"header":["列名1","列名2"],"rows":[["单元格","单元格"],...]}}
已知该表表头为：{header}
要求：
1. 严格按表头列顺序输出，每行单元格个数与表头一致；
2. 原表的纵向合并单元格（如机列号跨多台设备、设备名称跨多个配置子行）必须向下填充到它覆盖的每一行，
   不能留空、不能错位；
3. 单元格文字保持原文，看不清的留空，不要编造；
4. 只输出 JSON，不要解释。"""


def _enabled() -> bool:
    if os.environ.get("DESIGN_AGENT_LLM_PARSE", "1") in ("0", "false", "False", "off"):
        return False
    cfg = llm_config()
    return bool(cfg.get("api_key") and cfg.get("base_url"))


def _cache_dir() -> Optional[Path]:
    try:
        d = os.environ.get("DESIGN_AGENT_LLM_CACHE_DIR")
        if d:
            p = Path(d)
        else:
            base = os.environ.get("LOCALAPPDATA")
            p = (Path(base) / "design-agent-data" / "llm_cache") if base else (Path(tempfile.gettempdir()) / "design-agent-llm-cache")
        p.mkdir(parents=True, exist_ok=True)
        return p
    except Exception:
        return None


def _cache_get(key: str) -> Optional[dict]:
    d = _cache_dir()
    if d is None:
        return None
    try:
        f = d / f"{key}.json"
        if f.is_file():
            return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        pass
    return None


def _cache_put(key: str, data: dict) -> None:
    d = _cache_dir()
    if d is None:
        return
    try:
        (d / f"{key}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _key(prefix: str, payload: Any) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return f"{prefix}_{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:20]}"


# --------------------------------------------------------------------------- BOM 语义分类
def _bom_user_text(leaves: list[dict]) -> str:
    lines = []
    for i, lf in enumerate(leaves):
        lines.append(json.dumps({
            "i": i, "path": " / ".join(lf.get("path") or []), "subgroup": lf.get("subgroup") or "",
            "model": lf.get("model") or "", "desc": (lf.get("desc") or "")[:70], "qty": lf.get("qty"),
        }, ensure_ascii=False))
    return "\n".join(lines)


def _validate_bom_result(obj: Any, leaves: list[dict]) -> Optional[dict]:
    n = len(leaves)
    if not isinstance(obj, dict):
        return None
    items = obj.get("items")
    if not isinstance(items, list) or not items:
        return None
    roles: list[Optional[str]] = [None] * n
    parents: list[Optional[int]] = [None] * n
    for it in items:
        if not isinstance(it, dict):
            return None
        try:
            i = int(it.get("i"))
        except Exception:
            return None
        if i < 0 or i >= n:
            return None
        role = str(it.get("role") or "").strip().lower()
        if role not in _ROLES:
            return None
        roles[i] = role
        p = it.get("parent")
        if role == "component" and p is not None:
            try:
                p = int(p)
            except Exception:
                p = None
            parents[i] = p if (p is not None and 0 <= p < n and p != i) else None
    if any(r is None for r in roles):
        return None
    # 防幻觉：组件特征明显的描述不能被判成整机（宁可回退规则）
    comp_re = ("硬盘", "光模块", "内存", "网卡", "接口卡", "跳线", "电缆", "SSD", "HDD")
    for i, lf in enumerate(leaves):
        if roles[i] == "device":
            head = (lf.get("desc") or "").strip()[:12]
            if any(head.startswith(k) for k in comp_re):
                return None
            if any((k in (lf.get("subgroup") or "")) for k in ("硬盘", "内存", "接口卡")):
                return None
    # 组件必须有合法整机父节点；否则回退
    for i in range(n):
        if roles[i] == "component":
            p = parents[i]
            if p is None or roles[p] != "device":
                return None
    return {"roles": roles, "parents": parents, "note": "llm"}


def classify_bom(leaves: list[dict]) -> Optional[dict]:
    """返回 {"roles": [...], "parents": [...], "note": "llm"|"cache"}；失败/禁用返回 None。"""
    if not leaves or not _enabled():
        return None
    user = _bom_user_text(leaves)
    key = _key("bom", {"sys": _BOM_SYSTEM, "user": user})
    cached = _cache_get(key)
    if cached and isinstance(cached.get("roles"), list) and len(cached["roles"]) == len(leaves):
        cached["note"] = "cache"
        return cached
    try:
        res = chat_json(_BOM_SYSTEM, user, max_tokens=4000)
    except Exception:
        return None
    if not res or not res.get("ok"):
        return None
    obj = res.get("parsed")
    if obj is None:
        obj = extract_json_object(res.get("content") or res.get("reasoning"))
    out = _validate_bom_result(obj, leaves)
    if out is None:
        return None
    _cache_put(key, out)
    return out


# --------------------------------------------------------------------------- 视觉兜底：切碎的 PDF 表格
def vision_repair_table(page_png: bytes, header: list[str], title: str) -> Optional[dict]:
    """用视觉模型按给定表头重建 PDF 页面里的目标表格；返回 {"header":[...], "rows":[[...]]}。"""
    if not page_png or not _enabled():
        return None
    hdr = [str(h or "").strip() for h in header]
    ttl = (title or "").strip()
    key = _key("vt", {"title": ttl, "header": hdr, "png": hashlib.sha1(page_png).hexdigest()})
    cached = _cache_get(key)
    if cached and isinstance(cached.get("rows"), list):
        return cached
    user = _VISION_SYSTEM.format(title=ttl or "（页面主表）", header=json.dumps(hdr, ensure_ascii=False))
    try:
        res = vision_chat("data:image/png;base64," + base64.b64encode(page_png).decode(), user, max_tokens=6000)
    except Exception:
        return None
    if not res or not res.get("ok"):
        return None
    obj = extract_json_object(res.get("content") or res.get("reasoning"))
    if not isinstance(obj, dict):
        return None
    rows = obj.get("rows")
    if not isinstance(rows, list) or not rows:
        return None
    ncol = len(hdr)
    clean_rows: list[list[str]] = []
    for r in rows:
        if not isinstance(r, list):
            continue
        cells = [str(c if c is not None else "").replace("\n", " ").strip() for c in r]
        if len(cells) < ncol:
            cells += [""] * (ncol - len(cells))
        cells = cells[:ncol]
        if any(cells):
            clean_rows.append(cells)
    if not clean_rows:
        return None
    out = {"header": hdr, "rows": clean_rows}
    _cache_put(key, out)
    return out
