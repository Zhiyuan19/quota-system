"""端口占用与分配：v2.5 五条核心硬规则（不可关闭）。

R1 容量硬约束：池内剩余 ≥ 本期所需，不足阻塞告警，不跨池挪用
R2 速率链：链路速率 = 光模块速率 ≤ 端口速率（本期按精确速率分池，不自动降速）
R3 封装匹配：光模块封装 == 端口封装（按速率分池已隐含，单列校验）
R4 功能端口：mgmt / console 优先独立口；无独立口时降级用最后一个 GE 电口（default_fallback）；
   无剩余 GE 电口即不降级（不跨速率、不改用光口），输出阻断告警交人工确认
R5 业务端口：先用途分区（按速率分池）→ 池内按号升序 → 按设备类型连续分块不交叉
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..models import STATUS_EMPTY, STATUS_OCCUPIED, DeviceInstance, Issue, Port


@dataclass
class Allocator:
    device: DeviceInstance
    ports: list[Port]
    issues: list[Issue] = field(default_factory=list)
    cursor: dict[str, int] = field(default_factory=dict)
    # 该型号是否把 Console / MGMT 列入端口表；未列入时用业务口替代属正常口径，不告警
    functional_in_table: bool = True
    # 已报过的容量不足速率（同一设备同一速率只报一次，避免重复刷屏）
    _capacity_reported: set[str] = field(default_factory=set)
    # 已降级占用过业务口的 kind（同一功能口只借一个业务口，不重复借用）
    _fallback_done: set[str] = field(default_factory=set)

    def pool(self, speed: str) -> list[Port]:
        return [p for p in self.ports if p.link_speed == speed]

    def free(self, speed: str) -> list[Port]:
        """可用端口：链路速率匹配、未占用、且**已实配模块**（无模块插不了线）。"""
        return [
            p
            for p in self.ports
            if p.link_speed == speed and p.status == STATUS_EMPTY and p.has_module()
        ]

    def unmoduled(self, speed: str | None = None) -> list[Port]:
        """无实配模块的光口：存在但不可接链路。"""
        return [
            p
            for p in self.ports
            if p.port_type == "光口"
            and p.role == "business"
            and not p.has_module()
            and (speed is None or p.speed == speed)
        ]

    def take(self, speed: str, count: int, reason: str) -> list[Port]:
        """从指定链路速率池按号升序取端口；容量不足即阻塞，不跨池挪用。"""
        free = self.free(speed)
        if len(free) < count:
            if speed not in self._capacity_reported:
                self._capacity_reported.add(speed)
                self.issues.append(
                    Issue(
                        level="blocking",
                        code="R1_PORT_CAPACITY_INSUFFICIENT",
                        message=(
                            f"{self.device.name} 的 {speed} 可用端口不足：本次需要 {count}，剩余 {len(free)}"
                            f"（未实配模块的光口不可接链路，后续同类需求不再重复报）"
                        ),
                        target=self.device.name,
                        detail={"speed": speed, "need": count, "free": len(free), "reason": reason},
                    )
                )
            return []
        picked = free[:count]
        for p in picked:
            p.status = STATUS_OCCUPIED
            p.source = "rule"
        return picked

    def functional_fallback_candidates(self) -> list[Port]:
        """R4 降级候选：**只限 GE 速率的电口**，且未占用、可接线，按端口号升序返回。

        降级不是「随便找个口顶上」——功能口本身是电口，只能接电口，
        所以候选池必须同时满足「速率 = GE」与「形态 = 电口」，光口一律不在候选内。
        """
        return [p for p in self.free("GE") if p.port_type == "电口"]

    def take_functional(self, kind: str) -> Port | None:
        """功能端口接入（R4）：① 独立 mgmt/console 口 → ② 降级用最后一个 GE 电口 → ③ 无 GE 电口即不降级。

        **降级的前提**：该设备必须还有剩余的 GE 电口可用。降级只用「最后一个」GE 电口，
        即剩余 GE 电口里端口号最大的那个，不抢占已占用口、不换速率、不动光口。

        **无 GE 电口时不触发降级**：不向上找 10GE / 25GE / 100GE 池，直接输出阻断告警
        `R4_FUNCTIONAL_PORT_UNAVAILABLE` 交人工处置（补配 GE 板卡、改接带外网络、
        或确认该功能口本期不接）。这样做的原因是电口接光口物理不成立，
        且功能口链路速率只有 GE，跨速率顶替会同时违反 C1 形态一致与 R2 速率链两条硬规则。
        """
        named = [p for p in self.ports if p.role == kind and p.status == STATUS_EMPTY]
        if named:
            named[0].status = STATUS_OCCUPIED
            named[0].source = "rule"
            return named[0]
        candidates = self.functional_fallback_candidates()
        if candidates and kind not in self._fallback_done:
            port = candidates[-1]
            port.status = STATUS_OCCUPIED
            port.note = f"{kind} 使用最后一个 GE 电口替代"
            self._fallback_done.add(kind)
            if self.functional_in_table:
                port.source = "default_fallback"
                self.issues.append(
                    Issue(
                        level="warning",
                        code="R4_FUNCTIONAL_PORT_FALLBACK",
                        message=f"{self.device.name} 无独立 {kind} 口，按规则用最后一个 GE 电口（{port.display_no}）替代",
                        target=self.device.name,
                    )
                )
            else:
                # 型号未把功能口列入端口表：功能口物理存在但不占端口表行，接线走业务口
                port.source = "rule"
            return port
        # 不可降级 → 阻断（不跨速率、不改用光口、不重复借用业务口）
        reused = kind in self._fallback_done
        if reused:
            message = (
                f"{self.device.name} 的 {kind} 已降级占用一个业务口，同一功能口不重复借用业务口；"
                f"本条第 {kind} 链路不落地，须人工确认是否应加配功能口"
            )
        else:
            message = (
                f"{self.device.name} 无独立 {kind} 口，且无剩余 GE 电口可降级；"
                f"按 R4 不跨速率降级（不改用光口），{kind} 链路本期不落地，须人工确认接入方案"
            )
        self.issues.append(
            Issue(
                level="blocking",
                code="R4_FUNCTIONAL_PORT_UNAVAILABLE",
                message=message,
                target=self.device.name,
                detail={"kind": kind, "fallback_required": "GE 电口", "candidates": len(candidates)},
            )
        )
        return None

    def check_package(self, port: Port) -> None:
        """R3：光模块封装必须与端口封装一致。"""
        if port.port_type == "电口" and port.package != "RJ45":
            self.issues.append(
                Issue("blocking", "R3_PACKAGE_MISMATCH", f"{self.device.name} {port.display_no} 端口封装与模块不一致", self.device.name)
            )


def _peer_port_text(port: Port, peer_is_network: bool) -> str:
    """对端端口号：网络设备按真表口径写三段号，服务器按厂商字典（待补）。

    v3.6 起 `port.display_no` 本身就是 X/X/X 三段号（盒式 0/0/N、框式 {slot}/0/N），
    直接透传即可，不再二次拼前缀（否则会得到 `1/0/1/0/1` 这种双重前缀）。
    功能口（Console）没有端口号，真表对端列直接写角色标签（如 MGMT），
    不写「0/0/」这种空值。
    """
    if peer_is_network:
        if not port.display_no:
            return port.module or {"mgmt": "MGMT", "console": "Console", "combo": "COMBO"}.get(port.role, "")
        return port.display_no
    return "待确认"
