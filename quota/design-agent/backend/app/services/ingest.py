# -*- coding: utf-8 -*-
"""文件入库与解析编排：解析 → 文档块落库 → 事实抽取 → 状态更新。"""
import json
import os
from pathlib import Path

from ..config import P3_EXTS, SUPPORTED_PARSE_EXTS
from ..db import now_iso
from .cad_extract import parse_dwg, parse_dxf
from .drawing_extract import extract_drawing_facts, looks_like_design_drawing
from .facts import FactDraft, extract_facts
from .generic_facts import generic_extract_facts
from .parsers import ParseError, parse_file
from .rack_elevation import extract_rack_elevation_facts
from .vision import vision_extract_topology
from .visio_extract import parse_visio_file

CAD_VISION_PROMPT = """这是一张 CAD 图纸（机房平面布置图 / 网络拓扑图）的缩略图。请识别图中可见的文字、机柜/设备与连线关系，只输出 JSON，不要解释：
{"summary":"用 1-3 句中文描述图中画了什么（机房、机柜/设备布局、组网关系）",
 "nodes":["图中出现的机房名、机柜号、设备名、区域名称（保持原文）"],
 "edges":["设备A → 设备B（连线/端口标注）"]}
看不清的内容不要猜测，保持图中原文。"""


def uploads_dir(data_dir: Path) -> Path:
    p = Path(data_dir) / "uploads"
    p.mkdir(parents=True, exist_ok=True)
    return p


def file_abs_path(data_dir: Path, project_id: str, stored_name: str) -> Path:
    return uploads_dir(data_dir) / project_id / stored_name


def _file_with_counts(db, conn, file_row):
    d = db.row_to_dict(file_row)
    d["fact_count"] = conn.execute("SELECT COUNT(*) c FROM facts WHERE file_id=?", (d["id"],)).fetchone()["c"]
    d["document_count"] = conn.execute("SELECT COUNT(*) c FROM documents WHERE file_id=?", (d["id"],)).fetchone()["c"]
    return d


def _parse_by_format(path: Path, ext: str, data_dir: Path, file_id: str, manifest_path: Path):
    preview_dir = Path(data_dir) / "previews"
    if ext in (".vsdx", ".vsdm", ".vsd"):
        return parse_visio_file(path, ext, preview_dir=preview_dir, file_id=file_id,
                                convert_cache_dir=Path(data_dir) / "converted")
    if ext == ".dxf":
        return parse_dxf(path)
    if ext == ".dwg":
        return parse_dwg(path, preview_dir=preview_dir, file_id=file_id)
    return parse_file(path, ext)


def _drawing_extra_facts(parsed) -> list[FactDraft]:
    """Visio 拓扑 / CAD 文本 → 事实（带置信度与图元定位）。"""
    out: list[FactDraft] = []
    topo = parsed.meta.get("topology")
    if topo:
        for n in (topo.get("nodes") or [])[:600]:
            val = {"page": n.get("page"), "shape_id": n.get("shape_id"), "text": n.get("text"),
                   "master": n.get("master"), "x": n.get("x"), "y": n.get("y")}
            out.append(FactDraft(
                category="topology_node", name=(n.get("text") or "")[:120],
                value=json.dumps(val, ensure_ascii=False),
                evidence=f"visio:page:{n.get('page')}/shape:{n.get('shape_id')}", confidence=0.9,
            ))
        for e in (topo.get("edges") or [])[:1000]:
            name = f"{(e.get('src') or e.get('src_id') or '')} → {(e.get('dst') or e.get('dst_id') or '')}"[:200]
            out.append(FactDraft(
                category="topology_edge", name=name,
                value=json.dumps(e, ensure_ascii=False),
                evidence=f"visio:page:{e.get('page')}/connect:{e.get('connector_id')}", confidence=0.85,
            ))
    for b in parsed.blocks:
        if b.block_type == "cad_text":
            out.append(FactDraft(
                category="cad_text", name=str(b.meta.get("layer") or "CAD文字")[:120],
                value=json.dumps({"text": b.text, **(b.meta or {})}, ensure_ascii=False)[:4000],
                evidence=b.locator, confidence=0.8,
            ))
        elif b.block_type == "cad_summary":
            out.append(FactDraft(category="drawing_meta", name="CAD摘要", value=b.text,
                                 evidence=b.locator, confidence=0.9))
    if parsed.meta.get("needs_conversion"):
        out.append(FactDraft(
            category="drawing_meta", name="DWG待转换",
            value=json.dumps({"dwg_version": parsed.meta.get("dwg_version"),
                              "dwg_release": parsed.meta.get("dwg_release"),
                              "hint": parsed.meta.get("converter_hint")}, ensure_ascii=False),
            evidence="cad:dwg", confidence=0.9,
        ))
    return out


def parse_file_record(db, data_dir: Path, manifest_path: Path, file_id: str) -> dict:
    """解析单个文件；同步执行，便于测试与本地单机使用。"""
    with db.session() as conn:
        row = conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
        if not row:
            raise KeyError(f"file not found: {file_id}")
        f = dict(row)
        ext = f["ext"].lower()
        if ext not in SUPPORTED_PARSE_EXTS:
            msg = "P3 视觉阶段待接：图片需 OCR/VLM 识别（图纸格式 vsd/vsdx/dwg/dxf 已支持）"
            conn.execute("UPDATE files SET status=?, error=?, parsed_at=? WHERE id=?",
                         ("pending_p3" if ext in P3_EXTS else "unsupported", msg, now_iso(), file_id))
            return {"file_id": file_id, "status": "pending_p3" if ext in P3_EXTS else "unsupported",
                    "kind": f["kind"], "block_count": 0, "fact_count": 0, "meta": {}, "error": msg}
        conn.execute("UPDATE files SET status=?, error=NULL WHERE id=?", ("parsing", file_id))

    path = file_abs_path(data_dir, f["project_id"], f["stored_name"])
    try:
        parsed = _parse_by_format(path, ext, data_dir, file_id, manifest_path)
    except ParseError as e:
        with db.session() as conn:
            conn.execute("UPDATE files SET status=?, error=?, parsed_at=? WHERE id=?",
                         ("failed", str(e), now_iso(), file_id))
        return {"file_id": file_id, "status": "failed", "kind": f["kind"],
                "block_count": 0, "fact_count": 0, "meta": {}, "error": str(e)}

    # 结构化图纸抽取（仅 xlsx 且命中模板角色）
    drawing_mode = False
    rulepack_input = False
    facts = extract_facts(parsed, f["filename"])
    facts.extend(_drawing_extra_facts(parsed))
    generic_tables: list[dict] = []
    generic_fact_count = 0
    if ext == ".xlsx":
        try:
            from .rulepack_input import looks_like_rulepack_input, extract_rulepack_input_facts
            if looks_like_rulepack_input(path):
                # 迁移包自带的规则内核输入表（完整设计表 / 设备清单+机架正视）：
                # 用规则内核解析器抽 device / rack_device / rack_slot，衔接「聚合基线 + 按规则默认生成」
                rulepack_input = True
                rp_facts = extract_rulepack_input_facts(path)
                facts.extend(rp_facts)
                parsed.meta["rulepack_input"] = True
                parsed.meta["rulepack_fact_count"] = len(rp_facts)
            elif Path(manifest_path).exists() and looks_like_design_drawing(path, Path(manifest_path)):
                drawing_mode = True
                facts.extend(extract_drawing_facts(path, Path(manifest_path)))
        except Exception as e:
            parsed.meta["drawing_extract_error"] = str(e)

    # 通用结构化表抽取：对所有支持格式都执行（与文件名 / sheet 名无关，内容驱动）。
    # 标准设计图纸（drawing_mode）已有专属抽取，不再叠加通用事实，避免功耗表/引用表重复计列；
    # 规则内核输入表（rulepack_input）同样走专属抽取；其余文件走通用抽取。
    if not drawing_mode and not rulepack_input:
        try:
            generic_tables, gfacts = generic_extract_facts(path, ext)
            if gfacts:
                facts.extend(gfacts)
                generic_fact_count = len(gfacts)
        except Exception as e:
            parsed.meta["generic_extract_error"] = str(e)[:300]
    parsed.meta["generic_tables"] = generic_tables
    parsed.meta["generic_fact_count"] = generic_fact_count

    # 机柜立面图（PDF 设备面板图 / 硬件设备摆放图）：按矢量文字+图元还原每台设备的真实 U 位，
    # 补 rack_device（含原有/相关设备）与 rack_slot 事实，机柜正视图据此按真实机位渲染。
    elevation_fact_count = 0
    if not drawing_mode and ext == ".pdf":
        try:
            efs = extract_rack_elevation_facts(path)
            if efs:
                facts.extend(efs)
                elevation_fact_count = len(efs)
        except Exception as e:
            parsed.meta["elevation_extract_error"] = str(e)[:300]
    parsed.meta["elevation_fact_count"] = elevation_fact_count

    # DWG 没有可用的矢量文字（未配置/未找到转换器）：自动对文件内嵌缩略图做一次 VLM 视觉摘要。
    # 若已成功转 DXF（有矢量图层/文字事实），则不再跑缩略图视觉，避免低清摘要与矢量事实重复。
    needs_conv = bool(parsed.meta.get("needs_conversion"))
    if ext == ".dwg" and needs_conv and os.environ.get("DESIGN_AGENT_AUTO_VISION", "1") not in ("0", "false", "False"):
        thumb = parsed.meta.get("preview_path")
        if thumb and Path(thumb).exists():
            try:
                vis = vision_extract_topology(Path(thumb), CAD_VISION_PROMPT, max_tokens=4000)
                parsed.meta["vision"] = {
                    "status": vis.get("status"), "model": vis.get("model"),
                    "node_count": len(vis.get("nodes") or []), "edge_count": len(vis.get("edges") or []),
                    "summary": (vis.get("summary") or "")[:300],
                    "elapsed": vis.get("elapsed"),
                }
                if vis.get("status") == "ok" and (vis.get("summary") or vis.get("nodes") or vis.get("edges")):
                    facts.append(FactDraft(
                        category="vision_summary", name=f["filename"][:120],
                        value=json.dumps({"summary": vis.get("summary") or "",
                                          "nodes": (vis.get("nodes") or [])[:30],
                                          "edges": (vis.get("edges") or [])[:30],
                                          "model": vis.get("model")},
                                         ensure_ascii=False)[:4000],
                        evidence="vision:dwg_embedded_thumbnail", confidence=0.65,
                    ))
                elif vis.get("status") not in ("ok", "not_configured"):
                    parsed.meta["vision_error"] = (vis.get("message") or "")[:200]
            except Exception as e:
                parsed.meta["vision_error"] = str(e)[:200]

    topo = parsed.meta.get("topology")
    meta = {
        "kind": parsed.kind,
        "drawing_mode": drawing_mode,
        "rulepack_input": rulepack_input,
        "block_count": len(parsed.blocks),
        "fact_count": len(facts),
        "generic_table_count": len(generic_tables),
        "generic_fact_count": generic_fact_count,
        "parser_meta": parsed.meta,
        "topology_summary": topo.get("stats") if isinstance(topo, dict) else None,
    }
    final_status = "pending_conversion" if needs_conv else "parsed"
    err = parsed.meta.get("converter_hint") if needs_conv else None

    with db.session() as conn:
        conn.execute("DELETE FROM documents WHERE file_id=?", (file_id,))
        conn.execute("DELETE FROM facts WHERE file_id=?", (file_id,))
        conn.executemany(
            "INSERT INTO documents(file_id, project_id, locator, block_type, text, meta) VALUES (?,?,?,?,?,?)",
            [(file_id, f["project_id"], b.locator, b.block_type, b.text[:8000],
              json.dumps(b.meta, ensure_ascii=False, default=str)) for b in parsed.blocks],
        )
        ts = now_iso()
        conn.executemany(
            "INSERT INTO facts(project_id, file_id, category, name, value, evidence, confidence, status, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            [(f["project_id"], file_id, d.category, d.name[:255], d.value[:8000], d.evidence, float(d.confidence),
              "extracted", ts) for d in facts],
        )
        conn.execute(
            "UPDATE files SET status=?, error=?, parsed_at=?, parse_meta=? WHERE id=?",
            (final_status, err, ts, json.dumps(meta, ensure_ascii=False, default=str), file_id),
        )
        conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (ts, f["project_id"]))

    return {
        "file_id": file_id, "status": final_status, "kind": parsed.kind,
        "block_count": len(parsed.blocks), "fact_count": len(facts),
        "meta": {"drawing_mode": drawing_mode, "parser_meta": parsed.meta,
                 "generic_table_count": len(generic_tables),
                 "generic_fact_count": generic_fact_count,
                 "topology_summary": meta["topology_summary"]},
        "error": err,
    }
