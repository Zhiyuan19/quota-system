"""语义适配层（推理生成模块）——“规则资产 + 语义适配”（C 方案）。

两类输入在这里汇合，**输出同一结构** `ConnectionRule[]`，下游确定性链路对来源无感：
  1. `OfflineTopologyAdapter` —— 确定性正则解析（离线组网描述文本，本期默认路径）；
  2. `JsonTopologyAdapter`   —— 宿主 LLM / agent 产出的结构化规则 JSON（语义适配）。

硬约定（不可推翻，架构决策 2026-11-18 / C 方案 2026-12-23）：
  - 模型只做语义理解，把自然语言 / 拓扑图翻译成与离线解析器同构的 `ConnectionRule[]`；
  - 模型绝不参与端口分配、线缆选型、材料计算与最终出值；
  - 适配层产出是**草稿**：必须过「schema 校验 → 结构校验 → 人工确认」闸门才生效；
    draft 不落表（pipeline 遇到未确认 JSON 直接抛 `TopologyGateError`，不静默降级）；
  - 草稿 / 确认件写到 `output/topology_drafts/`，带 gate 留痕与确认人 / 时间，可审计、可回滚（删确认件即退回离线文本）。

JSON 契约（宿主 LLM 输出）：
    {
      "source": "host-llm",
      "rules": [
        {
          "device_types": ["业务交换机"],
          "uplinks": [
            {"specs": [{"count": 2, "speed": "100GE"}],
             "peer_type": "出口交换机", "peer_count": 2, "text": "原句"}
          ],
          "interconnect": {
            "specs": [{"count": 2, "speed": "100GE", "purpose": "peer_link"},
                      {"count": 1, "speed": "25GE", "purpose": "keepalive"}],
            "unqualified": false, "text": "原句"
          },
          "ha_tech": "", "ha_members": null, "text": "原句", "line_no": 1
        }
      ]
    }
    - speed 必为 GE/10GE/25GE/40GE/50GE/100GE/200GE/400GE/800GE；
    - purpose ∈ {"", "peer_link", "keepalive"}（PL-1 / PL-2 用途标签，可空）；
    - 未知字段直接拒绝（不忽略、不兜底）；文本字段不得含可执行代码迹象（同编译器闸门口径）。
"""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import config as _cfg
from ..parsers.devices import SPEED_ORDER
from ..parsers.topology import ConnectionRule, InterconnectRule, Spec, UplinkRule

# ------------------------------------------------------------------ 契约与校验

RULE_KEYS = {"device_types", "uplinks", "interconnect", "ha_tech", "ha_members", "text", "line_no", "warnings"}
UPLINK_KEYS = {"specs", "peer_type", "peer_count", "text"}
INTERCONNECT_KEYS = {"specs", "unqualified", "text"}
SPEC_KEYS = {"count", "speed", "purpose"}
PURPOSE_ENUM = {"", "peer_link", "keepalive"}
ALLOWED_SPEEDS = set(SPEED_ORDER)

# 与 rules/compiler.py 同口径：文本字段里出现可执行代码迹象即拒（本工具永不执行模型产出）
_CODE_MARK = re.compile(r"\b(eval|exec|compile|__import__|subprocess|system|open)\b|lambda\s*:", re.I)

DRAFT_STATUS = "draft_pending_human_review"
CONFIRMED_STATUS = "confirmed"
REJECTED_STATUS = "rejected"


@dataclass
class GateResult:
    """闸门判定结果（与 compiler.GateResult 同形，独立定义避免跨模块耦合）。"""

    gate: str
    passed: bool
    detail: str = ""


class TopologyGateError(RuntimeError):
    """语义规则未通过闸门（未确认 / 不合规），pipeline 直接拒绝出表。"""


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _bad_text(v: Any) -> bool:
    return isinstance(v, str) and bool(_CODE_MARK.search(v))


def _validate_specs(specs: Any, where: str, errors: list[str]) -> None:
    if not isinstance(specs, list) or not specs:
        errors.append(f"{where}.specs 必须为非空数组")
        return
    for i, sp in enumerate(specs):
        tag = f"{where}.specs[{i}]"
        if not isinstance(sp, dict):
            errors.append(f"{tag} 必须为对象")
            continue
        extra = set(sp) - SPEC_KEYS
        if extra:
            errors.append(f"{tag} 含未知字段 {sorted(extra)}")
        if not (_is_int(sp.get("count")) and sp["count"] > 0):
            errors.append(f"{tag}.count 必须为正整数")
        if sp.get("speed") not in ALLOWED_SPEEDS:
            errors.append(f"{tag}.speed 非法：{sp.get('speed')!r}（允许 {sorted(ALLOWED_SPEEDS)}）")
        purpose = sp.get("purpose", "")
        if purpose not in PURPOSE_ENUM:
            errors.append(f"{tag}.purpose 非法：{purpose!r}（允许 {sorted(PURPOSE_ENUM)}）")


def validate_topology_rules(items: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """schema 闸门：字段 / 枚举 / 类型 / 未知字段 / 代码迹象。返回 (规则列表, 错误列表)。"""
    errors: list[str] = []
    if not isinstance(items, list):
        return [], ["rules 必须为数组"]
    good: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        tag = f"rules[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{tag} 必须为对象")
            continue
        extra = set(item) - RULE_KEYS
        if extra:
            errors.append(f"{tag} 含未知字段 {sorted(extra)}")
        dt = item.get("device_types")
        if not (isinstance(dt, list) and dt and all(isinstance(x, str) and x.strip() for x in dt)):
            errors.append(f"{tag}.device_types 必须为非空字符串数组")
        elif any(_bad_text(x) for x in dt):
            errors.append(f"{tag}.device_types 含可执行代码迹象")
        if "text" in item and not isinstance(item["text"], str):
            errors.append(f"{tag}.text 必须为字符串")
        if _bad_text(item.get("text")):
            errors.append(f"{tag}.text 含可执行代码迹象")
        uplinks = item.get("uplinks", [])
        if not isinstance(uplinks, list):
            errors.append(f"{tag}.uplinks 必须为数组")
            uplinks = []
        for j, u in enumerate(uplinks):
            utag = f"{tag}.uplinks[{j}]"
            if not isinstance(u, dict):
                errors.append(f"{utag} 必须为对象")
                continue
            extra_u = set(u) - UPLINK_KEYS
            if extra_u:
                errors.append(f"{utag} 含未知字段 {sorted(extra_u)}")
            if not (isinstance(u.get("peer_type"), str) and u["peer_type"].strip()):
                errors.append(f"{utag}.peer_type 必须为非空字符串")
            elif _bad_text(u["peer_type"]):
                errors.append(f"{utag}.peer_type 含可执行代码迹象")
            pc = u.get("peer_count", 1)
            if not (_is_int(pc) and pc > 0):
                errors.append(f"{utag}.peer_count 必须为正整数")
            _validate_specs(u.get("specs"), utag, errors)
        ic = item.get("interconnect")
        if ic is not None:
            itag = f"{tag}.interconnect"
            if not isinstance(ic, dict):
                errors.append(f"{itag} 必须为对象或 null")
            else:
                extra_i = set(ic) - INTERCONNECT_KEYS
                if extra_i:
                    errors.append(f"{itag} 含未知字段 {sorted(extra_i)}")
                _validate_specs(ic.get("specs"), itag, errors)
                if "unqualified" in ic and not isinstance(ic["unqualified"], bool):
                    errors.append(f"{itag}.unqualified 必须为布尔值")
                if _bad_text(ic.get("text")):
                    errors.append(f"{itag}.text 含可执行代码迹象")
        if not uplinks and ic is None:
            errors.append(f"{tag} 未给出任何上联或互联（空规则无意义）")
        if "ha_tech" in item and not isinstance(item["ha_tech"], str):
            errors.append(f"{tag}.ha_tech 必须为字符串")
        hm = item.get("ha_members")
        if hm is not None and not (_is_int(hm) and hm > 0):
            errors.append(f"{tag}.ha_members 必须为正整数或 null")
        if "line_no" in item and not _is_int(item["line_no"]):
            errors.append(f"{tag}.line_no 必须为整数")
        if "warnings" in item and not (
            isinstance(item["warnings"], list) and all(isinstance(w, str) for w in item["warnings"])
        ):
            errors.append(f"{tag}.warnings 必须为字符串数组")
        good.append(item)
    return good, errors


def _structure_errors(items: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    if not items:
        errors.append("规则集为空（至少 1 条连接规则）")
    seen: dict[tuple[str, ...], int] = {}
    for idx, item in enumerate(items):
        key = tuple(str(x) for x in item.get("device_types", []))
        if key in seen:
            errors.append(f"rules[{idx}] 与 rules[{seen[key]}] 设备类型重复：{list(key)}")
        else:
            seen[key] = idx
    return errors


# ------------------------------------------------------------------ 序列化

def rules_to_payload(rules: list[ConnectionRule], *, source: str = "") -> dict[str, Any]:
    """ConnectionRule[] → JSON 契约对象（供宿主 / 测试 / 草稿留痕使用）。"""
    out: list[dict[str, Any]] = []
    for r in rules:
        item: dict[str, Any] = {
            "device_types": list(r.device_types),
            "uplinks": [
                {
                    "specs": [
                        {"count": s.count, "speed": s.speed, **({"purpose": s.purpose} if s.purpose else {})}
                        for s in u.specs
                    ],
                    "peer_type": u.peer_type,
                    "peer_count": u.peer_count,
                    "text": u.text,
                }
                for u in r.uplinks
            ],
            "ha_tech": r.ha_tech,
            "ha_members": r.ha_members,
            "text": r.text,
            "line_no": r.line_no,
        }
        if r.interconnect is not None:
            item["interconnect"] = {
                "specs": [
                    {"count": s.count, "speed": s.speed, **({"purpose": s.purpose} if s.purpose else {})}
                    for s in r.interconnect.specs
                ],
                "unqualified": r.interconnect.unqualified,
                "text": r.interconnect.text,
            }
        if r.warnings:
            item["warnings"] = list(r.warnings)
        out.append(item)
    return {"source": source, "rules": out}


def payload_to_rules(items: list[dict[str, Any]]) -> list[ConnectionRule]:
    """已通过 schema 闸门的规则对象 → ConnectionRule[]（与离线解析器同构）。"""
    rules: list[ConnectionRule] = []
    for i, item in enumerate(items):
        uplinks = [
            UplinkRule(
                specs=[Spec(int(s["count"]), str(s["speed"]), str(s.get("purpose", "") or "")) for s in u["specs"]],
                peer_type=str(u["peer_type"]).strip(),
                peer_count=int(u.get("peer_count", 1)),
                text=str(u.get("text", "")),
            )
            for u in item.get("uplinks", [])
        ]
        ic = item.get("interconnect")
        interconnect = None
        if isinstance(ic, dict):
            interconnect = InterconnectRule(
                specs=[Spec(int(s["count"]), str(s["speed"]), str(s.get("purpose", "") or "")) for s in ic["specs"]],
                text=str(ic.get("text", "")),
                unqualified=bool(ic.get("unqualified", False)),
            )
        rules.append(
            ConnectionRule(
                device_types=[str(x) for x in item["device_types"]],
                uplinks=uplinks,
                interconnect=interconnect,
                ha_tech=str(item.get("ha_tech", "") or ""),
                ha_members=item.get("ha_members"),
                text=str(item.get("text", "")),
                line_no=int(item.get("line_no", i + 1)),
                warnings=list(item.get("warnings", []) or []),
            )
        )
    return rules


# ------------------------------------------------------------------ 闸门 + 草稿落盘

def _load_payload(source: Any) -> tuple[Any, str]:
    """接受：dict / list / JSON 文本 / JSON 文件路径。读不到或不合法返回 (None, 错误)。"""
    if isinstance(source, (dict, list)):
        return source, ""
    if isinstance(source, Path):
        if not source.exists():
            return None, f"文件不存在：{source}"
        try:
            return json.loads(source.read_text(encoding="utf-8")), ""
        except Exception as e:  # noqa: BLE001
            return None, f"JSON 解析失败：{e}"
    if isinstance(source, str):
        p = Path(source)
        if p.exists() and p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8")), ""
            except Exception as e:  # noqa: BLE001
                return None, f"JSON 解析失败：{e}"
        try:
            return json.loads(source), ""
        except Exception as e:  # noqa: BLE001
            return None, f"既不是存在的文件，也不是合法 JSON：{e}"
    return None, f"不支持的输入类型：{type(source).__name__}"


def review_topology_draft(
    source: Any,
    *,
    confirmed: bool = False,
    confirmed_by: str = "",
    adapter: str = "json_topology",
    write: bool = True,
) -> dict[str, Any]:
    """语义规则草稿的三道闸门：schema → 结构 → 人工确认。

    - 只有 `confirmed=True`（或文件里已带 `status=confirmed` 且 `confirmed_by` 非空）才生效；
    - 生效的确认件写 `output/topology_drafts/confirmed_rules.json`（带确认人 / 时间）；
    - 草稿（未确认）写 `draft_rules.json`，**不生效、不出表**；
    - 不合规直接 `rejected`，不落盘任何草稿 / 确认件，不猜测补全。
    """
    payload, load_err = _load_payload(source)
    gates: list[GateResult] = []
    if payload is None:
        gates.append(GateResult("schema", False, load_err or "无法读取输入"))
        return _result(False, REJECTED_STATUS, gates, [], "", "")

    if isinstance(payload, list):
        items_raw: Any = payload
        meta: dict[str, Any] = {}
    else:
        items_raw = payload.get("rules")
        meta = payload

    items, schema_errors = validate_topology_rules(items_raw)
    gates.append(
        GateResult(
            "schema",
            not schema_errors,
            "字段 / 枚举 / 未知字段 / 代码迹象校验通过" if not schema_errors else "；".join(schema_errors[:8]),
        )
    )
    struct_errors = _structure_errors(items) if not schema_errors else []
    gates.append(
        GateResult(
            "structure",
            not schema_errors and not struct_errors,
            "结构校验通过（设备类型唯一、每条规则至少一条链路）"
            if not (schema_errors or struct_errors)
            else ("；".join(struct_errors) or "前置 schema 未通过，结构校验跳过"),
        )
    )
    schema_structure_ok = not schema_errors and not struct_errors

    already_confirmed = (
        isinstance(meta, dict)
        and meta.get("status") == CONFIRMED_STATUS
        and bool(str(meta.get("confirmed_by") or "").strip())
    )
    confirm_ok = schema_structure_ok and (confirmed or already_confirmed)
    if confirm_ok:
        detail = "已人工确认" if confirmed else f"确认件（confirmed_by={meta.get('confirmed_by')}）"
    elif schema_structure_ok:
        detail = "草稿待人工确认，不生效、不出表"
    else:
        detail = "前置闸门未通过，不予确认"
    gates.append(GateResult("confirmation", confirm_ok, detail))

    effective = schema_structure_ok and confirm_ok
    status = REJECTED_STATUS if not schema_structure_ok else (CONFIRMED_STATUS if effective else DRAFT_STATUS)
    rules = payload_to_rules(items) if effective else []

    draft_path = confirmed_path = ""
    if write and schema_structure_ok:
        drafts_dir = _cfg.output_dir() / "topology_drafts"
        drafts_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "status": status,
            "adapter": adapter,
            "source": str(meta.get("source", "")) if isinstance(meta, dict) else "",
            "confirmed_by": (confirmed_by or str(meta.get("confirmed_by", ""))) if effective else "",
            "confirmed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S") if effective else "",
            "gates": [{"gate": g.gate, "passed": g.passed, "detail": g.detail} for g in gates],
            "note": "语义适配层只产出 ConnectionRule 草稿；未确认不生效、不参与出表，模型不参与任何出值。",
            "rules": items,
        }
        text = json.dumps(record, ensure_ascii=False, indent=2)
        draft_path_obj = drafts_dir / "draft_rules.json"
        draft_path_obj.write_text(text, encoding="utf-8")
        draft_path = str(draft_path_obj)
        if effective:
            conf_obj = drafts_dir / "confirmed_rules.json"
            conf_obj.write_text(text, encoding="utf-8")
            confirmed_path = str(conf_obj)

    return _result(effective, status, gates, rules, draft_path, confirmed_path)


def _result(
    effective: bool,
    status: str,
    gates: list[GateResult],
    rules: list[ConnectionRule],
    draft_path: str,
    confirmed_path: str,
) -> dict[str, Any]:
    return {
        "effective": effective,
        "status": status,
        "gates": [{"gate": g.gate, "passed": g.passed, "detail": g.detail} for g in gates],
        "rules_count": len(rules),
        "rules": rules,
        "draft_path": draft_path,
        "confirmed_path": confirmed_path,
    }


# ------------------------------------------------------------------ 适配器

class SemanticAdapter(ABC):
    """语义适配层契约：自然语言 / 拓扑 → 连接规则。

    输出类型刻意与离线解析器 `load_topology` 完全一致（ConnectionRule[]），
    这样下游「实例化 → 分配 → 出表」的确定性链路对输入来源无感。
    """

    name: str = "base"

    @abstractmethod
    def parse(self, source: str | Path) -> list[ConnectionRule]:
        """把输入解析为连接规则。实现者只能产出结构化语义，不得产出任何表格数值。"""
        raise NotImplementedError


class NullSemanticAdapter(SemanticAdapter):
    """离线默认：空实现，不产出任何规则、不参与生成（保住确定性红线）。"""

    name = "null"

    def parse(self, source: str | Path) -> list[ConnectionRule]:
        return []


class OfflineTopologyAdapter(SemanticAdapter):
    """确定性离线解析器（组网描述文本 → ConnectionRule[]），基线实现。"""

    name = "offline_topology"

    def parse(self, source: str | Path) -> list[ConnectionRule]:
        from ..parsers.topology import load_topology

        return load_topology(source)


class JsonTopologyAdapter(SemanticAdapter):
    """宿主 LLM / agent 的语义产出（ConnectionRule JSON）→ ConnectionRule[]。

    只接受**已确认**的规则稿：草稿 / 不合规 / 未确认的 JSON 一律抛 `TopologyGateError`，
    绝不静默降级成离线解析，也不参与出表。
    """

    name = "json_topology"

    def parse(self, source: str | Path) -> list[ConnectionRule]:
        review = review_topology_draft(source, confirmed=False, write=False)
        if not review["effective"]:
            detail = "；".join(f"{g['gate']}: {g['detail']}" for g in review["gates"] if not g["passed"])
            raise TopologyGateError(
                f"语义规则稿未通过闸门，不参与出表（{detail or 'unknown'}）；"
                "请先审阅并经 review_topology_draft(confirmed=True) / CLI --confirm-topology 确认"
            )
        return review["rules"]


def default_adapter() -> SemanticAdapter:
    """返回离线默认适配器：空实现——离线模式下模型语义层不启用。

    语义产出通道走 `JsonTopologyAdapter`（需经人工确认闸门），由 pipeline 按输入类型选用。
    """
    return NullSemanticAdapter()
