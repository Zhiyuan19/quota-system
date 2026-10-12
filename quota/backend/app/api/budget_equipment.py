"""
预算设备（表四乙）CRUD API — DB 单真源

设计要点：与 budget_materials 镜像，仅字段差异
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.models import BudgetEquipmentEntry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agent/budget-equipment", tags=["Agent 预算设备"])


class BudgetEquipmentOut(BaseModel):
    id: int
    agent_session_id: int
    equipment_name: str
    equipment_spec: str
    unit: str
    quantity: float
    unit_price: float
    material_code: str
    needs_installation: bool
    category_group: str
    equipment_category: str = ""
    remark: str
    sort_order: int


class BudgetEquipmentPatch(BaseModel):
    equipment_name: Optional[str] = None
    equipment_spec: Optional[str] = None
    unit: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    material_code: Optional[str] = None
    needs_installation: Optional[bool] = None
    category_group: Optional[str] = None
    equipment_category: Optional[str] = None
    remark: Optional[str] = None
    sort_order: Optional[int] = None


class BudgetEquipmentCreate(BaseModel):
    equipment_name: str
    equipment_spec: str = ""
    unit: str = ""
    quantity: float = 0
    unit_price: float = 0
    material_code: str = ""
    needs_installation: bool = True
    category_group: str = ""
    equipment_category: str = ""
    remark: str = ""


class BudgetEquipmentBulkItem(BaseModel):
    equipment_name: str
    equipment_spec: str = ""
    unit: str = ""
    quantity: float = 0
    unit_price: float = 0
    material_code: str = ""
    needs_installation: bool = True
    category_group: str = ""
    equipment_category: str = ""
    remark: str = ""
    sort_order: int = 0


class BulkUpsertRequest(BaseModel):
    entries: list[BudgetEquipmentBulkItem]


def _to_out(row: BudgetEquipmentEntry) -> BudgetEquipmentOut:
    return BudgetEquipmentOut(
        id=row.id,
        agent_session_id=row.agent_session_id or 0,
        equipment_name=row.equipment_name,
        equipment_spec=row.equipment_spec or "",
        unit=row.unit or "",
        quantity=row.quantity or 0,
        unit_price=row.unit_price or 0,
        material_code=row.material_code or "",
        needs_installation=bool(row.needs_installation) if row.needs_installation is not None else True,
        category_group=row.category_group or "",
        equipment_category=row.equipment_category or "",
        remark=row.remark or "",
        sort_order=row.sort_order or 0,
    )


async def _verify_session(session_id: int, user_id: int, db: AsyncSession) -> int:
    from app.agent.models import AgentSession
    row = (await db.execute(
        select(AgentSession.id).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user_id,
        )
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "会话不存在")
    return user_id


@router.get("/by-session/{session_id}", response_model=list[BudgetEquipmentOut])
async def list_equipment(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _verify_session(session_id, user.id, db)
    q = select(BudgetEquipmentEntry).where(
        BudgetEquipmentEntry.agent_session_id == session_id
    ).order_by(BudgetEquipmentEntry.sort_order, BudgetEquipmentEntry.id)
    rows = (await db.execute(q)).scalars().all()
    return [_to_out(r) for r in rows]


@router.patch("/{entry_id}", response_model=BudgetEquipmentOut)
async def patch_equipment(
    entry_id: int,
    req: BudgetEquipmentPatch,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(
        select(BudgetEquipmentEntry).where(BudgetEquipmentEntry.id == entry_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "设备条目不存在")
    if row.agent_session_id:
        await _verify_session(row.agent_session_id, user.id, db)
    for field, value in req.model_dump(exclude_none=True).items():
        setattr(row, field, value)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


@router.post("/by-session/{session_id}", response_model=BudgetEquipmentOut)
async def create_equipment(
    session_id: int,
    req: BudgetEquipmentCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _verify_session(session_id, user.id, db)
    row = BudgetEquipmentEntry(
        agent_session_id=session_id,
        equipment_name=req.equipment_name,
        equipment_spec=req.equipment_spec,
        unit=req.unit,
        quantity=req.quantity,
        unit_price=req.unit_price,
        material_code=req.material_code,
        needs_installation=req.needs_installation,
        category_group=req.category_group,
        remark=req.remark,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


@router.delete("/{entry_id}")
async def delete_equipment(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(
        select(BudgetEquipmentEntry).where(BudgetEquipmentEntry.id == entry_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "设备条目不存在")
    if row.agent_session_id:
        await _verify_session(row.agent_session_id, user.id, db)
    await db.delete(row)
    await db.commit()
    return {"ok": True}


async def replace_equipment(db: AsyncSession, session_id: int, entries: list[BudgetEquipmentBulkItem]) -> int:
    """整表覆盖设备（删光重插），**不提交** —— 多表一次保存需单事务，
    理由见 budget_materials.replace_materials。"""
    await db.execute(
        delete(BudgetEquipmentEntry).where(
            BudgetEquipmentEntry.agent_session_id == session_id,
        )
    )
    for i, ent in enumerate(entries):
        row = BudgetEquipmentEntry(
            agent_session_id=session_id,
            equipment_name=ent.equipment_name,
            equipment_spec=ent.equipment_spec or "",
            unit=ent.unit or "",
            quantity=ent.quantity or 0,
            unit_price=ent.unit_price or 0,
            material_code=ent.material_code or "",
            needs_installation=ent.needs_installation,
            category_group=ent.category_group or "",
            equipment_category=ent.equipment_category or "",
            remark=ent.remark or "",
            # 用 is not None 而不是真值判断：sort_order=0 是合法值但 0 为 falsy，
            # 会被误判成"未提供"而静默回落成位置序号 i（D2）。
            sort_order=ent.sort_order if ent.sort_order is not None else i,
        )
        db.add(row)
    await db.flush()
    return len(entries)


@router.post("/by-session/{session_id}/bulk-upsert", response_model=dict)
async def bulk_upsert_equipment(session_id: int, req: BulkUpsertRequest,
                                user: User = Depends(get_current_user),
                                db: AsyncSession = Depends(get_db)):
    await _verify_session(session_id, user.id, db)
    count = await replace_equipment(db, session_id, req.entries)
    await db.commit()
    return {"ok": True, "count": count}