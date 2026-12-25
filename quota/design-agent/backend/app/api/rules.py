# -*- coding: utf-8 -*-
"""规则库可视化 + 规则默认填充（rulegen）API。

- GET  /api/rulepack/*        只读展示规则包内容（规则条文 / 形态库 / 型号规格库 / 光模块字典 / 介质库 / 版本签字）
- POST /api/projects/{pid}/rulegen  按规则内核自动生成网络设备端口/布线/耗材（dry_run 只预览不落库）
- GET  /api/changesets/{cid}/rule-trace  生成结果行 → 规则依据反查
"""
import json
import re
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from ..db import now_iso
from ..services import rulepack_view
from ..services.rule_engine import rulegen
from ..services.rule_overrides import parse_overrides
from . import changesets as cs_api

router = APIRouter(tags=["rules"])


# ------------------------------------------------------------------ 规则库只读接口

@router.get("/rulepack/summary")
def rulepack_summary():
    return rulepack_view.summary()


@router.get("/rulepack/libraries")
def rulepack_libraries():
    return {"libraries": rulepack_view.libraries()}


@router.get("/rulepack/rules")
def rulepack_rules(q: str = ""):
    return rulepack_view.rules(q=q)


@router.get("/rulepack/forms")
def rulepack_forms():
    return {"forms": rulepack_view.forms()}


@router.get("/rulepack/specs")
def rulepack_specs(q: str = "", vendor: str = "", form: str = ""):
    items = rulepack_view.specs(q=q, vendor=vendor, form=form)
    out = []
    for m in items:
        d = {k: v for k, v in m.items() if k != "_raw"}
        out.append(d)
    return {"count": len(out), "specs": out}


@router.get("/rulepack/specs/{model}/port-profile")
def rulepack_spec_profile(model: str):
    prof = rulepack_view.spec_port_profile(model)
    if prof is None:
        raise HTTPException(404, "model not found")
    return prof


@router.get("/rulepack/specs/{model}")
def rulepack_spec_detail(model: str):
    m = rulepack_view.spec_detail(model)
    if m is None:
        raise HTTPException(404, "model not found")
    return {k: v for k, v in m.items() if k != "_raw"}


@router.get("/rulepack/modules")
def rulepack_modules(series: str = "", q: str = ""):
    return rulepack_view.modules(series=series, q=q)


@router.get("/rulepack/media")
def rulepack_media():
    return rulepack_view.media()


@router.get("/rulepack/version")
def rulepack_version():
    return rulepack_view.version()


# ------------------------------------------------------------------ 规则默认填充 rulegen

class RuleGenIn(BaseModel):
    dry_run: bool = True
    topology_text: str = ""
    name: str = ""
    use_overrides: bool = True


class RuleOverrideIn(BaseModel):
    text: str
    confirm: bool = False
    use_llm: bool = True


def _project_topology_text(db, request: Request, pid: str) -> str:
    """若项目上传了组网说明 txt（含 上联/互联/每台设备 等句式），自动作为规则内核的组网输入。"""
    data_dir = Path(request.app.state.data_dir)
    with db.session() as conn:
        rows = conn.execute(
            "SELECT stored_name FROM files WHERE project_id=? AND lower(ext)='.txt' AND status='parsed' "
            "ORDER BY parsed_at DESC", (pid,)
        ).fetchall()
    for r in rows:
        p = data_dir / "uploads" / pid / r["stored_name"]
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if re.search(r"(上联|互联|每台设备)", txt):
            return txt
    # 没有独立 txt 时，取输入表里抽取的「组网描述」sheet 文本（运行demo.xlsx 类输入）
    with db.session() as conn:
        row = conn.execute(
            "SELECT value FROM facts WHERE project_id=? AND category='topology_text' ORDER BY id DESC LIMIT 1", (pid,)
        ).fetchone()
    if row:
        try:
            v = json.loads(row["value"]) if isinstance(row["value"], str) else row["value"]
            txt = str((v or {}).get("text") or "")
            if re.search(r"(上联|互联|每台设备)", txt):
                return txt
        except Exception:
            pass
    return ""


def _active_overrides(db, pid: str) -> list[dict]:
    import json as _json
    with db.session() as conn:
        rows = conn.execute(
            "SELECT * FROM rule_overrides WHERE project_id=? AND status='active' ORDER BY created_at, id", (pid,)
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            ops = _json.loads(d.get("ops_json") or "[]")
        except Exception:
            ops = []
        for op in (ops or []):
            if isinstance(op, dict):
                op.setdefault("reason", d.get("raw_text") or "")
                op["_override_id"] = d["id"]
                out.append(op)
    return out


@router.get("/projects/{project_id}/rule-overrides")
def list_rule_overrides(project_id: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        _require_project(db, conn, project_id)
        rows = conn.execute(
            "SELECT * FROM rule_overrides WHERE project_id=? ORDER BY created_at DESC", (project_id,)
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["ops"] = json.loads(d.pop("ops_json") or "[]")
        except Exception:
            d["ops"] = []
        out.append(d)
    return {"overrides": out}


@router.post("/projects/{project_id}/rule-overrides")
def create_rule_override(project_id: str, payload: RuleOverrideIn, request: Request):
    """解析用户特殊自然语言要求 → 覆盖规则默认值。confirm=false 只预览不落库；true 落库生效。"""
    db = request.app.state.db
    with db.session() as conn:
        project = _require_project(db, conn, project_id)
    base_plan, plan, _st, _bf, _refs = cs_api._build_plan(db, project_id, [], True, None)
    text = (payload.text or "").strip()
    if not text:
        raise HTTPException(400, "请输入特殊要求文本")
    parsed = parse_overrides(text, plan, template_path=request.app.state.template_path, use_llm=payload.use_llm)
    resp = {"confirm": payload.confirm, "raw_text": text, "ops": parsed.get("ops", []),
            "reply": parsed.get("reply", ""), "engine": parsed.get("engine", ""),
            "warnings": parsed.get("warnings", []), "saved": None}
    if payload.confirm:
        if not parsed.get("ops"):
            raise HTTPException(400, parsed.get("reply") or "未解析到可覆盖的规则项")
        oid = uuid.uuid4().hex[:16]
        ts = now_iso()
        with db.session() as conn:
            conn.execute(
                "INSERT INTO rule_overrides(id, project_id, raw_text, ops_json, reply, status, source, created_at, confirmed_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (oid, project_id, text, json.dumps(parsed["ops"], ensure_ascii=False), parsed.get("reply", ""),
                 "active", "model" if parsed.get("engine") == "llm" else "rules", ts, ts),
            )
        resp["saved"] = {"id": oid, "status": "active", "created_at": ts}
    return resp


@router.delete("/projects/{project_id}/rule-overrides/{override_id}")
def delete_rule_override(project_id: str, override_id: str, request: Request):
    """回退用户覆盖：删除后重新按规则默认值生成。"""
    db = request.app.state.db
    with db.session() as conn:
        _require_project(db, conn, project_id)
        row = conn.execute("SELECT id FROM rule_overrides WHERE id=? AND project_id=?", (override_id, project_id)).fetchone()
        if not row:
            raise HTTPException(404, "override not found")
        conn.execute("DELETE FROM rule_overrides WHERE id=?", (override_id,))
    return {"deleted": override_id, "message": "已回退，重新按规则默认值生成"}


def _require_project(db, conn, pid: str):
    row = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not row:
        raise HTTPException(404, "project not found")
    return dict(row)


@router.post("/projects/{project_id}/rulegen")
def project_rulegen(project_id: str, payload: RuleGenIn, request: Request):
    """按规则内核生成网络设备端口/布线/耗材。dry_run=true 只返回 ops 与复核清单，不落库。"""
    db = request.app.state.db
    with db.session() as conn:
        project = _require_project(db, conn, project_id)
    base_plan, plan, stats0, base_file_id, refs = cs_api._build_plan(db, project_id, [], True, None)
    if not (plan.devices or plan.rack_devices or plan.rack_slots):
        raise HTTPException(400, "项目暂无可用的设备清单/机柜事实，请先上传并解析输入文件（参考图纸/查勘表/方案等）")
    overrides = _active_overrides(db, project_id) if payload.use_overrides else []
    topo_text = (payload.topology_text or "").strip() or _project_topology_text(db, request, project_id)
    try:
        out = rulegen(
            plan,
            topology_text=topo_text or None,
            template_path=request.app.state.template_path,
            overrides=overrides or None,
            room=project.get("site") or "",
        )
    except Exception as e:
        raise HTTPException(500, f"规则内核运行失败：{e}")
    resp = {
        "dry_run": payload.dry_run,
        "project_id": project_id,
        "stats": out["stats"],
        "ops_summary": out["ops_summary"],
        "ports_by_sheet": out["ports_by_sheet"],
        "checklist": out["checklist"],
        "topology_source": out["topology_source"],
        "context": out["context"],
        "ops": out["ops"],
        "overrides_used": len(overrides),
        "overrides_applied": out.get("overrides_applied", []),
    }
    if payload.dry_run:
        return resp
    # 确认落库：创建变更集并确定性写回
    if out["checklist"].get("blocking"):
        # 阻断项不静默通过：仍允许生成但把阻断项放进返回，由前端提示人工确认
        resp["blocking_warning"] = f"存在 {len(out['checklist']['blocking'])} 项阻断（输入冲突），请先复核"
    ops = out["ops"]
    cid = uuid.uuid4().hex[:16]
    ts = now_iso()
    name = (payload.name or "规则默认生成（网络端口/布线/耗材）")[:120]
    with db.session() as conn:
        conn.execute(
            "INSERT INTO change_sets(id, project_id, name, summary, ops_json, base_file_id, status, "
            "created_at, include_baseline, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (cid, project_id, name, f"{name}：{out['ops_summary']}", json.dumps(ops, ensure_ascii=False),
             base_file_id, "draft", ts, 1, ts),
        )
    from .changesets import apply_changeset as _apply
    applied = _apply(cid, request)
    resp.update({"changeset_id": cid, "applied": applied.get("write_report", {}).get("validation_summary"),
                 "output_name": applied.get("output_name"), "validation": applied.get("validation")})
    return resp


class AutoGenerateIn(BaseModel):
    name: str = ""


@router.post("/projects/{project_id}/generate")
def project_generate(project_id: str, payload: AutoGenerateIn, request: Request):
    """一键生成完整设计图纸：按项目已解析的 设备清单 + 机柜正视图 + 组网描述，
    由嵌入规则自动补齐 端口（分类型端口表）/ 布线 / 耗材，创建变更集并写回。"""
    return project_rulegen(project_id, RuleGenIn(dry_run=False, name=payload.name or "设计图纸生成（规则自动补齐）"), request)


@router.get("/changesets/{cid}/rule-trace")
def changeset_rule_trace(cid: str, request: Request, sheet: str = Query(...), row: int = Query(..., ge=1)):
    """生成结果某一行 → 溯源信息（写入依据/规则备注）。"""
    db = request.app.state.db
    with db.session() as conn:
        r = conn.execute("SELECT * FROM change_sets WHERE id=?", (cid,)).fetchone()
    if not r:
        raise HTTPException(404, "changeset not found")
    wr = {}
    try:
        wr = json.loads(dict(r).get("write_report") or "{}")
    except Exception:
        wr = {}
    prov = [p for p in (wr.get("provenance") or []) if p.get("sheet") == sheet
            and int(p.get("row_start", 0)) <= row <= int(p.get("row_end", 0))]
    return {"changeset_id": cid, "sheet": sheet, "row": row, "provenance": prov,
            "rule_related": any("规则" in str(p.get("citation", "")) or "规则" in str(p.get("remark", "")) for p in prov)}
