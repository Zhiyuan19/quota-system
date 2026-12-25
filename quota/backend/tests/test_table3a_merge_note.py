"""表三甲跨机房合并 + 计算说明（K 列）测试。

需求：自动生成预算表时，同一定额跨机房只出一行（数量相加），
在「计算说明」列写清这一行由哪些机房构成，例如「四层综合机房06 10 + 二层综合机房02 1」。
拆除版与安装版项目名称不同，是两条不同定额，不能被并成一条。
"""
import asyncio

from openpyxl import Workbook, load_workbook


def _m(quota_no, name, unit, room, qty, skilled=0.5, unskilled=0.1):
    return {
        "quota_no": quota_no, "quota_name": name, "unit": unit,
        "quantity": qty, "skilled_days": skilled, "unskilled_days": unskilled,
        "room": room, "source_category": "switch", "source_name": "设备",
    }


ROOM_A = "粤港澳大湾区一体化数据中心A2栋四层综合机房06"
ROOM_B = "粤港澳大湾区一体化数据中心A2栋二层综合机房02"


def test_merge_across_rooms_and_note_composition():
    from app.scripts.generate_budget import _aggregate_per_room, merge_flat_3a

    mappings = [
        _m("TSY3-031", "安装低端局域网交换机", "台", ROOM_A, 10),
        _m("TSY3-031", "安装低端局域网交换机", "台", ROOM_B, 1),
        _m("TSY1-079", "放、绑软光纤 15m 以下", "条", ROOM_A, 73),
        _m("TSY1-079", "放、绑软光纤 15m 以下", "条", "粤港澳大湾区一体化数据中心A2栋布线间", 8),
    ]
    rows = merge_flat_3a(_aggregate_per_room(mappings))

    by_no = {}
    for r in rows:
        by_no.setdefault(r["quota_no"], []).append(r)

    # 同编号同名称跨机房 → 一行，数量相加
    assert len(by_no["TSY3-031"]) == 1
    assert by_no["TSY3-031"][0]["quantity"] == 11
    assert by_no["TSY3-031"][0]["calc_note"] == "四层综合机房06 10 + 二层综合机房02 1"

    assert by_no["TSY1-079"][0]["quantity"] == 81
    assert by_no["TSY1-079"][0]["calc_note"] == "四层综合机房06 73 + 布线间 8"

    # 排序：TSY1 在 TSY3 之前
    assert [r["quota_no"] for r in rows] == ["TSY1-079", "TSY3-031"]


def test_demolition_and_install_not_merged():
    """同一编号的「拆除安装…(拆除按照*30%)」与「安装…」是两条定额，不能合并。"""
    from app.scripts.generate_budget import _aggregate_per_room, merge_flat_3a

    mappings = [
        _m("TSY3-032", "拆除安装高、中端局域网交换机 安装机箱及电源模块 (拆除按照*30%)",
           "台", ROOM_A, 2, skilled=0.36),
        _m("TSY3-032", "安装高、中端局域网交换机 安装机箱及电源模块",
           "台", ROOM_B, 2, skilled=1.2),
    ]
    rows = merge_flat_3a(_aggregate_per_room(mappings))
    assert len(rows) == 2
    assert {r["quantity"] for r in rows} == {2}
    assert "拆除" in rows[0]["calc_note"] or rows[0]["quota_no"] == rows[1]["quota_no"]


def test_unassigned_room_noted():
    from app.scripts.generate_budget import _aggregate_per_room, merge_flat_3a

    rows = merge_flat_3a(_aggregate_per_room([_m("TSY2-059", "光端对测", "方向·系统", "", 8)]))
    assert rows[0]["calc_note"] == "未指定机房 8"


def test_template_writer_puts_note_in_column_k():
    """预览填充：计算说明写到 K 列（列 11），没值就留空。"""
    from app.scripts.generate_budget import TABLE_3A_COLS, write_table_3a_template

    assert TABLE_3A_COLS["K"] == "calc_note"

    wb = Workbook()
    ws = wb.active
    ws.title = "表三甲"
    coords = {}
    write_table_3a_template(ws, [
        {"quota_no": "TSY3-031", "quota_name": "安装低端交换机", "unit": "台",
         "quantity": 11, "skilled_days": 0.375, "unskilled_days": 0,
         "calc_note": "四层综合机房06 10 + 二层综合机房02 1", "_record_id": 7},
        {"quota_no": "TSY3-036", "quota_name": "安装调测集线器", "unit": "台",
         "quantity": 11, "skilled_days": 0.5, "unskilled_days": 0,
         "_record_id": 8},
    ], coord_out=coords)

    assert ws.cell(row=9, column=11).value == "四层综合机房06 10 + 二层综合机房02 1"
    assert ws.cell(row=10, column=11).value in (None, "")
    assert coords[9]["cols"]["K"] == "calc_note"


def test_xlsx_import_reads_calc_note(tmp_path):
    asyncio.run(_import_reads_note(tmp_path))


async def _import_reads_note(tmp_path):
    import app.models  # noqa: F401
    from sqlalchemy import select

    from app.agent.hermes.tools.quota.quota_budget import _xlsx_to_budget_entries
    from app.agent.models import AgentSession
    from app.database import async_session, init_db
    from app.models import BudgetEntry

    wb = Workbook()
    ws = wb.active
    ws.title = "表三甲"
    ws.append(["序号", "定额编号", "项目名称", "单位", "数量", "技工工日", "普工工日",
               "人工费", "材料费", "机械费", "计算说明"])
    ws.append([1, "TSY3-031", "安装低端交换机", "台", 11, 0.375, 0, 0, 0, 0,
               "四层综合机房06 10 + 二层综合机房02 1"])
    xlsx = tmp_path / "b.xlsx"
    wb.save(xlsx)

    await init_db()
    async with async_session() as db:
        sess = AgentSession(user_id=1, project_name="计算说明导入", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)

        await _xlsx_to_budget_entries(xlsx, sess.id, db)
        row = (await db.execute(
            select(BudgetEntry).where(BudgetEntry.agent_session_id == sess.id)
        )).scalars().first()
        assert row.calc_note == "四层综合机房06 10 + 二层综合机房02 1"
        assert row.quantity == 11
