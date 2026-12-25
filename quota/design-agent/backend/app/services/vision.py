# -*- coding: utf-8 -*-
"""P3 视觉抽取与交叉校验：可选 OpenAI 兼容 VLM 识图 + 与矢量拓扑交叉比对。"""
import base64
import json
import mimetypes
import os
import re
from pathlib import Path

import httpx


def _norm(s: str) -> str:
    s = str(s or "").lower()
    s = re.sub(r"[\s\-_/\\()（）【】\[\]：:，,。.;；'\"“”]+", "", s)
    return s


def _match_name(a: str, b: str) -> bool:
    x, y = _norm(a), _norm(b)
    if not x or not y:
        return False
    return x == y or x in y or y in x


def cross_validate(vector_topology: dict, vision_result: dict) -> dict:
    """把 VLM 抽出的节点/连线与矢量解析结果交叉比对，标出冲突与一致率。"""
    v_nodes = [n.get("text", "") if isinstance(n, dict) else str(n) for n in (vector_topology.get("nodes") or [])]
    v_edges = [(e.get("src", ""), e.get("dst", ""), e.get("label", "")) for e in (vector_topology.get("edges") or [])]
    m_nodes = [((n.get("text") or n.get("name") or n.get("label") or "") if isinstance(n, dict) else str(n))
               for n in (vision_result.get("nodes") or [])]
    m_edges = []
    for e in (vision_result.get("edges") or []):
        if isinstance(e, dict):
            m_edges.append((e.get("src") or e.get("from") or "", e.get("dst") or e.get("to") or "", e.get("label") or ""))
    # 节点匹配
    matched_v_nodes, unmatched_v_nodes = [], []
    used_m = set()
    for vn in v_nodes:
        hit = None
        for i, mn in enumerate(m_nodes):
            if i in used_m:
                continue
            if _match_name(vn, mn):
                hit = i
                break
        if hit is None:
            unmatched_v_nodes.append(vn)
        else:
            used_m.add(hit)
            matched_v_nodes.append(vn)
    unmatched_m_nodes = [mn for i, mn in enumerate(m_nodes) if i not in used_m]

    # 边匹配（方向不敏感）
    def edge_match(a, b):
        sa, da, _ = a
        sb, db, _ = b
        return (_match_name(sa, sb) and _match_name(da, db)) or (_match_name(sa, db) and _match_name(da, sb))

    matched_v_edges, unmatched_v_edges = [], []
    used_me = set()
    for ve in v_edges:
        hit = None
        for i, me in enumerate(m_edges):
            if i in used_me:
                continue
            if edge_match(ve, me):
                hit = i
                break
        if hit is None:
            unmatched_v_edges.append({"src": ve[0], "dst": ve[1], "label": ve[2]})
        else:
            used_me.add(hit)
            matched_v_edges.append({"src": ve[0], "dst": ve[1], "label": ve[2]})
    unmatched_m_edges = [{"src": m_edges[i][0], "dst": m_edges[i][1], "label": m_edges[i][2]}
                         for i in range(len(m_edges)) if i not in used_me]

    conflicts = []
    for n in unmatched_v_nodes[:50]:
        conflicts.append({"type": "node", "source": "vector_only", "value": n})
    for n in unmatched_m_nodes[:50]:
        conflicts.append({"type": "node", "source": "vision_only", "value": n})
    for e in unmatched_v_edges[:50]:
        conflicts.append({"type": "edge", "source": "vector_only", "value": e})
    for e in unmatched_m_edges[:50]:
        conflicts.append({"type": "edge", "source": "vision_only", "value": e})

    n_total = len(v_nodes) + len(m_nodes)
    e_total = len(v_edges) + len(m_edges)
    node_agree = (2 * len(matched_v_nodes) / n_total) if n_total else 1.0
    edge_agree = (2 * len(matched_v_edges) / e_total) if e_total else 1.0
    agree = round((node_agree + edge_agree) / 2, 3)
    status = "ok" if not conflicts else "conflict"
    return {
        "status": status,
        "agreement_rate": agree,
        "node_agreement": round(node_agree, 3),
        "edge_agreement": round(edge_agree, 3),
        "matched_nodes": len(matched_v_nodes),
        "matched_edges": len(matched_v_edges),
        "conflicts": conflicts,
        "conflict_count": len(conflicts),
        "vector_only": {"nodes": unmatched_v_nodes[:50], "edges": unmatched_v_edges[:50]},
        "vision_only": {"nodes": unmatched_m_nodes[:50], "edges": unmatched_m_edges[:50]},
    }


VISION_PROMPT = """你是通信设计图纸识别助手。请识别图中的组网拓扑与文字标注，只输出 JSON，不要解释：
{"summary":"用 1-3 句中文描述图中画了什么（机房/机柜/设备/组网关系）",
 "nodes":[{"name":"设备名","type":"交换机/服务器/防火墙/..."}],
 "edges":[{"src":"设备A","dst":"设备B","label":"如 10GE/40GE/上联/堆叠"}]}
要求：设备名、机柜号、文字标注保持图中原文（可合并换行）；只输出图中明确画出的连线，不要猜测；没有把握的连线不要输出。"""


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                return {}
    return {}


def vision_extract_topology(image_path: Path, prompt: str | None = None,
                            image_bytes: bytes | None = None, mime: str | None = None,
                            max_tokens: int = 4000) -> dict:
    """调用 OpenAI 兼容视觉模型识别拓扑；未配置时返回 not_configured。
    复用 P6 统一 LLM 配置（quota/.env 的 key/base，模型默认 MiniMax-M4）。"""
    from .llm import llm_config, vision_chat  # 延迟导入避免循环依赖
    cfg = llm_config()
    model = cfg["vision_model"] or cfg["model"]
    if not (cfg["api_key"] and cfg["base_url"] and model):
        return {
            "status": "not_configured", "nodes": [], "edges": [], "summary": "",
            "message": "未配置视觉模型（OPENAI_API_KEY / DESIGN_AGENT_LLM_API_KEY），跳过 VLM 识图",
        }
    image_path = Path(image_path) if image_path else None
    if image_bytes is None:
        if not image_path or not image_path.exists():
            return {"status": "error", "nodes": [], "edges": [], "summary": "", "message": "图片不存在"}
        image_bytes = image_path.read_bytes()
    if not mime:
        mime = (mimetypes.guess_type(str(image_path))[0] if image_path else None) or "image/png"
    b64 = base64.b64encode(image_bytes).decode("ascii")
    res = vision_chat(f"data:{mime};base64,{b64}", prompt or VISION_PROMPT, max_tokens=max_tokens)
    if not res.get("ok"):
        return {"status": "error", "nodes": [], "edges": [], "summary": "",
                "message": (res.get("error") or "VLM 调用失败")[:300]}
    content = res.get("content") or ""
    parsed = _extract_json(content)
    return {
        "status": "ok",
        "nodes": parsed.get("nodes", []),
        "edges": parsed.get("edges", []),
        "summary": parsed.get("summary") or "",
        "raw_content": content[:4000],
        "model": res.get("model") or model,
        "elapsed": res.get("elapsed"),
        "usage": res.get("usage") or {},
    }
