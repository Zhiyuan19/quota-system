# -*- coding: utf-8 -*-
"""P3 Visio 图纸解析：.vsdx 原生 OPC/XML 解析（节点/连接线/页面）；.vsd 通过本机 Visio 只读转为 .vsdm 包再解析。"""
import hashlib
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from .parsers import ParsedBlock, ParsedDocument, ParseError

NS = "http://schemas.microsoft.com/office/visio/2012/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _local(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _clean_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\u00a0", " ")).strip()


def _float(v, default=0.0):
    try:
        return float(v)
    except Exception:
        return default


# ------------------------------------------------------------------ 转换 .vsd → .vsdm 包（可当 vsdx 解包）
def convert_vsd_to_package(vsd_path: Path, cache_path: Path) -> Path:
    """用本机 Visio COM 把旧 .vsd 无界面另存为 .vsdm（OPC zip 包，XML 结构与 vsdx 相同）。
    注意：源文件若带 VB 宏，Visio 不允许存为 macro-free 的 .vsdx，因此存 .vsdm 再解析。"""
    vsd_path = Path(vsd_path)
    cache_path = Path(cache_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists() and cache_path.stat().st_size > 0:
        return cache_path
    try:
        import pythoncom
        import win32com.client
    except Exception as e:
        raise ParseError(f"Visio COM 不可用（仅 Windows + 本机 Visio 可转 .vsd）: {e}") from e
    tmp = tempfile.mkdtemp(prefix="visio_conv_")
    try:
        local_src = os.path.join(tmp, "input.vsd")
        local_out = os.path.join(tmp, "output.vsdm")
        shutil.copyfile(str(vsd_path), local_src)
        pythoncom.CoInitialize()
        app = None
        doc = None
        try:
            app = win32com.client.DispatchEx("Visio.InvisibleApp")
            try:
                app.AlertResponse = 1
            except Exception:
                pass
            try:
                app.EventsEnabled = False
            except Exception:
                pass
            try:
                app.ScreenUpdating = False
            except Exception:
                pass
            # visOpenHidden(64) | visOpenRO(2) | visOpenDontList(128) | visOpenMacrosDisabled(256) | visOpenNoWorkspace(1024)
            doc = app.Documents.OpenEx(local_src, 64 + 2 + 128 + 256 + 1024)
            doc.SaveAs(local_out)
            if not os.path.exists(local_out) or os.path.getsize(local_out) == 0:
                raise ParseError("Visio 另存 .vsdm 失败（未生成文件）")
            shutil.copyfile(local_out, str(cache_path))
            return cache_path
        finally:
            try:
                if doc is not None:
                    doc.Close()
            except Exception:
                pass
            try:
                if app is not None:
                    app.Quit()
            except Exception:
                pass
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
    except ParseError:
        raise
    except Exception as e:
        raise ParseError(f"Visio .vsd 转换失败: {e}") from e
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ vsdx/vsdm 解析
def _page_list(zf: zipfile.ZipFile):
    names = set(zf.namelist())
    rels = {}
    if "visio/pages/_rels/pages.xml.rels" in names:
        root = ET.fromstring(zf.read("visio/pages/_rels/pages.xml.rels"))
        for rel in root.iter():
            if _local(rel.tag) == "Relationship":
                rels[rel.attrib.get("Id")] = rel.attrib.get("Target")
    pages = []
    if "visio/pages/pages.xml" in names:
        root = ET.fromstring(zf.read("visio/pages/pages.xml"))
        idx = 0
        for el in root.iter():
            if _local(el.tag) != "Page":
                continue
            name = el.attrib.get("Name") or el.attrib.get("NameU") or f"Page-{idx + 1}"
            target = None
            for child in el.iter():
                if _local(child.tag) == "Rel":
                    rid = child.attrib.get(f"{{{NS_R}}}id") or child.attrib.get("id")
                    if rid in rels:
                        target = rels[rid]
                        break
            if not target:
                idx += 1
                target = f"page{idx}.xml"
            t = target.replace("../", "")
            t = t if t.startswith("visio/pages/") else "visio/pages/" + t.split("/")[-1]
            if t in names:
                pages.append({"name": name, "file": t,
                              "background": el.attrib.get("Background") == "1"})
    if not pages:
        for n in sorted(names):
            m = re.match(r"visio/pages/page(\d+)\.xml$", n)
            if m:
                pages.append({"name": f"页{m.group(1)}", "file": n, "background": False})
    return pages


def extract_topology_from_vsdx(vsdx_path: Path, max_nodes: int = 2000, max_edges: int = 3000) -> dict:
    """解析 vsdx/vsdm：返回 {pages, nodes, edges, stats}。"""
    vsdx_path = Path(vsdx_path)
    try:
        zf = zipfile.ZipFile(vsdx_path)
    except Exception as e:
        raise ParseError(f"不是有效的 vsdx/vsdx 包: {e}") from e

    pages = _page_list(zf)
    nodes, edges = [], []
    page_summaries = []
    for pg in pages:
        if pg.get("background"):
            # 背景页通常是水印/边框；仍解析但不作为主拓扑
            pass
        try:
            xml_bytes = zf.read(pg["file"])
            root = ET.fromstring(xml_bytes)
        except Exception:
            continue
        shapes = {}
        for el in root.iter():
            if _local(el.tag) != "Shape":
                continue
            sid = el.attrib.get("ID") or el.attrib.get("Id")
            if not sid:
                continue
            cells = {}
            text_parts = []
            has_children = False
            for ch in list(el):
                lt = _local(ch.tag)
                if lt == "Cell":
                    cells[ch.attrib.get("N", "")] = ch.attrib.get("V", "")
                elif lt == "Text":
                    text_parts.append("".join(ch.itertext()))
                elif lt == "Shapes":
                    has_children = True
            shapes[sid] = {
                "id": sid,
                "text": _clean_text(" ".join(text_parts)),
                "type": el.attrib.get("Type", "Shape"),
                "master": el.attrib.get("Master", ""),
                "cells": cells,
                "has_children": has_children,
            }
        # connects
        connector_targets: dict[str, dict[str, set]] = {}
        for el in root.iter():
            if _local(el.tag) != "Connect":
                continue
            fs = el.attrib.get("FromSheet")
            ts = el.attrib.get("ToSheet")
            fc = el.attrib.get("FromCell", "")
            if not fs or not ts or fs == ts:
                continue
            endpoint = "begin" if fc.lower().startswith("begin") else ("end" if fc.lower().startswith("end") else "other")
            connector_targets.setdefault(fs, {"begin": set(), "end": set(), "other": set()})[endpoint].add(ts)

        connectors = set(connector_targets.keys())
        # 1D  connector shapes with BeginX cell also treated as connectors
        for sid, sh in shapes.items():
            if "BeginX" in sh["cells"] and "EndX" in sh["cells"]:
                connectors.add(sid)

        page_nodes = {}
        for sid, sh in shapes.items():
            if sid in connectors or not sh["text"]:
                continue
            # 过滤纯符号/过短/页码类
            txt = sh["text"]
            if len(txt) < 2:
                continue
            cells = sh["cells"]
            node = {
                "page": pg["name"], "shape_id": sid, "text": txt[:200],
                "master": sh["master"], "type": sh["type"],
                "x": round(_float(cells.get("PinX")), 3),
                "y": round(_float(cells.get("PinY")), 3),
                "w": round(_float(cells.get("Width")), 3),
                "h": round(_float(cells.get("Height")), 3),
            }
            page_nodes[sid] = node

        page_edges = []
        for cid, targets in connector_targets.items():
            begins = sorted(targets["begin"])
            ends = sorted(targets["end"])
            if not begins or not ends:
                # 某些连接线只记录同侧 glued 点，取 distinct targets 兜底
                allt = sorted(set(begins + ends + sorted(targets["other"])))
                if len(allt) < 2:
                    continue
                begins, ends = [allt[0]], [allt[1]]
            # 取第一个有效目标；若端点挂在无文本组上，尝试取组内子 shape？这里保留 id，名称留空
            src_id, dst_id = begins[0], ends[0]
            if src_id == dst_id:
                continue
            src_text = (page_nodes.get(src_id) or shapes.get(src_id, {})).get("text", "")
            dst_text = (page_nodes.get(dst_id) or shapes.get(dst_id, {})).get("text", "")
            if not src_text and not dst_text:
                continue
            label = shapes.get(cid, {}).get("text", "")
            edge = {
                "page": pg["name"], "connector_id": cid,
                "src_id": src_id, "dst_id": dst_id,
                "src": src_text[:200], "dst": dst_text[:200], "label": label[:120],
            }
            page_edges.append(edge)

        # 纳入节点（去重：同一 page 同 shape 唯一）
        for n in page_nodes.values():
            if len(nodes) < max_nodes:
                nodes.append(n)
        for e in page_edges:
            if len(edges) < max_edges:
                edges.append(e)
        page_summaries.append({
            "name": pg["name"], "background": pg.get("background", False),
            "shapes": len(shapes), "nodes": len(page_nodes), "edges": len(page_edges),
        })
    try:
        zf.close()
    except Exception:
        pass
    return {
        "pages": page_summaries,
        "nodes": nodes,
        "edges": edges,
        "stats": {"page_count": len(pages), "node_count": len(nodes), "edge_count": len(edges)},
    }


def extract_thumbnail(vsdx_path: Path, out_dir: Path, file_id: str) -> str | None:
    """提取 vsdx/vsdm 自带缩略图（docProps/thumbnail.* 或 media 下最大 png/jpeg）供 UI 预览。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        zf = zipfile.ZipFile(vsdx_path)
        names = zf.namelist()
        candidates = [n for n in names if "thumbnail" in n.lower() and re.search(r"\.(png|jpe?g)$", n, re.I)]
        if not candidates:
            candidates = [n for n in names if n.startswith("visio/media/") and re.search(r"\.(png|jpe?g)$", n, re.I)]
        if not candidates:
            return None
        pick = max(candidates, key=lambda n: zf.getinfo(n).file_size)
        ext = Path(pick).suffix.lower() or ".png"
        dest = out_dir / f"{file_id}_thumb{ext}"
        dest.write_bytes(zf.read(pick))
        zf.close()
        return str(dest)
    except Exception:
        return None


def parse_visio_file(path: Path, ext: str, preview_dir: Path | None = None, file_id: str = "file",
                     convert_cache_dir: Path | None = None) -> ParsedDocument:
    """解析 .vsdx/.vsdm/.vsd → ParsedDocument（block 为节点/连接线，meta.topology 为结构化拓扑）。"""
    path = Path(path)
    ext = ext.lower()
    package_path = path
    converted = False
    if ext == ".vsd":
        cache_dir = Path(convert_cache_dir or (path.parent / "_converted"))
        sha = hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()[:12]
        cache_path = cache_dir / f"{path.stem}_{sha}.vsdm"
        package_path = convert_vsd_to_package(path, cache_path)
        converted = True
    topology = extract_topology_from_vsdx(package_path)
    thumb = None
    if preview_dir is not None:
        thumb = extract_thumbnail(package_path, preview_dir, file_id)
    doc = ParsedDocument(kind="drawing", meta={
        "format": "visio",
        "source_ext": ext,
        "converted_from_vsd": converted,
        "topology": topology,
        "preview_path": thumb,
    })
    for pg in topology["pages"]:
        page_nodes = [n for n in topology["nodes"] if n["page"] == pg["name"]]
        page_edges = [e for e in topology["edges"] if e["page"] == pg["name"]]
        if page_nodes:
            doc.blocks.append(ParsedBlock(
                locator=f"visio:page:{pg['name']}", block_type="visio_page",
                text=f"页面 {pg['name']}：{len(page_nodes)} 个设备节点，{len(page_edges)} 条连接线",
                meta=pg,
            ))
        for n in page_nodes:
            doc.blocks.append(ParsedBlock(
                locator=f"visio:page:{n['page']}/shape:{n['shape_id']}",
                block_type="visio_node", text=n["text"],
                meta={"page": n["page"], "shape_id": n["shape_id"], "x": n["x"], "y": n["y"]},
            ))
        for e in page_edges:
            doc.blocks.append(ParsedBlock(
                locator=f"visio:page:{e['page']}/connect:{e['connector_id']}",
                block_type="visio_edge",
                text=f"{e['src'] or e['src_id']} → {e['dst'] or e['dst_id']}" + (f"（{e['label']}）" if e.get("label") else ""),
                meta={"page": e["page"], "connector_id": e["connector_id"],
                      "src_id": e["src_id"], "dst_id": e["dst_id"],
                      "src": e["src"], "dst": e["dst"], "label": e.get("label", "")},
            ))
    return doc
