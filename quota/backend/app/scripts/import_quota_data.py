"""
定额数据导入脚本
从 2017版通信工程概预算定额库.xls 导入数据到 SQLite
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import xlrd
from sqlalchemy import select, delete
from app.database import async_session, init_db, engine
from app.models import (
    QuotaCategory, QuotaEntry, QuotaMachine, QuotaMaterial,
    QuotaConversion, Project, ProjectItem, ItemMatch, BudgetEntry,
    MappingRule, SystemRate, User,
)


async def import_categories(wb, session):
    sheet = wb.sheet_by_name("定额目录")
    count = 0
    for r in range(1, sheet.nrows):
        level = int(sheet.cell_value(r, 0)) if sheet.cell_value(r, 0) else 0
        chapter = str(sheet.cell_value(r, 1)).strip() if sheet.cell_value(r, 1) else ""
        title = str(sheet.cell_value(r, 2)).strip()
        work = str(sheet.cell_value(r, 3)).strip() if sheet.cell_value(r, 3) else ""
        idx = str(sheet.cell_value(r, 4)).strip() if sheet.cell_value(r, 4) else ""
        if not title:
            continue
        cat = QuotaCategory(level=level, chapter=chapter, title=title,
                            work_content=work, index=idx)
        session.add(cat)
        count += 1
    await session.flush()
    print(f"  导入定额目录: {count} 条")


async def import_quotas(wb, session):
    sheet = wb.sheet_by_name("定额库")

    # 先建索引: index -> category_id
    result = await session.execute(select(QuotaCategory.index, QuotaCategory.id))
    index_to_cat = {row[0]: row[1] for row in result}

    count = 0
    for r in range(1, sheet.nrows):
        book = str(sheet.cell_value(r, 1)).strip()
        quota_no = str(sheet.cell_value(r, 2)).strip()
        name = str(sheet.cell_value(r, 3)).strip()
        unit = str(sheet.cell_value(r, 4)).strip()
        skilled = float(sheet.cell_value(r, 5)) if sheet.cell_value(r, 5) else 0
        unskilled = float(sheet.cell_value(r, 6)) if sheet.cell_value(r, 6) else 0
        idx = str(sheet.cell_value(r, 7)).strip() if sheet.cell_value(r, 7) else ""

        cat_id = index_to_cat.get(idx) if idx else None
        entry = QuotaEntry(
            category_id=cat_id,
            book=book,
            quota_no=quota_no,
            name=name,
            unit=unit,
            skilled_labor_days=skilled,
            unskilled_labor_days=unskilled,
            index=idx,
        )
        session.add(entry)
        count += 1
    await session.flush()
    print(f"  导入定额条目: {count} 条")


async def import_machines(wb, session):
    sheet = wb.sheet_by_name("机械仪表费")
    # quota_no -> quota_id
    result = await session.execute(select(QuotaEntry.quota_no, QuotaEntry.id))
    no_to_id = {row[0]: row[1] for row in result}

    count = 0
    for r in range(1, sheet.nrows):
        quota_no = str(sheet.cell_value(r, 0)).strip()
        machine_no = str(sheet.cell_value(r, 2)).strip()
        machine_name = str(sheet.cell_value(r, 3)).strip()
        unit_price = float(sheet.cell_value(r, 4)) if sheet.cell_value(r, 4) else 0
        qty = float(sheet.cell_value(r, 5)) if sheet.cell_value(r, 5) else 0
        unit = str(sheet.cell_value(r, 6)).strip() if sheet.cell_value(r, 6) else "台班"
        fee_type = str(sheet.cell_value(r, 7)).strip() if sheet.cell_value(r, 7) else ""

        qid = no_to_id.get(quota_no)
        if not qid:
            continue
        m = QuotaMachine(
            quota_id=qid, quota_no=quota_no,
            machine_no=machine_no, machine_name=machine_name,
            unit_price=unit_price, quantity=qty,
            unit=unit, fee_type=fee_type,
        )
        session.add(m)
        count += 1
    await session.flush()
    print(f"  导入机械仪表费: {count} 条")


async def import_materials(wb, session):
    sheet = wb.sheet_by_name("定额主材")
    result = await session.execute(select(QuotaEntry.quota_no, QuotaEntry.id))
    no_to_id = {row[0]: row[1] for row in result}

    count = 0
    for r in range(1, sheet.nrows):
        quota_no = str(sheet.cell_value(r, 0)).strip()
        mat_name = str(sheet.cell_value(r, 2)).strip()
        qty = float(sheet.cell_value(r, 3)) if sheet.cell_value(r, 3) else 0
        spec = str(sheet.cell_value(r, 4)).strip() if sheet.cell_value(r, 4) else ""
        unit = str(sheet.cell_value(r, 5)).strip() if sheet.cell_value(r, 5) else ""
        price = float(sheet.cell_value(r, 6)) if sheet.cell_value(r, 6) else 0
        mat_type = str(sheet.cell_value(r, 7)).strip() if sheet.cell_value(r, 7) else ""

        if not quota_no or not mat_name:
            continue
        qid = no_to_id.get(quota_no)
        if not qid:
            continue
        m = QuotaMaterial(
            quota_id=qid, quota_no=quota_no,
            material_name=mat_name, quantity=qty,
            specification=spec, unit=unit,
            unit_price=price, material_type=mat_type,
        )
        session.add(m)
        count += 1
    await session.flush()
    print(f"  导入定额主材: {count} 条")


async def import_conversions(wb, session):
    sheet = wb.sheet_by_name("定额换算")
    result = await session.execute(select(QuotaEntry.quota_no, QuotaEntry.id))
    no_to_id = {row[0]: row[1] for row in result}
    result2 = await session.execute(select(QuotaCategory.index, QuotaCategory.id))
    index_to_id = {row[0]: row[1] for row in result2}

    count = 0
    for r in range(1, sheet.nrows):
        raw = str(sheet.cell_value(r, 0)).strip()
        rule_name = str(sheet.cell_value(r, 1)).strip()
        formula = str(sheet.cell_value(r, 2)).strip()
        if not raw or not rule_name:
            continue

        qid = no_to_id.get(raw)
        cat_id = index_to_id.get(raw)

        c = QuotaConversion(
            quota_id=qid, quota_no=raw if qid else None,
            index=raw if cat_id else None,
            rule_name=rule_name, formula=formula,
        )
        session.add(c)
        count += 1
    await session.flush()
    print(f"  导入定额换算: {count} 条")


async def import_rates(wb, session):
    sheet = wb.sheet_by_name("系统费率")
    count = 0
    for r in range(1, sheet.nrows):
        code = str(sheet.cell_value(r, 0)).strip()
        level = int(sheet.cell_value(r, 1)) if sheet.cell_value(r, 1) else 0
        seq = str(sheet.cell_value(r, 2)).strip() if sheet.cell_value(r, 2) else ""
        name = str(sheet.cell_value(r, 3)).strip()
        formula = str(sheet.cell_value(r, 4)).strip() if sheet.cell_value(r, 4) else ""
        rate = float(sheet.cell_value(r, 5)) if sheet.cell_value(r, 5) else 0
        unit = str(sheet.cell_value(r, 6)).strip() if sheet.cell_value(r, 6) else ""
        cat = str(sheet.cell_value(r, 7)).strip() if sheet.cell_value(r, 7) else ""

        if not name:
            continue
        sr = SystemRate(code=code, level=level, seq=seq, name=name,
                        formula=formula, rate=rate, unit=unit, category=cat)
        session.add(sr)
        count += 1
    await session.flush()
    print(f"  导入系统费率: {count} 条")


async def main():
    xls_path = "/home/clawhelper/.hermes/cache/documents/doc_de7565cc08fe_2017版通信工程概预算定额库.xls"
    wb = xlrd.open_workbook(xls_path)

    print("初始化数据库表...")
    await init_db()
    print("数据库表已就绪")

    print("清空旧数据...")
    async with async_session() as session:
        for table in [BudgetEntry, ItemMatch, ProjectItem, Project, MappingRule,
                      QuotaConversion, QuotaMaterial, QuotaMachine, QuotaEntry,
                      QuotaCategory, SystemRate, User]:
            try:
                await session.execute(delete(table))
            except Exception:
                pass
        await session.commit()
    print("旧数据已清空")

    print("开始导入定额数据...")
    async with async_session() as session:
        await import_categories(wb, session)
        await import_quotas(wb, session)
        await import_machines(wb, session)
        await import_materials(wb, session)
        await import_conversions(wb, session)
        await import_rates(wb, session)
        await session.commit()
    print("导入完成!")


if __name__ == "__main__":
    asyncio.run(main())
