"""
预算表生成服务
"""
from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import (
    ItemMatch, ProjectItem, Project, BudgetEntry,
    QuotaEntry, QuotaMachine, QuotaMaterial, SystemRate,
)


def create_item_match(item: ProjectItem, quota: QuotaEntry,
                      confidence: float, reason: str) -> ItemMatch:
    """创建匹配记录"""
    return ItemMatch(
        item_id=item.id,
        quota_id=quota.id,
        quota_no=quota.quota_no,
        quota_name=quota.name,
        quantity_ratio=1.0,
        confidence=confidence,
        status="confirmed" if confidence >= 0.9 else "pending",
        match_reason=reason,
    )


async def generate_budget(
    project_id: int, session: AsyncSession
) -> dict:
    """
    根据已确认的匹配结果，生成预算表条目
    返回 { construction: [...], instrument: [...] }
    """
    # 获取项目所有已确认的匹配
    items_result = await session.execute(
        select(ProjectItem).where(ProjectItem.project_id == project_id)
    )
    items = items_result.scalars().all()

    # 清空旧预算
    old = await session.execute(
        select(BudgetEntry).where(BudgetEntry.project_id == project_id)
    )
    for o in old.scalars().all():
        await session.delete(o)
    await session.flush()

    construction_entries = []
    instrument_entries = []

    for item in items:
        matches = await session.execute(
            select(ItemMatch).where(
                ItemMatch.item_id == item.id,
                ItemMatch.status == "confirmed",
            )
        )
        for match in matches.scalars().all():
            # 获取定额详情
            quota = await session.get(QuotaEntry, match.quota_id)
            if not quota:
                continue

            # 计算工程量
            qty = item.quantity * match.quantity_ratio

            # 人工费
            labor_skilled = quota.skilled_labor_days * qty
            labor_unskilled = quota.unskilled_labor_days * qty
            labor_cost = labor_skilled * 114 + labor_unskilled * 61

            # 材料费（从定额主材表获取）
            mats = await session.execute(
                select(QuotaMaterial).where(QuotaMaterial.quota_id == quota.id)
            )
            material_cost = sum(
                m.quantity * m.unit_price * qty for m in mats.scalars().all()
            )

            # 机械费 & 仪表费
            machines = await session.execute(
                select(QuotaMachine).where(QuotaMachine.quota_id == quota.id)
            )
            machine_cost = 0
            instrument_cost = 0
            for m in machines.scalars().all():
                cost = m.unit_price * m.quantity * qty
                if m.fee_type == "机械费":
                    machine_cost += cost
                else:
                    instrument_cost += cost

            total = labor_cost + material_cost + machine_cost + instrument_cost

            # 建安预算条目
            entry = BudgetEntry(
                project_id=project_id,
                quota_no=quota.quota_no,
                quota_name=quota.name,
                unit=quota.unit,
                quantity=qty,
                skilled_days=labor_skilled,
                unskilled_days=labor_unskilled,
                labor_cost=round(labor_cost, 2),
                material_cost=round(material_cost, 2),
                machine_cost=round(machine_cost, 2),
                instrument_cost=0,  # 仪表费单独一张表
                total_cost=round(total, 2),
                budget_type="construction",
                item_match_id=match.id,
            )
            session.add(entry)
            construction_entries.append(entry)

            # 如果该定额有仪表费，生成仪表费预算条目
            if instrument_cost > 0:
                inst = BudgetEntry(
                    project_id=project_id,
                    quota_no=quota.quota_no,
                    quota_name=quota.name,
                    unit=quota.unit,
                    quantity=qty,
                    skilled_days=0,
                    unskilled_days=0,
                    labor_cost=0,
                    material_cost=0,
                    machine_cost=0,
                    instrument_cost=round(instrument_cost, 2),
                    total_cost=round(instrument_cost, 2),
                    budget_type="instrument",
                    item_match_id=match.id,
                )
                session.add(inst)
                instrument_entries.append(inst)

    await session.commit()

    return {
        "construction": construction_entries,
        "instrument": instrument_entries,
    }


async def export_budget_excel(project_id: int, session: AsyncSession) -> bytes:
    """生成 Excel 预算表文件"""
    import openpyxl
    from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
    from openpyxl.utils import get_column_letter

    # 获取项目信息
    project = await session.get(Project, project_id)
    if not project:
        raise ValueError("项目不存在")

    # 获取预算条目
    entries = await session.execute(
        select(BudgetEntry).where(BudgetEntry.project_id == project_id)
    )
    all_entries = entries.scalars().all()

    wb = openpyxl.Workbook()

    # ── 表1: 建筑安装工程预算表 ──
    ws1 = wb.active
    ws1.title = "建筑安装工程预算表"

    headers1 = [
        "定额编号", "项目名称", "单位", "工程量",
        "技工工日", "普工工日", "人工费(元)", "材料费(元)",
        "机械费(元)", "合计(元)"
    ]
    ws1.append(headers1)

    construction = [e for e in all_entries if e.budget_type == "construction"]
    for e in construction:
        ws1.append([
            e.quota_no, e.quota_name, e.unit, e.quantity,
            round(e.skilled_days, 2), round(e.unskilled_days, 2),
            round(e.labor_cost, 2), round(e.material_cost, 2),
            round(e.machine_cost, 2), round(e.total_cost, 2),
        ])

    # 汇总行
    ws1.append([])
    ws1.append([
        "合计", "", "", sum(e.quantity for e in construction),
        round(sum(e.skilled_days for e in construction), 2),
        round(sum(e.unskilled_days for e in construction), 2),
        round(sum(e.labor_cost for e in construction), 2),
        round(sum(e.material_cost for e in construction), 2),
        round(sum(e.machine_cost for e in construction), 2),
        round(sum(e.total_cost for e in construction), 2),
    ])

    # ── 表2: 仪器仪表使用费预算表 ──
    ws2 = wb.create_sheet("仪器仪表使用费预算表")
    headers2 = [
        "定额编号", "项目名称", "单位", "工程量",
        "仪表费(元)", "合计(元)"
    ]
    ws2.append(headers2)

    instruments = [e for e in all_entries if e.budget_type == "instrument"]
    for e in instruments:
        ws2.append([
            e.quota_no, e.quota_name, e.unit, e.quantity,
            round(e.instrument_cost, 2), round(e.total_cost, 2),
        ])

    ws2.append([])
    ws2.append([
        "合计", "", "", sum(e.quantity for e in instruments),
        round(sum(e.instrument_cost for e in instruments), 2),
        round(sum(e.total_cost for e in instruments), 2),
    ])

    # 样式美化
    header_font = Font(bold=True, size=11)
    thin_border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin'),
    )

    for ws in [ws1, ws2]:
        for cell in ws[1]:
            cell.font = header_font
            cell.border = thin_border
            cell.alignment = Alignment(horizontal='center')

    output_path = f"/tmp/budget_{project_id}.xlsx"
    wb.save(output_path)

    import aiofiles
    async with aiofiles.open(output_path, "rb") as f:
        return await f.read()
