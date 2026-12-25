# -*- coding: utf-8 -*-
"""项目 API：创建/列表/详情/删除/聚合统计。"""
import json
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from ..db import now_iso
from ..schemas import ProjectCreate, ProjectFactsSummary, ProjectOut
from ..services.workbook_store import workbook_store

router = APIRouter(prefix="/projects", tags=["projects"])


def _project_out(db, conn, row):
    d = db.row_to_dict(row)
    d["file_count"] = conn.execute("SELECT COUNT(*) c FROM files WHERE project_id=?", (d["id"],)).fetchone()["c"]
    d["fact_count"] = conn.execute("SELECT COUNT(*) c FROM facts WHERE project_id=?", (d["id"],)).fetchone()["c"]
    return d


@router.post("", response_model=ProjectOut)
def create_project(payload: ProjectCreate, request: Request):
    db = request.app.state.db
    pid = uuid.uuid4().hex[:16]
    ts = now_iso()
    with db.session() as conn:
        conn.execute(
            "INSERT INTO projects(id, name, site, description, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (pid, payload.name, payload.site, payload.description, ts, ts),
        )
        row = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        return _project_out(db, conn, row)


@router.get("", response_model=list[ProjectOut])
def list_projects(request: Request):
    db = request.app.state.db
    with db.session() as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
        return [_project_out(db, conn, r) for r in rows]


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if not row:
            raise HTTPException(404, "project not found")
        return _project_out(db, conn, row)


@router.delete("/{project_id}")
def delete_project(project_id: str, request: Request):
    """删除项目及其全部关联数据（文件/事实/变更集/在线编辑/对话 + 磁盘产物）。

    级联顺序按依赖：先清子表，再清项目主记录；磁盘目录（uploads/outputs/previews/converted）
    在事务提交后尽力清理，单个文件清理失败不影响接口返回。
    """
    db, data_dir = request.app.state.db, Path(request.app.state.data_dir)
    with db.session() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if not row:
            raise HTTPException(404, "project not found")

        file_rows = conn.execute(
            "SELECT id, stored_name, parse_meta FROM files WHERE project_id=?", (project_id,)
        ).fetchall()
        file_ids = [r["id"] for r in file_rows]

        cs_rows = conn.execute(
            "SELECT id, output_path FROM change_sets WHERE project_id=?", (project_id,)
        ).fetchall()
        cs_ids = [r["id"] for r in cs_rows]

        # 项目下所有 change_sets 的在线编辑记录（cell_edits 无 project_id，按 changeset_id 关联）
        for cid in cs_ids:
            conn.execute("DELETE FROM cell_edits WHERE changeset_id=?", (cid,))
        conn.execute("DELETE FROM change_sets WHERE project_id=?", (project_id,))

        conn.execute("DELETE FROM documents WHERE project_id=?", (project_id,))
        conn.execute("DELETE FROM facts WHERE project_id=?", (project_id,))
        conn.execute("DELETE FROM files WHERE project_id=?", (project_id,))

        conn.execute("DELETE FROM chat_messages WHERE project_id=?", (project_id,))
        conn.execute("DELETE FROM chat_sessions WHERE project_id=?", (project_id,))
        conn.execute("DELETE FROM projects WHERE id=?", (project_id,))

    # 进程内缓存：清掉该项目下 changeset 的工作簿/预览/校验缓存
    for cid in cs_ids:
        try:
            workbook_store.invalidate(cid)
        except Exception:
            pass

    # 磁盘清理（尽力而为）：上传原件、产出图纸、缩略图、格式转换缓存
    cleanup_paths: list[Path] = []
    for r in file_rows:
        stored = r["stored_name"]
        if stored:
            cleanup_paths.append(data_dir / "uploads" / project_id / stored)
        # 预览缩略图：<file_id>_thumb.(png|jpg|jpeg)
        for ext in (".png", ".jpg", ".jpeg"):
            cleanup_paths.append(data_dir / "previews" / f"{r['id']}_thumb{ext}")
        # 格式转换缓存：<stem>_<sha12>.vsdm（sha 基于原路径算，无法精确反推，按 file_id 目录/前缀兜底）
        pm_raw = r["parse_meta"]
        try:
            pm = json.loads(pm_raw) if isinstance(pm_raw, str) else (pm_raw or {})
        except Exception:
            pm = {}
        pmeta = pm.get("parser_meta") if isinstance(pm, dict) else None
        if isinstance(pmeta, dict):
            pp = pmeta.get("preview_path")
            if pp:
                cleanup_paths.append(Path(pp))
    for r in cs_rows:
        op = r["output_path"]
        if op:
            cleanup_paths.append(Path(op))

    for p in cleanup_paths:
        try:
            if p.exists():
                p.unlink()
        except Exception:
            pass

    # 整目录清理：uploads/<pid>、outputs/<pid>、converted 下按项目/文件 ID 命名的缓存
    for d in (data_dir / "uploads" / project_id, data_dir / "outputs" / project_id):
        try:
            if d.exists():
                shutil.rmtree(d)
        except Exception:
            pass
    conv_dir = data_dir / "converted"
    if conv_dir.exists():
        for fid in file_ids:
            for hit in conv_dir.glob(f"*{fid}*"):
                try:
                    if hit.is_file():
                        hit.unlink()
                except Exception:
                    pass

    return {"deleted": project_id}


@router.get("/{project_id}/facts/summary", response_model=ProjectFactsSummary)
def facts_summary(project_id: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
            raise HTTPException(404, "project not found")
        by_cat = {r["category"]: r["c"] for r in conn.execute(
            "SELECT category, COUNT(*) c FROM facts WHERE project_id=? GROUP BY category", (project_id,))}
        by_file = {r["file_id"]: r["c"] for r in conn.execute(
            "SELECT file_id, COUNT(*) c FROM facts WHERE project_id=? GROUP BY file_id", (project_id,))}
        total = conn.execute("SELECT COUNT(*) c FROM facts WHERE project_id=?", (project_id,)).fetchone()["c"]
        return {"project_id": project_id, "total_facts": total, "by_category": by_cat, "by_file": by_file}
