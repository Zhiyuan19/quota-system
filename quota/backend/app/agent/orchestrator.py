"""
Agent 编排器 — 使用 Hermes Agent 驱动装架图解析问答流程

流程:
  1. parse: 调用 RackParser 提取设备+耗材
  2. questioning: 逐项向用户确认位置/等级/新购状态
  3. generating: 调用 MappingGenerator 生成预算表

使用 Hermes Agent 注册中心 + 自动多轮 tool calling 替代硬编码 LLM 调用。
"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.agent.models import AgentSession, AgentMessage
from app.agent.hermes_adapter import run_agent_turn as hermes_run_agent_turn


async def start_agent_session(
    user_id: int,
    equipment_raw: list[dict],
    materials_raw: list[dict],
    db_session: AsyncSession,
    project_id: int | None = None,
    project_name: str = "",
) -> AgentSession:
    """创建 agent session 并发送初始消息"""
    session = AgentSession(
        user_id=user_id,
        project_id=project_id,
        project_name=project_name,
        status="questioning",
        equipment_raw=equipment_raw,
        materials_raw=materials_raw,
        total_items=len(equipment_raw),
        current_item_idx=0,
        equipment_confirmed=[],
    )
    db_session.add(session)
    await db_session.flush()
    return session


async def run_agent_turn(
    session_id: int,
    user_message: str,
    db_session: AsyncSession,
    install_methods: list[dict] | None = None,
) -> dict:
    """执行一轮 agent 对话（委托给 Hermes 适配器）"""
    return await hermes_run_agent_turn(
        session_id=session_id,
        user_message=user_message,
        db_session=db_session,
        install_methods=install_methods,
    )
