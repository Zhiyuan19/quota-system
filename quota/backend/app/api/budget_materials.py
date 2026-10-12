"""
预算主材（表四甲）CRUD API — DB 单真源

设计要点：
- DB 单真源（BudgetMaterialEntry 表）
- 按 agent_session_id 隔离
- 支持单条 PATCH + 全量覆盖（bulk-upsert，给编辑器整表保存用）
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.models import BudgetMaterialEntry
from app.scripts.generate_budget import _normalize_material_category

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agent/budget-materials", tags=["Agent 预算主材"])


# ──────────────────────
# Schemas
# ──────────────────────
class BudgetMaterialOut(BaseModel):
    id: int
    agent_session_id: int
    material_name: str
    material_spec: str
    unit: str
    quantity: float
    unit_price: float
    supply_type: str
    material_category: str
    remark: str
    sort_order: int


class BudgetMaterialPatch(BaseModel):
    """单条修改 — 字段全部 optional"""
    material_name: Optional[str] = None
    material_spec: Optional[str] = None
    unit: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    supply_type: Optional[str] = None
    material_category: Optional[str] = None
    remark: Optional[str] = None
    sort_order: Optional[int] = None


class BudgetMaterialCreate(BaseModel):
    """新增条目"""
    material_name: str
    material_spec: str = ""
    unit: str = ""
    quantity: float = 0
    unit_price: float = 0
    supply_type: str = "甲供材料"
    material_category: str = "其他"
    remark: str = ""


class BudgetMaterialBulkItem(BaseModel):
    """批量覆盖的条目"""
    material_name: str
    material_spec: str = ""
    unit: str = ""
    quantity: float = 0
    unit_price: float = 0
    supply_type: str = "甲供材料"
    material_category: str = "其他"
    remark: str = ""
    sort_order: int = 0


class BulkUpsertRequest(BaseModel):
    """整张表覆盖"""
    entries: list[BudgetMaterialBulkItem]


# ──────────────────────
# Helpers
# ──────────────────────
def _to_out(row: BudgetMaterialEntry) -> BudgetMaterialOut:
    return BudgetMaterialOut(
        id=row.id,
        agent_session_id=row.agent_session_id or 0,
        material_name=row.material_name,
        material_spec=row.material_spec or "",
        unit=row.unit or "",
        quantity=row.quantity or 0,
        unit_price=row.unit_price or 0,
        supply_type=row.supply_type or "甲供材料",
        material_category=_normalize_material_category(row.material_category or ""),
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


# ──────────────────────
# 列表
# ──────────────────────
@router.get("/by-session/{session_id}", response_model=list[BudgetMaterialOut])
async def list_materials(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """列出某 agent session 的所有主材（按 sort_order 排序）"""
    await _verify_session(session_id, user.id, db)

    q = select(BudgetMaterialEntry).where(
        BudgetMaterialEntry.agent_session_id == session_id
    ).order_by(BudgetMaterialEntry.sort_order, BudgetMaterialEntry.id)
    rows = (await db.execute(q)).scalars().all()
    return [_to_out(r) for r in rows]


# ──────────────────────
# 单条 PATCH
# ──────────────────────
@router.patch("/{entry_id}", response_model=BudgetMaterialOut)
async def patch_material(
    entry_id: int,
    req: BudgetMaterialPatch,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(
        select(BudgetMaterialEntry).where(BudgetMaterialEntry.id == entry_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "主材条目不存在")
    if row.agent_session_id:
        await _verify_session(row.agent_session_id, user.id, db)

    for field, value in req.model_dump(exclude_none=True).items():
        setattr(row, field, value)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


# ──────────────────────
# 新增
# ──────────────────────
@router.post("/by-session/{session_id}", response_model=BudgetMaterialOut)
async def create_material(
    session_id: int,
    req: BudgetMaterialCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _verify_session(session_id, user.id, db)
    row = BudgetMaterialEntry(
        agent_session_id=session_id,
        material_name=req.material_name,
        material_spec=req.material_spec,
        unit=req.unit,
        quantity=req.quantity,
        unit_price=req.unit_price,
        supply_type=req.supply_type,
        material_category=req.material_category,
        remark=req.remark,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


# ──────────────────────
# 删除
# ──────────────────────
@router.delete("/{entry_id}")
async def delete_material(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(
        select(BudgetMaterialEntry).where(BudgetMaterialEntry.id == entry_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "主材条目不存在")
    if row.agent_session_id:
        await _verify_session(row.agent_session_id, user.id, db)
    await db.delete(row)
    await db.commit()
    return {"ok": True}


# ──────────────────────
# 全量覆盖
# ──────────────────────
async def replace_materials(db: AsyncSession, session_id: int, entries: list[BudgetMaterialBulkItem]) -> int:
    """整表覆盖主材（删光重插），**不提交** —— 事务边界由调用方掌握。

    为什么把 commit 交给调用方：预览保存一次可能同时改多张表（spec 2026-10-12 §5.5），
    逐表 commit 会在中途失败时留下"前几张表已写、后面的没写"的半成品。
    端点 `bulk_upsert_materials` 与预览保存都调用本函数，只是 commit 时机不同 ——
    写入载荷的构建逻辑仍然只有这一处（保住"唯一写入路径"）。
    """
    await db.execute(
        delete(BudgetMaterialEntry).where(
            BudgetMaterialEntry.agent_session_id == session_id,
        )
    )
    for i, ent in enumerate(entries):
        row = BudgetMaterialEntry(
            agent_session_id=session_id,
            material_name=ent.material_name,
            material_spec=ent.material_spec or "",
            unit=ent.unit or "",
            quantity=ent.quantity or 0,
            unit_price=ent.unit_price or 0,
            supply_type=ent.supply_type or "甲供材料",
            material_category=ent.material_category or "其他",
            remark=ent.remark or "",
            # 用 is not None 而不是真值判断：sort_order=0 是合法值但 0 为 falsy，
            # 会被误判成"未提供"而静默回落成位置序号 i（D2）。
            sort_order=ent.sort_order if ent.sort_order is not None else i,
        )
        db.add(row)
    await db.flush()
    return len(entries)


@router.post("/by-session/{session_id}/bulk-upsert", response_model=dict)
async def bulk_upsert_materials(
    session_id: int,
    req: BulkUpsertRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """整张表覆盖：删除该 session 下所有主材，重写为 req.entries"""
    await _verify_session(session_id, user.id, db)
    count = await replace_materials(db, session_id, req.entries)
    await db.commit()
    return {"ok": True, "count": count}
