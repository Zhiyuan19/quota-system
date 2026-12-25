"""LLM 配置相关 Pydantic schemas"""
from typing import Optional
from pydantic import BaseModel


class LLMProviderInfo(BaseModel):
    """Provider 元信息（不需要登录就能返回）"""
    id: str
    name: str
    default_base_url: str
    default_model: str
    description: str = ""


class ProviderModelsOut(BaseModel):
    """某 provider 的候选模型清单（优先厂商实时接口，回退 models.dev）"""
    models: list[str] = []
    source: str = ""   # provider_api | models_dev | ollama_local | ollama_fallback | none


class ProviderModelsRequest(BaseModel):
    """拉取候选模型时带上当前表单的 base_url / 临时 key（可空）"""
    base_url: str = ""
    api_key: str = ""


class LLMConfigOut(BaseModel):
    """返回用户当前激活的 LLM 配置（api_key 是 mask，不返回明文）"""
    id: Optional[int] = None
    provider: str = ""
    api_key_masked: str = ""           # 例如 "sk-cp-***Xpt3XK86u2fk5Zvw"
    api_key_set: bool = False          # 后端有没有加密存储过 key（mask 不暴露真实值）
    base_url: str = ""
    model: str = ""
    is_active: bool = False
    updated_at: Optional[str] = None   # ISO 字符串


class LLMConfigUpdate(BaseModel):
    """前端提交的修改"""
    provider: str
    api_key: str = ""                  # 明文（仅在需要修改时提交）
    base_url: str = ""
    model: str = ""
    # api_key 如果为空字符串 → 表示保留原值（让用户只切 provider/model 不重输 key）


class LLMTestRequest(BaseModel):
    """测试连通性"""
    provider: str = ""
    api_key: str = ""
    base_url: str = ""
    model: str = ""


class LLMTestResponse(BaseModel):
    """测试结果"""
    ok: bool
    message: str