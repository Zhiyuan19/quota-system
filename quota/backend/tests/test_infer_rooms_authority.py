"""机房推断的两条硬规则。

1. **同名同型号的多条记录共享一个机房**：设备清单常把同一批设备拆成 1+2+1 三行，
   图纸里的位置却是同一处。逐行判断 + 「只填没机房的那条」会让旧值永久保留，
   表三甲里同一定额被拆成两条（TSY3-031 = 10 + 1）。
2. **两份表冲突时听权威表的**：「网管名称」表是落地台账，一台设备只有一个位置；
   功耗表按机架抄，分段方式不同就会把设备串到别的机房。
"""
import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "app/agent/hermes"))

from app.agent.hermes_adapter import session_ctx  # noqa: E402
from app.agent.models import AgentSession  # noqa: E402
from tools.quota.quota_rooms import _infer_rooms  # noqa: E402

ROOM_A = "粤港澳大湾区一体化数据中心A2栋四层综合机房06"
ROOM_B = "粤港澳大湾区一体化数据中心A2栋二层综合机房02"


def _build(tmp_path, sheets: dict[str, list[list]]) -> str:
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for sn, rows in sheets.items():
        ws = wb.create_sheet(sn[:31])
        for row in rows:
            ws.append(row)
    path = tmp_path / "rack.xlsx"
    wb.save(path)
    return str(path)


# 功耗表把 4 台分到两个机房（表按机架分段，容易串）
POWER_A = [
    ["", ROOM_A],
    ["备注", "上架设备名称", "厂家型号", "机架号"],
    ["新增设备", "千兆带外管理交换机-1", "S5552S", "15-01"],
    ["新增设备", "千兆带外管理交换机-2", "S5552S", "15-02"],
]
POWER_B = [
    ["", ROOM_B],
    ["备注", "上架设备名称", "厂家型号", "机架号"],
    ["新增设备", "千兆带外管理交换机-9", "S5552S", "01-09"],
    ["新增设备", "千兆带外管理交换机-10", "S5552S", "01-10"],
]
# 网管名称表：全部在 ROOM_A（权威）
MGMT = [
    ["所属机房", "所属机架", "设备名称"],
    [ROOM_A, "15-01", "千兆带外管理交换机-1"],
    [ROOM_A, "15-02", "千兆带外管理交换机-2"],
    [ROOM_A, "15-09", "千兆带外管理交换机-9"],
    [ROOM_A, "15-10", "千兆带外管理交换机-10"],
]

RAW = [
    {"name": "千兆带外管理交换机\n（裸金属）", "spec": "S5552S",
     "raw_spec": "千兆带外管理交换机（裸金属） 台 1 S5552S", "quantity": 1},
    {"name": "千兆带外管理交换机\n（裸金属）", "spec": "S5552S",
     "raw_spec": "千兆带外管理交换机（裸金属） 台 2 S5552S", "quantity": 2},
    {"name": "千兆带外管理交换机\n（裸金属）", "spec": "S5552S",
     "raw_spec": "千兆带外管理交换机（裸金属） 台 1 S5552S", "quantity": 1},
]


def _run(path, raw, confirmed=None):
    session = AgentSession()
    session.id = 1
    session.file_path = path
    session.equipment_raw = [dict(r) for r in raw]
    session.equipment_confirmed = [dict(c) for c in (confirmed or [])]
    token = session_ctx.set(session)
    try:
        out = json.loads(_infer_rooms({}))
    finally:
        session_ctx.reset(token)
    return out, session


def test_authoritative_sheet_beats_power_table(tmp_path):
    """功耗表一半记在 B 机房，但网管名称表全写 A → 全部 A。"""
    path = _build(tmp_path, {
        "设备清单": [["序号", "设备名称", "规格型号", "数量", "单位"],
                    [1, "千兆带外管理交换机", "S5552S", 4, "台"]],
        "机架功耗表（A）": POWER_A,
        "机架功耗表（B）": POWER_B,
        "网管名称": MGMT,
    })
    _, session = _run(path, RAW)
    rooms = {(c.get("room") or "") for c in session.equipment_confirmed if c}
    assert rooms == {ROOM_A}


def test_reinfer_overwrites_stale_room(tmp_path):
    """重新推断必须覆盖历史误判的机房，而不是只填「空的」那几条。"""
    path = _build(tmp_path, {
        "设备清单": [["序号", "设备名称", "规格型号", "数量", "单位"],
                    [1, "千兆带外管理交换机", "S5552S", 4, "台"]],
        "机架功耗表（A）": POWER_A,
        "机架功耗表（B）": POWER_B,
        "网管名称": MGMT,
    })
    # 模拟旧状态：第三条曾被误判到 B
    stale = [dict(r) for r in RAW]
    stale[2]["room"] = ROOM_B
    _, session = _run(path, RAW, confirmed=stale)
    assert session.equipment_confirmed[2]["room"] == ROOM_A
