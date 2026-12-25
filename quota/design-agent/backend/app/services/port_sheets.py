# -*- coding: utf-8 -*-
"""分类型端口表映射：一种网络设备一张端口表（{设备类型}端口表）+ 旧名兼容。"""
from __future__ import annotations

import re

# 模板预置的 6 张分类型端口表（按设备类型）
PORT_TYPES = ["出口交换机", "防火墙", "业务交换机", "存储交换机", "带内管理交换机", "带外管理交换机"]
PORT_SHEETS = [f"{t}端口表" for t in PORT_TYPES]

# 旧名 → 新名（2026-12-24 改名：带内管理端口表 → 带内管理交换机端口表）
SHEET_ALIASES = {"带内管理端口表": "带内管理交换机端口表"}

# 设备名前缀 → 设备类型（长的优先，避免「带内管理交换机」被「交换机」类误判）
_TYPE_HINTS = [
    ("带外管理交换机", "带外管理交换机"),
    ("带内管理交换机", "带内管理交换机"),
    ("出口交换机", "出口交换机"),
    ("业务交换机", "业务交换机"),
    ("存储交换机", "存储交换机"),
    ("防火墙", "防火墙"),
]


def normalize_sheet_name(name: str) -> str:
    return SHEET_ALIASES.get((name or "").strip(), (name or "").strip())


def is_port_sheet(name: str) -> bool:
    return normalize_sheet_name(name).endswith("端口表")


def sheet_for_type(type_name: str) -> str:
    """设备类型 → 端口表名；未知类型返回 ''。"""
    t = (type_name or "").strip()
    if not t:
        return ""
    if t.endswith("端口表"):
        return normalize_sheet_name(t)
    for key, typ in _TYPE_HINTS:
        if key in t:
            return f"{typ}端口表"
    # 通用规则：类型名去掉「交换机」等后缀仍按原样建表（一种网络设备一张表）
    return f"{t}端口表"


def infer_port_type(device_name: str) -> str:
    """由本端设备名推断端口表：如「业务交换机-1」→ 业务交换机端口表。"""
    n = (device_name or "").strip()
    for key, typ in _TYPE_HINTS:
        if key in n:
            return f"{typ}端口表"
    m = re.match(r"^([\u4e00-\u9fa5A-Za-z（）()]+?)[-－_]?\d+$", n)
    if m and ("交换机" in m.group(1) or "防火墙" in m.group(1)):
        return f"{m.group(1)}端口表"
    return "带内管理交换机端口表"


def port_sheet_names(wb_sheetnames: list[str]) -> list[str]:
    """返回工作簿中实际存在的端口表名（规范名，兼容旧名）。"""
    out = []
    for s in wb_sheetnames:
        n = normalize_sheet_name(s)
        if n.endswith("端口表") and n not in out:
            out.append(n)
    return out
