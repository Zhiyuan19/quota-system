"""③ 规则引擎包 —— 规则库 + 函数执行器 + 自然语言编译工具。

显式边界（v3.7 四模块调整）：port_alloc / cable / registry / compiler / cabling 归位于此。
本期新增 registry（注册表与执行入口）与 compiler（自然语言→受限 DSL + 五道闸门），
不改现有 R1–R5 / C1–C5 的执行逻辑，pipeline 仍直接调用原函数，零行为变化。
"""
from .registry import (  # noqa: F401
    Decision,
    RuleExecutor,
    RuleMeta,
    RuleRegistry,
    default_registry,
)
from .compiler import (  # noqa: F401
    Compilation,
    GateResult,
    compile_natural_rule,
    compile_with_gates,
)
