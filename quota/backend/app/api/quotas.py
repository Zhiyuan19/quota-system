from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional

from app.database import get_db
from app.models import User, QuotaEntry, QuotaMachine, QuotaMaterial
from app.schemas import QuotaEntryOut
from app.services.auth import get_current_user

router = APIRouter(prefix="/api/quotas", tags=["定额查询"])


@router.get("/search", response_model=List[QuotaEntryOut])
async def search_quotas(
    q: str = Query("", description="搜索关键词"),
    book: Optional[str] = Query(None, description="定额册筛选"),
    limit: int = Query(100, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """搜索定额条目"""
    query = select(QuotaEntry)

    if q:
        query = query.where(
            or_(
                QuotaEntry.quota_no.like(f"%{q}%"),
                QuotaEntry.name.like(f"%{q}%"),
            )
        )
    if book:
        query = query.where(QuotaEntry.book == book)

    query = query.order_by(QuotaEntry.id).limit(limit)
    result = await db.execute(query)
    return result.scalars().all()


@router.get("/{quota_id}")
async def get_quota_detail(
    quota_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取定额详情（含机械仪表、主材）"""
    quota = await db.get(QuotaEntry, quota_id)
    if not quota:
        raise HTTPException(404, "定额不存在")

    machines = await db.execute(
        select(QuotaMachine).where(QuotaMachine.quota_id == quota_id)
    )
    materials = await db.execute(
        select(QuotaMaterial).where(QuotaMaterial.quota_id == quota_id)
    )

    return {
        "id": quota.id,
        "quota_no": quota.quota_no,
        "name": quota.name,
        "unit": quota.unit,
        "book": quota.book,
        "skilled_labor_days": quota.skilled_labor_days,
        "unskilled_labor_days": quota.unskilled_labor_days,
        "machines": [
            {"name": m.machine_name, "unit_price": m.unit_price,
             "quantity": m.quantity, "fee_type": m.fee_type}
            for m in machines.scalars().all()
        ],
        "materials": [
            {"name": m.material_name, "quantity": m.quantity,
             "unit": m.unit, "unit_price": m.unit_price}
            for m in materials.scalars().all()
        ],
    }
