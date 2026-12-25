"""机房推断的三条判据（2026-11-12 修：设计图纸 85/97 台被统一判到一个机房）。

根因：
  ① 网管名称表里「GPU服务器-1…479」几百条同名记录，旧逻辑**按条数累加**分数，
     一个机房凭空拿到 6 万分，把设备清单里写明的机房全冲掉；
  ② 机架索引表的机房列填的是机架号（"A1栋404"），被 room_key 当成合法机房；
  ③ `_infer_rooms` 无条件覆盖解析阶段已写入的机房。
这里分别守住这三条。
"""
import asyncio

import pytest
from openpyxl import Workbook


def _build(tmp_path, sheets: dict[str, list[list]], name="rack.xlsx") -> str:
    wb = Workbook()
    wb.remove(wb.active)
    for sn, rows in sheets.items():
        ws = wb.create_sheet(sn[:31])
        for row in rows:
            ws.append(row)
    path = tmp_path / name
    wb.save(path)
    return str(path)


# ── ① 条数不堆叠：来源权重才是决定因素 ──
def test_same_name_records_do_not_stack_by_count():
    from app.agent.hermes.tools.quota import quota_rooms as R

    recs = []
    # 100 条同名记录落在 X 机房（功耗表，来源权重 1.0）
    for i in range(100):
        recs.append({"raw_name": f"GPU服务器-{i + 1}", "room": "A3栋3F数据机房02", "sheet": "机架功耗表",
                     "status": "新增", "model": ""})
    # 1 条落在 Y 机房（网管名称，来源权重 1.8）
    recs.append({"raw_name": "GPU服务器-1", "room": "A3栋3F数据机房01", "sheet": "网管名称",
                 "status": "新增", "model": ""})

    prepared = R._prepare_records(recs)
    index = R._build_index(prepared)
    room, score = R._match_records("GPU 服务器", prepared, index)
    assert room == "A3栋3F数据机房01", f"应采信来源权重更高的网管名称，实际 {room} ({score})"


def test_more_records_still_win_when_same_source():
    """同来源下条数不影响结论：两个机房同权重时，谁有匹配记录就归谁（不因条数放大）。"""
    from app.agent.hermes.tools.quota import quota_rooms as R

    recs = [{"raw_name": "汇聚交换机-1", "room": "A栋二层综合机房02", "sheet": "机架功耗表",
             "status": "新增", "model": ""}]
    recs += [{"raw_name": f"汇聚交换机-{i}", "room": "A栋四层综合机房06", "sheet": "机架功耗表",
              "status": "新增", "model": ""} for i in range(2, 60)]
    prepared = R._prepare_records(recs)
    index = R._build_index(prepared)
    room, _ = R._match_records("汇聚交换机-1", prepared, index)
    assert room == "A栋二层综合机房02", "完全同名的记录优先于其它同族记录"


# ── ② 机房列里是机架号 → 不能当机房 ──
@pytest.mark.parametrize("text", ["A1栋404", "08-02", "A3栋301", "01-01"])
def test_rack_only_values_rejected(text):
    from app.agent.hermes.tools.quota import quota_rooms as R

    assert R._is_rack_only_room(text) is True


@pytest.mark.parametrize("text", ["A3栋3F数据机房01", "301机房", "3F-01",
                                  "知识城A3栋3楼综合机房01", "A2栋布线间"])
def test_real_room_values_kept(text):
    from app.agent.hermes.tools.quota import quota_rooms as R

    assert R._is_rack_only_room(text) is False


def test_prepare_records_drops_rack_only_room():
    from app.agent.hermes.tools.quota import quota_rooms as R

    recs = [
        {"raw_name": "交换机A", "room": "A1栋404", "sheet": "机架索引表", "status": "新增", "model": ""},
        {"raw_name": "交换机B", "room": "A3栋3F数据机房01", "sheet": "机架索引表", "status": "新增", "model": ""},
    ]
    kept = R._prepare_records(recs)
    assert [r["room"] for r in kept] == ["A3栋3F数据机房01"]


# ── ③ 设备清单写明的机房不被推断覆盖 ──
def test_declared_room_is_not_overwritten(tmp_path):
    asyncio.run(_declared_room(tmp_path))


async def _declared_room(tmp_path):
    import app.models  # noqa: F401
    from types import SimpleNamespace
    from sqlalchemy import delete

    from app.agent.models import AgentSession
    from app.agent.hermes_adapter import session_ctx
    from app.database import async_session, init_db
    from app.agent.hermes.tools.quota.quota_rooms import _infer_rooms
    from app.services import sheet_cache

    # 图纸里：设备清单声明 A 机房，功耗表把同一设备写在 B 机房
    path = _build(tmp_path, {
        "设备清单": [
            ["序号", "设备名称", "规格型号", "数量", "单位", "安装机房"],
            [1, "25G交换机", "S6850", 4, "台", "A3栋3F数据机房01"],
        ],
        "机架功耗表（A3栋3F数据机房02）": [
            ["机柜编号", "设备名称", "厂家型号", "备注"],
            ["02-01", "25G交换机", "S6850", "新增"],
        ],
    })
    sheet_cache.clear_cache()

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="declared-room", file_path=path,
                            equipment_raw=[{"name": "25G交换机", "spec": "S6850", "quantity": 4,
                                            "unit": "台", "room": "A3栋3F数据机房01"}],
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        tok = session_ctx.set(sess)
        try:
            import json
            out = json.loads(_infer_rooms({}))
            assert out["kept_from_drawing"] == 1
            assert sess.equipment_confirmed[0]["room"] == "A3栋3F数据机房01", \
                sess.equipment_confirmed[0]["room"]
        finally:
            session_ctx.reset(tok)
            await db.execute(delete(AgentSession).where(AgentSession.id == sess.id))
            await db.commit()
