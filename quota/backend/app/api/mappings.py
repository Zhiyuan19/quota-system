import csv
import io
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from app.database import get_db
from app.models import User, MappingRule, QuotaEntry, ItemMatch, ProjectItem, Project
from app.schemas import MappingRuleCreate, MappingRuleUpdate, MappingRuleOut
from app.services.auth import get_current_user

router = APIRouter(prefix="/api/mappings", tags=["映射规则"])


async def _build_rule_out(rule: MappingRule, db: AsyncSession) -> MappingRuleOut:
    quota = await db.get(QuotaEntry, rule.quota_id)
    return MappingRuleOut(
        id=rule.id, source_name=rule.source_name, source_category=rule.source_category,
        quota_id=rule.quota_id,
        quota_no=quota.quota_no if quota else "",
        quota_name=quota.name if quota else "",
        unit_ratio=rule.unit_ratio, confidence=rule.confidence,
        notes=rule.notes, is_auto=rule.is_auto, created_at=rule.created_at,
    )


@router.get("", response_model=List[MappingRuleOut])
async def list_mappings(
    q: str = Query("", description="搜索源名称"),
    category: str = Query("", description="按类别筛选"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    query = select(MappingRule)
    if q:
        query = query.where(MappingRule.source_name.like(f"%{q}%"))
    if category:
        query = query.where(MappingRule.source_category == category)

    query = query.order_by(MappingRule.created_at.desc())
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    rules = result.scalars().all()

    output = []
    for r in rules:
        output.append(await _build_rule_out(r, db))
    return output


@router.post("", response_model=MappingRuleOut)
async def create_mapping(
    data: MappingRuleCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    quota = await db.get(QuotaEntry, data.quota_id)
    if not quota:
        raise HTTPException(404, "定额不存在")

    # 检查是否已存在相同的映射
    existing = await db.execute(
        select(MappingRule).where(
            MappingRule.source_name == data.source_name,
            MappingRule.quota_id == data.quota_id,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(409, f"物料「{data.source_name}」到该定额的映射已存在")

    rule = MappingRule(
        source_name=data.source_name,
        source_category=data.source_category,
        quota_id=data.quota_id,
        unit_ratio=data.unit_ratio,
        confidence=1.0,
        notes=data.notes,
        created_by=user.id,
        is_auto=False,
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return await _build_rule_out(rule, db)


@router.put("/{mapping_id}", response_model=MappingRuleOut)
async def update_mapping(
    mapping_id: int,
    data: MappingRuleUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rule = await db.get(MappingRule, mapping_id)
    if not rule:
        raise HTTPException(404, "映射规则不存在")

    if data.source_name is not None:
        rule.source_name = data.source_name
    if data.source_category is not None:
        rule.source_category = data.source_category
    if data.quota_id is not None:
        quota = await db.get(QuotaEntry, data.quota_id)
        if not quota:
            raise HTTPException(404, "定额不存在")
        rule.quota_id = data.quota_id
    if data.unit_ratio is not None:
        rule.unit_ratio = data.unit_ratio
    if data.notes is not None:
        rule.notes = data.notes

    await db.commit()
    await db.refresh(rule)
    return await _build_rule_out(rule, db)


@router.delete("/{mapping_id}")
async def delete_mapping(
    mapping_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rule = await db.get(MappingRule, mapping_id)
    if not rule:
        raise HTTPException(404, "映射规则不存在")
    await db.delete(rule)
    await db.commit()
    return {"message": "已删除"}


@router.post("/batch", response_model=List[MappingRuleOut])
async def batch_create_mappings(
    data: List[MappingRuleCreate],
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """批量创建映射规则"""
    created = []
    for item in data:
        quota = await db.get(QuotaEntry, item.quota_id)
        if not quota:
            continue
        # 跳过已存在的
        existing = await db.execute(
            select(MappingRule).where(
                MappingRule.source_name == item.source_name,
                MappingRule.quota_id == item.quota_id,
            )
        )
        if existing.scalar_one_or_none():
            continue
        rule = MappingRule(
            source_name=item.source_name,
            source_category=item.source_category,
            quota_id=item.quota_id,
            unit_ratio=item.unit_ratio or 1.0,
            confidence=1.0,
            notes=item.notes or "",
            created_by=user.id,
            is_auto=False,
        )
        db.add(rule)
        created.append(rule)
    await db.commit()
    for rule in created:
        await db.refresh(rule)
    return [await _build_rule_out(r, db) for r in created]


@router.post("/import-csv")
async def import_mappings_csv(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """从 CSV 文件导入映射规则（列: source_name, quota_no, source_category, unit_ratio, notes）"""
    if not file.filename.endswith(".csv"):
        raise HTTPException(400, "仅支持 CSV 文件")

    content = await file.read()
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))

    imported = 0
    skipped = 0
    errors = []

    for row_num, row in enumerate(reader, start=2):
        source_name = row.get("source_name", "").strip()
        quota_no = row.get("quota_no", "").strip()
        if not source_name or not quota_no:
            skipped += 1
            continue

        # 查找定额编号
        q_result = await db.execute(
            select(QuotaEntry).where(QuotaEntry.quota_no == quota_no)
        )
        quota = q_result.scalar_one_or_none()
        if not quota:
            errors.append(f"第{row_num}行: 定额编号 {quota_no} 不存在")
            continue

        # 跳过已存在的
        existing = await db.execute(
            select(MappingRule).where(
                MappingRule.source_name == source_name,
                MappingRule.quota_id == quota.id,
            )
        )
        if existing.scalar_one_or_none():
            skipped += 1
            continue

        try:
            unit_ratio = float(row.get("unit_ratio", "1.0")) if row.get("unit_ratio") else 1.0
        except ValueError:
            unit_ratio = 1.0

        rule = MappingRule(
            source_name=source_name,
            source_category=row.get("source_category", "").strip(),
            quota_id=quota.id,
            unit_ratio=unit_ratio,
            confidence=1.0,
            notes=row.get("notes", "").strip(),
            created_by=user.id,
            is_auto=False,
        )
        db.add(rule)
        imported += 1

    await db.commit()
    return {
        "imported": imported,
        "skipped": skipped,
        "errors": errors,
        "message": f"导入完成: 成功 {imported} 条, 跳过 {skipped} 条, 错误 {len(errors)} 条",
    }


@router.get("/export/csv")
async def export_mappings_csv(
    q: str = Query("", description="搜索源名称"),
    category: str = Query("", description="按类别筛选"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """导出映射规则为 CSV 文件"""
    query = select(MappingRule)
    if q:
        query = query.where(MappingRule.source_name.like(f"%{q}%"))
    if category:
        query = query.where(MappingRule.source_category == category)
    query = query.order_by(MappingRule.source_name)
    result = await db.execute(query)
    rules = result.scalars().all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["source_name", "source_category", "quota_no", "unit_ratio", "confidence", "notes", "is_auto"])

    for r in rules:
        quota = await db.get(QuotaEntry, r.quota_id)
        writer.writerow([
            r.source_name, r.source_category,
            quota.quota_no if quota else "",
            r.unit_ratio, r.confidence, r.notes, r.is_auto,
        ])

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=mapping_rules.csv"},
    )


@router.post("/auto-generate/{project_id}", response_model=List[MappingRuleOut])
async def auto_generate_mappings(
    project_id: int,
    min_confidence: float = Query(0.8, ge=0, le=1),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """从项目中已确认的匹配结果自动生成映射规则"""
    project = await db.get(Project, project_id)
    if not project or project.owner_id != user.id:
        raise HTTPException(404, "项目不存在")

    # 获取所有已确认的匹配
    result = await db.execute(
        select(ItemMatch).where(
            ItemMatch.status == "confirmed",
        )
    )
    matches = result.scalars().all()

    # 按 item_id 分组，找到对应的 source_name
    item_ids = [m.item_id for m in matches]
    if not item_ids:
        raise HTTPException(400, "该项目没有已确认的匹配结果")

    items_result = await db.execute(
        select(ProjectItem).where(ProjectItem.id.in_(item_ids))
    )
    items_map = {item.id: item for item in items_result.scalars().all()}

    created = []
    for match in matches:
        if match.confidence < min_confidence:
            continue
        item = items_map.get(match.item_id)
        if not item:
            continue

        # 跳过已存在的映射
        existing = await db.execute(
            select(MappingRule).where(
                MappingRule.source_name == item.source_name,
                MappingRule.quota_id == match.quota_id,
            )
        )
        if existing.scalar_one_or_none():
            continue

        rule = MappingRule(
            source_name=item.source_name,
            source_category=item.category or "",
            quota_id=match.quota_id,
            unit_ratio=match.quantity_ratio or 1.0,
            confidence=match.confidence,
            notes=f"从项目#{project_id}自动生成，{match.match_reason}",
            created_by=user.id,
            is_auto=True,
        )
        db.add(rule)
        created.append(rule)

    await db.commit()
    for rule in created:
        await db.refresh(rule)
    return [await _build_rule_out(r, db) for r in created]
