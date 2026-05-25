"""
设备类型→定额 映射规则管理 API
"""
import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from app.database import get_db
from app.models import EquipmentMapping
from app.services.auth import get_current_user
from app.models import User
from app.config import DATA_DIR

router = APIRouter(prefix="/api/equipment-mappings", tags=["设备映射规则"])


class MappingCreate(BaseModel):
    equipment_type: str
    grade: str = ""
    conditions: str = "{}"
    process_name: str
    quota_no: str
    unit: str = ""
    per_device: float = 1.0
    factor: float = 1.0
    sort_order: int = 0
    is_demolition: bool = False
    step_type: str = ""


class MappingUpdate(MappingCreate):
    pass


class MappingOut(MappingCreate):
    id: int

    class Config:
        from_attributes = True


class MappingWithQuotaOut(MappingOut):
    matched_quota_no: str = ""
    matched_quota_name: str = ""


_QUOTA_DB_PATH: Path | None = None


def _get_quota_db_path() -> Path:
    global _QUOTA_DB_PATH
    if _QUOTA_DB_PATH is None:
        _QUOTA_DB_PATH = DATA_DIR / "quota.db"
    return _QUOTA_DB_PATH


def _lookup_quota_name(quota_no: str) -> str:
    """同步查询定额库，返回定额名称"""
    if not quota_no:
        return ""
    db_path = _get_quota_db_path()
    if not db_path.exists():
        return ""
    try:
        conn = sqlite3.connect(str(db_path))
        cursor = conn.execute(
            "SELECT name FROM quota_entries WHERE quota_no = ?", (quota_no,)
        )
        row = cursor.fetchone()
        conn.close()
        return row[0] if row else ""
    except Exception:
        return ""


@router.get("", response_model=list[MappingOut] | list[MappingWithQuotaOut])
async def list_mappings(
    equipment_type: str | None = None,
    include_quota: bool = Query(False, description="是否同时显示匹配的定额编号"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = select(EquipmentMapping).order_by(
        EquipmentMapping.equipment_type,
        EquipmentMapping.conditions,
        EquipmentMapping.sort_order,
    )
    if equipment_type:
        query = query.where(EquipmentMapping.equipment_type == equipment_type)
    result = await db.execute(query)
    mappings = result.scalars().all()

    if not include_quota:
        return mappings

    result_list = []
    for m in mappings:
        qname = _lookup_quota_name(m.quota_no)
        result_list.append(MappingWithQuotaOut(
            id=m.id,
            equipment_type=m.equipment_type,
            grade=m.grade or "",
            conditions=m.conditions or "{}",
            process_name=m.process_name,
            quota_no=m.quota_no,
            unit=m.unit,
            per_device=m.per_device,
            factor=m.factor,
            sort_order=m.sort_order,
            is_demolition=m.is_demolition or False,
            step_type=m.step_type or "",
            matched_quota_no=m.quota_no,
            matched_quota_name=qname,
        ))
    return result_list


@router.post("", response_model=MappingOut)
async def create_mapping(
    req: MappingCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    mapping = EquipmentMapping(**req.model_dump())
    db.add(mapping)
    await db.commit()
    await db.refresh(mapping)
    return mapping


@router.put("/{mapping_id}", response_model=MappingOut)
async def update_mapping(
    mapping_id: int,
    req: MappingUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(EquipmentMapping).where(EquipmentMapping.id == mapping_id)
    )
    mapping = result.scalar_one_or_none()
    if not mapping:
        raise HTTPException(404, "映射规则不存在")
    for key, val in req.model_dump().items():
        setattr(mapping, key, val)
    await db.commit()
    await db.refresh(mapping)
    return mapping


@router.delete("/{mapping_id}")
async def delete_mapping(
    mapping_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(EquipmentMapping).where(EquipmentMapping.id == mapping_id)
    )
    mapping = result.scalar_one_or_none()
    if not mapping:
        raise HTTPException(404, "映射规则不存在")
    await db.delete(mapping)
    await db.commit()
    return {"ok": True}
