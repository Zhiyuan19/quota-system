# -*- coding: utf-8 -*-
"""P7 设计助手对话 API：项目级会话持久化、多轮对话（带历史）、@ 引用输入文件、附件上传解析、确认生成。"""
import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile

from ..config import ALLOWED_EXTS, MAX_UPLOAD_MB, ext_kind
from ..db import now_iso
from ..schemas import ChatMessageIn
from ..services import planner
from ..services.ingest import _file_with_counts, parse_file_record, uploads_dir
from ..services.llm import llm_info
from ..services.project_context import referenced_files_context
from . import changesets as cs_api
from .assistant import _prepare

router = APIRouter(tags=["chat"])

CONFIRM_WORDS = {"确认", "确定", "应用", "应用吧", "生成", "生成吧", "执行", "好的", "好", "可以", "行", "ok", "yes", "确认生成", "确认并生成"}


def _require_project(db, conn, pid: str):
    row = conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not row:
        raise HTTPException(404, "project not found")
    return dict(row)


def _get_or_create_session(conn, pid: str) -> dict:
    row = conn.execute("SELECT * FROM chat_sessions WHERE project_id=? ORDER BY updated_at DESC LIMIT 1", (pid,)).fetchone()
    if row:
        return dict(row)
    sid = uuid.uuid4().hex[:16]
    ts = now_iso()
    conn.execute("INSERT INTO chat_sessions(id, project_id, title, created_at, updated_at) VALUES (?,?,?,?,?)",
                 (sid, pid, "设计助手对话", ts, ts))
    return dict(conn.execute("SELECT * FROM chat_sessions WHERE id=?", (sid,)).fetchone())


def _msg_out(row) -> dict:
    d = dict(row)
    meta = {}
    try:
        meta = json.loads(d.get("meta_json") or "{}")
    except Exception:
        meta = {}
    d["meta"] = meta if isinstance(meta, dict) else {}
    d.pop("meta_json", None)
    return d


def _append_message(conn, session_id: str, pid: str, role: str, content: str, meta: Optional[dict] = None) -> dict:
    ts = now_iso()
    cur = conn.execute(
        "INSERT INTO chat_messages(session_id, project_id, role, content, meta_json, created_at) VALUES (?,?,?,?,?,?)",
        (session_id, pid, role, content, json.dumps(meta or {}, ensure_ascii=False), ts),
    )
    conn.execute("UPDATE chat_sessions SET updated_at=? WHERE id=?", (ts, session_id))
    row = conn.execute("SELECT * FROM chat_messages WHERE id=?", (cur.lastrowid,)).fetchone()
    return _msg_out(row)


def _recent_history(conn, session_id: str, before_id: int, limit: int = 8) -> list[dict]:
    rows = conn.execute(
        "SELECT role, content, meta_json FROM chat_messages WHERE session_id=? AND id<? ORDER BY id DESC LIMIT ?",
        (session_id, before_id, limit),
    ).fetchall()
    out = []
    for r in reversed(rows):
        text = r["content"] or ""
        try:
            meta = json.loads(r["meta_json"] or "{}")
        except Exception:
            meta = {}
        if r["role"] == "assistant" and isinstance(meta, dict) and meta.get("ops") and not meta.get("applied_changeset_id"):
            # 让模型知道上一轮建议过哪些操作（若用户说“再加一条/改一下”可对照）
            text += "\n（上一条建议 ops：" + json.dumps(meta["ops"], ensure_ascii=False)[:1200] + "）"
        if r["role"] == "assistant" and isinstance(meta, dict) and meta.get("kind") == "upload":
            continue  # 附件解析回执是系统提示，不占模型对话历史
        if r["role"] in ("user", "assistant"):
            out.append({"role": r["role"], "content": text[:2600]})
    return out


def _mention_ids(text: str, files: list[dict], explicit: Optional[list[str]] = None) -> list[str]:
    """解析 @文件名（支持全名或不带扩展名的部分匹配），合并前端显式传入的引用 id。"""
    chosen: list[str] = []
    explicit = [x for x in (explicit or []) if x]
    by_id = {f["id"]: f for f in files}
    for fid in explicit:
        if fid in by_id and fid not in chosen:
            chosen.append(fid)
    # 按文件名长度降序匹配，避免短名抢先命中
    for f in sorted(files, key=lambda x: -len(x["filename"])):
        fn = f["filename"]
        stem = re.sub(r"\.[a-zA-Z0-9]{2,5}$", "", fn)
        if f"@{fn}" in text or (stem and f"@{stem}" in text):
            if f["id"] not in chosen:
                chosen.append(f["id"])
    # 宽松匹配："@四期方案" 这类前缀且唯一命中
    for m in re.finditer(r"@([^\s@，。；,;：:]+)", text):
        token = m.group(1).strip()
        if not token:
            continue
        hits = [f for f in files if token in f["filename"] or token in re.sub(r"\.[a-zA-Z0-9]{2,5}$", "", f["filename"])]
        if len(hits) == 1 and hits[0]["id"] not in chosen:
            chosen.append(hits[0]["id"])
    return chosen


def _apply_ops(request: Request, pid: str, ops: list[dict], name: str) -> dict:
    """用已确认的 ops 创建变更集并确定性写回生成图纸（复用 changesets 内部逻辑）。"""
    db = request.app.state.db
    base_plan, plan, stats, base_file_id, refs = cs_api._build_plan(db, pid, ops, True, None)
    if stats.get("errors") and stats.get("applied", 0) == 0:
        raise HTTPException(400, f"ops 无法应用：{stats['errors']}")
    cid = uuid.uuid4().hex[:16]
    ts = now_iso()
    summary = f"{name}：应用 {stats['applied']} 项操作"
    with db.session() as conn:
        conn.execute(
            "INSERT INTO change_sets(id, project_id, name, summary, ops_json, base_file_id, status, "
            "created_at, include_baseline, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (cid, pid, name[:120], summary, json.dumps(ops, ensure_ascii=False), base_file_id, "draft", ts, 1, ts),
        )
    applied = cs_api.apply_changeset(cid, request)
    return applied


@router.get("/projects/{project_id}/chat")
def get_chat(project_id: str, request: Request, session_id: Optional[str] = None, limit: int = Query(200, ge=1, le=500)):
    db = request.app.state.db
    with db.session() as conn:
        _require_project(db, conn, project_id)
        if session_id:
            row = conn.execute("SELECT * FROM chat_sessions WHERE id=? AND project_id=?", (session_id, project_id)).fetchone()
            if not row:
                raise HTTPException(404, "chat session not found")
            sess = dict(row)
        else:
            sess = _get_or_create_session(conn, project_id)
        rows = conn.execute(
            "SELECT * FROM chat_messages WHERE session_id=? ORDER BY id ASC LIMIT ?", (sess["id"], limit)
        ).fetchall()
        files = conn.execute("SELECT * FROM files WHERE project_id=? ORDER BY created_at", (project_id,)).fetchall()
        files_out = []
        for r in files:
            d = _file_with_counts(db, conn, r)
            files_out.append({"id": d["id"], "filename": d["filename"], "ext": d["ext"], "kind": d["kind"],
                              "status": d["status"], "fact_count": d.get("fact_count", 0)})
    return {
        "session_id": sess["id"], "project_id": project_id, "title": sess.get("title"),
        "messages": [_msg_out(r) for r in rows], "files": files_out,
    }


@router.post("/projects/{project_id}/chat/upload")
async def chat_upload(project_id: str, request: Request, files: list[UploadFile] = File(...),
                      session_id: Optional[str] = Query(None)):
    """聊天窗附件按钮：上传并同步解析（PDF/Word/PPT/表格/Visio/DWG 等），解析结果立刻进入项目事实模型与 @ 候选列表。"""
    if not files:
        raise HTTPException(400, "no files")
    db, data_dir = request.app.state.db, request.app.state.data_dir
    with db.session() as conn:
        _require_project(db, conn, project_id)
    uploaded = []
    for uf in files:
        filename = (uf.filename or "unnamed").strip()
        ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
        if ext not in ALLOWED_EXTS:
            raise HTTPException(400, f"不支持的扩展名: {ext or '(无)'} ({filename})")
        content = await uf.read()
        if len(content) > MAX_UPLOAD_MB * 1024 * 1024:
            raise HTTPException(413, f"文件超过 {MAX_UPLOAD_MB}MB 限制: {filename}")
        fid = uuid.uuid4().hex[:16]
        dest_dir = uploads_dir(data_dir) / project_id
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / f"{fid}{ext}").write_bytes(content)
        ts = now_iso()
        sha = hashlib.sha256(content).hexdigest()
        with db.session() as conn:
            conn.execute(
                "INSERT INTO files(id, project_id, filename, stored_name, ext, size, sha256, kind, status, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (fid, project_id, filename, f"{fid}{ext}", ext, len(content), sha, ext_kind(ext), "uploaded", ts),
            )
            conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (ts, project_id))
        uploaded.append({"id": fid, "filename": filename, "ext": ext, "size": len(content)})

    results = []
    for u in uploaded:
        try:
            res = parse_file_record(db, data_dir, request.app.state.manifest_path, u["id"])
        except Exception as e:
            res = {"file_id": u["id"], "status": "failed", "fact_count": 0, "block_count": 0, "error": str(e)[:200]}
        results.append({
            "id": u["id"], "filename": u["filename"], "status": res.get("status"),
            "fact_count": res.get("fact_count", 0), "block_count": res.get("block_count", 0),
            "error": res.get("error"), "drawing_mode": bool((res.get("meta") or {}).get("drawing_mode")),
        })

    # 在会话里留一条解析回执（不是模型回复）
    notes = []
    for r in results:
        st = r.get("status")
        if st == "parsed":
            notes.append(f"{r['filename']}（已解析，抽取 {r['fact_count']} 条事实）")
        elif st == "pending_conversion":
            notes.append(f"{r['filename']}（DWG 已提取版本/缩略图并做视觉摘要，{r['fact_count']} 条事实）")
        else:
            notes.append(f"{r['filename']}（{st}，{r.get('error') or '无事实'}）")
    with db.session() as conn:
        if session_id:
            row = conn.execute("SELECT * FROM chat_sessions WHERE id=? AND project_id=?", (session_id, project_id)).fetchone()
            sess = dict(row) if row else _get_or_create_session(conn, project_id)
        else:
            sess = _get_or_create_session(conn, project_id)
        msg = _append_message(conn, sess["id"], project_id, "assistant",
                              "已上传附件并解析：" + "；".join(notes) + "。后续可直接提问，也可用 @ 引用该文件。",
                              {"kind": "upload", "files": results})
    return {"session_id": sess["id"], "files": results, "message": msg}


@router.post("/projects/{project_id}/chat/messages")
def chat_send(project_id: str, payload: ChatMessageIn, request: Request):
    """发送一条对话：多轮历史 + @ 引用文件 → 模型规划 → 返回用户消息与助手消息（ops 待确认）。"""
    db = request.app.state.db
    text = (payload.message or "").strip()
    if not text:
        raise HTTPException(400, "message 不能为空")
    pending_confirm = None
    with db.session() as conn:
        _require_project(db, conn, project_id)
        if payload.session_id:
            row = conn.execute("SELECT * FROM chat_sessions WHERE id=? AND project_id=?", (payload.session_id, project_id)).fetchone()
            if not row:
                raise HTTPException(404, "chat session not found")
            sess = dict(row)
        else:
            sess = _get_or_create_session(conn, project_id)
        files = [dict(r) for r in conn.execute(
            "SELECT id, filename, kind, status FROM files WHERE project_id=? ORDER BY created_at", (project_id,)).fetchall()]
        ref_ids = _mention_ids(text, files, payload.referenced_file_ids)
        ref_names = [f["filename"] for f in files if f["id"] in ref_ids]
        user_msg = _append_message(conn, sess["id"], project_id, "user", text,
                                   {"referenced_file_ids": ref_ids, "referenced_files": ref_names})
        # 会话标题：首条用户消息
        cnt = conn.execute("SELECT COUNT(*) c FROM chat_messages WHERE session_id=? AND role='user'", (sess["id"],)).fetchone()["c"]
        if cnt == 1:
            conn.execute("UPDATE chat_sessions SET title=? WHERE id=?", (text.replace("\n", " ")[:40], sess["id"]))

        # 「确认/生成」快捷路径：上一条助手建议带 ops 且尚未应用 → 记下来，提交本次事务后再复用（不在写事务内再开连接）
        short = re.sub(r"[\s，。！!,.]+", "", text).lower()
        if short in CONFIRM_WORDS:
            last = conn.execute(
                "SELECT * FROM chat_messages WHERE session_id=? AND role='assistant' ORDER BY id DESC LIMIT 1", (sess["id"],)
            ).fetchone()
            if last:
                lm = _msg_out(last)["meta"]
                if lm.get("ops") and not lm.get("applied_changeset_id"):
                    pending_confirm = {"message_id": last["id"], "meta": lm, "session_id": sess["id"],
                                       "title": lm.get("title") or sess.get("title") or "设计变更"}
        history = [] if pending_confirm else _recent_history(conn, sess["id"], before_id=user_msg["id"], limit=8)
        sess_title = sess.get("title") or text[:40]

    if pending_confirm:
        try:
            cs_app = _apply_ops(request, project_id, pending_confirm["meta"]["ops"],
                                f"AI助手：{str(pending_confirm['title'])[:40]}")
        except HTTPException as e:
            with db.session() as conn:
                err = _append_message(conn, pending_confirm["session_id"], project_id, "assistant",
                                      f"生成失败：{e.detail}", {"kind": "error", "error": str(e.detail)})
            return {"session_id": pending_confirm["session_id"], "user_message": user_msg, "assistant_message": err}
        v = (cs_app.get("validation") or {}).get("summary") or {}
        lm = dict(pending_confirm["meta"])
        lm.update({"applied": True, "applied_changeset_id": cs_app["id"], "changeset_id": cs_app["id"],
                   "output_name": cs_app.get("output_name"),
                   "editor_url": f"/editor?cid={cs_app['id']}&project={project_id}"})
        with db.session() as conn:
            conn.execute("UPDATE chat_messages SET meta_json=? WHERE id=?",
                         (json.dumps(lm, ensure_ascii=False), pending_confirm["message_id"]))
            msg = _append_message(
                conn, pending_confirm["session_id"], project_id, "assistant",
                f"已按上一条建议生成图纸：{cs_app.get('output_name')}（校验 {v.get('passed', 0)}/{v.get('total', 0)} 通过）。可在下方「打开编辑器」查看或继续在线编辑。",
                {"kind": "applied", "changeset_id": cs_app["id"], "output_name": cs_app.get("output_name"),
                 "editor_url": f"/editor?cid={cs_app['id']}&project={project_id}", "validation": v})
        return {"session_id": pending_confirm["session_id"], "user_message": user_msg, "assistant_message": msg,
                "applied": True,
                "changeset": {"id": cs_app["id"], "status": cs_app.get("status"),
                              "output_name": cs_app.get("output_name"),
                              "validation": cs_app.get("validation", {}).get("summary"),
                              "editor_url": f"/editor?cid={cs_app['id']}&project={project_id}"}}

    # 准备事实模型上下文 & @ 引用文件补充内容
    data, model, ctx, base_plan = _prepare(request, project_id, payload.base_file_id, True)
    filenames = [f.get("filename") for f in data.get("files") or []]
    extra_ctx = referenced_files_context(data, ref_ids) if ref_ids else ""
    try:
        draft = planner.plan_changes(text, ctx, base_plan, filenames, model=payload.model,
                                     history=history, extra_context=extra_ctx)
    except Exception as e:
        draft = {"ok": False, "error": f"{e}"[:400]}

    with db.session() as conn:
        if not draft.get("ok"):
            err = draft.get("error") or "模型调用失败"
            msg = _append_message(conn, sess["id"], project_id, "assistant", f"模型调用失败：{err}",
                                  {"kind": "error", "error": err})
            return {"session_id": sess["id"], "user_message": user_msg, "assistant_message": msg, "error": err}
        content = draft.get("reply") or ("已生成变更建议（%d 项）" % len(draft.get("ops") or []))
        meta = {
            "kind": "draft", "title": sess_title,
            "ops": draft.get("ops") or [], "assumptions": draft.get("assumptions") or [],
            "questions": draft.get("questions") or [], "preflight_issues": draft.get("preflight_issues") or [],
            "citation_warnings": draft.get("citation_warnings") or [],
            "diff": draft.get("diff"), "plan_validation": {
                "ok": (draft.get("plan_validation") or {}).get("ok"),
                "summary": (draft.get("plan_validation") or {}).get("summary"),
                "errors": (draft.get("plan_validation") or {}).get("errors") or [],
            },
            "apply_stats": draft.get("apply_stats"),
            "model": draft.get("model"), "elapsed": draft.get("elapsed"),
            "usage": draft.get("usage"), "repair_rounds": draft.get("repair_rounds"),
            "referenced_file_ids": ref_ids, "referenced_files": ref_names,
            "context_chars": len(ctx), "referenced_context_chars": len(extra_ctx),
            "history_turns": len(history), "applied": False,
        }
        msg = _append_message(conn, sess["id"], project_id, "assistant", content, meta)
    return {"session_id": sess["id"], "user_message": user_msg, "assistant_message": msg,
            "referenced_files": ref_names}


@router.post("/chat/messages/{message_id}/apply")
def chat_apply(message_id: int, request: Request):
    """确认某条助手消息里的 ops：创建变更集并写回生成图纸，更新该消息状态并追加一条回执。"""
    db = request.app.state.db
    with db.session() as conn:
        row = conn.execute("SELECT * FROM chat_messages WHERE id=?", (message_id,)).fetchone()
        if not row:
            raise HTTPException(404, "message not found")
        msg = _msg_out(row)
        meta = dict(msg["meta"])
        if meta.get("kind") not in (None, "draft") or not meta.get("ops"):
            raise HTTPException(400, "该消息没有可应用的变更操作")
        pid = msg["project_id"]
        sess_row = conn.execute("SELECT * FROM chat_sessions WHERE id=?", (msg["session_id"],)).fetchone()
        sess = dict(sess_row) if sess_row else _get_or_create_session(conn, pid)
        if meta.get("applied_changeset_id"):
            out_name = meta.get("output_name")
            # 已应用过：幂等返回
            return {"already_applied": True, "message": msg,
                    "changeset": {"id": meta["applied_changeset_id"], "output_name": out_name,
                                  "editor_url": f"/editor?cid={meta['applied_changeset_id']}&project={pid}"}}
    title = meta.get("title") or sess.get("title") or "设计变更"
    name = f"AI助手：{str(title)[:40]}"
    cs_app = _apply_ops(request, pid, meta["ops"], name)
    v = (cs_app.get("validation") or {}).get("summary") or {}
    with db.session() as conn:
        meta.update({"applied": True, "applied_changeset_id": cs_app["id"], "changeset_id": cs_app["id"],
                     "output_name": cs_app.get("output_name"),
                     "editor_url": f"/editor?cid={cs_app['id']}&project={pid}"})
        conn.execute("UPDATE chat_messages SET meta_json=? WHERE id=?",
                     (json.dumps(meta, ensure_ascii=False), message_id))
        receipt = _append_message(
            conn, msg["session_id"], pid, "assistant",
            f"已按你的确认生成图纸：{cs_app.get('output_name')}（校验 {v.get('passed', 0)}/{v.get('total', 0)} 通过）。可在下方「打开编辑器」查看或继续在线编辑。",
            {"kind": "applied", "changeset_id": cs_app["id"], "output_name": cs_app.get("output_name"),
             "editor_url": f"/editor?cid={cs_app['id']}&project={pid}", "validation": v},
        )
        updated_row = conn.execute("SELECT * FROM chat_messages WHERE id=?", (message_id,)).fetchone()
    return {"already_applied": False, "message": _msg_out(updated_row), "assistant_message": receipt,
            "changeset": cs_app, "editor_url": f"/editor?cid={cs_app['id']}&project={pid}"}
