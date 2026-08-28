from pydantic import BaseModel, EmailStr
from typing import Optional, List
from datetime import datetime


# ─── 用户 ───
class UserRegister(BaseModel):
    username: str
    password: str
    display_name: str = ""
    email: str = ""   # 邮箱验证启用时必填(auth 端点内校验)
    code: str = ""    # 邮箱验证码, 同上


class UserLogin(BaseModel):
    username: str  # 兼收 用户名 或 邮箱(登录互通)
    password: str


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    is_admin: bool

    class Config:
        from_attributes = True


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ─── 项目 ───
class ProjectCreate(BaseModel):
    name: str
    description: str = ""


class ProjectOut(BaseModel):
    id: int
    name: str
    description: str
    status: str
    owner_id: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


# ─── 物料条目 ───
class ProjectItemOut(BaseModel):
    id: int
    seq: int
    source_name: str
    specification: str
    unit: str
    quantity: float
    category: str
    notes: str

    class Config:
        from_attributes = True


# ─── 匹配结果 ───
class MatchResult(BaseModel):
    quota_id: int
    quota_no: str
    quota_name: str
    unit: str
    skilled_labor_days: float
    unskilled_labor_days: float
    quantity_ratio: float
    confidence: float
    match_reason: str


class ItemMatchOut(BaseModel):
    id: int
    item_id: int
    quota_id: int
    quota_no: str
    quota_name: str
    quantity_ratio: float
    confidence: float
    status: str
    match_reason: str

    class Config:
        from_attributes = True


class ItemWithMatches(BaseModel):
    item: ProjectItemOut
    matches: List[ItemMatchOut]


class ConfirmMatch(BaseModel):
    match_id: int
    status: str  # confirmed / rejected


class BatchConfirmMatches(BaseModel):
    matches: List[ConfirmMatch]


# ─── 预算 ───
class BudgetEntryOut(BaseModel):
    id: int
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

    class Config:
        from_attributes = True


# ─── 定额查询 ───
class QuotaEntryOut(BaseModel):
    id: int
    quota_no: str
    name: str
    unit: str
    skilled_labor_days: float
    unskilled_labor_days: float
    book: str

    class Config:
        from_attributes = True


# ─── 映射规则 ───
class MappingRuleCreate(BaseModel):
    source_name: str
    source_category: str = ""
    quota_id: int
    unit_ratio: float = 1.0
    notes: str = ""


class MappingRuleUpdate(BaseModel):
    source_name: str | None = None
    source_category: str | None = None
    quota_id: int | None = None
    unit_ratio: float | None = None
    notes: str | None = None


class MappingRuleOut(BaseModel):
    id: int
    source_name: str
    source_category: str
    quota_id: int
    quota_no: str
    quota_name: str
    unit_ratio: float
    confidence: float
    notes: str
    is_auto: bool
    created_at: datetime

    class Config:
        from_attributes = True
