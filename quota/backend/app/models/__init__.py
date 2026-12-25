import datetime
from sqlalchemy import Column, Integer, String, Float, Text, DateTime, ForeignKey, Boolean, text
from sqlalchemy.orm import relationship
from app.database import Base

# 导入 agent 模型以注册表
from app.agent import models as agent_models  # noqa


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(64), unique=True, index=True, nullable=False)
    hashed_password = Column(String(256), nullable=False)
    display_name = Column(String(128), default="")
    email = Column(String(128), unique=True, nullable=True, index=True)
    is_admin = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    projects = relationship("Project", back_populates="owner")


# ──────────────────────────
# 定额数据
# ──────────────────────────

class QuotaCategory(Base):
    """定额目录（五级树形结构）"""
    __tablename__ = "quota_categories"

    id = Column(Integer, primary_key=True, index=True)
    level = Column(Integer, nullable=False)  # 目录级别 1-5
    chapter = Column(String(32), default="")  # 章号
    title = Column(String(512), nullable=False)  # 内容标题
    work_content = Column(Text, default="")  # 工作内容说明
    index = Column(String(64), index=True, nullable=False)  # 目录索引 S01.01.01.01

    quotas = relationship("QuotaEntry", back_populates="category")


class QuotaEntry(Base):
    """定额条目"""
    __tablename__ = "quota_entries"

    id = Column(Integer, primary_key=True, index=True)
    category_id = Column(Integer, ForeignKey("quota_categories.id"), nullable=True)
    book = Column(String(32), nullable=False)  # 第1册 ~ 第5册
    quota_no = Column(String(32), index=True, nullable=False)  # TSD1-001
    name = Column(String(512), nullable=False)
    unit = Column(String(32), nullable=False)
    skilled_labor_days = Column(Float, default=0)  # 技工工日
    unskilled_labor_days = Column(Float, default=0)  # 普工工日
    index = Column(String(64), default="")

    category = relationship("QuotaCategory", back_populates="quotas")
    machines = relationship("QuotaMachine", back_populates="quota")
    materials = relationship("QuotaMaterial", back_populates="quota")
    conversions = relationship("QuotaConversion", back_populates="quota")


class QuotaMachine(Base):
    """机械仪表费"""
    __tablename__ = "quota_machines"

    id = Column(Integer, primary_key=True, index=True)
    quota_id = Column(Integer, ForeignKey("quota_entries.id"), nullable=False)
    quota_no = Column(String(32), nullable=False)
    machine_no = Column(String(32), default="")
    machine_name = Column(String(256), nullable=False)
    unit_price = Column(Float, default=0)  # 台班单价
    quantity = Column(Float, default=0)  # 台班数量
    unit = Column(String(32), default="台班")
    fee_type = Column(String(16), default="仪表费")  # 仪表费 / 机械费

    quota = relationship("QuotaEntry", back_populates="machines")


class QuotaMaterial(Base):
    """定额主材"""
    __tablename__ = "quota_materials"

    id = Column(Integer, primary_key=True, index=True)
    quota_id = Column(Integer, ForeignKey("quota_entries.id"), nullable=False)
    quota_no = Column(String(32), nullable=False)
    material_name = Column(String(256), nullable=False)
    quantity = Column(Float, default=0)
    specification = Column(String(256), default="")
    unit = Column(String(32), default="")
    unit_price = Column(Float, default=0)
    material_type = Column(String(64), default="")

    quota = relationship("QuotaEntry", back_populates="materials")


class QuotaConversion(Base):
    """定额换算规则"""
    __tablename__ = "quota_conversions"

    id = Column(Integer, primary_key=True, index=True)
    quota_id = Column(Integer, ForeignKey("quota_entries.id"), nullable=True)
    quota_no = Column(String(32), nullable=True)
    index = Column(String(64), nullable=True)
    rule_name = Column(String(128), nullable=False)
    formula = Column(Text, nullable=False)

    quota = relationship("QuotaEntry", back_populates="conversions")


class SystemRate(Base):
    """系统费率"""
    __tablename__ = "system_rates"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(32), nullable=False)
    level = Column(Integer, nullable=False)
    seq = Column(String(32), default="")
    name = Column(String(256), nullable=False)
    formula = Column(String(256), default="")
    rate = Column(Float, default=0)
    unit = Column(String(32), default="")
    category = Column(String(64), default="")


# ──────────────────────────
# 映射规则
# ──────────────────────────

class MappingRule(Base):
    """物料名称→定额编号 映射规则"""
    __tablename__ = "mapping_rules"

    id = Column(Integer, primary_key=True, index=True)
    source_name = Column(String(512), index=True, nullable=False)  # 源物料名称
    source_category = Column(String(64), default="")  # 物料类别
    quota_id = Column(Integer, ForeignKey("quota_entries.id"), nullable=False)
    unit_ratio = Column(Float, default=1.0)  # 数量转换系数
    confidence = Column(Float, default=1.0)  # 置信度
    notes = Column(Text, default="")
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    is_auto = Column(Boolean, default=False)  # 是否为自动生成
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    quota = relationship("QuotaEntry")


# ──────────────────────────
# 设备类型→定额映射规则（替代 generate_budget.py 中的硬编码工序链）
# ──────────────────────────

class EquipmentMapping(Base):
    """设备类型 + 等级 → 工序 → 定额 映射"""
    __tablename__ = "equipment_mappings"

    id = Column(Integer, primary_key=True, index=True)
    equipment_type = Column(String(64), nullable=False, index=True)
    grade = Column(String(16), default="")  # high/mid/low/空=所有等级 (deprecated, use conditions)
    conditions = Column(String(512), default="{}")  # JSON: {"grade": "high", "commissioning_method": "厂家调测"}
    process_name = Column(String(128), nullable=False)
    quota_no = Column(String(32), nullable=False, index=True)  # 定额编号
    unit = Column(String(32), default="")
    per_device = Column(Float, default=1.0)
    factor = Column(Float, default=1.0)
    sort_order = Column(Integer, default=0)
    is_demolition = Column(Boolean, default=False)
    step_type = Column(String(32), default="")  # install/commission/factory_commission
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class MaterialMapping(Base):
    """耗材类型 + 规格型号 + 长度条件 → 定额编号 直接映射"""
    __tablename__ = "material_mappings"

    id = Column(Integer, primary_key=True, index=True)
    material_type = Column(String(64), nullable=False, index=True)  # 耗材类型：多模光纤、电力电缆
    spec_condition = Column(String(64), default="")  # 规格型号：LC-LC、OM3、2芯等；空=通用
    length_condition = Column(String(32), default="")  # 长度条件：15m以下/15m以上/16mm²以下；空=不限
    process_name = Column(String(128), nullable=False)
    quota_no = Column(String(32), nullable=False, index=True)
    unit = Column(String(32), nullable=False)
    odf = Column(String(16), default="no")  # 接ODF: yes/否, no/否, any/不限
    sort_order = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


# ──────────────────────────
# 项目与预算
# ──────────────────────────

class Project(Base):
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(256), nullable=False)
    description = Column(Text, default="")
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    status = Column(String(32), default="draft")  # draft / matched / budgeted
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    owner = relationship("User", back_populates="projects")
    items = relationship("ProjectItem", back_populates="project", cascade="all, delete-orphan")
    budget_entries = relationship("BudgetEntry", back_populates="project", cascade="all, delete-orphan")


class ProjectItem(Base):
    """项目中的原始物料/设备条目"""
    __tablename__ = "project_items"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    seq = Column(Integer, default=0)  # 序号
    source_name = Column(String(512), nullable=False)  # 原始名称
    specification = Column(String(512), default="")  # 规格型号
    unit = Column(String(32), default="")
    quantity = Column(Float, default=0)
    category = Column(String(64), default="")  # 分类
    notes = Column(Text, default="")

    project = relationship("Project", back_populates="items")
    matches = relationship("ItemMatch", back_populates="item", cascade="all, delete-orphan")


class ItemMatch(Base):
    """物料条目与定额的匹配结果"""
    __tablename__ = "item_matches"

    id = Column(Integer, primary_key=True, index=True)
    item_id = Column(Integer, ForeignKey("project_items.id"), nullable=False)
    quota_id = Column(Integer, ForeignKey("quota_entries.id"), nullable=False)
    quota_no = Column(String(32), nullable=False)
    quota_name = Column(String(512), default="")
    quantity_ratio = Column(Float, default=1.0)  # 工程量系数
    confidence = Column(Float, default=0)  # LLM置信度
    status = Column(String(16), default="pending")  # pending / confirmed / rejected
    match_reason = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    item = relationship("ProjectItem", back_populates="matches")
    quota = relationship("QuotaEntry")


class BudgetEntry(Base):
    """预算条目（计算结果）

    支持两种隔离维度：
    - project_id：Project 路径（services/budget.py）
    - agent_session_id：Agent 会话路径（generate_budget.py + Univer 编辑器）
    两者二选一（或都为空，旧数据兼容）。
    """
    __tablename__ = "budget_entries"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    agent_session_id = Column(Integer, ForeignKey("agent_sessions.id"), nullable=True, index=True)
    quota_no = Column(String(32), nullable=False)
    quota_name = Column(String(512), nullable=False)
    unit = Column(String(32), nullable=False)
    quantity = Column(Float, default=0)  # 工程量
    skilled_days = Column(Float, default=0)
    unskilled_days = Column(Float, default=0)
    labor_cost = Column(Float, default=0)  # 人工费
    material_cost = Column(Float, default=0)  # 材料费
    machine_cost = Column(Float, default=0)  # 机械费
    instrument_cost = Column(Float, default=0)  # 仪表费
    total_cost = Column(Float, default=0)  # 合计
    budget_type = Column(String(16), default="construction")  # construction / instrument
    # 表三甲按机房分段用：这一行属于哪个机房（空=未指定）。
    # 平表合并时只能把机房塞进 calc_note，临时机房那段就看不出来（2026-11-13 反馈）。
    room = Column(String(128), default="")
    # 部署阶段：formal（正式部署）/ temporary（临时部署）。
    # 表三甲暂时只按这两类分段（2026-11-13 用户要求），具体机房写在 calc_note。
    deploy_phase = Column(String(16), default="")
    # 表三丙明细字段（每行对应一台仪表）
    machine_name = Column(String(256), default="")       # 仪表名称
    machine_unit_price = Column(Float, default=0)         # 单价(元)
    machine_qty_per_unit = Column(Float, default=0)       # 台班定额（每台仪表×数量）
    # 显式行顺序（1 起始）。空表/未迁移时回填为按 id 的序号。
    # 为什么不能用 id 表达顺序：整表保存是「删光重插」，id 每次都会换。
    # 0 是合法的「排最前」值；写入层一律用 `is not None` 判断（见 D2 修复），
    # 模型 default=0 / server_default=text("0") 仅为兼容不写该列的旧写入方，
    # 两个值必须同时存在：default 管 ORM 插入，server_default 管绕过 ORM 的裸 SQL 插入。
    # server_default 用 text("0") 而非 "0"：后者会被 SQLAlchemy 当成字符串字面量、
    # 生成 `DEFAULT '0'`，与迁移 ALTER 的 `DEFAULT 0` 在 PRAGMA table_info 里对不上。
    # 不加 index：没有任何查询按 sort_order 过滤或排序（读序是
    # (agent_session_id, budget_type, sort_order, id)，单列索引帮不上），
    # 而「删光重插」会反复维护它。
    sort_order = Column(Integer, default=0, server_default=text("0"), nullable=False)
    # 计算说明（表三甲 K 列）：跨机房合并后，写清这一行的数量由哪些机房构成，
    # 例如「四层综合机房06 10 + 二层综合机房02 1」。用户可在预览里改，改完照样落库。
    calc_note = Column(String(512), default="", server_default=text("''"))
    item_match_id = Column(Integer, ForeignKey("item_matches.id"), nullable=True)

    project = relationship("Project", back_populates="budget_entries")


class BudgetMaterialEntry(Base):
    """预算主材（表四甲）

    字段映射到 xlsx 表四主材列：
    - material_name   → B 器材名称
    - material_spec   → C 规格程式
    - unit            → D 单位
    - quantity        → E 数量
    - unit_price      → F 单价(元)除税价（用户填）
    - 公式列 G/H/I 在 xlsx 中由 openpyxl 写入字符串 "=E*F" 等，不进 DB
    - supply_type     → J 供货类型（甲供材料/乙供材料/自购；SUMIFS 判别列）
    - material_category → L 主材类型（光缆/电路/塑料/木材/水泥/其他）
    - remark          → K 备注
    """
    __tablename__ = "budget_material_entries"

    id = Column(Integer, primary_key=True, index=True)
    agent_session_id = Column(Integer, ForeignKey("agent_sessions.id"), nullable=True, index=True)
    material_name = Column(String(512), nullable=False)
    material_spec = Column(String(512), default="", nullable=False)
    unit = Column(String(32), default="", nullable=False)
    quantity = Column(Float, default=0)
    unit_price = Column(Float, default=0)
    supply_type = Column(String(16), default="甲供材料")
    material_category = Column(String(16), default="其他")
    remark = Column(String(512), default="")
    sort_order = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class BudgetEquipmentEntry(Base):
    """预算设备（表四乙）

    字段映射到 xlsx 表四设备列：
    - equipment_name  → B 器材名称
    - equipment_spec  → C 规格程式
    - unit            → D 单位
    - quantity        → E 数量
    - unit_price      → F 单价(元)除税价（用户填）
    - material_code   → K 物料代码
    - needs_installation → L 是否需要安装
    """
    __tablename__ = "budget_equipment_entries"

    id = Column(Integer, primary_key=True, index=True)
    agent_session_id = Column(Integer, ForeignKey("agent_sessions.id"), nullable=True, index=True)
    equipment_name = Column(String(512), nullable=False)
    equipment_spec = Column(String(512), default="", nullable=False)
    unit = Column(String(32), default="", nullable=False)
    quantity = Column(Float, default=0)
    unit_price = Column(Float, default=0)
    material_code = Column(String(64), default="")
    needs_installation = Column(Boolean, default=True)
    category_group = Column(String(16), default="")
    equipment_category = Column(String(16), default="")  # 表四大类：一/二/三/四/五
    remark = Column(String(512), default="")
    sort_order = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class IntegrationWorkQuota(Base):
    """集成工日定额（附件八 6.3实施阶段+收尾）"""
    __tablename__ = "integration_work_quota"

    id = Column(Integer, primary_key=True, index=True)
    stage = Column(String(32), nullable=False, default="实施")   # 阶段：实施 / 收尾
    category = Column(String(32), nullable=False)                # 大类：硬件设备类/通用软件类/系统及数据管理类/收尾类
    item_name = Column(String(256), nullable=False)              # 设备或工作名称
    grade = Column(String(32), default="")                       # 档次(高档/中档/低档/中档A...)
    unit = Column(String(32), default="")                        # 单位(台/套/条/个/分区)
    work_item = Column(String(512), default="")                  # 工作内容步骤 / 硬件填 X端XX设备
    base_days = Column(Float, default=0)                         # 基准工作人日
    attr_new = Column(Float, default=1.0)                        # 属性=新增 系数
    attr_reloc = Column(Float, nullable=True)                    # 属性=利旧搬迁 系数（无则 None）
    attr_expand = Column(Float, nullable=True)                   # 属性=扩容 系数
    attr_online = Column(Float, nullable=True)                   # 属性=现网调测 系数
    rule_notes = Column(Text, default="")                        # 备注原文
    source_doc = Column(String(128), default="")

class IntegrationWorkloadEntry(Base):
    __tablename__ = 'integration_workload_entries'
    id = Column(Integer, primary_key=True, index=True)
    agent_session_id = Column(Integer, ForeignKey('agent_sessions.id'), nullable=True, index=True)
    sort_order = Column(Integer, default=0)
    device_name = Column(String(256), default='')      # C 设备型号
    work_item = Column(String(256), default='')        # D 集成内容(库表 work_item)
    attr = Column(String(32), default='')              # E 属性(新增/利旧搬迁/扩容/现网调测)
    unit = Column(String(32), default='')              # F 单位
    quantity = Column(Float, default=0)                # G 数量
    unit_days = Column(Float, default=0)               # H 单位定额值(工日)
    total_days = Column(Float, default=0)              # I 合计定额值=G*H
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
