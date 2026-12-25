"""规则注册表与统一执行入口 —— 规则引擎模块（决策 2，2026-11-18）。

定位：把散落在 template_mapping.yaml、五份基线 YAML 与代码常量里的「规则元数据」
      （ID / 版本 / 来源 / 启停 / 依赖基线 / 能否关闭）收敛到一处，并给出统一的
      RuleExecutor 入口。规则「内容」仍由 YAML 承载，代码只做执行，不做编译。

硬约定（不可推翻）：
  - 五条端口核心基线 R1–R5 不可关闭（core_baseline_cannot_be_disabled）；
  - 线缆 C1–C5 可逐条启停，但物理一致性最低要求恒开；
  - 本模块只读现有配置，不改任何规则行为，不接入 pipeline 调用路径；
  - 执行结果保持与现有函数（decide / allocate）同构，零行为变化。

本模块是「规则库元数据视图 + 统一入口骨架」，为后续把 run() 内联调用收口做准备，
本期 pipeline 仍直接调用原函数，因此输出数字完全不变。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ..config import RuleConfig, load_rules


@dataclass(frozen=True)
class RuleMeta:
    """一条规则的元数据（不是规则内容本身，内容在 YAML / 代码执行器里）。"""

    rule_id: str
    name: str
    category: str                  # port_allocation / cable_selection / cabling
    baseline_version: str          # 依赖的基线版本
    can_disable: bool              # 核心基线不可关闭
    enabled_by_default: bool = True
    source: str = "baseline"       # baseline / dsl_compiled / project_config


@dataclass
class Decision:
    """统一决策结果，与各执行器原生结果同构。"""

    rule_id: str
    blocked: bool = False
    issues: list[Any] = field(default_factory=list)
    value: Any = None
    rule_refs: list[str] = field(default_factory=list)


class RuleRegistry:
    """规则注册表：从配置构建全部规则的元数据视图，提供查询与启停状态。"""

    def __init__(self, rules: RuleConfig | None = None) -> None:
        self.rules = rules or load_rules()
        self._meta: dict[str, RuleMeta] = {}
        self._build()

    def _build(self) -> None:
        raw = self.rules.raw
        br = raw.get("business_rules", {})
        pa = br.get("port_allocation_baseline", {})
        cb = br.get("cable_selection_baseline", {})
        pa_version = str(pa.get("ruleset_version", ""))
        cb_version = str(cb.get("cable_matrix_version", ""))

        # 端口占用：R1–R5 核心基线，不可关闭
        port_names = {
            "R1": "端口数量硬约束",
            "R2": "速率链",
            "R3": "封装匹配",
            "R4": "功能端口",
            "R5": "业务端口顺序",
        }
        for rid, name in port_names.items():
            self._meta[rid] = RuleMeta(
                rule_id=rid,
                name=name,
                category="port_allocation",
                baseline_version=pa_version,
                can_disable=False,
            )

        # 线缆选型：C1–C5，可逐条启停
        cable_rules = (cb.get("rules") or {})
        if isinstance(cable_rules, dict):
            ids = list(cable_rules.keys())
        else:
            ids = [r.get("id", "") if isinstance(r, dict) else str(r) for r in cable_rules]
        short = {"C1": "连接器与模块匹配", "C2": "光连接器分类搭配", "C3": "单多模",
                 "C4": "长度分档", "C5": "模块字典驱动"}
        for full_id in ids:
            key = str(full_id).split("_")[0] if full_id else ""
            self._meta[str(full_id)] = RuleMeta(
                rule_id=str(full_id),
                name=short.get(key, str(full_id)),
                category="cable_selection",
                baseline_version=cb_version,
                can_disable=True,
            )
        # 保证 C1–C5 短码也在表中（配置里可能只存长 ID）
        for cid, name in short.items():
            if not any(k.startswith(cid) for k in self._meta):
                self._meta[cid] = RuleMeta(
                    rule_id=cid,
                    name=name,
                    category="cable_selection",
                    baseline_version=cb_version,
                    can_disable=True,
                )

        # 布线规则：本期占位（走线方式 / 长度不做，落表待确认）
        self._meta["B0"] = RuleMeta(
            rule_id="B0",
            name="布线方式 / 长度（本期待确认）",
            category="cabling",
            baseline_version="",
            can_disable=False,
            enabled_by_default=False,
        )

    def get(self, rule_id: str) -> RuleMeta | None:
        return self._meta.get(rule_id)

    def all(self) -> list[RuleMeta]:
        return list(self._meta.values())

    def by_category(self, category: str) -> list[RuleMeta]:
        return [m for m in self._meta.values() if m.category == category]

    def is_enabled(self, rule_id: str) -> bool:
        meta = self.get(rule_id)
        if meta is None:
            return False
        if not meta.enabled_by_default:
            return False
        if meta.category != "cable_selection":
            return True
        key = rule_id.split("_")[0] if "_" in rule_id else rule_id
        return self.rules.cable_rule_enabled.get(
            f"{key}_optical_connectors" if key == "C2" else rule_id, True
        )

    def can_set_enabled(self, rule_id: str) -> bool:
        meta = self.get(rule_id)
        return bool(meta and meta.can_disable)

    def summary(self) -> dict[str, Any]:
        return {
            "total": len(self._meta),
            "port_allocation": len(self.by_category("port_allocation")),
            "cable_selection": len(self.by_category("cable_selection")),
            "cabling": len(self.by_category("cabling")),
            "non_disableable": [m.rule_id for m in self._meta.values() if not m.can_disable],
        }


class RuleExecutor:
    """统一执行入口骨架：按规则类别路由到现有确定性函数。

    本期只提供「注册 + 路由」骨架，不改变 decide / take 的调用方式；
    pipeline 仍直接调用原函数。未来收口时，把 run() 里的调用换成
    executor.execute(...) 即可，规则内容不变。
    """

    def __init__(self, registry: RuleRegistry | None = None) -> None:
        self.registry = registry or RuleRegistry()

    def execute(self, rule_id: str, handler: Callable[..., Any], *args: Any, **kwargs: Any) -> Decision:
        """按 rule_id 查注册表决定能否执行，再调用传入的确定性 handler。

        handler 由调用方注入（现有函数），因此本方法不改变任何规则逻辑；
        仅负责「规则是否启用 / 是否可关闭」的元数据校验。
        """
        meta = self.registry.get(rule_id)
        if meta is None:
            return Decision(rule_id=rule_id, blocked=True,
                            issues=[f"RULE_NOT_REGISTERED: {rule_id}"])
        if not self.registry.is_enabled(rule_id):
            return Decision(rule_id=rule_id, blocked=False, value=None,
                            issues=[f"RULE_DISABLED: {rule_id}"])
        result = handler(*args, **kwargs)
        return Decision(rule_id=rule_id, value=result, rule_refs=[rule_id])


def default_registry() -> RuleRegistry:
    return RuleRegistry()
