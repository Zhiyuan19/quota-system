"""Agent 会话相关 SQLAlchemy 模型"""
import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, Float, ForeignKey, JSON, Boolean
from sqlalchemy.orm import relationship
from app.database import Base


def _utcnow():
    """返回带 tz 的 UTC datetime，序列化为 ISO 时会带 +00:00 后缀，避免前端误解析"""
    return datetime.datetime.now(datetime.timezone.utc)


class AgentSession(Base):
    """Agent 会话 — 一次装架图处理流程"""
    __tablename__ = "agent_sessions"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    project_name = Column(String(256), default="")  # 从文件名提取的项目名称
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    status = Column(String(32), default="parsing")  # parsing → questioning → generating → done
    file_path = Column(String(512), default="")

    # 解析后的中间数据（JSON）
    equipment_raw = Column(JSON, default=list)   # 从装架图提取的原始设备清单
    materials_raw = Column(JSON, default=list)   # 从装架图提取的原始耗材表
    equipment_confirmed = Column(JSON, default=list)  # 用户确认后的完整设备信息
    materials_confirmed = Column(JSON, default=list)  # 用户确认后的耗材信息（含ODF状态）

    current_item_idx = Column(Integer, default=0)  # 当前问到第几个设备
    total_items = Column(Integer, default=0)

    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow,
                        onupdate=_utcnow)

    messages = relationship("AgentMessage", back_populates="session",
                            cascade="all, delete-orphan", order_by="AgentMessage.created_at")


class AgentMessage(Base):
    """Agent 会话中的聊天消息"""
    __tablename__ = "agent_messages"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("agent_sessions.id"), nullable=False)
    role = Column(String(16), nullable=False)  # user / assistant / tool
    content = Column(Text, default="")
    tool_calls = Column(JSON, default=list)  # 如果是 assistant, 记录 tool_calls
    tool_call_id = Column(String(64), default="")
    tool_name = Column(String(64), default="")
    reasoning_content = Column(Text, default="")  # DeepSeek thinking mode 回传
    created_at = Column(DateTime, default=_utcnow)

    session = relationship("AgentSession", back_populates="messages")
