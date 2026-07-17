"""
表四设备附加费百分比读写 API

存储在 AgentSession.equipment_budget_config (JSON)
默认: {"logistics_rate": 0.0517, "warehouse_rate": 0.0364, "delivery_rate": 0.0263}
"""
import json
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.agent.models import AgentSession

router = APIRouter(prefix="/api/agent/sessions", tags=["Agent 附加费配置"])

DEFAULT_CONFIG = {
    "logistics_rate": 0.0517,   # 干线物流费（小计1 × 5.17%）
    "warehouse_rate": 0.0364,   # 省库仓储费（小计1 × 3.64%）
    "delivery_rate": 0.0263,    # 末端配送费（小计1 × 2.63%）
}


class EquipmentBudgetConfig(BaseModel):
    logistics_rate: float = 0.0517
    warehouse_rate: float = 0.0364
    delivery_rate: float = 0.0263


async def _verify_session(session_id: int, user_id: int, db: AsyncSession) -> AgentSession:
    sess = (await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user_id,
        )
    )).scalar_one_or_none()
    if not sess:
        raise HTTPException(404, "会话不存在")
    return sess


@router.get("/{session_id}/equipment-budget-config", response_model=EquipmentBudgetConfig)
async def get_config(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sess = await _verify_session(session_id, user.id, db)
    cfg = sess.equipment_budget_config or {}
    if isinstance(cfg, str):
        try:
            cfg = json.loads(cfg)
        except (ValueError, TypeError):
            cfg = {}
    return EquipmentBudgetConfig(
        logistics_rate=float(cfg.get("logistics_rate", DEFAULT_CONFIG["logistics_rate"])),
        warehouse_rate=float(cfg.get("warehouse_rate", DEFAULT_CONFIG["warehouse_rate"])),
        delivery_rate=float(cfg.get("delivery_rate", DEFAULT_CONFIG["delivery_rate"])),
    )


@router.post("/{session_id}/equipment-budget-config", response_model=EquipmentBudgetConfig)
async def set_config(
    session_id: int,
    req: EquipmentBudgetConfig,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sess = await _verify_session(session_id, user.id, db)
    sess.equipment_budget_config = req.model_dump()
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(sess, "equipment_budget_config")
    await db.commit()
    await db.refresh(sess)
    return req
