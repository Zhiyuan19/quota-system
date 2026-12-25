"""
Settings API — 用户级 LLM 配置管理

端点：
- GET  /api/settings/llm/providers        返回所有内置 provider 元信息（无需登录）
- GET  /api/settings/llm/providers/{id}/models  返回该 provider 的候选模型清单
                                          （无需登录；按需从 models.dev 拉取，失败降级为空列表）
- GET  /api/settings/llm/active          返回当前用户激活的 LLM 配置（masked key）
- PUT  /api/settings/llm/active          创建或更新配置；切换 is_active=true
- POST /api/settings/llm/test            用提交的 key 测试连通性
- GET  /api/settings/llm/history         返回该用户所有历史配置
"""
import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from openai import AsyncOpenAI

from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.services.encryption import encrypt_api_key, decrypt_api_key
from app.agent.models import UserLLMConfig
from app.agent.llm_config_schemas import (
    LLMProviderInfo, LLMConfigOut, LLMConfigUpdate, LLMTestRequest, LLMTestResponse,
    ProviderModelsOut, ProviderModelsRequest,
)
from app.agent.models import _utcnow
from app.services.provider_models import list_provider_models

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/llm", tags=["Settings · LLM 配置"])


# ─────────────────────────────────────────────
# 内置 provider 列表（与 hermes 通用 OpenAI-兼容协议）
#
# ⚠️ default_model / description 是**静态**的，最后核实日期 2026-09-17。
# 候选清单（供前端「模型」下拉）走动态的 GET /providers/{id}/models，
# 不在这个列表里维护 —— 这里只放"摘要 + 一个短标签"。
# ⚠️ description 的括号内容会被前端 providerMeta 渲染成**单个 chip**，而 chip 是
# nowrap 且无省略号 ⇒ 只能放短名单（≤32 字符），放长清单会撑破右栏并触发横向滚动
# （e2e 的 test_cards_opaque_no_glass_no_h_scroll_and_stacks 会因此变红）。
# ─────────────────────────────────────────────
LLM_PROVIDERS = [
    {"id": "openai", "name": "OpenAI",
     "default_base_url": "https://api.openai.com/v1",
     "default_model": "gpt-6-astra",
     "description": "OpenAI 官方（GPT-6 Astra / 5.6 系列 / 5.5）"},
    {"id": "deepseek", "name": "DeepSeek",
     "default_base_url": "https://api.deepseek.com/v1",
     "default_model": "deepseek-flash",
     "description": "深度求索 DeepSeek V4（Flash / V4 Pro）"},
    {"id": "minimax", "name": "MiniMax",
     "default_base_url": "https://api.minimaxi.com/v1",
     "default_model": "MiniMax-M3",
     "description": "MiniMax M3（1M 上下文 / M2.7 可选）"},
    {"id": "zhipu", "name": "智谱 BigModel",
     "default_base_url": "https://open.bigmodel.cn/api/paas/v4",
     "default_model": "glm-5.3",
     "description": "智谱 GLM-5.3（1M 上下文 / Flash 版可选）"},
    {"id": "moonshot", "name": "月之暗面 Kimi",
     "default_base_url": "https://api.moonshot.cn/v1",
     "default_model": "kimi-k3",
     "description": "月之暗面 Kimi K3（1M 上下文 / K2.7 Code 可选）"},
    {"id": "dashscope", "name": "阿里云 DashScope (Qwen)",
     "default_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
     "default_model": "qwen3.8-flash",
     "description": "阿里云百炼 通义千问（Qwen3.8 Max·Flash）"},
    {"id": "ollama", "name": "Ollama (本地)",
     "default_base_url": "http://localhost:11434/v1",
     "default_model": "qwen3.5",
     "description": "本地 Ollama（Qwen3.5 / Gemma 4）"},
    {"id": "custom", "name": "自定义 (OpenAI 兼容)",
     "default_base_url": "",
     "default_model": "",
     "description": "任意 OpenAI 兼容协议端点"},
]

_PROVIDERS_BY_ID = {p["id"]: p for p in LLM_PROVIDERS}


def _mask_key(plain: str) -> str:
    """把 API key 显示成 'sk-***Xpt3XK86u2fk5Zvw' 这种 mask"""
    if not plain:
        return ""
    if len(plain) <= 8:
        return "***"
    return plain[:6] + "***" + plain[-6:]


@router.get("/providers", response_model=list[LLMProviderInfo])
async def list_providers():
    """返回所有内置 provider 元信息（不需要登录）"""
    return [
        LLMProviderInfo(
            id=p["id"], name=p["name"],
            default_base_url=p["default_base_url"],
            default_model=p["default_model"],
            description=p.get("description", ""),
        )
        for p in LLM_PROVIDERS
    ]


@router.get("/providers/{provider_id}/models", response_model=ProviderModelsOut)
async def get_provider_models(provider_id: str) -> ProviderModelsOut:
    """按需返回该 provider 的候选模型清单。

    无需登录：与 GET /providers 一样是静态元信息，不含用户数据。
    """
    if provider_id not in _PROVIDERS_BY_ID:
        raise HTTPException(404, f"未知的 provider: {provider_id}")
    # ⚠️ fetch_models_dev() 内部是同步 requests，新进程首次约 2s（spec F10/F13）
    # ⇒ 必须挪出事件循环，否则这 2s 会把整个后端的所有请求一起卡住。
    result = await asyncio.to_thread(list_provider_models, provider_id)
    return ProviderModelsOut(models=result.models, source=result.source)


@router.post("/providers/{provider_id}/models", response_model=ProviderModelsOut)
async def fetch_provider_models(
    provider_id: str,
    req: ProviderModelsRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProviderModelsOut:
    """实时拉取候选模型：优先问厂商 `GET {base_url}/models`，失败回退 models.dev。

    需要登录：api_key 为空串时回退到该用户该 provider 的**已存 key**
    （与 POST /test 同语义 —— 前端不改 Key 时只能传空串），因此这里不能匿名。
    """
    if provider_id not in _PROVIDERS_BY_ID:
        raise HTTPException(404, f"未知的 provider: {provider_id}")

    base_url = (req.base_url or _PROVIDERS_BY_ID[provider_id]["default_base_url"]).strip()
    api_key = req.api_key
    if not api_key and provider_id != "ollama":
        row = (await db.execute(
            select(UserLLMConfig).where(
                UserLLMConfig.user_id == user.id,
                UserLLMConfig.provider == provider_id,
            )
        )).scalar_one_or_none()
        if row and row.api_key_encrypted:
            api_key = decrypt_api_key(row.api_key_encrypted)

    result = await asyncio.to_thread(
        list_provider_models, provider_id, base_url=base_url, api_key=api_key,
    )
    return ProviderModelsOut(models=result.models, source=result.source)


@router.get("/active", response_model=LLMConfigOut)
async def get_active_config(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取当前用户激活的 LLM 配置（api_key 不返回明文）"""
    row = (await db.execute(
        select(UserLLMConfig).where(
            UserLLMConfig.user_id == user.id,
            UserLLMConfig.is_active == True,
        )
    )).scalar_one_or_none()

    if not row:
        return LLMConfigOut()

    plain_key = decrypt_api_key(row.api_key_encrypted or "")
    return LLMConfigOut(
        id=row.id,
        provider=row.provider or "",
        api_key_masked=_mask_key(plain_key),
        api_key_set=bool(row.api_key_encrypted),
        base_url=row.base_url or "",
        model=row.model or "",
        is_active=row.is_active,
        updated_at=row.updated_at.isoformat() if row.updated_at else None,
    )


@router.get("/history", response_model=list[LLMConfigOut])
async def list_history(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """返回该用户所有历史配置（不含明文 key）"""
    rows = (await db.execute(
        select(UserLLMConfig)
        .where(UserLLMConfig.user_id == user.id)
        .order_by(UserLLMConfig.updated_at.desc())
    )).scalars().all()

    return [
        LLMConfigOut(
            id=r.id,
            provider=r.provider or "",
            api_key_masked="***" if r.api_key_encrypted else "",
            api_key_set=bool(r.api_key_encrypted),
            base_url=r.base_url or "",
            model=r.model or "",
            is_active=r.is_active,
            updated_at=r.updated_at.isoformat() if r.updated_at else None,
        )
        for r in rows
    ]


@router.put("/active", response_model=LLMConfigOut)
async def set_active_config(
    req: LLMConfigUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    创建或更新当前用户的激活配置：
    - 把所有该用户的 is_active 全置 false
    - 找到同 provider 的旧记录 → 复用 + 更新字段
    - 否则新建一条
    - api_key 为空字符串 → 保留旧值（让用户只切 provider/model 不重输）
    """
    if req.provider not in _PROVIDERS_BY_ID:
        raise HTTPException(400, f"不支持的 provider: {req.provider}")

    # 1) 把所有该用户的 is_active 全置 false（保证一个 user 最多一个 active）
    existing_active = (await db.execute(
        select(UserLLMConfig).where(
            UserLLMConfig.user_id == user.id,
            UserLLMConfig.is_active == True,
        )
    )).scalars().all()
    for r in existing_active:
        r.is_active = False
    flag_modified_batch = []

    # 2) 找同 provider 旧记录
    existing_same = (await db.execute(
        select(UserLLMConfig).where(
            UserLLMConfig.user_id == user.id,
            UserLLMConfig.provider == req.provider,
        )
    )).scalar_one_or_none()

    if existing_same:
        row = existing_same
        # 保留旧 key 当用户没填
        if req.api_key:
            row.api_key_encrypted = encrypt_api_key(req.api_key)
        row.base_url = req.base_url or _PROVIDERS_BY_ID[req.provider]["default_base_url"]
        row.model = req.model or _PROVIDERS_BY_ID[req.provider]["default_model"]
        row.is_active = True
        row.updated_at = _utcnow()
    else:
        # 新建 — 必须有 api_key（除非是 ollama 之类）
        api_key_plain = req.api_key
        if not api_key_plain and req.provider != "ollama":
            raise HTTPException(400, "请填写 API Key")
        # 先把 user.id 取出来：下面一旦撞唯一约束，`db.rollback()` 会 expire 本 session
        # 内**所有**对象（含 user），重试分支里再访问 user.id 会触发同步 lazy load，
        # 在 async 上下文里直接抛 MissingGreenlet。
        _uid = user.id
        row = UserLLMConfig(
            user_id=_uid,
            provider=req.provider,
            api_key_encrypted=encrypt_api_key(api_key_plain) if api_key_plain else "",
            base_url=req.base_url or _PROVIDERS_BY_ID[req.provider]["default_base_url"],
            model=req.model or _PROVIDERS_BY_ID[req.provider]["default_model"],
            is_active=True,
            updated_at=_utcnow(),
        )
        db.add(row)
        try:
            await db.commit()
        except IntegrityError:
            # 并发：另一个请求刚插入了同 (user_id, provider)，唯一约束拒绝了本条。
            # 回滚后改走"更新已存在那条"。
            # ⚠️ 上面那次 commit 把"把其它 active 置 false"也一起回滚了，这里要重做。
            await db.rollback()
            row = (await db.execute(
                select(UserLLMConfig).where(
                    UserLLMConfig.user_id == _uid,
                    UserLLMConfig.provider == req.provider,
                )
            )).scalar_one_or_none()
            if row is None:
                # 不是"同 provider 并发"造成的（例如撞的是 active 部分唯一索引），原样抛出
                raise
            for other in (await db.execute(
                select(UserLLMConfig).where(
                    UserLLMConfig.user_id == _uid,
                    UserLLMConfig.is_active == True,      # noqa: E712
                    UserLLMConfig.id != row.id,
                )
            )).scalars().all():
                other.is_active = False
            # ⚠️ 必须在这里 flush，不能省、也不能挪到"激活 row"之后：
            # SQLAlchemy 的 flush 把持久对象按**主键升序**发送，所以上面的"置 0"与下面的
            # "激活 row"若落在同一次 flush，谁先落库由 id 决定（不是这里的赋值顺序）
            # —— 可能先激活、后置非 active，直接撞 uq_user_llm_configs_active。
            await db.flush()
            if req.api_key:
                row.api_key_encrypted = encrypt_api_key(req.api_key)
            row.base_url = req.base_url or _PROVIDERS_BY_ID[req.provider]["default_base_url"]
            row.model = req.model or _PROVIDERS_BY_ID[req.provider]["default_model"]
            row.is_active = True
            row.updated_at = _utcnow()
            await db.commit()

    await db.commit()
    await db.refresh(row)

    plain_key = decrypt_api_key(row.api_key_encrypted or "")
    return LLMConfigOut(
        id=row.id,
        provider=row.provider,
        api_key_masked=_mask_key(plain_key),
        api_key_set=bool(row.api_key_encrypted),
        base_url=row.base_url or "",
        model=row.model or "",
        is_active=True,
        updated_at=row.updated_at.isoformat() if row.updated_at else None,
    )


@router.post("/test", response_model=LLMTestResponse)
async def test_config(
    req: LLMTestRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    测试连通性：用提交的 provider/api_key/base_url/model 跑一次最小调用
    成功 → ok=True；任何异常 → ok=False + 错误信息
    """
    base_url = req.base_url or (
        _PROVIDERS_BY_ID.get(req.provider, {}).get("default_base_url", "")
    )
    model = req.model or (
        _PROVIDERS_BY_ID.get(req.provider, {}).get("default_model", "gpt-6-astra")
    )
    # 前端在"用户没改 Key"时只能传空串（掩码不可逆，见 _mask_key）⇒ 回退取该用户
    # **该 provider** 的已存 key。与 PUT /active 的"空 = 保留旧值"语义保持一致。
    # 注意：必须按 req.provider 取，不能取"当前 active 配置" —— 用户可能已经在表单里
    # 切到了另一个 provider（尚未保存），拿旧 provider 的 key 去测新 provider 是错的。
    api_key = req.api_key
    if not api_key and req.provider != "ollama":
        row = (await db.execute(
            select(UserLLMConfig).where(
                UserLLMConfig.user_id == user.id,
                UserLLMConfig.provider == req.provider,
            )
        )).scalar_one_or_none()
        if row and row.api_key_encrypted:
            api_key = decrypt_api_key(row.api_key_encrypted)

    if not api_key and req.provider != "ollama":
        return LLMTestResponse(ok=False, message="缺少 API Key")
    if not base_url:
        return LLMTestResponse(ok=False, message="缺少 base_url")

    try:
        client = AsyncOpenAI(api_key=api_key or "ollama", base_url=base_url)
        # 用最少 token 的调用验证连通性（限制 5s 超时）
        resp = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=5,
            timeout=10,
        )
        # 不打印响应内容，避免泄漏；只验证形状
        _ = resp.choices[0].message.content if resp.choices else None
        return LLMTestResponse(ok=True, message="连接成功")
    except Exception as e:
        logger.warning("LLM test failed: %s", e)
        return LLMTestResponse(ok=False, message=f"{type(e).__name__}: {e}")


# 一些编辑工具会被 flag_modified 单独使用，这里确保 import 不被清理
_ = flag_modified