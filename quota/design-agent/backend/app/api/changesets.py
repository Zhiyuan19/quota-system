# -*- coding: utf-8 -*-
"""P2/P4 ChangeSet API：草稿变更集 → 确定性写回模板 → 新图纸；
P4 增加：计划/图纸校验、基线差异、单元格溯源、在线单元格编辑与撤销、变更历史。"""
import copy
import json
import os
import re
import shutil
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

import openpyxl
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.worksheet.formula import ArrayFormula

from ..db import now_iso
from ..schemas import CellEditBatchIn, CellEditIn, ChangeSetCreate
from ..services.design_plan import DesignPlan, apply_ops, plan_from_facts
from ..services.diff import diff_plans
from ..services.generic_facts import plan_from_all_facts
from ..services.lo_recalc import recalc_workbook, summarize_recalc
from ..services.project_context import STRUCTURED_CATEGORIES
from ..services.provenance import (
    build_marks,
    entries_for_cell,
    group_by_citation,
    parse_coord,
    summarize_provenance,
)
from ..services.validator import (
    summarize_checks,
    validate_all,
    validate_plan,
    validate_workbook,
    validate_workbook_only,
)
from ..services.workbook_store import workbook_store
from ..services.workbook_writer import render_drawing

router = APIRouter(tags=["changesets"])

BASELINE_STATUSES = {"", "沿用", "现状", "原有"}


def _row(conn, cid):
    r = conn.execute("SELECT * FROM change_sets WHERE id=?", (cid,)).fetchone()
    if not r:
        raise HTTPException(404, "changeset not found")
    return dict(r)


def _out(cs: dict):
    d = dict(cs)
    try:
        d["ops"] = json.loads(d.pop("ops_json") or "[]")
    except Exception:
        d["ops"] = []
    try:
        d["write_report"] = json.loads(d["write_report"]) if d.get("write_report") else None
    except Exception:
        d["write_report"] = None
    d["include_baseline"] = bool(d.get("include_baseline", 1))
    if d.get("output_name"):
        d["download_url"] = f"/api/changesets/{d['id']}/download"
    if d.get("write_report") and isinstance(d["write_report"], dict):
        # 列表接口不返回大块 provenance / 校验明细，避免响应过大
        wr = dict(d["write_report"])
        wr.pop("provenance", None)
        wr.pop("validation", None)
        d["write_report_brief"] = {
            "sheets": wr.get("sheets"), "plan_summary": wr.get("plan_summary"),
            "warnings": (wr.get("warnings") or [])[:5], "output_name": wr.get("output"),
        }
        d["write_report"] = wr
    return d


def _build_plan(db, project_id: str, ops: list[dict], include_baseline: bool, base_file_id: Optional[str]):
    """返回 (基线计划, 应用变更后的计划, 应用统计, 基线文件id, 引用文件列表)。

    基线来源优先级：
      1) 显式 base_file_id 指定的文件；
      2) 最新解析且 parse_meta.drawing_mode 的标准设计图纸；
      3) 都没有时，用全项目结构化事实（device/device_spec/rack_device/rack_slot/
         inband_port/cable/material）聚合出基线计划（baseline_mode=aggregate，base_file_id=None）。
    """
    chosen = None
    with db.session() as conn:
        proj = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if not proj:
            raise HTTPException(404, "project not found")
        project_name = proj["name"]
        if include_baseline:
            if base_file_id:
                chosen = conn.execute(
                    "SELECT * FROM files WHERE id=? AND project_id=?", (base_file_id, project_id)
                ).fetchone()
            else:
                rows = conn.execute(
                    "SELECT * FROM files WHERE project_id=? AND status='parsed' ORDER BY parsed_at DESC",
                    (project_id,),
                ).fetchall()
                for r in rows:
                    meta = {}
                    try:
                        meta = json.loads(r["parse_meta"] or "{}")
                    except Exception:
                        pass
                    if meta.get("drawing_mode"):
                        chosen = r
                        break
        facts, refs = [], []
        if chosen is not None:
            facts = [dict(r) for r in conn.execute(
                "SELECT * FROM facts WHERE file_id=? ORDER BY id", (chosen["id"],)
            ).fetchall()]
            refs = [chosen["filename"]]
        elif include_baseline:
            # 兜底：无标准设计图纸 → 全项目结构化事实聚合
            parsed_ids = [r["id"] for r in conn.execute(
                "SELECT id FROM files WHERE project_id=? AND status='parsed'", (project_id,)
            ).fetchall()]
            if parsed_ids:
                q = ",".join("?" * len(parsed_ids))
                all_rows = [dict(r) for r in conn.execute(
                    f"SELECT * FROM facts WHERE project_id=? AND file_id IN ({q}) ORDER BY id",
                    [project_id, *parsed_ids],
                ).fetchall()]
                struct_facts = [r for r in all_rows if (r.get("category") or "") in STRUCTURED_CATEGORIES]
                if struct_facts:
                    fn_rows = conn.execute(
                        "SELECT id, filename FROM files WHERE project_id=?", (project_id,)
                    ).fetchall()
                    fn_by_id = {r["id"]: r["filename"] for r in fn_rows}
                    for r in struct_facts:
                        fn = fn_by_id.get(r.get("file_id")) or ""
                        if fn and fn not in refs:
                            refs.append(fn)
                    base_plan = plan_from_all_facts(struct_facts, project_name, refs)
                    plan = copy.deepcopy(base_plan)
                    stats = apply_ops(plan, ops)
                    return base_plan, plan, stats, None, refs
    if facts:
        base_plan = plan_from_facts(facts, project_name, refs)
    else:
        base_plan = DesignPlan(project_name=project_name, source_refs=refs)
    plan = copy.deepcopy(base_plan)
    stats = apply_ops(plan, ops)
    return base_plan, plan, stats, (chosen["id"] if chosen is not None else None), refs


def _sanitize(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", name).strip()[:80] or "项目"


def _edits(conn, cid: str, sheet: Optional[str] = None, coord: Optional[str] = None,
           limit: int = 100) -> list[dict]:
    sql = "SELECT * FROM cell_edits WHERE changeset_id=?"
    args: list[Any] = [cid]
    if sheet:
        sql += " AND sheet=?"
        args.append(sheet)
    if coord:
        sql += " AND UPPER(coord)=?"
        args.append(coord.upper())
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(max(1, min(int(limit), 500)))
    return [_out_edit(dict(r)) for r in conn.execute(sql, args).fetchall()]


def _json_decode(raw):
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return raw


def _out_edit(d: dict) -> dict:
    old_value = _json_decode(d.get("old_value"))
    new_value = _json_decode(d.get("new_value"))
    return {
        "id": d.get("id"), "changeset_id": d.get("changeset_id"),
        "sheet": d.get("sheet"), "coord": d.get("coord"),
        "old_value": old_value, "new_value": new_value,
        "old_formula": d.get("old_formula"), "new_formula": d.get("new_formula"),
        "old_is_array": bool(d.get("old_is_array")),
        "new_is_array": bool(d.get("new_is_array")),
        "old_state": {"value": old_value, "formula": d.get("old_formula"),
                      "is_array": bool(d.get("old_is_array"))},
        "new_state": {"value": new_value, "formula": d.get("new_formula"),
                      "is_array": bool(d.get("new_is_array"))},
        "note": d.get("note"), "editor": d.get("editor"),
        "revision_file": d.get("revision_file"), "created_at": d.get("created_at"),
    }


# --------------------------------------------------------------------------- 变更集基础接口

@router.post("/projects/{project_id}/changesets")
def create_changeset(project_id: str, payload: ChangeSetCreate, request: Request):
    db = request.app.state.db
    base_plan, plan, stats, base_file_id, refs = _build_plan(
        db, project_id, payload.ops, payload.include_baseline, payload.base_file_id,
    )
    cid = uuid.uuid4().hex[:16]
    ts = now_iso()
    summary = f"{payload.name}：应用 {stats['applied']} 项操作"
    if stats["errors"]:
        summary += f"，{len(stats['errors'])} 项错误"
    with db.session() as conn:
        conn.execute(
            "INSERT INTO change_sets(id, project_id, name, summary, ops_json, base_file_id, status, "
            "created_at, include_baseline, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (cid, project_id, payload.name, summary, json.dumps(payload.ops, ensure_ascii=False),
             base_file_id, "draft", ts, 1 if payload.include_baseline else 0, ts),
        )
        cs = _row(conn, cid)
    out = _out(cs)
    out["apply_stats"] = stats
    out["baseline_file_id"] = base_file_id
    out["baseline_mode"] = "drawing" if base_file_id else ("aggregate" if payload.include_baseline else "none")
    out["source_refs"] = refs
    out["plan_summary"] = {
        "device_summaries": len(plan.devices), "rack_devices": len(plan.rack_devices),
        "rack_slots": len(plan.rack_slots), "ports": len(plan.ports),
        "links": len(plan.links), "materials": len(plan.materials), "racks": plan.rack_order,
    }
    out["diff"] = diff_plans(base_plan, plan)
    out["plan_validation"] = summarize_checks(validate_plan(plan))
    return out


@router.get("/projects/{project_id}/changesets")
def list_changesets(project_id: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
            raise HTTPException(404, "project not found")
        rows = conn.execute(
            "SELECT * FROM change_sets WHERE project_id=? ORDER BY created_at DESC", (project_id,)
        ).fetchall()
        out = []
        for r in rows:
            d = _out(dict(r))
            d["edits_count"] = conn.execute(
                "SELECT COUNT(*) FROM cell_edits WHERE changeset_id=?", (d["id"],)
            ).fetchone()[0]
            out.append(d)
        return out


@router.get("/changesets/{cid}")
def get_changeset(cid: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        d = _out(_row(conn, cid))
        d["edits_count"] = conn.execute(
            "SELECT COUNT(*) FROM cell_edits WHERE changeset_id=?", (cid,)
        ).fetchone()[0]
        return d


@router.post("/changesets/{cid}/apply")
def apply_changeset(cid: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
    ops = json.loads(cs["ops_json"] or "[]")
    base_plan, plan, stats, base_file_id, refs = _build_plan(
        db, cs["project_id"], ops, bool(cs.get("include_baseline", 1)), cs.get("base_file_id"),
    )
    if stats["errors"] and stats["applied"] == 0:
        raise HTTPException(400, f"ChangeSet 无可应用操作: {stats['errors']}")
    out_dir = Path(request.app.state.data_dir) / "outputs" / cs["project_id"] / cid
    out_dir.mkdir(parents=True, exist_ok=True)
    ts_name = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_name = f"{_sanitize(plan.project_name)}-设计图纸-{ts_name}.xlsx"
    out_path = out_dir / out_name
    wr = render_drawing(Path(request.app.state.template_path), plan, out_path,
                        project_name=plan.project_name, source_files=refs)
    # 先让进程内缓存持有打开好的 Workbook，后续校验/切表/点单元格/在线编辑都不再重复读盘
    workbook_store.invalidate(cid)
    _cached_wb = workbook_store.get(cid, out_path)
    validation = validate_all(plan, out_path, wr, wb=_cached_wb)
    workbook_store.put_validation(cid, out_path, validation)
    diff = diff_plans(base_plan, plan)
    wr["validation_summary"] = validation["summary"]
    wr["diff_summary"] = diff["totals"]
    wr["apply_stats"] = stats
    ts = now_iso()
    with db.session() as conn:
        conn.execute(
            "UPDATE change_sets SET status=?, applied_at=?, output_path=?, output_name=?, "
            "write_report=?, updated_at=? WHERE id=?",
            ("applied", ts, str(out_path), out_name, json.dumps(wr, ensure_ascii=False), ts, cid),
        )
        cs2 = _row(conn, cid)
        conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (ts, cs["project_id"]))
    out = _out(cs2)
    out["write_report"] = wr
    out["validation"] = validation
    out["diff"] = diff
    return out


@router.get("/changesets/{cid}/diff")
def changeset_diff(cid: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
        edits_n = conn.execute(
            "SELECT COUNT(*) FROM cell_edits WHERE changeset_id=?", (cid,)
        ).fetchone()[0]
    ops = json.loads(cs["ops_json"] or "[]")
    base_plan, plan, stats, _, refs = _build_plan(
        db, cs["project_id"], ops, bool(cs.get("include_baseline", 1)), cs.get("base_file_id"),
    )
    d = diff_plans(base_plan, plan)
    d["online_edits_count"] = edits_n
    d["apply_stats"] = stats
    d["source_refs"] = refs
    return d


@router.get("/changesets/{cid}/validation")
def changeset_validation(cid: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
        edits_n = conn.execute(
            "SELECT COUNT(*) FROM cell_edits WHERE changeset_id=?", (cid,)
        ).fetchone()[0]
    ops = json.loads(cs["ops_json"] or "[]")
    base_plan, plan, stats, _, refs = _build_plan(
        db, cs["project_id"], ops, bool(cs.get("include_baseline", 1)), cs.get("base_file_id"),
    )
    out_path = Path(cs["output_path"]) if cs.get("output_path") else None
    report = None
    try:
        report = json.loads(cs["write_report"]) if cs.get("write_report") else None
    except Exception:
        report = None
    if out_path and out_path.exists():
        result = workbook_store.validation(
            cid, out_path,
            lambda e: validate_all(plan, out_path, report, wb=e.wb),
        )
        if result is None:
            result = validate_all(plan, out_path, report)
        result["scope"] = "plan+workbook"
    else:
        result = summarize_checks(validate_plan(plan))
        result["scope"] = "plan"
    result["changeset_id"] = cid
    result["online_edits_count"] = edits_n
    result["output_name"] = cs.get("output_name")
    result["label"] = "已生成图纸校验" if result["scope"] == "plan+workbook" else "生成前计划校验"
    return result


# --------------------------------------------------------------------------- 溯源 / 在线预览

@router.get("/changesets/{cid}/provenance")
def changeset_provenance(cid: str, request: Request, sheet: Optional[str] = None):
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
        edits = _edits(conn, cid, limit=200)
    try:
        report = json.loads(cs["write_report"]) if cs.get("write_report") else {}
    except Exception:
        report = {}
    prov = (report or {}).get("provenance") or []
    summary = summarize_provenance(prov, edits)
    entries = [e for e in prov if not sheet or e.get("sheet") == sheet]
    return {
        "changeset_id": cid, "output_name": cs.get("output_name"),
        "summary": summary, "by_file": group_by_citation(prov),
        "entries": entries[:800],
        "entry_total": len(entries), "edits": edits if not sheet else [x for x in edits if x.get("sheet") == sheet],
        "scope_note": "行级溯源来自写回报告；by_file 按输入文件反查受影响工作表/行；线上手工修改记录来自 cell_edits",
    }


def _merged_info(ws, coord: str) -> dict:
    row, col = parse_coord(coord)
    for rng in ws.merged_cells.ranges:
        if rng.min_row <= row <= rng.max_row and rng.min_col <= col <= rng.max_col:
            top = f"{get_column_letter(rng.min_col)}{rng.min_row}"
            return {"merged": True, "range": str(rng), "top_left": top, "is_top_left": coord == top}
    return {"merged": False, "range": None, "top_left": coord, "is_top_left": True}


def _jsonable(v):
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return str(v)


def _cell_state(cell) -> dict:
    v = cell.value
    if isinstance(v, ArrayFormula):
        return {"kind": "array_formula", "value": None, "formula": v.text,
                "is_array": True, "is_formula": True}
    if isinstance(v, str) and v.startswith("="):
        return {"kind": "formula", "value": None, "formula": v,
                "is_array": False, "is_formula": True}
    return {"kind": "value", "value": _jsonable(v), "formula": None,
            "is_array": False, "is_formula": False}


def _coerce_value(v):
    if v is None or isinstance(v, (int, float, bool)):
        return v
    if isinstance(v, str):
        s = v.strip()
        if s == "":
            return None
        if re.fullmatch(r"-?(?:0|[1-9]\d*)", s):
            try:
                return int(s)
            except Exception:
                return v
        if re.fullmatch(r"-?(?:\d+\.\d*|\d*\.\d+)", s):
            try:
                return float(s)
            except Exception:
                return v
        return v
    return v


def _cell_payload(ws, sheet: str, coord: str, prov: list[dict], edits: list[dict],
                  write_report: Optional[dict] = None) -> dict:
    row, col = parse_coord(coord)
    cell = ws.cell(row, col)
    state = _cell_state(cell)
    merged = _merged_info(ws, coord)
    try:
        fill = None
        if cell.fill and cell.fill.fill_type and cell.fill.fill_type != "none":
            fg = cell.fill.fgColor
            if fg and fg.type == "rgb" and isinstance(fg.rgb, str):
                fill = fg.rgb[-6:]
    except Exception:
        fill = None
    return {
        "sheet": sheet, "coord": coord, "row": row, "col": col,
        **state, "display": state["formula"] if state["is_formula"] else state["value"],
        "fill": fill, "merged": merged,
        "provenance": [e for e in entries_for_cell(prov, sheet, coord)],
        "edits": [e for e in edits if e.get("sheet") == sheet and str(e.get("coord", "")).upper() == coord],
        "mark": None,
    }


@router.get("/changesets/{cid}/cell")
def get_cell(cid: str, request: Request, sheet: str, coord: str):
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
        edits_all = _edits(conn, cid, limit=300)
    out_path = _ensure_output(cs)
    try:
        coord = coord.strip().upper()
        parse_coord(coord)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        report = json.loads(cs["write_report"]) if cs.get("write_report") else {}
    except Exception:
        report = {}
    prov = (report or {}).get("provenance") or []
    with workbook_store.lock:
        try:
            wb = workbook_store.get(cid, out_path)
        except Exception as e:
            raise HTTPException(500, f"打开产出图纸失败：{e}")
        if sheet not in wb.sheetnames:
            raise HTTPException(404, f"sheet not found: {sheet}")
        payload = _cell_payload(wb[sheet], sheet, coord, prov, edits_all)
        marks = build_marks(prov, sheet, edits_all)
        payload["mark"] = marks.get(coord)
    return payload


@router.get("/changesets/{cid}/workbook")
def preview_workbook(cid: str, request: Request, sheet: str | None = None,
                     max_rows: int = 120, max_cols: int = 30):
    """输出图纸的在线预览/编辑网格（走进程内缓存 + 预览结果缓存，切表毫秒级）。"""
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
        edits = _edits(conn, cid, limit=500)
    out_path = _ensure_output(cs)
    try:
        report = json.loads(cs["write_report"]) if cs.get("write_report") else {}
    except Exception:
        report = {}
    prov = (report or {}).get("provenance") or []
    requested = sheet or ""
    key = (requested, max(1, min(int(max_rows), 200)), max(1, min(int(max_cols), 60)))

    def _build(e):
        wb = e.wb
        names = wb.sheetnames
        target = sheet if sheet in names else next((n for n in names if wb[n].sheet_state == "visible"), names[0])
        ws = wb[target]
        mr = min(ws.max_row, key[1])
        mc = min(ws.max_column, key[2])
        grid = []
        for r in range(1, mr + 1):
            row_vals = []
            for c in range(1, mc + 1):
                cell = ws.cell(r, c)
                v = cell.value
                item = {}
                if isinstance(v, ArrayFormula):
                    item["f"] = v.text
                    item["arr"] = True
                elif isinstance(v, str) and v.startswith("="):
                    item["f"] = v
                elif v is not None:
                    item["v"] = v if isinstance(v, (int, float, bool)) else str(v)[:500]
                try:
                    if cell.fill and cell.fill.fill_type and cell.fill.fill_type != "none":
                        fg = cell.fill.fgColor
                        if fg and fg.type == "rgb" and isinstance(fg.rgb, str):
                            item["fill"] = fg.rgb[-6:]
                        else:
                            item["fill"] = "pattern"
                except Exception:
                    pass
                try:
                    if cell.font and cell.font.bold:
                        item["bold"] = True
                except Exception:
                    pass
                row_vals.append(item)
            grid.append(row_vals)
        marks = build_marks(prov, target, edits)
        return {
            "changeset_id": cid, "output_name": cs.get("output_name"),
            "sheet": target, "sheets": e.sheet_meta,
            "sheet_index": names.index(target),
            "grid": grid, "merges": [str(r) for r in ws.merged_cells.ranges],
            "max_row": ws.max_row, "max_col": ws.max_column,
            "truncated": ws.max_row > mr or ws.max_column > mc,
            "marks": marks,
            "edits_count": len([x for x in edits if x.get("sheet") == target]),
        }

    return workbook_store.preview(cid, out_path, key, _build)


# --------------------------------------------------------------------------- 在线编辑

def _ensure_output(cs: dict) -> Path:
    if not cs.get("output_path") or not Path(cs["output_path"]).exists():
        raise HTTPException(404, "output not generated; call apply first")
    return Path(cs["output_path"])


def _backup_output(path: Path) -> str:
    rev_dir = path.parent / "revisions"
    rev_dir.mkdir(parents=True, exist_ok=True)
    rev_name = f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{path.name}"
    shutil.copy2(path, rev_dir / rev_name)
    return rev_name


def _save_atomic(wb, path: Path):
    """保存到临时文件后原子替换；不关闭 wb（缓存继续复用该 Workbook）。"""
    tmp = path.with_name(path.stem + ".editing.xlsx")
    wb.save(tmp)
    os.replace(tmp, path)


def _state_key(st: dict):
    v = st.get("value")
    if isinstance(v, bool):
        v = ("bool", v)
    elif isinstance(v, (int, float)):
        v = ("num", float(v))
    return (st.get("formula"), v, bool(st.get("is_array")))


def _record_edit(conn, cid, sheet, coord, old_state, new_state, note, editor, rev_name, ts) -> int:
    cur = conn.execute(
        "INSERT INTO cell_edits(changeset_id, sheet, coord, old_value, new_value, old_formula, "
        "new_formula, old_is_array, new_is_array, note, editor, revision_file, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            cid, sheet, coord,
            None if old_state["is_formula"] else json.dumps(old_state.get("value"), ensure_ascii=False),
            None if new_state["is_formula"] else json.dumps(new_state.get("value"), ensure_ascii=False),
            old_state.get("formula"), new_state.get("formula"),
            1 if old_state.get("is_array") else 0, 1 if new_state.get("is_array") else 0,
            note, editor or "user", rev_name, ts,
        ),
    )
    eid = cur.lastrowid
    conn.execute("UPDATE change_sets SET updated_at=? WHERE id=?", (ts, cid))
    return eid


def _cached_validation(cid: str, out_path: Path, wb=None) -> dict:
    """基于缓存 Workbook 的图纸校验（毫秒级；缓存失效后首次重算也无需读盘）。"""
    return workbook_store.validation(
        cid, out_path,
        lambda e: validate_workbook_only(out_path, wb=e.wb),
    )


def _edit_response(db, cid: str, sheet: str, coord: str, eid: int, rev_name: str) -> dict:
    with db.session() as conn:
        cs = _row(conn, cid)
        edits_all = _edits(conn, cid, limit=500)
        edit_row = conn.execute("SELECT * FROM cell_edits WHERE id=?", (eid,)).fetchone()
    out_path = _ensure_output(cs)
    try:
        report = json.loads(cs["write_report"]) if cs.get("write_report") else {}
    except Exception:
        report = {}
    prov = (report or {}).get("provenance") or []
    with workbook_store.lock:
        wb = workbook_store.get(cid, out_path)
        if sheet not in wb.sheetnames:
            raise HTTPException(404, f"sheet not found: {sheet}")
        payload = _cell_payload(wb[sheet], sheet, coord, prov, edits_all)
        marks = build_marks(prov, sheet, edits_all)
        payload["mark"] = marks.get(coord)
        validation = _cached_validation(cid, out_path, wb)
    return {
        "edit": _out_edit(dict(edit_row)),
        "cell": payload,
        "edits": [e for e in edits_all if e.get("sheet") == sheet and e.get("coord") == coord],
        "revision_file": rev_name,
        "validation": validation,
    }


@router.post("/changesets/{cid}/cells")
def edit_cell(cid: str, payload: CellEditIn, request: Request):
    """在线编辑单元格：值/公式（公式需 allow_formula=true 解锁）；自动备份、记录历史并校验。
    复用缓存 Workbook 写盘，保存后仅失效预览/校验缓存，切表与后续点击仍保持毫秒级。"""
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
    out_path = _ensure_output(cs)
    sheet = payload.sheet
    try:
        coord = payload.coord.strip().upper()
        parse_coord(coord)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not (1 <= len(coord) <= 12):
        raise HTTPException(400, "非法单元格坐标")
    with workbook_store.lock:
        try:
            wb = workbook_store.get(cid, out_path)
        except Exception as e:
            raise HTTPException(500, f"打开产出图纸失败：{e}")
        if sheet not in wb.sheetnames:
            raise HTTPException(404, f"sheet not found: {sheet}")
        ws = wb[sheet]
        merged = _merged_info(ws, coord)
        if merged["merged"] and not merged["is_top_left"]:
            raise HTTPException(400, f"{coord} 位于合并区 {merged['range']} 内，请编辑左上角 {merged['top_left']}")
        cell = ws[coord]
        if isinstance(cell, MergedCell):
            raise HTTPException(400, f"{coord} 为合并区从属单元格，不可编辑")
        cur = _cell_state(cell)
        if cur["is_formula"] and not payload.allow_formula:
            raise HTTPException(
                400,
                f"{coord} 是公式单元格（{str(cur['formula'])[:80]}）；为避免破坏公式链默认只读，"
                "如需覆盖请传 allow_formula=true。",
            )

        # 计算目标值
        if payload.formula is not None:
            f = payload.formula.strip()
            if not f.startswith("="):
                raise HTTPException(400, "formula 必须以 = 开头")
            is_array = bool(cur["is_array"] and payload.allow_formula)
            cell.value = ArrayFormula(ref=coord, text=f) if is_array else f
            new_state = {"kind": "array_formula" if is_array else "formula", "value": None,
                         "formula": f, "is_array": is_array, "is_formula": True}
        elif payload.clear or payload.value is None:
            cell.value = None
            new_state = {"kind": "value", "value": None, "formula": None,
                         "is_array": False, "is_formula": False}
        else:
            v = payload.value
            if isinstance(v, str) and v.lstrip().startswith("=") and not payload.allow_formula:
                raise HTTPException(400, "输入以 = 开头；如需写入公式请勾选“按公式保存”并传 formula 字段")
            coerced = _coerce_value(v)
            cell.value = coerced
            new_state = {"kind": "value", "value": _jsonable(coerced), "formula": None,
                         "is_array": False, "is_formula": False}

        if _state_key(cur) == _state_key(new_state):
            raise HTTPException(400, "单元格内容未变化")

        rev_name = _backup_output(out_path)
        try:
            _save_atomic(wb, out_path)
            workbook_store.commit_saved(cid, out_path, wb)
        except Exception as e:
            workbook_store.invalidate(cid)
            raise HTTPException(500, f"保存产出图纸失败：{e}")
        ts = now_iso()
        note = (payload.note or "").strip() or "在线编辑"
        editor = (payload.editor or "user").strip() or "user"
        with db.session() as conn:
            eid = _record_edit(conn, cid, sheet, coord, cur, new_state, note, editor, rev_name, ts)
    return _edit_response(db, cid, sheet, coord, eid, rev_name)


@router.post("/changesets/{cid}/cells/batch")
def edit_cells_batch(cid: str, payload: CellEditBatchIn, request: Request):
    """Univer 在线编辑保存：一次接收多格改动（本地先行、统一落盘、备份一次、校验一次）。"""
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
    out_path = _ensure_output(cs)
    if not payload.edits:
        raise HTTPException(400, "没有需要保存的修改")
    with workbook_store.lock:
        try:
            wb = workbook_store.get(cid, out_path)
        except Exception as e:
            raise HTTPException(500, f"打开产出图纸失败：{e}")
        # 第一遍：全部校验并算出目标值，任何一格不合法整批拒绝（不改内存/文件）
        targets = []
        for i, raw in enumerate(payload.edits):
            sheet = raw.sheet
            try:
                coord = raw.coord.strip().upper()
                parse_coord(coord)
            except ValueError as e:
                raise HTTPException(400, f"第 {i + 1} 项：{e}")
            if sheet not in wb.sheetnames:
                raise HTTPException(400, f"第 {i + 1} 项：sheet not found: {sheet}")
            ws = wb[sheet]
            merged = _merged_info(ws, coord)
            if merged["merged"] and not merged["is_top_left"]:
                raise HTTPException(400, f"{sheet}!{coord} 位于合并区 {merged['range']}，请编辑左上角 {merged['top_left']}")
            cell = ws[coord]
            if isinstance(cell, MergedCell):
                raise HTTPException(400, f"{sheet}!{coord} 为合并区从属单元格，不可编辑")
            cur = _cell_state(cell)
            if cur["is_formula"] and not raw.allow_formula:
                raise HTTPException(400, f"{sheet}!{coord} 是公式单元格，默认只读（如需覆盖请传 allow_formula=true）")
            if raw.formula is not None:
                f = raw.formula.strip()
                if not f.startswith("="):
                    raise HTTPException(400, f"{sheet}!{coord} formula 必须以 = 开头")
                is_array = bool(cur["is_array"] and raw.allow_formula)
                new_state = {"kind": "array_formula" if is_array else "formula", "value": None,
                             "formula": f, "is_array": is_array, "is_formula": True}
                spec = ("formula", f, is_array)
            elif raw.clear or raw.value is None:
                new_state = {"kind": "value", "value": None, "formula": None,
                             "is_array": False, "is_formula": False}
                spec = ("value", None)
            else:
                v = raw.value
                if isinstance(v, str) and v.lstrip().startswith("=") and not raw.allow_formula:
                    raise HTTPException(400, f"{sheet}!{coord} 输入以 = 开头；如需写公式请传 formula + allow_formula")
                coerced = _coerce_value(v)
                new_state = {"kind": "value", "value": _jsonable(coerced), "formula": None,
                             "is_array": False, "is_formula": False}
                spec = ("value", coerced)
            if _state_key(cur) == _state_key(new_state):
                continue  # 无变化跳过
            targets.append((sheet, coord, raw, cur, new_state, spec))
        if not targets:
            raise HTTPException(400, "没有需要保存的修改")

        rev_name = _backup_output(out_path)
        # 第二遍：真正写入内存 Workbook；按目标 cell 合并同格重复（后者覆盖前者）
        for sheet, coord, raw, cur, new_state, spec in targets:
            cell = wb[sheet][coord]
            if spec[0] == "formula":
                cell.value = ArrayFormula(ref=coord, text=spec[1]) if spec[2] else spec[1]
            else:
                cell.value = spec[1]
        try:
            _save_atomic(wb, out_path)
            workbook_store.commit_saved(cid, out_path, wb)
        except Exception as e:
            workbook_store.invalidate(cid)
            raise HTTPException(500, f"保存产出图纸失败：{e}")
        ts = now_iso()
        editor = (payload.editor or "user").strip() or "user"
        saved = []
        with db.session() as conn:
            for sheet, coord, raw, cur, new_state, spec in targets:
                note = (raw.note or payload.note or "").strip() or "在线编辑（Univer 批量保存）"
                eid = _record_edit(conn, cid, sheet, coord, cur, new_state, note, editor, rev_name, ts)
                saved.append({"id": eid, "sheet": sheet, "coord": coord,
                              "old_state": cur, "new_state": new_state})
        validation = _cached_validation(cid, out_path, wb)
    return {"saved": len(saved), "edits": saved, "revision_file": rev_name,
            "validation": validation, "changeset_id": cid}


@router.get("/changesets/{cid}/univer-snapshot")
def univer_snapshot(cid: str, request: Request):
    """产出图纸 → Univer IWorkbookData 快照（进程内缓存；超重隐藏表 EU 跳过）。"""
    from ..services.xlsx_to_univer import workbook_to_univer_snapshot
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
        edits_n = conn.execute(
            "SELECT COUNT(*) FROM cell_edits WHERE changeset_id=?", (cid,)
        ).fetchone()[0]
    out_path = _ensure_output(cs)
    snap = workbook_store.snapshot(
        cid, out_path, ("univer",),
        lambda e: workbook_to_univer_snapshot(
            e.wb, workbook_id=f"design-{cid}",
            name=cs.get("output_name") or "设计图纸.xlsx",
        ),
    )
    skipped = snap.pop("_skipped_sheets", [])
    return {
        "changeset_id": cid, "output_name": cs.get("output_name"),
        "snapshot": snap, "skipped_sheets": skipped, "edits_count": edits_n,
    }


@router.get("/changesets/{cid}/edits")
def list_edits(cid: str, request: Request, sheet: Optional[str] = None,
               coord: Optional[str] = None, limit: int = 100):
    db = request.app.state.db
    with db.session() as conn:
        _row(conn, cid)
        edits = _edits(conn, cid, sheet=sheet, coord=coord, limit=limit)
    return {"changeset_id": cid, "count": len(edits), "edits": edits}


@router.post("/changesets/{cid}/edits/{edit_id}/revert")
def revert_edit(cid: str, edit_id: int, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
        row = conn.execute(
            "SELECT * FROM cell_edits WHERE id=? AND changeset_id=?", (edit_id, cid)
        ).fetchone()
    if not row:
        raise HTTPException(404, "edit not found")
    ed = _out_edit(dict(row))
    out_path = _ensure_output(cs)
    sheet, coord = ed["sheet"], ed["coord"]
    with workbook_store.lock:
        try:
            wb = workbook_store.get(cid, out_path)
        except Exception as e:
            raise HTTPException(500, f"打开产出图纸失败：{e}")
        if sheet not in wb.sheetnames:
            raise HTTPException(404, f"sheet not found: {sheet}")
        ws = wb[sheet]
        cell = ws[coord]
        cur = _cell_state(cell)
        expected_new = {"value": ed["new_value"], "formula": ed["new_formula"],
                        "is_array": ed["new_is_array"]}
        if _state_key(cur) != _state_key(expected_new):
            raise HTTPException(409, "该单元格在此次编辑之后又被修改，已拒绝撤销；请先撤销更新的记录或手动改回")
        # 旧状态（若旧公式为数组公式则按数组公式还原）
        old_formula, old_value, old_array = ed["old_formula"], ed["old_value"], ed["old_is_array"]
        if old_formula is not None:
            cell.value = ArrayFormula(ref=coord, text=old_formula) if old_array else old_formula
            target = {"kind": "array_formula" if old_array else "formula", "value": None,
                      "formula": old_formula, "is_array": bool(old_array), "is_formula": True}
        else:
            cell.value = old_value
            target = {"kind": "value", "value": _jsonable(old_value), "formula": None,
                      "is_array": False, "is_formula": False}
        rev_name = _backup_output(out_path)
        try:
            _save_atomic(wb, out_path)
            workbook_store.commit_saved(cid, out_path, wb)
        except Exception as e:
            workbook_store.invalidate(cid)
            raise HTTPException(500, f"保存产出图纸失败：{e}")
        ts = now_iso()
        note = f"撤销编辑 #{edit_id}"
        with db.session() as conn:
            eid = _record_edit(conn, cid, sheet, coord, cur, target, note,
                               (ed.get("editor") or "user"), rev_name, ts)
    res = _edit_response(db, cid, sheet, coord, eid, rev_name)
    res["reverted_edit_id"] = edit_id
    return res


@router.post("/changesets/{cid}/recalc")
def recalc_changeset(cid: str, request: Request):
    """LibreOffice headless 重算：生成带缓存值的重算副本（不改原始产出），并回填写回报告的 recalc 摘要。"""
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
    try:
        out_path = _ensure_output(cs)
    except HTTPException:
        raise
    target = out_path.parent / "recalc" / f"{out_path.stem}.recalc.xlsx"
    run = recalc_workbook(out_path, target)
    result = {"changeset_id": cid, "output_name": cs.get("output_name"), **run}
    if not run.get("ok"):
        return result
    summary = summarize_recalc(target)
    result["summary"] = summary
    result["download_url"] = f"/api/changesets/{cid}/recalc/download"
    # 回填报告摘要（不覆盖 provenance / validation）
    report = {}
    try:
        report = json.loads(cs["write_report"]) if cs.get("write_report") else {}
    except Exception:
        report = {}
    report["recalc"] = {
        "ok": True, "elapsed_seconds": run.get("elapsed_seconds"),
        "output_size": run.get("output_size"),
        "formula_cells_scanned": summary.get("formula_cells_scanned"),
        "computed_nonempty": summary.get("computed_nonempty"),
        "computed_empty": summary.get("computed_empty"),
    }
    with db.session() as conn:
        conn.execute("UPDATE change_sets SET write_report=? WHERE id=?",
                     (json.dumps(report, ensure_ascii=False), cid))
    return result


@router.get("/changesets/{cid}/recalc/download")
def download_recalc(cid: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
    out_path = _ensure_output(cs)
    target = out_path.parent / "recalc" / f"{out_path.stem}.recalc.xlsx"
    if not target.is_file():
        raise HTTPException(404, "recalc copy not generated; call POST /recalc first")
    return FileResponse(target, filename=f"{Path(cs.get('output_name') or '设计图纸').stem}-重算副本.xlsx")


@router.get("/changesets/{cid}/download")
def download_output(cid: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        cs = _row(conn, cid)
    if not cs.get("output_path") or not Path(cs["output_path"]).exists():
        raise HTTPException(404, "output not generated; call apply first")
    return FileResponse(cs["output_path"], filename=cs.get("output_name") or "设计图纸.xlsx")
