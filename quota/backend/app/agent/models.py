"""Agent 会话相关 SQLAlchemy 模型"""
import datetime
from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, JSON,
    String, Text, text,
)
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
    # 耗材表候选清单：[{sheet, kind(total|room|other), odf, room, rows, quantity}]
    # 同一图纸常有总表 + 各机房分表 + 一分二表，需要用户勾选哪几张计入预算。
    material_sheets = Column(JSON, default=list)
    # 用户勾选的 sheet 名；空列表 = 未选，走默认规则（总表优先，无总表则全表汇总）
    material_sheet_choice = Column(JSON, default=list)
    # 临时部署（预部署）计列口径：include=计入本次预算（临时机房多一段安装+拆除），
    # exclude=只计正式部署，None/""=用户还没答（生成前应先问）
    temp_policy = Column(String(16), default="")
    # 布线表 ODF 分析结果：{"类型\x01规格": {rows, qty_cross, qty_out, test_qty, rooms, peer_rooms}}
    # 决定「线路段光端对测」数量（跨机房互联 ×0.5、对端出局 ×1），生成预算时传给脚本。
    odf_summary = Column(JSON, default=dict)
    equipment_budget_config = Column(JSON, default=dict)  # 表四设备 3 个附加费百分比
        # 默认值: {"logistics_rate": 0.0517, "warehouse_rate": 0.0364, "delivery_rate": 0.0263}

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


class UserLLMConfig(Base):
    """用户级 LLM 配置 — 切换 provider 后下次请求立即生效"""
    __tablename__ = "user_llm_configs"
    __table_args__ = (
        # 同一用户同一 provider 只允许一条（并发 PUT 曾会各自插入，见设计 §1）。
        # 用 Index(unique=True) 而非 UniqueConstraint：迁移里建的是
        # `CREATE UNIQUE INDEX uq_user_llm_configs_user_provider`，两者同名同义；
        # 若用 UniqueConstraint，SQLite 还会额外生成一个 sqlite_autoindex_* 隐式索引，
        # 同一语义就出现两个索引（本项目已有"新鲜库 vs 迁移库定义分叉"的教训）。
        Index(
            "uq_user_llm_configs_user_provider",
            "user_id",
            "provider",
            unique=True,
        ),
        # 同一用户至多一条 active（部分唯一索引，SQLite 支持）
        Index(
            "uq_user_llm_configs_active",
            "user_id",
            unique=True,
            sqlite_where=text("is_active = 1"),
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    provider = Column(String(64), nullable=False)        # openai / deepseek / minimax / ...
    api_key_encrypted = Column(Text, default="")         # AES 加密后的 api_key
    base_url = Column(String(512), default="")
    model = Column(String(128), default="")
    is_active = Column(Boolean, default=False)            # 当前激活（每个用户至多一条）
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)
