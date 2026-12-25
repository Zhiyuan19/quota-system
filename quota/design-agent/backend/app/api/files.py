# -*- coding: utf-8 -*-
"""输入文件中心 API：上传、列表、预览、解析、下载、删除、事实查询。"""
import hashlib
import json
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse

from ..config import ALLOWED_EXTS, MAX_UPLOAD_MB, P3_EXTS, SUPPORTED_PARSE_EXTS, ext_kind
from ..db import now_iso
from ..schemas import DocumentOut, FactOut, FactStatusUpdate, FileOut, ParseOut
from ..services.ingest import _file_with_counts, file_abs_path, parse_file_record, uploads_dir
from ..services.vision import cross_validate, vision_extract_topology

router = APIRouter(tags=["files"])


def _require_project(db, conn, project_id):
    if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
        raise HTTPException(404, "project not found")


def _get_file(db, conn, file_id):
    row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row:
        raise HTTPException(404, "file not found")
    return row


@router.post("/projects/{project_id}/files", response_model=list[FileOut])
async def upload_files(project_id: str, request: Request, files: list[UploadFile] = File(...)):
    if not files:
        raise HTTPException(400, "no files")
    db = request.app.state.db
    data_dir = request.app.state.data_dir
    with db.session() as conn:
        _require_project(db, conn, project_id)

    created_ids = []
    for uf in files:
        filename = (uf.filename or "unnamed").strip()
        ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
        if ext not in ALLOWED_EXTS:
            raise HTTPException(400, f"不支持的扩展名: {ext or '(无)'} ({filename})")
        content = await uf.read()
        if len(content) > MAX_UPLOAD_MB * 1024 * 1024:
            raise HTTPException(413, f"文件超过 {MAX_UPLOAD_MB}MB 限制: {filename}")
        fid = uuid.uuid4().hex[:16]
        stored_name = f"{fid}{ext}"
        dest_dir = uploads_dir(data_dir) / project_id
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / stored_name).write_bytes(content)
        ts = now_iso()
        sha = hashlib.sha256(content).hexdigest()
        with db.session() as conn:
            conn.execute(
                "INSERT INTO files(id, project_id, filename, stored_name, ext, size, sha256, kind, status, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (fid, project_id, filename, stored_name, ext, len(content), sha, ext_kind(ext), "uploaded", ts),
            )
            conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (ts, project_id))
        created_ids.append(fid)

    with db.session() as conn:
        out = []
        for fid in created_ids:
            out.append(_file_with_counts(db, conn, _get_file(db, conn, fid)))
        return out


@router.get("/projects/{project_id}/files", response_model=list[FileOut])
def list_files(project_id: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        _require_project(db, conn, project_id)
        rows = conn.execute("SELECT * FROM files WHERE project_id=? ORDER BY created_at ASC", (project_id,)).fetchall()
        return [_file_with_counts(db, conn, r) for r in rows]


@router.get("/files/{file_id}", response_model=FileOut)
def get_file(file_id: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        return _file_with_counts(db, conn, _get_file(db, conn, file_id))


@router.post("/files/{file_id}/parse", response_model=ParseOut)
def parse_one(file_id: str, request: Request):
    db, data_dir = request.app.state.db, request.app.state.data_dir
    try:
        res = parse_file_record(db, data_dir, request.app.state.manifest_path, file_id)
    except KeyError as e:
        raise HTTPException(404, str(e))
    return res


@router.post("/projects/{project_id}/parse", response_model=list[ParseOut])
def parse_project(project_id: str, request: Request, force: bool = Query(False)):
    db, data_dir = request.app.state.db, request.app.state.data_dir
    with db.session() as conn:
        _require_project(db, conn, project_id)
        rows = conn.execute("SELECT id, status, ext FROM files WHERE project_id=? ORDER BY created_at", (project_id,)).fetchall()
        ids = [r["id"] for r in rows if force or r["status"] in ("uploaded", "failed", "pending_conversion")]
    results = []
    for fid in ids:
        try:
            results.append(parse_file_record(db, data_dir, request.app.state.manifest_path, fid))
        except Exception as e:
            results.append({"file_id": fid, "status": "failed", "kind": "other", "block_count": 0,
                            "fact_count": 0, "meta": {}, "error": str(e)})
    return results


@router.get("/files/{file_id}/preview")
def preview_file(file_id: str, request: Request, limit: int = Query(600, ge=1, le=5000), offset: int = Query(0, ge=0)):
    db = request.app.state.db
    with db.session() as conn:
        row = _get_file(db, conn, file_id)
        f = _file_with_counts(db, conn, row)
        blocks = conn.execute(
            "SELECT id, file_id, locator, block_type, text, meta FROM documents WHERE file_id=? ORDER BY id LIMIT ? OFFSET ?",
            (file_id, limit, offset),
        ).fetchall()
        total = conn.execute("SELECT COUNT(*) c FROM documents WHERE file_id=?", (file_id,)).fetchone()["c"]
        docs = [db.row_to_dict(b) for b in blocks]
        # 同文件事实列表（轻量）
        facts = conn.execute("SELECT * FROM facts WHERE file_id=? ORDER BY id LIMIT 200", (file_id,)).fetchall()
        pm = f.get("parse_meta") or {}
        pmeta = pm.get("parser_meta") or {}
        preview_path = pmeta.get("preview_path")
        return {
            "file": f, "block_total": total, "blocks": docs, "facts": [dict(x) for x in facts],
            "topology": pmeta.get("topology"),
            "vision_analysis": pm.get("vision_analysis"),
            "preview_url": f"/api/files/{file_id}/thumbnail" if preview_path and Path(preview_path).exists() else None,
        }


@router.get("/files/{file_id}/thumbnail")
def file_thumbnail(file_id: str, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        row = _get_file(db, conn, file_id)
        f = db.row_to_dict(row)
    pmeta = (f.get("parse_meta") or {}).get("parser_meta") or {}
    path = pmeta.get("preview_path")
    if not path or not Path(path).exists():
        raise HTTPException(404, "no thumbnail")
    return FileResponse(path)


@router.post("/files/{file_id}/vision")
def run_vision(file_id: str, request: Request):
    """可选：对图纸缩略图调用 VLM 抽拓扑，并与矢量结果交叉校验。未配置视觉模型时返回 not_configured。"""
    db = request.app.state.db
    with db.session() as conn:
        row = _get_file(db, conn, file_id)
        f = db.row_to_dict(row)
    pm = f.get("parse_meta") or {}
    pmeta = pm.get("parser_meta") or {}
    path = pmeta.get("preview_path")
    if not path or not Path(path).exists():
        raise HTTPException(400, "该文件没有可用的缩略图/预览图")
    vision = vision_extract_topology(Path(path))
    vector = pmeta.get("topology") or {"nodes": [], "edges": []}
    if vision.get("status") == "ok":
        analysis = {"vision": {"status": "ok", "model": vision.get("model"),
                               "node_count": len(vision.get("nodes", [])), "edge_count": len(vision.get("edges", []))},
                    "cross_validation": cross_validate(vector, vision)}
    else:
        analysis = {"vision": {"status": vision.get("status"), "message": vision.get("message")}}
    pm["vision_analysis"] = analysis
    with db.session() as conn:
        conn.execute("UPDATE files SET parse_meta=? WHERE id=?", (json.dumps(pm, ensure_ascii=False, default=str), file_id))
    return analysis


@router.patch("/facts/{fact_id}")
def update_fact_status(fact_id: str, payload: FactStatusUpdate, request: Request):
    db = request.app.state.db
    with db.session() as conn:
        row = conn.execute("SELECT * FROM facts WHERE id=?", (fact_id,)).fetchone()
        if not row:
            raise HTTPException(404, "fact not found")
        conn.execute("UPDATE facts SET status=? WHERE id=?", (payload.status, fact_id))
        return dict(conn.execute("SELECT * FROM facts WHERE id=?", (fact_id,)).fetchone())


@router.get("/files/{file_id}/download")
def download_file(file_id: str, request: Request):
    db, data_dir = request.app.state.db, request.app.state.data_dir
    with db.session() as conn:
        row = _get_file(db, conn, file_id)
    path = file_abs_path(data_dir, row["project_id"], row["stored_name"])
    if not path.exists():
        raise HTTPException(404, "stored file lost")
    return FileResponse(path, filename=row["filename"])


@router.delete("/files/{file_id}")
def delete_file(file_id: str, request: Request):
    db, data_dir = request.app.state.db, request.app.state.data_dir
    with db.session() as conn:
        row = _get_file(db, conn, file_id)
        conn.execute("DELETE FROM documents WHERE file_id=?", (file_id,))
        conn.execute("DELETE FROM facts WHERE file_id=?", (file_id,))
        conn.execute("DELETE FROM files WHERE id=?", (file_id,))
    path = file_abs_path(data_dir, row["project_id"], row["stored_name"])
    try:
        path.unlink(missing_ok=True)
    except Exception:
        pass
    return {"deleted": file_id}


@router.get("/projects/{project_id}/facts", response_model=list[FactOut])
def list_facts(
    project_id: str, request: Request,
    category: Optional[str] = None, file_id: Optional[str] = None,
    limit: int = Query(200, ge=1, le=2000), offset: int = Query(0, ge=0),
):
    db = request.app.state.db
    with db.session() as conn:
        _require_project(db, conn, project_id)
        sql = "SELECT * FROM facts WHERE project_id=?"
        args: list = [project_id]
        if category:
            sql += " AND category=?"
            args.append(category)
        if file_id:
            sql += " AND file_id=?"
            args.append(file_id)
        sql += " ORDER BY id LIMIT ? OFFSET ?"
        args += [limit, offset]
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
