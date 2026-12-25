# -*- coding: utf-8 -*-
"""P3 CAD 图纸解析：DXF（ezdxf 直接解析文本/图层/块引用）；DWG（提取版本/缩略图，转换器可用时转 DXF 再解析）。

DWG→DXF 转换器解析顺序（任一可用即转换，失败自动回退下一个）：
1. 环境变量 `DESIGN_AGENT_DWG_CONVERTER`（可读 design-agent/.env）：命令模板，支持 `{in}` `{out}` 占位；
   不含占位时按 `<cmd> <in> <out>` 调用。
2. 本机 PATH / 常见安装位置的 `dwg2dxf`（GNU LibreDWG）。
3. Windows 后端：经 `wsl.exe` 调用 WSL 内的 `scripts/dwg_convert_wsl.sh`（脚本自动把 Windows 路径转成 WSL 路径）。
"""
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..config import DESIGN_AGENT_DIR
from .parsers import ParsedBlock, ParsedDocument, ParseError

DWG_VERSIONS = {
    "AC1009": "R11/R12", "AC1012": "R13", "AC1014": "R14", "AC1015": "AutoCAD 2000",
    "AC1018": "AutoCAD 2004", "AC1021": "AutoCAD 2007", "AC1024": "AutoCAD 2010",
    "AC1027": "AutoCAD 2013", "AC1032": "AutoCAD 2018",
}

WSL_CONVERT_SCRIPT = DESIGN_AGENT_DIR / "scripts" / "dwg_convert_wsl.sh"
LOCAL_DWG2DXF_CANDIDATES = (
    "/usr/local/bin/dwg2dxf", "/usr/bin/dwg2dxf", "/opt/libredwg/bin/dwg2dxf",
    "/opt/design-agent-tools/bin/dwg2dxf",
)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\u00a0", " ")).strip()


MAX_CAD_ENTRIES = 3000
LAYOUT_BLOCK_NAMES = {"*model_space", "*paper_space", "*model space", "*paper space"}
_NUMERIC_TEXT_RE = re.compile(r"^[-+]?\d+(?:\.\d+)?$")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def parse_dxf(path: Path) -> ParsedDocument:
    import ezdxf
    recovered = False
    try:
        doc = ezdxf.readfile(str(path))
    except Exception as e:
        # LibreDWG 等转换器产出的 DXF 可能有结构瑕疵（缺 OBJECTS/EOF 等），用 recover 兜底读取
        try:
            from ezdxf import recover
            doc, auditor = recover.readfile(str(path))
            recovered = True
        except Exception:
            raise ParseError(f"DXF 打开失败: {e}") from e
    msp = doc.modelspace()

    # 容器：模型空间 + 块定义。DWG 转出的 DXF 常把全部实体放在匿名块里（模型空间为空），
    # 只扫模型空间会一条文字都拿不到，因此块定义也要扫（跳过与模型/布局空间重复的块）。
    containers = [("modelspace", msp)]
    try:
        for blk in doc.blocks:
            name = str(getattr(blk, "name", "") or "")
            if not name or name.lower() in LAYOUT_BLOCK_NAMES:
                continue
            containers.append((f"block:{name}", blk))
    except Exception:
        pass

    layer_set = [layer.dxf.name for layer in doc.layers]
    counts: dict[str, int] = {}
    msp_counts: dict[str, int] = {}
    block_counts: dict[str, int] = {}
    entries: list[dict] = []
    seen: set[tuple] = set()

    def add_layer(ln):
        if ln and ln not in layer_set:
            layer_set.append(ln)

    def note_type(etype: str, target: dict):
        target[etype] = target.get(etype, 0) + 1
        counts[etype] = counts.get(etype, 0) + 1

    def push(entry: dict):
        text = str(entry.get("text") or "")
        # 过滤噪声：纯数字标注（尺寸值）与 AutoCAD 内部箭头块（_OBLIQUE/_ARCHTICK 等）
        if _NUMERIC_TEXT_RE.match(text):
            return
        if entry.get("type") == "INSERT" and str(entry.get("block") or "").startswith("_") and " " not in text:
            return
        key = (entry.get("source"), entry.get("layer"), entry.get("type"), text)
        if key in seen or len(entries) >= MAX_CAD_ENTRIES:
            return
        seen.add(key)
        entries.append(entry)

    for source, container in containers:
        is_msp = source == "modelspace"
        target = msp_counts if is_msp else block_counts
        try:
            entities = list(container)
        except Exception:
            continue
        for ent in entities:
            try:
                etype = ent.dxftype()
                layer = ent.dxf.layer
            except Exception:
                continue
            add_layer(layer)
            if etype in ("LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "TEXT", "MTEXT", "INSERT", "DIMENSION"):
                note_type(etype, target)
            if etype not in ("TEXT", "MTEXT", "INSERT"):
                continue
            try:
                pos = ent.dxf.insert
                x, y = round(float(pos[0]), 2), round(float(pos[1]), 2)
            except Exception:
                x, y = 0.0, 0.0
            if etype in ("TEXT", "MTEXT"):
                try:
                    txt = ent.dxf.text if etype == "TEXT" else (
                        ent.plain_text() if hasattr(ent, "plain_text") else ent.text)
                except Exception:
                    continue
                txt = _clean(txt)
                if txt:
                    push({"layer": layer, "type": etype, "text": txt[:300], "x": x, "y": y, "source": source})
            else:  # INSERT：块名 + 属性文字
                try:
                    block = ent.dxf.name
                    attrs = []
                    for att in getattr(ent, "attribs", []):
                        t = _clean(getattr(att.dxf, "text", ""))
                        if t:
                            attrs.append(t)
                except Exception:
                    continue
                label = " ".join([str(block)] + attrs) if attrs else str(block)
                push({"layer": layer, "type": "INSERT", "text": _clean(label)[:300], "x": x, "y": y,
                      "block": block, "source": source})

    # 中文标注优先（下游 LLM 上下文只取前若干条 cad_text 事实），稳定排序保持原有相对顺序
    entries.sort(key=lambda e: 0 if _CJK_RE.search(str(e.get("text") or "")) else 1)

    layers = layer_set
    doc_meta = ParsedDocument(kind="drawing", meta={
        "format": "dxf", "dxf_version": getattr(doc, "dxfversion", ""),
        "layers": layers, "entity_counts": counts,
        "modelspace_entity_counts": msp_counts, "block_entity_counts": block_counts,
        "recovered": recovered, "block_definitions": max(len(containers) - 1, 0),
    })
    doc_meta.meta["text_count"] = len(entries)
    doc_meta.meta["blocks"] = len(set(e.get("block") for e in entries if e.get("block")))
    scope = "" if not block_counts or msp_counts else "（模型空间）"
    summary = (f"DXF {doc_meta.meta['dxf_version']}；图层 {len(layers)} 个；实体 {sum(counts.values())}{scope}；"
               f"文本/块标注 {len(entries)} 条"
               + ("；含块定义内文字" if block_counts and not msp_counts else "")
               + ("；recover 修复读取" if recovered else ""))
    doc_meta.blocks.append(ParsedBlock(
        locator="cad:summary", block_type="cad_summary", text=summary,
        meta={"layers": layers, "entity_counts": counts,
              "modelspace_entity_counts": msp_counts, "block_entity_counts": block_counts},
    ))
    for i, ent in enumerate(entries, 1):
        src = ent.get("source") or "modelspace"
        loc = f"cad:{'layer' if src == 'modelspace' else 'block'}:{ent['layer']}/{ent['type'].lower()}:{i}"
        doc_meta.blocks.append(ParsedBlock(
            locator=loc, block_type="cad_text", text=ent["text"], meta=ent,
        ))
    return doc_meta


def extract_dwg_thumbnail(path: Path, out_dir: Path, file_id: str) -> str | None:
    """DWG 内嵌预览图通常是 PNG（部分版本为 BMP/无），提取 PNG 供 UI 缩略图。"""
    try:
        data = Path(path).read_bytes()
        start = data.find(b"\x89PNG\r\n\x1a\n")
        if start < 0:
            return None
        # 找最近的 IEND 结束
        end = data.find(b"IEND", start)
        if end < 0:
            return None
        end += 8
        png = data[start:end]
        if len(png) < 100:
            return None
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / f"{file_id}_thumb.png"
        dest.write_bytes(png)
        return str(dest)
    except Exception:
        return None


def _env_map() -> dict:
    """读取合并后的环境（进程环境 + design-agent/.env + quota/.env），保证 .env 里的转换器配置生效。"""
    try:
        from .llm import resolved_env  # 延迟导入，避免循环依赖
        return resolved_env()
    except Exception:
        return {k: v for k, v in os.environ.items() if v}


def _wsl_posix_path(p) -> str | None:
    """把 Windows 路径转成 WSL 内可访问的 POSIX 路径；无法判断时返回 None。"""
    s = str(p).replace("\\", "/")
    m = re.match(r"^//wsl\.localhost/([^/]+)/(.*)$", s, flags=re.I)
    if m:
        return "/" + m.group(2)
    m = re.match(r"^([A-Za-z]):/(.*)$", s)
    if m:
        return f"/mnt/{m.group(1).lower()}/{m.group(2)}"
    if s.startswith("/"):
        return s
    return None


def _expand_placeholders(cmd_parts: list[str], dwg_path: Path, dxf_path: Path) -> list[str]:
    """替换 {in} {out}。经 wsl.exe 调用时，Windows 路径里的反斜杠会被 WSL 参数传递吃掉，
    因此先把路径转成 WSL 内的 POSIX 路径（/mnt/c/... 或 //wsl.localhost 映射的 /home/...）。"""
    via_wsl = bool(cmd_parts) and os.path.basename(str(cmd_parts[0])).lower().startswith("wsl")
    in_s, out_s = str(dwg_path), str(dxf_path)
    if via_wsl:
        in_s = _wsl_posix_path(dwg_path) or in_s
        out_s = _wsl_posix_path(dxf_path) or out_s
    return [p.replace("{in}", in_s).replace("{out}", out_s) for p in cmd_parts]


def _build_cmd(template: str, dwg_path: Path, dxf_path: Path) -> list[str]:
    parts = shlex.split(template)
    if any("{in}" in p or "{out}" in p for p in parts):
        return _expand_placeholders(parts, dwg_path, dxf_path)
    return parts + [str(dwg_path), str(dxf_path)]


def _converter_candidates() -> list[tuple[str, list[str] | str]]:
    """返回 [(标签, 命令模板或 argv)]，按优先级排列。"""
    out: list[tuple[str, list[str] | str]] = []
    env = _env_map()
    template = (env.get("DESIGN_AGENT_DWG_CONVERTER") or "").strip()
    if template and template.lower() not in ("auto", "0", "false", "none"):
        out.append((f"env:{template}", template))

    local_bin = shutil.which("dwg2dxf")
    if not local_bin:
        for c in (str(Path.home() / ".local" / "bin" / "dwg2dxf"),) + LOCAL_DWG2DXF_CANDIDATES:
            if Path(c).exists():
                local_bin = c
                break
    if local_bin:
        out.append((f"dwg2dxf:{local_bin}", [local_bin, "-y", "-o", "{out}", "{in}"]))

    # Windows 后端：借 WSL 里的 LibreDWG 转换（脚本内部做路径转换）
    if os.name == "nt" and WSL_CONVERT_SCRIPT.exists():
        wsl = shutil.which("wsl") or shutil.which("wsl.exe") or r"C:\Windows\System32\wsl.exe"
        if Path(wsl).exists() or shutil.which("wsl") or shutil.which("wsl.exe"):
            script = _wsl_posix_path(WSL_CONVERT_SCRIPT)
            if script:
                out.append((f"wsl:{script}", [wsl, "--", script, "{in}", "{out}"]))
    return out


def converter_status() -> dict:
    """供 /api/system 展示：当前可用的 DWG→DXF 转换器。"""
    cands = _converter_candidates()
    return {
        "configured": bool(cands),
        "candidates": [c[0] for c in cands],
        "env_var": "DESIGN_AGENT_DWG_CONVERTER",
    }


def _run_converter(dwg_path: Path, dxf_path: Path) -> str | None:
    """依次尝试各转换器，成功返回所用转换器标签。"""
    try:
        dwg_path = Path(dwg_path).resolve()
        dxf_path = Path(dxf_path).resolve()
    except Exception:
        pass
    try:
        timeout = float(_env_map().get("DESIGN_AGENT_DWG_CONVERTER_TIMEOUT") or 180)
    except Exception:
        timeout = 180.0
    for label, tpl in _converter_candidates():
        try:
            if isinstance(tpl, str):
                cmd = _build_cmd(tpl, dwg_path, dxf_path)
            else:
                cmd = _expand_placeholders(list(tpl), dwg_path, dxf_path)
            subprocess.run(cmd, check=True, timeout=timeout, capture_output=True)
            if dxf_path.exists() and dxf_path.stat().st_size > 0:
                return label
        except Exception:
            continue
    return None


def convert_dwg_to_dxf(dwg_path: Path, dxf_path: Path) -> bool:
    """DWG→DXF 转换（环境变量配置 > 本机 dwg2dxf > WSL 包装脚本）。"""
    return _run_converter(Path(dwg_path), Path(dxf_path)) is not None


def parse_dwg(path: Path, preview_dir: Path | None = None, file_id: str = "file") -> ParsedDocument:
    path = Path(path)
    head = path.open("rb").read(6)
    try:
        ver_code = head.decode("ascii", "ignore")
    except Exception:
        ver_code = ""
    ver_name = DWG_VERSIONS.get(ver_code, "未知/过新版本")
    thumb = None
    if preview_dir is not None:
        thumb = extract_dwg_thumbnail(path, preview_dir, file_id)
    # 有转换器则转 DXF 再解析
    tmp_dxf = Path(tempfile.gettempdir()) / f"design_agent_{file_id}.dxf"
    try:
        tmp_dxf.unlink(missing_ok=True)
    except Exception:
        pass
    used = _run_converter(path, tmp_dxf)
    if used:
        try:
            doc = parse_dxf(tmp_dxf)
            doc.meta.update({
                "format": "dwg", "source_format": "dwg", "dwg_version": ver_code,
                "dwg_release": ver_name, "converted_to_dxf": True, "converter": used,
                "preview_path": thumb,
            })
            doc.blocks.insert(0, ParsedBlock(
                locator="cad:dwg", block_type="cad_summary",
                text=f"DWG {ver_code}（{ver_name}），已转 DXF 解析（{used}），缩略图{'已提取' if thumb else '无'}",
                meta={"dwg_version": ver_code, "dwg_release": ver_name, "converter": used},
            ))
            return doc
        except Exception:
            pass
        finally:
            try:
                tmp_dxf.unlink(missing_ok=True)
            except Exception:
                pass
    # 未转换：返回版本/缩略图元信息，待转换
    hint = ("未找到可用的 DWG→DXF 转换器：可安装 GNU LibreDWG 的 dwg2dxf（apt/源码编译），"
            "或配置 DESIGN_AGENT_DWG_CONVERTER（如 ODA File Converter / 中望CAD DWG→DXF 转换命令，"
            "支持 {in} {out} 占位）后重新解析，即可抽取图层与标注文字")
    doc = ParsedDocument(kind="drawing", meta={
        "format": "dwg", "dwg_version": ver_code, "dwg_release": ver_name,
        "needs_conversion": True, "preview_path": thumb,
        "converter_hint": hint,
    })
    doc.blocks.append(ParsedBlock(
        locator="cad:dwg", block_type="cad_summary",
        text=f"DWG {ver_code}（{ver_name}）；未配置 DWG→DXF 转换器，仅提取版本/缩略图；安装 dwg2dxf 或配置 DESIGN_AGENT_DWG_CONVERTER 后可解析实体文字",
        meta={"dwg_version": ver_code, "dwg_release": ver_name, "needs_conversion": True},
    ))
    return doc
