# -*- coding: utf-8 -*-
"""API 请求/响应模型。"""
from typing import Any, Optional

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    site: Optional[str] = None
    description: Optional[str] = None


class ProjectOut(BaseModel):
    id: str
    name: str
    site: Optional[str] = None
    description: Optional[str] = None
    created_at: str
    updated_at: str
    file_count: int = 0
    fact_count: int = 0


class FileOut(BaseModel):
    id: str
    project_id: str
    filename: str
    ext: str
    size: int
    kind: str
    status: str
    error: Optional[str] = None
    created_at: str
    parsed_at: Optional[str] = None
    parse_meta: Optional[dict[str, Any]] = None
    fact_count: int = 0
    document_count: int = 0


class DocumentOut(BaseModel):
    id: int
    file_id: str
    locator: str
    block_type: str
    text: str
    meta: Optional[dict[str, Any]] = None


class FactOut(BaseModel):
    id: int
    project_id: str
    file_id: str
    category: str
    name: str
    value: str
    evidence: str
    confidence: float
    status: str
    created_at: str


class ParseOut(BaseModel):
    file_id: str
    status: str
    kind: str
    block_count: int = 0
    fact_count: int = 0
    meta: dict[str, Any] = {}
    error: Optional[str] = None


class ProjectFactsSummary(BaseModel):
    project_id: str
    total_facts: int
    by_category: dict[str, int]
    by_file: dict[str, int]


class ChangeSetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    ops: list[dict[str, Any]] = []
    include_baseline: bool = True
    base_file_id: Optional[str] = None
    notes: Optional[str] = None


class FactStatusUpdate(BaseModel):
    status: str = Field(pattern="^(extracted|confirmed|rejected)$")


class CellEditIn(BaseModel):
    sheet: str = Field(min_length=1, max_length=60)
    coord: str = Field(min_length=2, max_length=12)
    value: Any = None
    formula: Optional[str] = None
    clear: bool = False
    allow_formula: bool = False
    note: Optional[str] = Field(default=None, max_length=200)
    editor: Optional[str] = Field(default="user", max_length=60)


class CellEditBatchIn(BaseModel):
    edits: list[CellEditIn] = []
    editor: Optional[str] = Field(default="user", max_length=60)
    note: Optional[str] = Field(default=None, max_length=200)



class AssistantPlanIn(BaseModel):
    instruction: str = Field(min_length=2, max_length=4000)
    base_file_id: Optional[str] = None
    include_baseline: bool = True
    model: Optional[str] = Field(default=None, max_length=80)


class AssistantRunIn(AssistantPlanIn):
    name: Optional[str] = Field(default=None, max_length=120)
    auto_apply: bool = True
    ops: Optional[list[dict[str, Any]]] = None  # 传入用户在预览里确认过的 ops，避免重复调用模型



class ChatMessageIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: Optional[str] = None
    referenced_file_ids: list[str] = []
    base_file_id: Optional[str] = None
    model: Optional[str] = Field(default=None, max_length=80)
