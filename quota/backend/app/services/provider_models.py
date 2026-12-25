"""模型提供商 → 候选模型清单（动态来自 models.dev）。

设计：`quota/docs/superpowers/specs/2026-09-17-provider-model-list-design.md`

职责边界：本模块只回答"这个 provider 现在有哪些主力模型可选"，
不做 HTTP、不碰 DB、不认识 FastAPI。失败一律降级为空清单（spec D8）。
"""
from __future__ import annotations

import httpx
import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

logger = logging.getLogger(__name__)

# 本项目 provider id → models.dev provider key。
# ⚠️ 国内站优先：本项目的 default_base_url 全部指向国内站点
#   （api.minimaxi.com / open.bigmodel.cn / api.moonshot.cn / dashscope.aliyuncs.com）
# ⇒ 清单必须取国内站条目，否则会"列了模型但该站点没有"。
# ollama 走本地 API、custom 无候选 ⇒ 都不在此表。
PROVIDER_TO_MODELS_DEV_KEY: dict[str, str] = {
    "openai": "openai",
    "deepseek": "deepseek",
    "minimax": "minimax-cn",
    "zhipu": "zhipuai",
    "moonshot": "moonshotai-cn",
    "dashscope": "alibaba-cn",
}

# 这些站点在 models.dev 里**混装了第三方模型**（alibaba-cn 下挂着
# deepseek-v4-pro / glm-5.3 / kimi-k3）⇒ 按名字前缀收敛到本家。
NAME_PREFIX: dict[str, str] = {
    "zhipu": "glm",
    "moonshot": "kimi",
    "dashscope": "qwen",
}

MAX_MODELS = 8
WINDOW_DAYS = 365

# 厂商实时接口（GET {base_url}/models）一次可能返回几十上百条
# （含 embedding/tts/视觉等），过滤后仍偏多 ⇒ 单独设一个比 models.dev 宽的上限。
MAX_REMOTE_MODELS = 60
REMOTE_TIMEOUT = 6.0

OLLAMA_DEFAULT_BASE_URL = "http://localhost:11434/v1"
OLLAMA_FALLBACK_MODELS = ["qwen3.5", "gemma4", "gpt-oss:20b"]

# C4：非对话类别 + 视觉变体。
# `\dv` 覆盖智谱的 glm-5v-turbo / glm-4.6v；`-vl` 覆盖 qwen3-vl-*；
# `vision` 覆盖 deepseek-v4-flash-vision-exp。
# ⚠️ 只匹配"数字后跟 v"，所以 deepseek-v4-flash（v 后跟数字）不受影响。
_EXCLUDE_RE = re.compile(
    r"embed|rerank|tts|whisper|transcri|moderation|image|video|audio|realtime"
    r"|ocr|asr|speech|music|voice|dall|sora|vision|-vl|\dv",
    re.IGNORECASE,
)


@dataclass
class ProviderModels:
    """清单结果。source 让前端与测试能区分"真候选"与"降级"。"""

    models: list[str] = field(default_factory=list)
    # provider_api | models_dev | ollama_local | ollama_fallback | none
    source: str = "none"


def _fetch_models_dev() -> dict[str, Any]:
    """惰性 import：hermes 是 vendored 框架，它 import 失败不该拖垮后端启动。"""
    from app.agent.hermes.agent.models_dev import fetch_models_dev

    return fetch_models_dev()


def _normalize_release_date(raw: Any) -> str:
    """把 release_date 规范化成可比较的 'YYYY-MM-DD'。

    ⚠️ models.dev 同时存在 '2026-09-04' 与 '2026-09' 两种粒度（spec F15）。
    字典序比较是**逐字符**的：当年份或月份不同时，差异在更靠前的字符上就已分出，
    长度不参与比较（所以 '2026-09' vs '2025-09-17' 这种跨年比较本来就没问题）。
    真正会出错的是年份与月份都相同、而 cutoff 恰好是某月 01 日的时候：
    '2025-10' < '2025-10-01' 为真（短串更小）⇒ 本应保留的记录被误判为过期。
    补齐成 'YYYY-MM-01' 即消除这个边界。
    """
    text = str(raw or "").strip()
    if len(text) == 7 and text[4] == "-":
        return text + "-01"
    return text


def _is_candidate(model_id: str, entry: dict[str, Any], prefix: str | None) -> bool:
    if not entry.get("tool_call"):                                   # C1
        return False
    modalities = entry.get("modalities") or {}
    if "text" not in (modalities.get("output") or []):               # C2
        return False
    if str(entry.get("status") or "").lower() in ("deprecated", "retired"):   # C3
        return False
    if _EXCLUDE_RE.search(model_id):                                 # C4
        return False
    lowered = model_id.lower()
    if "preview" in lowered:                                         # C6
        return False
    if prefix and not lowered.startswith(prefix):                    # C5
        return False
    return True


def _pick_models(
    models: dict[str, Any], prefix: str | None, today: date,
) -> list[str]:
    """C1–C8 一把过：筛选 → 时间窗 → 倒序 → 截断。"""
    cutoff = (today - timedelta(days=WINDOW_DAYS)).isoformat()
    hits: list[tuple[str, str]] = []
    for model_id, entry in models.items():
        try:
            if not isinstance(entry, dict):
                continue
            if not _is_candidate(model_id, entry, prefix):
                continue
            released = _normalize_release_date(entry.get("release_date"))
        except Exception:
            # 单条脏数据只掉它自己，**不能连坐整份清单**。models.dev 是社区维护库
            # （spec R2），schema 漂移不是零概率事件 —— 例如 modalities 存在但不是 dict
            # 时，`"text".get(...)` 会抛 AttributeError 并被最外层兜底吞掉，
            # 结果是整份候选清单变成空（实测复现过）。
            logger.debug("skip malformed models.dev entry: %s", model_id)
            continue
        if released < cutoff:                                        # C7
            continue
        hits.append((released, model_id))
    hits.sort(reverse=True)
    return [model_id for _, model_id in hits[:MAX_MODELS]]           # C8


def _models_url(base_url: str) -> str:
    """把 OpenAI 兼容 base_url 推导成厂商的模型清单端点。

    'https://api.minimaxi.com/v1' → 'https://api.minimaxi.com/v1/models'
    用户已经把完整 /models 填进 base_url 时原样返回，避免拼出 /models/models。
    """
    base = base_url.strip().rstrip("/")
    if base.endswith("/models"):
        return base
    return base + "/models"


def _list_remote_models(base_url: str, api_key: str = "") -> ProviderModels:
    """直接问厂商自己的 `GET /models` —— 实时反映该账号/站点当前可用的模型。

    失败（无网络、401、非 OpenAI 兼容响应）一律返回空清单，
    由调用方决定是否回退到 models.dev。
    """
    if not base_url:
        return ProviderModels()
    url = _models_url(base_url)
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        resp = httpx.get(url, headers=headers, timeout=REMOTE_TIMEOUT)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as e:      # noqa: BLE001 — 实时接口不可达是常态，交给下一级回退
        logger.warning("provider models endpoint unavailable (%s): %s", url, e)
        return ProviderModels()

    # OpenAI 兼容形态是 {"object":"list","data":[{"id":"..."}]}；
    # 少数厂商直接返回列表或 {"models": [...]}，一并兼容。
    raw = None
    if isinstance(payload, dict):
        raw = payload.get("data")
        if raw is None:
            raw = payload.get("models")
    elif isinstance(payload, list):
        raw = payload
    if not isinstance(raw, list):
        return ProviderModels()

    ids: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, dict):
            mid = item.get("id") or item.get("name")
        else:
            mid = item
        if not isinstance(mid, str):
            continue
        mid = mid.strip()
        if not mid or mid in seen:
            continue
        if _EXCLUDE_RE.search(mid):        # 同 C4：滤掉 embedding/tts/视觉等非对话模型
            continue
        seen.add(mid)
        ids.append(mid)
    if not ids:
        return ProviderModels()

    # 厂商返回顺序不保证（有的按创建时间正序），统一把新版本/正式版排前面：
    # 名称倒序近似版本号倒序（M3.1 > M3 > M2.7），preview 垫底。
    stable = sorted(
        [m for m in ids if "preview" not in m.lower()], key=str.lower, reverse=True,
    )
    preview = sorted(
        [m for m in ids if "preview" in m.lower()], key=str.lower, reverse=True,
    )
    return ProviderModels((stable + preview)[:MAX_REMOTE_MODELS], "provider_api")


def list_provider_models(
    provider_id: str, base_url: str = "", today: date | None = None,
    api_key: str = "",
) -> ProviderModels:
    """取该 provider 的候选模型清单。

    优先级：
    1. 传了 base_url + api_key（或 ollama）→ 直接问厂商 `GET /models`（实时）
    2. 否则（或实时失败）→ models.dev 社区库（按主力口径筛：最近 1 年 + 上限 8）

    任何失败都降级为空清单（spec D8）：候选是"锦上添花"，
    拿不到不该让用户看到报错，更不该阻塞保存。

    Args:
        provider_id: 本项目 provider id（openai / deepseek / ... / custom）
        base_url: 厂商 OpenAI 兼容地址；ollama 下也用于推导 /api/tags
        today: 注入用（测试固定时间），空则取当天
        api_key: 用户本次输入或后端回退出的已存 key；为空则不请求厂商接口
    """
    if provider_id == "ollama":
        return _list_ollama_local_models(base_url)

    if base_url and api_key:
        live = _list_remote_models(base_url, api_key)
        if live.models:
            return live

    mdev_key = PROVIDER_TO_MODELS_DEV_KEY.get(provider_id)
    if not mdev_key:
        return ProviderModels([], "none")

    try:
        payload = _fetch_models_dev()
        provider_data = payload.get(mdev_key) or {}
        models = provider_data.get("models")
        if not isinstance(models, dict):
            logger.warning("models.dev payload for %s is malformed", mdev_key)
            return ProviderModels([], "none")
        hits = _pick_models(models, NAME_PREFIX.get(provider_id), today or date.today())
        return ProviderModels(hits, "models_dev" if hits else "none")
    except Exception as e:      # noqa: BLE001 — 降级是设计要求，不是兜底偷懒
        logger.warning("list_provider_models(%s) failed: %s", provider_id, e)
        return ProviderModels([], "none")


def _ollama_tags_url(base_url: str) -> str:
    """把 OpenAI 兼容 base_url 推导成 Ollama 原生端点。

    'http://localhost:11434/v1' → 'http://localhost:11434/api/tags'
    """
    base = (base_url or OLLAMA_DEFAULT_BASE_URL).rstrip("/")
    if base.endswith("/v1"):
        base = base[: -len("/v1")]
    return base + "/api/tags"


def _list_ollama_local_models(base_url: str = "") -> ProviderModels:
    """列**用户本机已装**的模型。

    models.dev 只有 `ollama-cloud`（云端），与本地库不是一回事（spec D6），
    所以本地这条路必须直接问 Ollama 自己。
    """
    url = _ollama_tags_url(base_url)
    try:
        resp = httpx.get(url, timeout=3.0)
        resp.raise_for_status()
        raw = (resp.json() or {}).get("models") or []
        names = [
            str(item.get("name"))
            for item in raw
            if isinstance(item, dict) and item.get("name")
        ]
        if names:
            # 本地路径**不套用 MAX_MODELS**：C8 的"上限 8"是为 models.dev 的"当前主力"
            # 启发式定义的，而这里要回答的是"我本地装了什么"（D6）—— 截断会丢信息。
            return ProviderModels(names, "ollama_local")
    except Exception as e:      # noqa: BLE001 — 本机没装/没跑 Ollama 是常态
        logger.info("ollama local tags unavailable (%s): %s", url, e)
    return ProviderModels(list(OLLAMA_FALLBACK_MODELS), "ollama_fallback")
