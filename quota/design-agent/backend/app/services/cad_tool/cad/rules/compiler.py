"""自然语言 → 受限 DSL 编译工具 + 五道闸门（决策 2，2026-11-18）。

硬约定（不可推翻，见 template_mapping.yaml::port_allocation_rules 与 v3.6 方案 5.3）：
  - 自然语言规则**禁止编译为可执行代码**——本工具只产出声明式 DSL 数据（dict/YAML），
    由确定性解释器执行；不生成脚本、不 eval、不执行任意表达式、不做文件/网络调用。
  - 编译产物默认是 draft，**draft 绝不生效**；模型 / 编译输出永不自动发布。
  - 必须经五道闸门：Schema 校验 → 语义规范化与冲突检测 → 干跑影响预览 →
    人工确认 → 版本化发布（可回滚、记录所用版本）。
  - 五条端口核心基线不可被 DSL 规则关闭或覆盖；冲突检测阶段直接拒绝。

本模块本期是**可运行的工具骨架**：编译采用确定性模板映射（不调用模型，输出可复现），
预留 SemanticAdapter 作为可选的自然语言理解前端；无论何种前端，产出都只能是受限 DSL，
并统一进入五道闸门。它不接入 pipeline，因此不改变任何现有输出。

DSL 字段（与 v3.6 方案 5.3 一致）：
  id / version / scope / action{type,target,direction,group_by} / priority /
  conflict_group / source_text / confidence / status(draft|confirmed|disabled) / enabled
action 枚举：ordering / grouping / exclude / reserve / spread / module_quota
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Callable

ACTION_ENUM = {"ordering", "grouping", "exclude", "reserve", "spread", "module_quota"}
STATUS_ENUM = {"draft", "confirmed", "disabled"}
CORE_BASELINE_IDS = {"R1", "R2", "R3", "R4", "R5"}

# 确定性模板映射：自然语言关键词 → 受限 DSL action（不含任何代码生成）
_ACTION_PATTERNS: list[tuple[re.Pattern[str], dict[str, Any]]] = [
    (re.compile(r"从小号到大号|升序|从小到大|按号升序"),
     {"type": "ordering", "target": "port_no", "direction": "ascending"}),
    (re.compile(r"从大号到小号|降序|从大到小"),
     {"type": "ordering", "target": "port_no", "direction": "descending"}),
    (re.compile(r"同组|聚合|放在一组|成组"),
     {"type": "grouping", "target": "device_class"}),
    (re.compile(r"排除|不使用|禁用端口"),
     {"type": "exclude", "target": "port_no"}),
    (re.compile(r"预留|保留端口"),
     {"type": "reserve", "target": "port_no"}),
    (re.compile(r"跨板卡|分散|不同板卡"),
     {"type": "spread", "target": "card"}),
    (re.compile(r"光模块.*配额|模块配额|按模块分配"),
     {"type": "module_quota", "target": "module"}),
]


@dataclass
class GateResult:
    """一道闸门的判定结果。"""

    gate: str
    passed: bool
    detail: str = ""
    payload: Any = None


@dataclass
class Compilation:
    """编译产物：受限 DSL（纯数据）+ 五道闸门留痕。"""

    draft: dict[str, Any]
    gates: list[GateResult] = field(default_factory=list)

    @property
    def effective(self) -> bool:
        """是否生效：只有走完五道闸门且状态 confirmed 才生效。"""
        return (
            self.draft.get("status") == "confirmed"
            and bool(self.gates)
            and all(g.passed for g in self.gates)
        )

    @property
    def passed(self) -> bool:
        return all(g.passed for g in self.gates)


def compile_natural_rule(
    text: str,
    rule_id: str = "R001",
    priority: int = 100,
    conflict_group: str | None = None,
) -> dict[str, Any]:
    """把一条自然语言规则编译为受限 DSL draft（数据，不是代码）。

    未能识别时返回 status=draft 且 action=None 的产物——它会在 Schema 闸门被拒，
    不会猜测补全，也不会落到任何规则集里。
    """
    action: dict[str, Any] | None = None
    for pattern, templ in _ACTION_PATTERNS:
        if pattern.search(text or ""):
            action = copy.deepcopy(templ)
            break
    return {
        "id": rule_id,
        "version": 1,
        "scope": {"port_speed": "any", "link_class": "intra_office"},
        "action": action,
        "priority": priority,
        "conflict_group": conflict_group or (action["type"] if action else "unresolved"),
        "source_text": text,
        "confidence": 0.9 if action else 0.0,
        "status": "draft",
        "enabled": False,
    }


# --------------------------------------------------------------- 五道闸门

def gate_schema(draft: dict[str, Any]) -> GateResult:
    """闸门 1：字段、枚举、范围合法性；不合法直接拒绝，不猜测补全。"""
    required = {"id", "version", "scope", "action", "priority", "status"}
    missing = [k for k in required if k not in draft]
    if missing:
        return GateResult("schema_validation", False, f"缺字段：{missing}")
    if draft.get("status") not in STATUS_ENUM:
        return GateResult("schema_validation", False, f"非法 status：{draft.get('status')}")
    action = draft.get("action")
    if not isinstance(action, dict) or action.get("type") not in ACTION_ENUM:
        return GateResult("schema_validation", False,
                          f"action.type 必须是 {sorted(ACTION_ENUM)} 之一，实际 {action!r}")
    # 禁止把任意代码 / 表达式塞进字符串字段
    forbidden = re.compile(r"\b(eval|exec|compile|__import__|open|system|subprocess)\b|lambda\s*:", re.I)
    for key in ("source_text", "id", "conflict_group"):
        if forbidden.search(str(draft.get(key, ""))):
            return GateResult("schema_validation", False, f"字段 {key} 含可执行代码迹象，拒绝")
    return GateResult("schema_validation", True, "字段与枚举合法，无可执行代码", draft)


def gate_conflict(
    draft: dict[str, Any],
    existing: list[dict[str, Any]] | None = None,
) -> GateResult:
    """闸门 2：与现有规则集比对，识别重复 / 互斥 / 优先级矛盾；核心基线不可覆盖。"""
    if str(draft.get("id", "")).split("-")[0] in CORE_BASELINE_IDS:
        return GateResult("conflict_detection", False,
                          "编译规则 id 与端口核心基线 R1–R5 冲突，禁止覆盖")
    for prior in existing or []:
        if prior.get("id") == draft.get("id"):
            return GateResult("conflict_detection", False, f"规则 id 重复：{draft['id']}")
        if (
            prior.get("conflict_group") == draft.get("conflict_group")
            and isinstance(prior.get("action"), dict)
            and isinstance(draft.get("action"), dict)
            and prior["action"].get("type") == draft["action"].get("type")
            and prior["action"].get("direction") != draft["action"].get("direction")
        ):
            return GateResult("conflict_detection", False,
                              f"同组 {draft['conflict_group']} 内动作方向相反")
    return GateResult("conflict_detection", True, "无重复 / 互斥 / 核心基线冲突")


def gate_dry_run(
    draft: dict[str, Any],
    preview: Callable[[dict[str, Any]], Any] | None = None,
) -> GateResult:
    """闸门 3：不写表的前提下模拟应用，输出影响预览。"""
    if preview is None:
        return GateResult("dry_run_impact_preview", True,
                          "未提供干跑预览器；标记需人工复核影响，不写表")
    try:
        impact = preview(draft)
        return GateResult("dry_run_impact_preview", True, "干跑完成（未写表）", impact)
    except Exception as exc:  # 干跑失败即视为未通过，不猜测
        return GateResult("dry_run_impact_preview", False, f"干跑异常：{exc}")


def gate_human_confirm(draft: dict[str, Any], confirmed: bool = False) -> GateResult:
    """闸门 4：人工确认。未经确认，状态保持 draft，绝不生效。"""
    if not confirmed:
        d = copy.deepcopy(draft)
        d["status"] = "draft"
        d["enabled"] = False
        return GateResult("human_confirmation", False,
                          "未经人工确认，保持 draft 且不生效", d)
    return GateResult("human_confirmation", True, "已人工确认")


def gate_publish(draft: dict[str, Any], version: str = "1") -> GateResult:
    """闸门 5：版本化发布与回滚。发布后状态 confirmed、可禁用可回滚。"""
    published = copy.deepcopy(draft)
    published["version"] = version
    published["status"] = "confirmed"
    published["enabled"] = True
    return GateResult("versioned_publish", True, f"发布版本 {version}（可回滚）", published)


def compile_with_gates(
    text: str,
    *,
    rule_id: str = "R001",
    conflict_group: str | None = None,
    existing: list[dict[str, Any]] | None = None,
    preview: Callable[[dict[str, Any]], Any] | None = None,
    confirmed: bool = False,
    version: str = "1",
) -> Compilation:
    """完整链路：编译 → 五道闸门。默认不确认、不生效。

    调用方要发布，必须显式确认（confirmed=True）且前四道闸门全部通过；
    任一道失败即停止在失败处，不继续发布。
    """
    draft = compile_natural_rule(text, rule_id=rule_id, conflict_group=conflict_group)
    comp = Compilation(draft=copy.deepcopy(draft))

    g1 = gate_schema(draft)
    comp.gates.append(g1)
    if not g1.passed:
        return comp

    g2 = gate_conflict(draft, existing)
    comp.gates.append(g2)
    if not g2.passed:
        return comp

    g3 = gate_dry_run(draft, preview)
    comp.gates.append(g3)
    if not g3.passed:
        return comp

    g4 = gate_human_confirm(draft, confirmed=confirmed)
    comp.gates.append(g4)
    if not g4.passed:
        comp.draft = g4.payload or draft
        return comp

    g5 = gate_publish(draft, version=version)
    comp.gates.append(g5)
    comp.draft = g5.payload or draft
    return comp
