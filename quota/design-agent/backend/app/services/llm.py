# -*- coding: utf-8 -*-
"""P6 统一 LLM 客户端（OpenAI 兼容）。

配置来源优先级：进程环境变量 > design-agent/.env > quota/.env（复用 quota 的 API Key 与 Base URL）。
模型默认使用最新可用的 MiniMax-M4（可用 DESIGN_AGENT_LLM_MODEL / design-agent/.env 的 LLM_MODEL 覆盖）。
"""
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from ..config import DESIGN_AGENT_DIR

DEFAULT_MODEL = "MiniMax-M4"
DEFAULT_BASE_URL = "https://api.minimaxi.com/v1"
QUOTA_ENV = DESIGN_AGENT_DIR.parent / ".env"
DESIGN_AGENT_ENV = DESIGN_AGENT_DIR / ".env"


def _parse_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        if not path.is_file():
            return out
    except Exception:
        return out
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
            v = v[1:-1]
        if k:
            out[k] = v
    return out


def resolved_env() -> dict[str, str]:
    """合并后的环境映射：进程环境 ← quota/.env（复用 key/base）← design-agent/.env。
    注意：shell 里可能被注入占位的 OPENAI_BASE_URL/OPENAI_API_KEY（如 localhost 代理），
    项目 .env 必须覆盖它们；只有显式 DESIGN_AGENT_* 变量才以进程环境为准。"""
    merged: dict[str, str] = {k: v for k, v in os.environ.items() if v}
    merged.update(_parse_env_file(QUOTA_ENV))
    merged.update(_parse_env_file(DESIGN_AGENT_ENV))
    for k, v in os.environ.items():
        if v and k.startswith("DESIGN_AGENT_"):
            merged[k] = v
    return merged


def llm_config() -> dict[str, Any]:
    env = resolved_env()
    api_key = env.get("DESIGN_AGENT_LLM_API_KEY") or env.get("OPENAI_API_KEY") or env.get("VISION_API_KEY") or ""
    base_url = (env.get("DESIGN_AGENT_LLM_BASE_URL") or env.get("OPENAI_BASE_URL")
                or env.get("VISION_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    # 模型：design-agent 侧优先，quota/.env 里的旧 LLM_MODEL 不作为默认值（用户要求用最新模型）
    model = (env.get("DESIGN_AGENT_LLM_MODEL")
             or _parse_env_file(DESIGN_AGENT_ENV).get("LLM_MODEL")
             or DEFAULT_MODEL)
    vision_model = env.get("DESIGN_AGENT_VISION_MODEL") or env.get("VISION_MODEL") or model
    try:
        timeout = float(env.get("DESIGN_AGENT_LLM_TIMEOUT") or 180)
    except Exception:
        timeout = 180.0
    return {
        "api_key": api_key, "base_url": base_url, "model": model,
        "vision_model": vision_model, "timeout": timeout,
    }


def llm_info() -> dict[str, Any]:
    cfg = llm_config()
    key = cfg["api_key"]
    host = re.sub(r"^https?://", "", cfg["base_url"]).split("/")[0]
    return {
        "available": bool(key and cfg["base_url"] and cfg["model"]),
        "model": cfg["model"],
        "vision_model": cfg["vision_model"],
        "base_url_host": host,
        "api_key_hint": (key[:6] + "…" + key[-4:]) if len(key) > 12 else ("已配置" if key else "未配置"),
        "config_sources": [str(p) for p in (DESIGN_AGENT_ENV, QUOTA_ENV) if p.is_file()],
    }


def strip_think(text: Any) -> str:
    s = str(text or "")
    s = re.sub(r"<think(?:ing)?>.*?</think(?:ing)?>", "", s, flags=re.S | re.I)
    s = re.sub(r"<think(?:ing)?>.*$", "", s, flags=re.S | re.I)
    return s.strip()


def extract_json_object(text: Any) -> Optional[dict]:
    """从模型输出里提取第一个完整 JSON 对象（容忍 ```json 代码块与前后说明文字）。"""
    s = strip_think(text)
    if not s:
        return None
    fenced = re.search(r"```(?:json)?\s*(.*?)```", s, flags=re.S | re.I)
    candidates = [fenced.group(1).strip()] if fenced else []
    candidates.append(s.strip())
    for c in candidates:
        try:
            v = json.loads(c)
            if isinstance(v, dict):
                return v
        except Exception:
            pass
    # 括号配平扫描
    for i, ch in enumerate(s):
        if ch != "{":
            continue
        depth, in_str, esc = 0, False, False
        for j in range(i, len(s)):
            cj = s[j]
            if in_str:
                if esc:
                    esc = False
                elif cj == "\\":
                    esc = True
                elif cj == '"':
                    in_str = False
                continue
            if cj == '"':
                in_str = True
            elif cj == "{":
                depth += 1
            elif cj == "}":
                depth -= 1
                if depth == 0:
                    try:
                        v = json.loads(s[i:j + 1])
                        if isinstance(v, dict):
                            return v
                    except Exception:
                        break
        break
    return None


def chat(messages: list[dict], model: Optional[str] = None, temperature: float = 0.2,
         max_tokens: int = 6000, timeout: Optional[float] = None,
         reasoning_effort: Optional[str] = None) -> dict[str, Any]:
    """OpenAI 兼容 chat/completions。返回 {ok, content, reasoning, usage, elapsed, model, error}。
    MiniMax-M4 等推理模型默认会花大量 token 思考；默认用 reasoning_effort=low 控制时延
    （可用 DESIGN_AGENT_LLM_REASONING_EFFORT 调为 medium/high）。"""
    cfg = llm_config()
    if not cfg["api_key"]:
        return {"ok": False, "error": "未配置 LLM API Key（OPENAI_API_KEY / DESIGN_AGENT_LLM_API_KEY）",
                "content": "", "reasoning": "", "model": model or cfg["model"]}
    use_model = model or cfg["model"]
    payload = {
        "model": use_model, "messages": messages, "temperature": temperature,
        "max_tokens": max_tokens,
    }
    effort = reasoning_effort or resolved_env().get("DESIGN_AGENT_LLM_REASONING_EFFORT") or "low"
    if effort and effort not in ("0", "off", "none"):
        payload["reasoning_effort"] = effort
    url = cfg["base_url"] + "/chat/completions"
    headers = {"Authorization": f"Bearer {cfg['api_key']}", "Content-Type": "application/json"}
    t0 = time.time()
    try:
        resp = httpx.post(url, headers=headers, json=payload,
                          timeout=timeout or cfg["timeout"])
        resp.raise_for_status()
        data = resp.json()
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        content = msg.get("content")
        if isinstance(content, list):
            content = "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in content)
        return {
            "ok": True, "content": content or "", "reasoning": msg.get("reasoning_content") or "",
            "usage": data.get("usage") or {}, "elapsed": round(time.time() - t0, 2),
            "model": use_model, "finish_reason": (data.get("choices") or [{}])[0].get("finish_reason"),
        }
    except Exception as e:
        body = ""
        try:
            body = resp.text[:400]  # type: ignore[possibly-undefined]
        except Exception:
            pass
        return {"ok": False, "error": f"{e} {body}".strip()[:500], "content": "", "reasoning": "",
                "elapsed": round(time.time() - t0, 2), "model": use_model}


def chat_json(system: str, user: str, model: Optional[str] = None, temperature: float = 0.15,
              max_tokens: int = 8000, reasoning_effort: Optional[str] = None) -> dict[str, Any]:
    """要求模型输出 JSON 对象；解析失败时返回 error 字段与原文供上层重试。"""
    res = chat(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        model=model, temperature=temperature, max_tokens=max_tokens, reasoning_effort=reasoning_effort,
    )
    if not res.get("ok"):
        return res
    parsed = extract_json_object(res.get("content"))
    if parsed is None:
        # 某些服务把正文放在 reasoning 里或截断，再尝试一次提取
        parsed = extract_json_object(res.get("reasoning"))
    res["parsed"] = parsed
    if parsed is None:
        res["parse_error"] = "模型输出不是合法 JSON： " + str(res.get("content") or "")[:200]
    return res


def vision_chat(image_data_url: str, prompt: str, model: Optional[str] = None,
                max_tokens: int = 4000, temperature: float = 0.1) -> dict[str, Any]:
    cfg = llm_config()
    use_model = model or cfg["vision_model"] or cfg["model"]
    msgs = [{"role": "user", "content": [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": image_data_url}},
    ]}]
    # 视觉模型常把 token 花在思考上，给足预算；content 为空时退回 reasoning
    res = chat(msgs, model=use_model, temperature=temperature, max_tokens=max_tokens)
    if res.get("ok") and not (res.get("content") or "").strip():
        res["content"] = res.get("reasoning") or ""
    return res
