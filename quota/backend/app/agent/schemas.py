"""Agent API 的 Pydantic 模型"""
from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class AgentSessionCreate(BaseModel):
    project_id: Optional[int] = None


class AgentSessionOut(BaseModel):
    id: int
    project_id: Optional[int]
    project_name: str = ""
    status: str
    current_item_idx: int
    total_items: int
    equipment_raw: list
    equipment_confirmed: list
    materials_raw: list = []
    materials_confirmed: dict = {}
    created_at: datetime

    class Config:
        from_attributes = True


class AgentChatRequest(BaseModel):
    message: str
    install_methods: list[dict] = []  # [{"index": 0, "install_method": "...", "commissioning_method": "..."}]


class AgentEquipmentItem(BaseModel):
    index: int
    name: str
    spec: str
    quantity: float
    unit: str
    room: str  # 确认后的机房位置
    grade: str  # 等级: high / mid / low
    purchase_status: str  # new / existing / relocation
    is_confirmed: bool


class AgentChatResponse(BaseModel):
    session_id: int
    role: str  # assistant / tool
    content: str
    need_input: bool  # 是否等待用户输入
    current_item: Optional[AgentEquipmentItem] = None
    equipment_list: list = []
    equipment_confirmed: list = []  # 最新的 confirmed 数据（含安装/调测方式）
    install_methods_updated: bool = False  # 本轮是否修改了安装/调测方式
    done: bool = False  # 所有信息已确认
    budget_ready: bool = False  # 预算表是否已生成
    budget_url: str = ""  # 预算表下载链接


class AgentGenerateResponse(BaseModel):
    session_id: int
    status: str
    budget_url: str = ""
    message: str = ""


class EquipmentConfirmItem(BaseModel):
    name: str
    equipment_type: str = ""
    room: str = ""
    grade: str = "mid"
    purchase_status: str = "new"
    include_in_budget: bool = True
    board_total: Optional[float] = None


class ConfirmEquipmentRequest(BaseModel):
    equipment: list[EquipmentConfirmItem]


class InstallMethodItem(BaseModel):
    index: int
    install_method: str = "工程队安装"
    commissioning_method: str = "工程队调测"


class InstallMethodRequest(BaseModel):
    items: list[InstallMethodItem]


class MaterialConfirmItem(BaseModel):
    index: int
    type: str = ""
    spec: str = ""
    quantity: float = 1
    unit: str = ""
    odf: bool = False


class ConfirmMaterialsRequest(BaseModel):
    materials: list[MaterialConfirmItem]
