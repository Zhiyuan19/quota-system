"""
集成工作量细表（Integration Workload Entry）API — DB 单真源

设计要点：
- DB 单真源（IntegrationWorkloadEntry 表）
- 按 agent_session_id 隔离
- GET /by-session 在无录入时从 session.equipment_confirmed 预填返回（不落库）
- POST /by-session/{id}/bulk-upsert 整表覆盖（给编辑器整表保存用）
- GET /options 从 integration_work_quota 聚合一键下拉选项
- GET /resolve 按 work_item + attr 查集成定额系数
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User, IntegrationWorkloadEntry, IntegrationWorkQuota
from app.services.auth import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agent/integration-workload", tags=["Agent 集成工作量"])


# ──────────────────────
# 常量
# ──────────────────────
ATTRS = ["新增", "利旧搬迁", "扩容", "现网调测"]
# 属性 -> 库表 IntegrationWorkQuota 系数列名
ATTR_COLUMN_MAP = {
    "新增": "attr_new",
    "利旧搬迁": "attr_reloc",
    "扩容": "attr_expand",
    "现网调测": "attr_online",
}

# 预填映射: equipment_type -> item_name
ETYPE_TO_ITEM = {
    "server": "PC Server",
    "switch": "网络交换机",
    "router": "路由器",
}
# 等级 -> 库表 grade（按等级语义映射）
GRADE_MAP = {
    "PC Server": {"high": "高端", "mid": "中端", "low": "低端"},
    "网络交换机": {"high": "高端", "mid": "中端", "low": "低端"},
    "路由器": {"high": "高档", "mid": "中档A", "low": "低档"},
}
SWITCH_CARD_GRADE = "高端"  # 板卡扩容默认高端（与网络交换机库表 grade 对齐）


# ──────────────────────
# Schemas
# ──────────────────────
class IntegrationWorkloadOut(BaseModel):
    id: int
    agent_session_id: int
    sort_order: int
    device_name: str
    work_item: str
    attr: str
    unit: str
    quantity: float
    unit_days: float
    total_days: float


class IntegrationWorkloadBulkItem(BaseModel):
    """批量覆盖的条目"""
    sort_order: int = 0
    device_name: str = ""
    work_item: str = ""
    attr: str = ""
    unit: str = ""
    quantity: float = 0
    unit_days: float = 0
    total_days: float = 0


class BulkUpsertRequest(BaseModel):
    """整张表覆盖"""
    entries: list[IntegrationWorkloadBulkItem]


class WorkloadOptionItem(BaseModel):
    category: str
    work_items: list[str]


class WorkloadOptionsOut(BaseModel):
    categories: list[WorkloadOptionItem]
    attrs: list[str]


class ResolveOut(BaseModel):
    ok: bool
    base_days: Optional[float] = None
    coef: Optional[float] = None
    unit_days: Optional[float] = None
    unit: Optional[str] = None          # 命中行的单位（Task 10：供细表 insert 带出）
    message: Optional[str] = None


# ──────────────────────
# Helpers
# ──────────────────────
def _to_out(row: IntegrationWorkloadEntry) -> IntegrationWorkloadOut:
    return IntegrationWorkloadOut(
        id=row.id,
        agent_session_id=row.agent_session_id or 0,
        sort_order=row.sort_order or 0,
        device_name=row.device_name or "",
        work_item=row.work_item or "",
        attr=row.attr or "",
        unit=row.unit or "",
        quantity=row.quantity or 0,
        unit_days=row.unit_days or 0,
        total_days=row.total_days or 0,
    )


async def _verify_session(session_id: int, user_id: int, db: AsyncSession) -> None:
    from app.agent.models import AgentSession
    row = (await db.execute(
        select(AgentSession.id).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user_id,
        )
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "会话不存在")


# ──────────────────────
# 预填公共函数（预览 GET 与预算下载共用）
# ──────────────────────
async def prefill_workload_entries(db: AsyncSession, session_id: int) -> list[dict]:
    """从 session.equipment_confirmed 预填集成工作量细表（不落库）。

    返回 download 端点可直接使用的 dict 列表：
    [{device_name, work_item, attr, unit, quantity, unit_days, total_days}]
    无设备或无匹配时返回空列表。
    """
    from app.agent.models import AgentSession
    sess = (await db.execute(
        select(AgentSession.equipment_confirmed).where(AgentSession.id == session_id)
    )).scalar_one_or_none()
    devices = sess or []
    # 构建库表索引 (item_name, grade) -> work_item，用于智能匹配预填
    quota_rows = (await db.execute(select(IntegrationWorkQuota))).scalars().all()
    quota_idx = {(r.item_name, r.grade or ""): r for r in quota_rows}
    prefill = []
    for i, dev in enumerate(devices):
        if not isinstance(dev, dict):
            continue
        if not dev.get("include_in_budget"):
            continue
        # 智能匹配 work_item + attr
        etype = (dev.get("equipment_type") or "").lower()
        work_item = ""
        attr = ""
        unit_days = 0
        if etype == "switch_card":
            item = "网络交换机"
            grade_key = SWITCH_CARD_GRADE
            attr = "扩容"
        elif etype in ETYPE_TO_ITEM:
            item = ETYPE_TO_ITEM[etype]
            raw_grade = (dev.get("grade") or "").lower()
            grade_key = GRADE_MAP.get(item, {}).get(raw_grade, "")
            ps = (dev.get("purchase_status") or "new").lower()
            attr = "新增" if ps == "new" else "利旧搬迁"
        else:
            item = None  # optical_module 等跳过
        # 查库表拿 work_item 和系数
        if item:
            rec = quota_idx.get((item, grade_key)) or quota_idx.get((item, ""))
            if rec:
                work_item = rec.work_item or ""
                coef = getattr(rec, ATTR_COLUMN_MAP.get(attr, ""), None)
                if coef is not None:
                    unit_days = round((rec.base_days or 0) * coef, 2)
                else:
                    attr = ""  # 该属性无系数，留空让用户手选
        prefill.append({
            "device_name": dev.get("name") or "",
            "work_item": work_item,
            "attr": attr,
            "unit": dev.get("unit") or "",
            "quantity": dev.get("quantity", 0) or 0,
            "unit_days": unit_days,
            "total_days": round((dev.get("quantity", 0) or 0) * unit_days, 0),
        })
    return prefill


# ──────────────────────
# 列表（无录入时从 equipment_confirmed 预填）
# ──────────────────────
@router.get("/by-session/{session_id}", response_model=list[IntegrationWorkloadOut])
async def list_workload(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """列出某 agent session 的集成工作量细表（按 sort_order 排序）。

    若该 session 尚无任何录入记录，则从 equipment_confirmed 中
    include_in_budget=True 的设备预填返回（仅内存拼接，不落库）。
    """
    await _verify_session(session_id, user.id, db)

    q = select(IntegrationWorkloadEntry).where(
        IntegrationWorkloadEntry.agent_session_id == session_id
    ).order_by(IntegrationWorkloadEntry.sort_order, IntegrationWorkloadEntry.id)
    rows = (await db.execute(q)).scalars().all()

    if rows:
        return [_to_out(r) for r in rows]

    # 无录入 → 从会话设备清单预填（不写库）
    # `sort_order` 归一为 1 起始（与全项目约定一致；此前是 0 基 `i`）。
    entries = await prefill_workload_entries(db, session_id)
    return [
        IntegrationWorkloadOut(
            id=0,
            agent_session_id=session_id,
            sort_order=i + 1,
            device_name=e["device_name"],
            work_item=e["work_item"],
            attr=e["attr"],
            unit=e["unit"],
            quantity=e["quantity"],
            unit_days=e["unit_days"],
            total_days=e["total_days"],
        )
        for i, e in enumerate(entries)
    ]


# ──────────────────────
# 全量覆盖
# ──────────────────────
async def replace_workload(db: AsyncSession, session_id: int, entries: list[IntegrationWorkloadBulkItem]) -> int:
    """整表覆盖集成工作量细表（删光重插），**不提交** —— 多表一次保存需单事务，
    理由见 budget_materials.replace_materials。"""
    await db.execute(
        delete(IntegrationWorkloadEntry).where(
            IntegrationWorkloadEntry.agent_session_id == session_id,
        )
    )
    for i, ent in enumerate(entries):
        row = IntegrationWorkloadEntry(
            agent_session_id=session_id,
            # 用 is not None 而不是真值判断：sort_order=0 是合法值但 0 为 falsy，
            # 会被误判成"未提供"而静默回落成位置序号 i（D2）。
            sort_order=ent.sort_order if ent.sort_order is not None else i,
            device_name=ent.device_name or "",
            work_item=ent.work_item or "",
            attr=ent.attr or "",
            unit=ent.unit or "",
            quantity=ent.quantity or 0,
            unit_days=ent.unit_days or 0,
            total_days=ent.total_days or 0,
        )
        db.add(row)
    await db.flush()
    return len(entries)


@router.post("/by-session/{session_id}/bulk-upsert", response_model=dict)
async def bulk_upsert_workload(session_id: int, req: BulkUpsertRequest,
                               user: User = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)):
    """整张表覆盖：删除该 session 下所有细表行，重写为 req.entries"""
    await _verify_session(session_id, user.id, db)
    count = await replace_workload(db, session_id, req.entries)
    await db.commit()
    return {"ok": True, "count": count}


# ──────────────────────
# 选项聚合
# ──────────────────────
@router.get("/options", response_model=WorkloadOptionsOut)
async def workload_options(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """从 integration_work_quota 聚合 work_item 选项 + 固定 attr 列表。

    categories 按 category 分组，work_items 去重列出该类所有 work_item。
    """
    rows = (await db.execute(
        select(IntegrationWorkQuota.category, IntegrationWorkQuota.work_item)
    )).all()

    grouped: dict[str, list[str]] = {}
    for category, work_item in rows:
        if not category or not work_item:
            continue
        items = grouped.setdefault(category, [])
        if work_item not in items:
            items.append(work_item)

    categories = [
        WorkloadOptionItem(category=cat, work_items=items)
        for cat, items in grouped.items()
    ]
    return WorkloadOptionsOut(categories=categories, attrs=ATTRS)


# ──────────────────────
# 系数解析
# ──────────────────────
async def resolve_workload_entry(
    db: AsyncSession,
    work_item: str,
    attr: str,
    item_name: Optional[str] = None,
) -> ResolveOut:
    """按 work_item + attr 查集成定额，返回单位定额值 = base_days * 系数。

    attr 到系数列的映射：
      新增→attr_new / 利旧搬迁→attr_reloc / 扩容→attr_expand / 现网调测→attr_online
    无匹配行、对应系数为空、base_days 缺失时返回 {ok: false}；
    **同一 work_item 命中多行且未传 item_name 时也返回 {ok: false}**（不猜，附 message）。

    ⚠️ **唯一实现处**（Task 10 从 `/resolve` 端点内联逻辑提取）：`/resolve` 端点与
    `preview_helpers._resolve_workload_or_400`（细表 insert 带出单位工日）共用它 ——
    该表的"属性系数"语义只应有这一处定义，另写一套必然漂移。
    """
    col = ATTR_COLUMN_MAP.get(attr)
    if not col:
        return ResolveOut(ok=False)

    conditions = [IntegrationWorkQuota.work_item == work_item]
    if item_name:
        conditions.append(IntegrationWorkQuota.item_name == item_name)

    rows = (await db.execute(
        select(IntegrationWorkQuota).where(*conditions)
    )).scalars().all()

    if not rows:
        return ResolveOut(ok=False)
    if not item_name and len(rows) > 1:
        # 同一 work_item 有多行（不同 item_name / base_days），无法唯一确定
        return ResolveOut(ok=False, message="多个匹配,请传item_name消歧")

    row = rows[0]

    coef = getattr(row, col, None)
    if coef is None:
        return ResolveOut(ok=False)
    if row.base_days is None:
        return ResolveOut(ok=False)

    return ResolveOut(ok=True, base_days=row.base_days, coef=coef,
                      unit_days=round(row.base_days * coef, 2), unit=row.unit or "")


@router.get("/resolve", response_model=ResolveOut)
async def resolve_workload(
    work_item: str = Query(..., description="集成内容（库表 work_item）"),
    attr: str = Query(..., description="属性（新增/利旧搬迁/扩容/现网调测）"),
    item_name: Optional[str] = Query(None, description="可选消歧：库表 item_name，当同一 work_item 有多行时按 (work_item, item_name) 精确匹配"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """GET 包装：解析逻辑见 `resolve_workload_entry`（唯一实现处）。"""
    return await resolve_workload_entry(db, work_item, attr, item_name)
