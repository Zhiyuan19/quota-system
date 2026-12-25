"""设备采购状态：利旧不能被误判成搬迁。

背景：`SHEET_PATTERNS["relocation"]` 里带了「利旧/替换/退网」，于是
「二楼利旧B-leaf」「二楼B-leaf交换机替换光模块」这些**利旧设备的端口表**
也被当成搬迁对照表，表里的「对端设备」列被整批收进搬迁名单，
结果清单里大批利旧设备被强制标成 relocation。
再加上 `_is_relocation` 用「互相包含」判定，「GPU服务器」会撞上对照表里的
「GPU服务器-1」，同系列设备一起被误标。
"""
import asyncio
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "app/agent/hermes"))

import pytest  # noqa: E402

from tools.quota import quota_equipment  # noqa: E402
from tools.quota.quota_equipment import (  # noqa: E402
    _is_relocation,
    _relocation_names,
    _relocation_records,
    _set_purchase_status,
)
from tools.quota._sheet_utils import is_sheet  # noqa: E402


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


def test_favorable_sheets_contribute_no_names(tmp_path):
    """「二楼利旧B-leaf」「换光模块」这类表即使带「设备名称」列，也不产出搬迁名单。"""
    rows = [["设备名称", "机架", "位置"], ["千兆带外管理交换机-11", "02-08", "A2栋二层综合机房02"]]
    path = _build(tmp_path, {
        "二楼利旧B-leaf": rows,
        "二楼B-leaf交换机替换光模块": rows,
        "机柜正视图（搬迁拆除）": rows,
    })
    assert _relocation_names(path) == set()


FOUR_COL = ["序号", "搬迁前机房名称", "搬迁前设备名称", "搬迁后机房名称", "搬迁后设备名称"]


def test_peer_device_column_not_collected(tmp_path):
    """端口表里只有「对端设备」列 → 不能把别人的设备名当搬迁名单。"""
    path = _build(tmp_path, {
        "设备端口表": [
            ["槽位", "板卡名称", "对端设备", "对端设备位置"],
            ["1", "10GE多模", "千兆带外管理交换机-11", "02-08"],
            ["2", "10GE多模", "串口交换机-3", "02-11"],
        ],
    })
    assert _relocation_names(path) == set()


def test_row_marked_existing_is_skipped(tmp_path):
    """对照表里写明「本期利旧」的行不算搬迁。"""
    path = _build(tmp_path, {"搬迁对照表": [
        FOUR_COL,
        [1, "A2栋二层综合机房02", "核心交换机-1", "A2栋四层综合机房06", "核心交换机-1", "本期利旧，原地不动"],
    ]})
    assert _relocation_names(path) == set()


def test_real_relocation_rows_collected(tmp_path):
    path = _build(tmp_path, {"搬迁前后对照表": [
        FOUR_COL,
        [1, "A2栋二层综合机房02", "Spine交换机-3", "A2栋四层综合机房06", "Spine交换机-1（4楼）"],
    ]})
    names = _relocation_names(path)
    assert any("Spine交换机-1" in n for n in names), names


def test_series_name_not_misjudged_as_relocation():
    """「GPU服务器」≠「GPU服务器-1」：包含/去序号匹配会把整批同系列设备拖下水。"""
    names = {"GPU服务器-1", "GPU服务器-2"}
    assert not _is_relocation("GPU服务器", names)
    assert _is_relocation("GPU服务器-1", names)
    assert _is_relocation("GPU服务器-1（4楼）", names)   # 全半角括号差异归一后仍相等


def test_parts_are_not_the_host():
    """板卡/模块类名字与整机不同名，不因为共享主干就被判搬迁。"""
    names = {"Spine交换机-1（4楼）"}
    assert not _is_relocation("业务Spine交换机板卡", names)


# ── 对照表结构化 & LLM 兜底 ──────────────────────────────────
RELOC_TABLE = [
    ["", "序号", "搬迁前机房名称", "机柜编号", "U位", "搬迁前设备名称",
     "搬迁后机房名称", "机柜编号", "U位", "搬迁后设备名称", "设备型号", "备注"],
    ["", 1, "A2栋二层综合机房02", "01-05", "3-18U", "Spine交换机-3",
     "A2栋四层综合机房06", "15-01", "5-20U", "Spine交换机-1（4楼）", "CE16808",
     "拆走搬迁至A2栋4楼综合机房06"],
]


def test_relocation_records_are_structured(tmp_path):
    """对照表要读成「搬迁前/后 机房+设备名+备注」，LLM 才有得判断。"""
    path = _build(tmp_path, {"2台Spine交换机搬迁前后对照表": RELOC_TABLE})
    recs = _relocation_records(path)
    assert len(recs) == 1
    r = recs[0]
    assert "Spine交换机-3" in r["from_name"]
    assert "Spine交换机-1" in r["to_name"]
    assert "二层综合机房02" in r["from_room"]
    assert "四层综合机房06" in r["to_room"]


class _FakeDB:
    async def flush(self):
        return None


RAW = [
    {"name": "千兆带外管理交换机\n（裸金属）", "quantity": 2, "room": "A2栋四层综合机房06"},
    {"name": "业务Spine交换机", "quantity": 2, "room": "A2栋二层综合机房02"},
]


def _run_set_status(tmp_path, monkeypatch, llm_hits, items):
    path = _build(tmp_path, {"2台Spine交换机搬迁前后对照表": RELOC_TABLE})
    from app.agent.hermes_adapter import db_ctx, session_ctx
    from app.agent.models import AgentSession

    session = AgentSession()
    session.id = 1
    session.file_path = path
    session.equipment_raw = [dict(r) for r in RAW]
    session.equipment_confirmed = [dict(r) for r in RAW]

    async def fake_llm(db, sess, records, raw):
        return llm_hits

    monkeypatch.setattr(quota_equipment, "_llm_relocation_map", fake_llm)
    tok_db = db_ctx.set(_FakeDB())
    tok_sess = session_ctx.set(session)
    try:
        asyncio.run(_set_purchase_status({"items": items}))
    finally:
        db_ctx.reset(tok_db)
        session_ctx.reset(tok_sess)
    return [c.get("purchase_status") for c in session.equipment_confirmed]


def test_llm_fallback_marks_relocation_when_names_differ(tmp_path, monkeypatch):
    """清单叫「业务Spine交换机」、对照表叫「Spine交换机-1（4楼）」—— 靠 LLM 对上。"""
    statuses = _run_set_status(
        tmp_path, monkeypatch, {1: "数量与机房吻合"},
        [{"index": 0, "purchase_status": "new", "quantity": 2,
          "name": "千兆带外管理交换机\n（裸金属）"},
         {"index": 1, "purchase_status": "new", "quantity": 2, "name": "业务Spine交换机"}],
    )
    assert statuses == ["new", "relocation"]


def test_llm_fallback_does_not_touch_other_devices(tmp_path, monkeypatch):
    """LLM 只命中搬迁那条；没命中的保持调用方给的状态。"""
    statuses = _run_set_status(
        tmp_path, monkeypatch, {1: "x"},
        [{"index": 0, "purchase_status": "existing", "quantity": 2,
          "name": "千兆带外管理交换机\n（裸金属）"},
         {"index": 1, "purchase_status": "existing", "quantity": 2, "name": "业务Spine交换机"}],
    )
    assert statuses == ["existing", "relocation"]
