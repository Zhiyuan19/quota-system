"""
耗材类型 + 规格条件 → 定额编号 直接映射 API
"""
import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from app.database import get_db
from app.models import MaterialMapping
from app.services.auth import get_current_user
from app.models import User
from app.config import DATA_DIR

router = APIRouter(prefix="/api/material-mappings", tags=["耗材映射规则"])


class MappingCreate(BaseModel):
    material_type: str
    spec_condition: str = ""  # 规格型号，空=通用
    length_condition: str = ""  # 长度条件，空=不限
    process_name: str
    quota_no: str
    unit: str
    odf: str = "no"  # 接ODF: yes/是, no/否, any/不限
    sort_order: int = 0


class MappingUpdate(MappingCreate):
    pass


class MappingOut(MappingCreate):
    id: int

    class Config:
        from_attributes = True


class MappingWithQuotaOut(MappingOut):
    matched_quota_name: str = ""


_QUOTA_DB_PATH: Path | None = None


def _get_quota_db_path() -> Path:
    global _QUOTA_DB_PATH
    if _QUOTA_DB_PATH is None:
        _QUOTA_DB_PATH = DATA_DIR / "quota.db"
    return _QUOTA_DB_PATH


def _lookup_quota_name(quota_no: str) -> str:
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
    include_quota: bool = Query(False, description="是否同时显示匹配的定额名称"),
    material_type: str | None = Query(None, description="按耗材类型筛选"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = select(MaterialMapping).order_by(
        MaterialMapping.material_type, MaterialMapping.sort_order,
    )
    if material_type:
        query = query.where(MaterialMapping.material_type == material_type)
    result = await db.execute(query)
    mappings = result.scalars().all()

    if not include_quota:
        return mappings

    result_list = []
    for m in mappings:
        item = MappingWithQuotaOut(
            id=m.id,
            material_type=m.material_type,
            spec_condition=m.spec_condition or "",
            length_condition=m.length_condition or "",
            process_name=m.process_name,
            quota_no=m.quota_no,
            unit=m.unit,
            odf=getattr(m, 'odf', 'no'),
            sort_order=m.sort_order,
            matched_quota_name=_lookup_quota_name(m.quota_no),
        )
        result_list.append(item)
    return result_list


@router.post("", response_model=MappingOut)
async def create_mapping(
    data: MappingCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    mapping = MaterialMapping(**data.model_dump())
    db.add(mapping)
    await db.commit()
    await db.refresh(mapping)
    return mapping


@router.put("/{mapping_id}", response_model=MappingOut)
async def update_mapping(
    mapping_id: int,
    data: MappingUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    result = await db.execute(select(MaterialMapping).where(MaterialMapping.id == mapping_id))
    mapping = result.scalar_one_or_none()
    if not mapping:
        raise HTTPException(404, "映射规则不存在")
    for k, v in data.model_dump().items():
        setattr(mapping, k, v)
    await db.commit()
    await db.refresh(mapping)
    return mapping


@router.delete("/{mapping_id}")
async def delete_mapping(
    mapping_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    result = await db.execute(select(MaterialMapping).where(MaterialMapping.id == mapping_id))
    mapping = result.scalar_one_or_none()
    if not mapping:
        raise HTTPException(404, "映射规则不存在")
    await db.delete(mapping)
    await db.commit()
    return {"ok": True}
