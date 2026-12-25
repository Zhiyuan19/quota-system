import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from app.database import get_db
from app.models import User, Project, ProjectItem, ItemMatch, QuotaEntry
from app.schemas import (
    ProjectCreate, ProjectOut, ProjectItemOut,
    ItemMatchOut, ItemWithMatches, ConfirmMatch, BatchConfirmMatches,
)
from app.services.auth import get_current_user
from app.services.matcher import match_item, keyword_match, llm_match
from app.services.budget import generate_budget, export_budget_excel
from app.config import UPLOAD_DIR

router = APIRouter(prefix="/api/projects", tags=["项目"])


# ─── 项目 CRUD ───

@router.get("", response_model=List[ProjectOut])
async def list_projects(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Project).where(Project.owner_id == user.id)
        .order_by(Project.updated_at.desc())
    )
    return result.scalars().all()


@router.post("", response_model=ProjectOut)
async def create_project(
    data: ProjectCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    project = Project(name=data.name, description=data.description, owner_id=user.id)
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(project_id: int, user: User = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    project = await db.get(Project, project_id)
    if not project or project.owner_id != user.id:
        raise HTTPException(404, "项目不存在")
    return project


@router.delete("/{project_id}")
async def delete_project(
    project_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    project = await db.get(Project, project_id)
    if not project or project.owner_id != user.id:
        raise HTTPException(404, "项目不存在")
    await db.delete(project)
    await db.commit()
    return {"message": "已删除"}


# ─── 物料上传 ───

@router.post("/{project_id}/upload", response_model=List[ProjectItemOut])
async def upload_materials(
    project_id: int,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """上传物料清单 Excel/CSV"""
    project = await db.get(Project, project_id)
    if not project or project.owner_id != user.id:
        raise HTTPException(404, "项目不存在")

    # 保存上传文件
    content = await file.read()
    file_path = UPLOAD_DIR / f"{project_id}_{file.filename}"
    with open(file_path, "wb") as f:
        f.write(content)

    # 解析文件
    if file.filename.endswith(".csv"):
        df = pd.read_csv(file_path)
    elif file.filename.endswith((".xlsx", ".xls")):
        df = pd.read_excel(file_path, engine="openpyxl" if file.filename.endswith(".xlsx") else "xlrd")
    else:
        raise HTTPException(400, "仅支持 Excel(.xlsx/.xls) 或 CSV 文件")

    # 自动识别列名
    col_map = _detect_columns(df.columns.tolist())

    if not col_map.get("name"):
        raise HTTPException(400, f"无法识别物料名称列，可用列: {df.columns.tolist()}")

    items = []
    for i, row in df.iterrows():
        item = ProjectItem(
            project_id=project_id,
            seq=i + 1,
            source_name=str(row.get(col_map["name"], "")).strip(),
            specification=str(row.get(col_map.get("spec", ""), "")).strip() if col_map.get("spec") else "",
            unit=str(row.get(col_map.get("unit", ""), "")).strip() if col_map.get("unit") else "",
            quantity=float(row.get(col_map.get("qty", ""), 1)) if col_map.get("qty") else 1,
            category=str(row.get(col_map.get("category", ""), "")).strip() if col_map.get("category") else "",
            notes="",
        )
        if item.source_name:
            db.add(item)
            items.append(item)

    await db.commit()
    for item in items:
        await db.refresh(item)
    return items


def _detect_columns(cols):
    """自动识别列名"""
    col_lower = [c.lower().strip() for c in cols]
    col_map = {}
    name_keywords = ["名称", "name", "物料", "材料", "设备", "物资", "项目", "材料名称", "设备名称", "物料名称"]
    spec_keywords = ["规格", "型号", "spec", "规格型号", "规格程式"]
    unit_keywords = ["单位", "unit"]
    qty_keywords = ["数量", "qty", "quantity", "工程量", "用量", "数量(工程量)"]
    cat_keywords = ["类别", "分类", "category", "类型", "种类"]

    for i, c in enumerate(cols):
        cl = c.lower().strip()
        if not col_map.get("name") and any(k in cl for k in name_keywords):
            col_map["name"] = c
        if not col_map.get("spec") and any(k in cl for k in spec_keywords):
            col_map["spec"] = c
        if not col_map.get("unit") and any(k in cl for k in unit_keywords):
            col_map["unit"] = c
        if not col_map.get("qty") and any(k in cl for k in qty_keywords):
            col_map["qty"] = c
        if not col_map.get("category") and any(k in cl for k in cat_keywords):
            col_map["category"] = c

    return col_map


# ─── 物料列表 ───

@router.get("/{project_id}/items", response_model=List[ProjectItemOut])
async def list_items(project_id: int, user: User = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)):
    project = await db.get(Project, project_id)
    if not project or project.owner_id != user.id:
        raise HTTPException(404, "项目不存在")
    result = await db.execute(
        select(ProjectItem).where(ProjectItem.project_id == project_id)
        .order_by(ProjectItem.seq)
    )
    return result.scalars().all()


# ─── 定额匹配 ───

@router.post("/{project_id}/match")
async def run_match(
    project_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """对项目所有物料执行定额匹配"""
    project = await db.get(Project, project_id)
    if not project or project.owner_id != user.id:
        raise HTTPException(404, "项目不存在")

    result = await db.execute(
        select(ProjectItem).where(ProjectItem.project_id == project_id)
    )
    items = result.scalars().all()

    total = len(items)
    matched = 0
    for item in items:
        matches = await match_item(item, db)
        if matches:
            matched += 1

    project.status = "matched"
    await db.commit()

    return {
        "total_items": total,
        "matched_items": matched,
        "message": f"匹配完成，{matched}/{total} 条物料有匹配结果",
    }


@router.get("/{project_id}/matches", response_model=List[ItemWithMatches])
async def list_matches(project_id: int, user: User = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)):
    """查看所有物料的匹配结果"""
    project = await db.get(Project, project_id)
    if not project or project.owner_id != user.id:
        raise HTTPException(404, "项目不存在")

    result = await db.execute(
        select(ProjectItem).where(ProjectItem.project_id == project_id)
        .order_by(ProjectItem.seq)
    )
    items = result.scalars().all()

    output = []
    for item in items:
        match_result = await db.execute(
            select(ItemMatch).where(ItemMatch.item_id == item.id)
            .order_by(ItemMatch.confidence.desc())
        )
        matches = match_result.scalars().all()
        output.append(ItemWithMatches(
            item=ProjectItemOut(
                id=item.id, seq=item.seq, source_name=item.source_name,
                specification=item.specification, unit=item.unit,
                quantity=item.quantity, category=item.category, notes=item.notes,
            ),
            matches=[
                ItemMatchOut(
                    id=m.id, item_id=m.item_id, quota_id=m.quota_id,
                    quota_no=m.quota_no, quota_name=m.quota_name,
                    quantity_ratio=m.quantity_ratio, confidence=m.confidence,
                    status=m.status, match_reason=m.match_reason,
                ) for m in matches
            ],
        ))
    return output


@router.put("/matches/confirm")
async def confirm_matches(
    data: BatchConfirmMatches,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """批量确认/拒绝匹配结果"""
    for cm in data.matches:
        match = await db.get(ItemMatch, cm.match_id)
        if match:
            match.status = cm.status
    await db.commit()
    return {"message": f"已更新 {len(data.matches)} 条匹配状态"}


# ─── 预算生成 ───

@router.post("/{project_id}/budget")
async def create_budget(
    project_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """生成预算表"""
    project = await db.get(Project, project_id)
    if not project or project.owner_id != user.id:
        raise HTTPException(404, "项目不存在")
    result = await generate_budget(project_id, db)
    project.status = "budgeted"
    await db.commit()
    return {
        "construction_count": len(result["construction"]),
        "instrument_count": len(result["instrument"]),
        "message": "预算表生成完成",
    }


@router.get("/{project_id}/export")
async def export_budget(
    project_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """导出预算表 Excel"""
    project = await db.get(Project, project_id)
    if not project or project.owner_id != user.id:
        raise HTTPException(404, "项目不存在")

    from fastapi.responses import StreamingResponse
    import io

    content = await export_budget_excel(project_id, db)
    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=budget_{project_id}.xlsx"},
    )
