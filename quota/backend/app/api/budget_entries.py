"""
预算条目 CRUD API — Univer 编辑器 + agent tool-calling 共享

设计要点：
- DB 单真源（BudgetEntry 表）
- 按 agent_session_id 隔离（不用 project_id）
- 支持单条 PATCH + 全量覆盖（bulk-upsert，给 Univer 整表保存用）
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, delete, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.models import BudgetEntry, QuotaEntry, QuotaMachine

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agent/budget-entries", tags=["Agent 预算条目"])


# ──────────────────────
# Helpers
# ──────────────────────
def round4(n: float) -> float:
    return round((n or 0) * 10000) / 10000


# ──────────────────────
# Schemas
# ──────────────────────
class BudgetEntryOut(BaseModel):
    id: int
    agent_session_id: int
    quota_no: str
    quota_name: str
    unit: str
    quantity: float
    skilled_days: float
    unskilled_days: float
    labor_cost: float
    material_cost: float
    machine_cost: float
    instrument_cost: float
    total_cost: float
    budget_type: str
    item_match_id: Optional[int] = None
    machine_name: str = ""
    machine_qty_per_unit: float = 0
    machine_unit_price: float = 0
    # 来自 QuotaEntry 的定额（只读，前端用作定额基准）
    skilled_days_quota: float = 0       # 技工工日定额
    unskilled_days_quota: float = 0     # 普工工日定额
    labor_unit_price: float = 0          # 技工工日单价
    unskilled_unit_price: float = 0      # 普工工日单价


class BudgetEntryPatch(BaseModel):
    """单条修改 — 字段全部 optional"""
    quantity: Optional[float] = None
    skilled_days: Optional[float] = None
    unskilled_days: Optional[float] = None
    labor_cost: Optional[float] = None
    material_cost: Optional[float] = None
    machine_cost: Optional[float] = None
    instrument_cost: Optional[float] = None
    total_cost: Optional[float] = None
    unit: Optional[str] = None
    quota_name: Optional[str] = None
    quota_no: Optional[str] = None


class BudgetEntryCreate(BaseModel):
    """新增条目"""
    quota_no: str
    quota_name: str
    unit: str = ""
    quantity: float = 0
    skilled_days: float = 0
    unskilled_days: float = 0
    labor_cost: float = 0
    material_cost: float = 0
    machine_cost: float = 0
    instrument_cost: float = 0
    total_cost: float = 0
    budget_type: str = "construction"
    item_match_id: Optional[int] = None


class BudgetEntryBulkItem(BaseModel):
    """批量覆盖的条目（不需要 id / agent_session_id——后端自动填入）"""
    quota_no: str
    quota_name: str
    unit: str = ""
    quantity: float = 0
    skilled_days: float = 0
    unskilled_days: float = 0
    labor_cost: float = 0
    material_cost: float = 0
    machine_cost: float = 0
    instrument_cost: float = 0
    total_cost: float = 0
    budget_type: str = "construction"
    machine_name: str = ""
    machine_qty_per_unit: float = 0
    machine_unit_price: float = 0
    # 显式行顺序（1 起始）；不传则由端点按请求位置兜底
    sort_order: Optional[int] = None


class BulkUpsertRequest(BaseModel):
    """整张表覆盖 — 编辑器保存用"""
    entries: list[BudgetEntryBulkItem]
    # 空载荷时无法从 entries 推断分段 ⇒ 必须显式给；
    # 否则会误删该 session 的**两段**（表三甲 + 表三丙共用一张表）。
    budget_type: Optional[str] = None


# ──────────────────────
# Helpers
# ──────────────────────
def _to_out(row: BudgetEntry, quota=None) -> BudgetEntryOut:
    return BudgetEntryOut(
        id=row.id,
        agent_session_id=row.agent_session_id or 0,
        quota_no=row.quota_no,
        quota_name=row.quota_name,
        unit=row.unit,
        quantity=row.quantity or 0,
        skilled_days=row.skilled_days or 0,
        unskilled_days=row.unskilled_days or 0,
        labor_cost=row.labor_cost or 0,
        material_cost=row.material_cost or 0,
        machine_cost=row.machine_cost or 0,
        instrument_cost=row.instrument_cost or 0,
        total_cost=row.total_cost or 0,
        budget_type=row.budget_type or "construction",
        item_match_id=row.item_match_id,
        machine_name=row.machine_name or "",
        machine_qty_per_unit=row.machine_qty_per_unit or 0,
        machine_unit_price=row.machine_unit_price or 0,
        skilled_days_quota=quota.get("skilled_labor_days", 0) if quota else 0,
        unskilled_days_quota=quota.get("unskilled_labor_days", 0) if quota else 0,
        labor_unit_price=quota.get("labor_unit_price", 114.0) if quota else 114.0,
        unskilled_unit_price=quota.get("unskilled_unit_price", 61.0) if quota else 61.0,
    )


async def _verify_session(session_id: int, user_id: int, db: AsyncSession) -> int:
    """校验 session 归属当前 user，返回 user_id（未通过则 404）"""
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
# 定额数据库模糊搜索（项目名称下拉用）
# ──────────────────────
class QuotaMachineHit(BaseModel):
    machine_name: str = ""
    machine_qty_per_unit: float = 0
    machine_unit_price: float = 0
    fee_type: str = ""


class QuotaSearchHit(BaseModel):
    quota_no: str
    quota_name: str
    unit: str
    skilled_days: float = 0
    unskilled_days: float = 0
    machines: list[QuotaMachineHit] = []


@router.get("/quota-search", response_model=list[QuotaSearchHit])
async def quota_search(
    q: str = Query("", description="关键字，模糊匹配项目名称或定额编号"),
    limit: int = Query(30, ge=1, le=200),
    budget_type: str = "construction",
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """按关键字模糊搜索定额数据库。

    q 匹配 项目名称(name) 或 定额编号(quota_no)。
    返回该定额的工日(skilled_days/unskilled_days)；
    budget_type="instrument"(表三丙) 时附带其 仪表费(台班) 明细。
    """
    kw = (q or "").strip()
    if not kw:
        return []
    like = f"%{kw}%"
    rows = (await db.execute(
        select(QuotaEntry)
        .where(or_(QuotaEntry.name.like(like), QuotaEntry.quota_no.like(like)))
        .order_by(QuotaEntry.quota_no)
        .limit(limit)
    )).scalars().all()
    hits: list[QuotaSearchHit] = []
    for en in rows:
        machines: list[QuotaMachineHit] = []
        if budget_type == "instrument":
            mq = (await db.execute(
                select(QuotaMachine).where(
                    QuotaMachine.quota_no == en.quota_no,
                    QuotaMachine.fee_type == "仪表费",
                )
            )).scalars().all()
            machines = [QuotaMachineHit(
                machine_name=(m.machine_name or ""),
                machine_qty_per_unit=(m.quantity or 0),
                machine_unit_price=(m.unit_price or 0),
                fee_type=(m.fee_type or ""),
            ) for m in mq]
        hits.append(QuotaSearchHit(
            quota_no=en.quota_no,
            quota_name=en.name,
            unit=en.unit or "",
            skilled_days=en.skilled_labor_days or 0,
            unskilled_days=en.unskilled_labor_days or 0,
            machines=machines,
        ))
    return hits


# ──────────────────────
# 列表（按 agent_session_id）
# ──────────────────────
@router.get("/by-session/{session_id}", response_model=list[BudgetEntryOut])
async def list_entries(
    session_id: int,
    budget_type: Optional[str] = Query(None, description="construction/instrument 过滤"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """列出某 agent session 的所有预算条目（按 budget_type 过滤可选）"""
    await _verify_session(session_id, user.id, db)

    q = select(BudgetEntry).where(BudgetEntry.agent_session_id == session_id)
    if budget_type:
        q = q.where(BudgetEntry.budget_type == budget_type)
    q = q.order_by(BudgetEntry.agent_session_id,
                   BudgetEntry.budget_type,
                   BudgetEntry.sort_order,
                   BudgetEntry.id)
    rows = (await db.execute(q)).scalars().all()

    # 批量查 QuotaEntry（取定额）
    quota_nos = list({r.quota_no for r in rows if r.quota_no})
    quota_map = {}
    if quota_nos:
        from app.models import QuotaEntry as QE
        qrows = (await db.execute(select(QE).where(QE.quota_no.in_(quota_nos)))).scalars().all()
        for q in qrows:
            quota_map[q.quota_no] = {
                "skilled_labor_days": q.skilled_labor_days or 0,
                "unskilled_labor_days": q.unskilled_labor_days or 0,
            }

    return [_to_out(r, quota_map.get(r.quota_no)) for r in rows]


# ──────────────────────
# 单条 PATCH
# ──────────────────────
@router.patch("/{entry_id}", response_model=BudgetEntryOut)
async def patch_entry(
    entry_id: int,
    req: BudgetEntryPatch,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """修改某条预算条目（agent 或前端用）"""
    row = (await db.execute(
        select(BudgetEntry).where(BudgetEntry.id == entry_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "条目不存在")

    # 校验归属：要么项目属于 user，要么 agent session 属于 user
    if row.agent_session_id:
        await _verify_session(row.agent_session_id, user.id, db)
    elif row.project_id:
        from app.models import Project
        proj = (await db.execute(
            select(Project.id).where(
                Project.id == row.project_id,
                Project.owner_id == user.id,
            )
        )).scalar_one_or_none()
        if not proj:
            raise HTTPException(403, "无权访问此条目")

    for field, value in req.model_dump(exclude_none=True).items():
        setattr(row, field, value)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


# ──────────────────────
# 新增
# ──────────────────────
@router.post("/by-session/{session_id}", response_model=BudgetEntryOut)
async def create_entry(
    session_id: int,
    req: BudgetEntryCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """在某 agent session 下新增一条预算条目"""
    await _verify_session(session_id, user.id, db)

    # 追加到本 (session, budget_type) 段尾。sort_order 只在段内有意义，而模型 default=0
    # 会把不写该列的新行顶到段首（0 是合法的"排最前"值）。
    # 用 max+1 而不是 count+1，两个理由：
    # ① 老数据可能整段都是 0，count+1 会与已有序号撞车；
    # ② 段中间删过行会留下空洞（如只剩 1、5），count+1=3 会把新行插进**段中间**，
    #    而 max+1=6 才是真正的追加。
    next_order = (await db.execute(
        select(func.max(BudgetEntry.sort_order)).where(
            BudgetEntry.agent_session_id == session_id,
            BudgetEntry.budget_type == req.budget_type,
        )
    )).scalar() or 0

    row = BudgetEntry(
        agent_session_id=session_id,
        quota_no=req.quota_no,
        quota_name=req.quota_name,
        unit=req.unit,
        quantity=req.quantity,
        skilled_days=req.skilled_days,
        unskilled_days=req.unskilled_days,
        labor_cost=req.labor_cost,
        material_cost=req.material_cost,
        machine_cost=req.machine_cost,
        instrument_cost=req.instrument_cost,
        total_cost=req.total_cost,
        budget_type=req.budget_type,
        item_match_id=req.item_match_id,
        sort_order=next_order + 1,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


# ──────────────────────
# 删除
# ──────────────────────
@router.delete("/{entry_id}")
async def delete_entry(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """删除某条预算条目"""
    row = (await db.execute(
        select(BudgetEntry).where(BudgetEntry.id == entry_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "条目不存在")
    if row.agent_session_id:
        await _verify_session(row.agent_session_id, user.id, db)
    elif row.project_id:
        from app.models import Project
        proj = (await db.execute(
            select(Project.id).where(
                Project.id == row.project_id,
                Project.owner_id == user.id,
            )
        )).scalar_one_or_none()
        if not proj:
            raise HTTPException(403, "无权访问此条目")
    await db.delete(row)
    await db.commit()
    return {"ok": True}


# ──────────────────────
# 全量覆盖（Univer 编辑器保存用）
# ──────────────────────
async def replace_entries(db: AsyncSession, session_id: int, entries: list[BudgetEntryBulkItem],
                          budget_type: str | None = None) -> int:
    """整表覆盖某个 budget_type 段的预算条目（删光重插），**不提交**。

    事务边界由调用方掌握（理由见 ``budget_materials.replace_materials``）：预览保存一次
    可能同时改多张表，逐表 commit 会在中途失败时留下半成品。

    分段：非空载荷沿用"取 entries[0]"的既有契约；空载荷必须显式指定 budget_type ——
    表三甲（construction）与表三丙（instrument）**共用** budget_entries，只按 session
    删会把另一段一起删光（用户删掉某段最后一行时，那段载荷就是空的）。
    """
    bt = entries[0].budget_type if entries else budget_type
    if bt is None:
        raise HTTPException(400, detail={"rejected": [{"code": "missing_budget_type"}]})

    await db.execute(
        delete(BudgetEntry).where(
            BudgetEntry.agent_session_id == session_id,
            BudgetEntry.budget_type == bt,
        )
    )
    for i, ent in enumerate(entries):
        # skilled_days / unskilled_days 已是"单位工日定额"（与生成脚本回填、
        # 单条 create_entry 的语义一致）。此前这里误把定额 ÷quantity 当作
        # "合计→定额"换算，导致每次整表保存都会把定额再除一次数量、DB 持续
        # 缩水（如 0.375 → 0.0341）。直接存前端传来的定额值。
        db.add(BudgetEntry(
            agent_session_id=session_id,
            quota_no=ent.quota_no,
            quota_name=ent.quota_name,
            unit=ent.unit,
            quantity=ent.quantity,
            skilled_days=round4(ent.skilled_days or 0),
            unskilled_days=round4(ent.unskilled_days or 0),
            labor_cost=ent.labor_cost,
            material_cost=ent.material_cost,
            machine_cost=ent.machine_cost,
            instrument_cost=ent.instrument_cost,
            total_cost=ent.total_cost,
            budget_type=ent.budget_type,
            sort_order=ent.sort_order if ent.sort_order is not None else i + 1,
            machine_name=ent.machine_name or "",
            machine_qty_per_unit=ent.machine_qty_per_unit or 0,
            machine_unit_price=ent.machine_unit_price or 0,
        ))
    await db.flush()
    return len(entries)


@router.post("/by-session/{session_id}/bulk-upsert", response_model=dict)
async def bulk_upsert(session_id: int, req: BulkUpsertRequest,
                      user: User = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    """整张表覆盖：删除该 session 下指定 budget_type 的所有条目，重写为 req.entries

    注意：Univer 整表保存时不区分 add/edit/delete，所以这里用"按 budget_type 全量替换"
    """
    await _verify_session(session_id, user.id, db)
    count = await replace_entries(db, session_id, req.entries, req.budget_type)
    await db.commit()
    return {"ok": True, "count": count}