# -*- coding: utf-8 -*-
"""P6 AI 设计助手 API：自然语言 → 事实模型上下文 → LLM 规划 ChangeSet ops → 确认后确定性落表生成。"""
import json
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException, Request

from ..db import now_iso
from ..schemas import AssistantPlanIn, AssistantRunIn
from ..services import planner
from ..services.design_plan import DesignPlan
from ..services.llm import llm_info
from ..services.project_context import build_fact_model, collect_project_data, context_text
from . import changesets as cs_api

router = APIRouter(tags=["assistant"])


def _prepare(request: Request, project_id: str, base_file_id: Optional[str], include_baseline: bool):
    db = request.app.state.db
    try:
        data = collect_project_data(db, project_id, base_file_id if include_baseline else None)
    except KeyError:
        raise HTTPException(404, "project not found")
    if not include_baseline:
        data["base_file"] = None
        data["base_plan"] = DesignPlan(project_name=data["project"].get("name") or "")
    model = build_fact_model(data)
    ctx = context_text(model)
    plan = data.get("base_plan") or DesignPlan()
    return data, model, ctx, plan


def _draft_out(draft: dict, data: dict, model: dict, ctx: str) -> dict:
    out = dict(draft)
    out["baseline_file"] = (data.get("base_file") or {}).get("filename")
    out["baseline_file_id"] = (data.get("base_file") or {}).get("id")
    out["baseline_mode"] = model.get("baseline_mode") or data.get("baseline_mode") or "none"
    out["baseline_sources"] = model.get("baseline_sources") or []
    out["context_chars"] = len(ctx)
    out["context_stats"] = {
        "files": len(model.get("files") or []),
        "requirements": len(model.get("requirements") or []),
        "survey": len(model.get("survey") or []),
        "racks": len(model.get("racks") or []),
        "devices": len(model.get("device_catalog") or []),
        "port_devices": len(model.get("port_devices") or {}),
        "links": len(model.get("link_catalog") or []),
        "materials": len(model.get("material_catalog") or []),
        "topology": len(model.get("topology") or []),
        "conflicts": len(model.get("conflicts") or []),
    }
    out["source_files"] = [f.get("filename") for f in (model.get("files") or [])]
    return out


@router.get("/system/llm")
def system_llm():
    return llm_info()


@router.get("/projects/{project_id}/assistant/context")
def assistant_context(project_id: str, request: Request, base_file_id: Optional[str] = None,
                      include_baseline: bool = True, text: bool = False):
    """调试/验收用：查看助手看到的事实模型与上下文（不调用模型）。"""
    data, model, ctx, base_plan = _prepare(request, project_id, base_file_id, include_baseline)
    return {
        "project_id": project_id,
        "baseline_file": (data.get("base_file") or {}).get("filename"),
        "baseline_mode": model.get("baseline_mode") or data.get("baseline_mode") or "none",
        "baseline_sources": model.get("baseline_sources") or [],
        "context_chars": len(ctx),
        "context": ctx if text else ctx[:4000],
        "context_truncated": (not text) and len(ctx) > 4000,
        "fact_model": {
            "counts": model.get("counts"), "racks": [r["rack"] for r in model.get("racks") or []],
            "free_ranges": {r["rack"]: r["free_ranges"] for r in model.get("racks") or []},
            "files": [{"filename": f["filename"], "fact_count": f["fact_count"], "status": f["status"]}
                      for f in model.get("files") or []],
            "conflicts": model.get("conflicts") or [],
            "port_devices": {k: len(v) for k, v in (model.get("port_devices") or {}).items()},
        },
    }


@router.post("/projects/{project_id}/assistant/plan")
def assistant_plan(project_id: str, payload: AssistantPlanIn, request: Request):
    """自然语言 → 变更建议（只规划与预演校验，不创建变更集、不写文件）。"""
    data, model, ctx, base_plan = _prepare(request, project_id, payload.base_file_id, payload.include_baseline)
    filenames = [f.get("filename") for f in data.get("files") or []]
    draft = planner.plan_changes(payload.instruction, ctx, base_plan, filenames, model=payload.model)
    if not draft.get("ok"):
        raise HTTPException(502, draft.get("error") or "变更规划失败")
    return _draft_out(draft, data, model, ctx)


@router.post("/projects/{project_id}/assistant/run")
def assistant_run(project_id: str, payload: AssistantRunIn, request: Request):
    """规划并创建变更集；auto_apply=true 时立即确定性写回模板生成新图纸。"""
    db = request.app.state.db
    data, model, ctx, base_plan = _prepare(request, project_id, payload.base_file_id, payload.include_baseline)
    filenames = [f.get("filename") for f in data.get("files") or []]
    if payload.ops is not None:
        # 用户确认的是 plan 阶段预览过的 ops：直接复用，不再调用模型，保证所见即所得
        draft = planner.evaluate_ops(base_plan, payload.ops, filenames)
        draft["reply"] = "（已按确认的变更建议执行）"
        draft["assumptions"] = []
        draft["questions"] = []
        draft["model"] = "reused-confirmed-ops"
    else:
        draft = planner.plan_changes(payload.instruction, ctx, base_plan, filenames, model=payload.model)
        if not draft.get("ok"):
            raise HTTPException(502, draft.get("error") or "变更规划失败")
    draft_out = _draft_out(draft, data, model, ctx)
    ops = draft.get("ops") or []
    if not ops:
        return {"ok": True, "draft": draft_out, "changeset": None, "applied": False,
                "message": "本轮未产生可执行变更（仅答复/提问），未创建变更集。"}

    name = (payload.name or "").strip() or ("AI助手：" + payload.instruction.strip().replace("\n", " ")[:28])
    base_file_id = (data.get("base_file") or {}).get("id")
    cid = uuid.uuid4().hex[:16]
    ts = now_iso()
    summary = f"{name}：应用 {draft['apply_stats']['applied']} 项操作"
    with db.session() as conn:
        conn.execute(
            "INSERT INTO change_sets(id, project_id, name, summary, ops_json, base_file_id, status, "
            "created_at, include_baseline, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (cid, project_id, name[:120], summary, json.dumps(ops, ensure_ascii=False),
             base_file_id, "draft", ts, 1 if payload.include_baseline else 0, ts),
        )
    result = {"ok": True, "draft": draft_out, "changeset": None, "applied": False,
              "editor_url": f"/editor?cid={cid}&project={project_id}"}
    if payload.auto_apply:
        applied = cs_api.apply_changeset(cid, request)
        result["changeset"] = applied
        result["applied"] = True
    else:
        with db.session() as conn:
            row = conn.execute("SELECT * FROM change_sets WHERE id=?", (cid,)).fetchone()
        result["changeset"] = cs_api._out(dict(row))
    return result
