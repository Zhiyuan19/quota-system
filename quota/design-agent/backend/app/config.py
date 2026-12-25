# -*- coding: utf-8 -*-
"""应用配置：项目根路径、模板/数据目录、上传大小限制等。"""
import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
DESIGN_AGENT_DIR = BACKEND_DIR.parent
DEFAULT_TEMPLATE = DESIGN_AGENT_DIR / "templates" / "design_template_clean_v3.xlsx"
DEFAULT_MANIFEST = DESIGN_AGENT_DIR / "templates" / "template_manifest_v3.yaml"
# 规则内核（通信工程设计辅助工具迁移包）目录
CAD_TOOL_DIR = Path(__file__).resolve().parent / "services" / "cad_tool"
DEFAULT_DATA_DIR = BACKEND_DIR / "data"

MAX_UPLOAD_MB = int(os.environ.get("DESIGN_AGENT_MAX_UPLOAD_MB", "200"))
ALLOWED_EXTS = {
    ".xlsx", ".xls", ".csv",
    ".docx", ".doc", ".pdf", ".pptx", ".ppt",
    ".vsd", ".vsdx", ".vsdm", ".dwg", ".dxf",
    ".png", ".jpg", ".jpeg", ".bmp", ".webp", ".txt",
}

# 受支持解析的格式（P1）；其余格式（图纸/图片）登记为待 P3 视觉/矢量解析
SUPPORTED_PARSE_EXTS = {".xlsx", ".xls", ".docx", ".pptx", ".pdf", ".vsdx", ".vsdm", ".vsd", ".dxf", ".dwg"}
# 仅图片（OCR/VLM 待接）保持 pending_p3；图纸格式已由 P3 解析器接管
P3_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}


def ext_kind(ext: str) -> str:
    ext = ext.lower()
    if ext in {".xlsx", ".xls", ".csv"}:
        return "spreadsheet"
    if ext in {".docx", ".doc"}:
        return "document"
    if ext in {".pptx", ".ppt"}:
        return "presentation"
    if ext == ".pdf":
        return "pdf"
    if ext in {".vsd", ".vsdx", ".vsdm", ".dwg", ".dxf"}:
        return "drawing"
    if ext in {".png", ".jpg", ".jpeg", ".bmp", ".webp"}:
        return "image"
    return "other"
