# -*- coding: utf-8 -*-
"""多格式文档解析：xlsx/xls/docx/pptx/pdf → 统一文本/表格块（带定位，可追溯）。"""
import re
import warnings
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

# fitz 新版提示改用 pymupdf，这里兼容两种导入
try:
    import pymupdf as _pdf_mod  # type: ignore
except Exception:  # pragma: no cover
    warnings.filterwarnings("ignore", category=FutureWarning)
    import fitz as _pdf_mod  # type: ignore


@dataclass
class ParsedBlock:
    locator: str
    block_type: str
    text: str
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedDocument:
    kind: str
    blocks: list[ParsedBlock] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "meta": self.meta, "blocks": [asdict(b) for b in self.blocks]}


class ParseError(Exception):
    pass


def _s(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).replace("\r", "").strip()
    return re.sub(r"[ \t]+", " ", s)


def _truncate(s: str, n: int = 4000) -> str:
    return s if len(s) <= n else s[:n] + f"…(截断, 共{len(s)}字)"


# ------------------------------------------------------------------ XLSX
XLSX_HEADER_SCAN_ROWS = 12
XLSX_MAX_ROWS = 800
XLSX_MAX_COLS = 80


def _sheet_visible_rows_cols(ws):
    hidden_cols = set()
    for key, dim in ws.column_dimensions.items():
        if dim.hidden:
            hidden_cols.add(key.upper())
    hidden_rows = set()
    for key, dim in ws.row_dimensions.items():
        if dim.hidden:
            hidden_rows.add(int(key))
    return hidden_cols, hidden_rows


def _looks_like_header(values: list[str]) -> bool:
    nonempty = [v for v in values if v]
    if len(nonempty) < 2:
        return False
    texty = sum(1 for v in nonempty if re.search(r"[\u4e00-\u9fa5A-Za-z]", v))
    return texty / len(nonempty) >= 0.6


def parse_xlsx(path: Path) -> ParsedDocument:
    import openpyxl
    from openpyxl.utils import get_column_letter

    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as e:
        raise ParseError(f"xlsx 打开失败: {e}") from e

    doc = ParsedDocument(kind="spreadsheet", meta={"sheets": [], "skipped_hidden_sheets": []})
    for ws in wb.worksheets:
        if ws.sheet_state != "visible":
            doc.meta["skipped_hidden_sheets"].append(ws.title)
            continue
        hidden_cols, hidden_rows = _sheet_visible_rows_cols(ws)
        max_row = min(ws.max_row, XLSX_MAX_ROWS)
        max_col = min(ws.max_column, XLSX_MAX_COLS)
        rows: list[tuple[int, dict[str, str]]] = []
        for r in range(1, max_row + 1):
            if r in hidden_rows:
                continue
            row_vals: dict[str, str] = {}
            for c in range(1, max_col + 1):
                col = get_column_letter(c)
                if col in hidden_cols:
                    continue
                v = _s(ws.cell(r, c).value)
                if v:
                    row_vals[col] = v
            if row_vals:
                rows.append((r, row_vals))

        # 找表头行：前 N 个非空行里第一个像表头的行
        header_idx = None
        for i, (r, rv) in enumerate(rows[:XLSX_HEADER_SCAN_ROWS]):
            if _looks_like_header(list(rv.values())):
                header_idx = i
                break
        headers: dict[str, str] = {}
        if header_idx is not None:
            hr, hvals = rows[header_idx]
            headers = dict(hvals)
            hdr_text = " | ".join(f"{col}={v}" for col, v in hvals.items())
            doc.blocks.append(ParsedBlock(
                locator=f"sheet:{ws.title}!header",
                block_type="sheet_header",
                text=_truncate(hdr_text),
                meta={"sheet": ws.title, "row": hr, "columns": hvals},
            ))

        body_start_i = (header_idx + 1) if header_idx is not None else 0
        emitted = 0
        for r, rv in rows[body_start_i:]:
            parts = []
            for col, v in rv.items():
                label = headers.get(col)
                parts.append(f"{label}={v}" if label and label != v else f"{col}={v}")
            if not parts:
                continue
            doc.blocks.append(ParsedBlock(
                locator=f"sheet:{ws.title}!r{r}",
                block_type="sheet_row",
                text=_truncate(" | ".join(parts)),
                meta={"sheet": ws.title, "row": r, "cells": rv},
            ))
            emitted += 1
        doc.meta["sheets"].append({
            "name": ws.title,
            "dimension": ws.dimensions,
            "header_row": rows[header_idx][0] if header_idx is not None else None,
            "columns": headers,
            "rows_emitted": emitted,
            "truncated": ws.max_row > XLSX_MAX_ROWS or ws.max_column > XLSX_MAX_COLS,
        })
    doc.meta["sheet_count"] = len(doc.meta["sheets"])
    doc.meta["block_count"] = len(doc.blocks)
    return doc


# ------------------------------------------------------------------ XLS
def parse_xls(path: Path) -> ParsedDocument:
    import xlrd
    from openpyxl.utils import get_column_letter

    try:
        book = xlrd.open_workbook(str(path))
    except Exception as e:
        raise ParseError(f"xls 打开失败: {e}") from e
    doc = ParsedDocument(kind="spreadsheet", meta={"sheets": [], "skipped_hidden_sheets": []})
    for sh in book.sheets():
        if getattr(sh, "visibility", 0) != 0:
            doc.meta["skipped_hidden_sheets"].append(sh.name)
            continue
        max_row = min(sh.nrows, XLSX_MAX_ROWS)
        max_col = min(sh.ncols, XLSX_MAX_COLS)
        rows = []
        for r in range(max_row):
            rv = {}
            for c in range(max_col):
                v = _s(sh.cell_value(r, c))
                if v:
                    rv[get_column_letter(c + 1)] = v
            if rv:
                rows.append((r + 1, rv))
        header_idx = None
        for i, (r, rv) in enumerate(rows[:XLSX_HEADER_SCAN_ROWS]):
            if _looks_like_header(list(rv.values())):
                header_idx = i
                break
        headers = {}
        if header_idx is not None:
            hr, hvals = rows[header_idx]
            headers = dict(hvals)
            doc.blocks.append(ParsedBlock(
                locator=f"sheet:{sh.name}!header", block_type="sheet_header",
                text=_truncate(" | ".join(f"{k}={v}" for k, v in hvals.items())),
                meta={"sheet": sh.name, "row": hr, "columns": hvals},
            ))
        body_start_i = (header_idx + 1) if header_idx is not None else 0
        emitted = 0
        for r, rv in rows[body_start_i:]:
            parts = []
            for col, v in rv.items():
                label = headers.get(col)
                parts.append(f"{label}={v}" if label and label != v else f"{col}={v}")
            doc.blocks.append(ParsedBlock(
                locator=f"sheet:{sh.name}!r{r}", block_type="sheet_row",
                text=_truncate(" | ".join(parts)),
                meta={"sheet": sh.name, "row": r, "cells": rv},
            ))
            emitted += 1
        doc.meta["sheets"].append({"name": sh.name, "header_row": rows[header_idx][0] if header_idx is not None else None,
                                   "columns": headers, "rows_emitted": emitted})
    doc.meta["sheet_count"] = len(doc.meta["sheets"])
    doc.meta["block_count"] = len(doc.blocks)
    return doc


# ------------------------------------------------------------------ DOCX
def parse_docx(path: Path) -> ParsedDocument:
    from docx import Document

    try:
        d = Document(str(path))
    except Exception as e:
        raise ParseError(f"docx 打开失败: {e}") from e
    doc = ParsedDocument(kind="document", meta={"paragraphs": 0, "tables": 0})
    for i, p in enumerate(d.paragraphs, 1):
        t = _s(p.text)
        if t:
            doc.blocks.append(ParsedBlock(
                locator=f"paragraph:{i}", block_type="paragraph", text=_truncate(t),
                meta={"style": p.style.name if p.style else None},
            ))
            doc.meta["paragraphs"] += 1
    for ti, table in enumerate(d.tables, 1):
        doc.meta["tables"] += 1
        for ri, row in enumerate(table.rows, 1):
            cells = [_s(c.text) for c in row.cells]
            if any(cells):
                doc.blocks.append(ParsedBlock(
                    locator=f"table:{ti}!r{ri}", block_type="table_row",
                    text=_truncate(" | ".join(c for c in cells if c)),
                    meta={"table": ti, "row": ri, "cells": cells},
                ))
    doc.meta["block_count"] = len(doc.blocks)
    return doc


# ------------------------------------------------------------------ PPTX
def _walk_pptx_shapes(shapes):
    for sh in shapes:
        yield sh
        if getattr(sh, "shape_type", None) is not None and hasattr(sh, "shapes"):
            try:
                yield from _walk_pptx_shapes(sh.shapes)
            except Exception:
                pass


def parse_pptx(path: Path) -> ParsedDocument:
    from pptx import Presentation

    try:
        prs = Presentation(str(path))
    except Exception as e:
        raise ParseError(f"pptx 打开失败: {e}") from e
    doc = ParsedDocument(kind="presentation", meta={"slide_count": len(prs.slides), "slides": []})
    max_slides = min(len(prs.slides), 300)
    for si in range(max_slides):
        slide = prs.slides[si]
        texts: list[str] = []
        tables = 0
        images = 0
        table_blocks: list[ParsedBlock] = []
        for sh in _walk_pptx_shapes(slide.shapes):
            try:
                if sh.has_text_frame and sh.text_frame.text.strip():
                    texts.append(_s(sh.text_frame.text))
                if getattr(sh, "has_table", False) and sh.has_table:
                    tables += 1
                    for ri, row in enumerate(sh.table.rows, 1):
                        cells = [_s(c.text) for c in row.cells]
                        if any(cells):
                            table_blocks.append(ParsedBlock(
                                locator=f"slide:{si + 1}/table:{tables}!r{ri}", block_type="table_row",
                                text=_truncate(" | ".join(cells)),
                                meta={"slide": si + 1, "table": tables, "row": ri, "cells": cells},
                            ))
                if sh.shape_type == 13:  # PICTURE
                    images += 1
            except Exception:
                continue
        notes = ""
        try:
            if slide.has_notes_slide:
                notes = _s(slide.notes_slide.notes_text_frame.text)
        except Exception:
            pass
        full = "\n".join(texts + ([f"[备注] {notes}"] if notes else []))
        if full.strip():
            doc.blocks.append(ParsedBlock(
                locator=f"slide:{si + 1}", block_type="slide", text=_truncate(full),
                meta={"slide": si + 1, "tables": tables, "images": images},
            ))
            doc.blocks.extend(table_blocks)
        doc.meta["slides"].append({"slide": si + 1, "text_chars": len(full), "tables": tables, "images": images})
    if len(prs.slides) > max_slides:
        doc.meta["truncated"] = True
    doc.meta["block_count"] = len(doc.blocks)
    return doc


# ------------------------------------------------------------------ PDF
def parse_pdf(path: Path) -> ParsedDocument:
    try:
        pdf = _pdf_mod.open(str(path))
    except Exception as e:
        raise ParseError(f"pdf 打开失败: {e}") from e
    doc = ParsedDocument(kind="pdf", meta={"page_count": pdf.page_count, "needs_vision_pages": []})
    max_pages = min(pdf.page_count, 300)
    for i in range(max_pages):
        page = pdf.load_page(i)
        text = _s(page.get_text("text"))
        if not text:
            if page.get_images(full=True):
                doc.meta["needs_vision_pages"].append(i + 1)
        doc.blocks.append(ParsedBlock(
            locator=f"page:{i + 1}", block_type="page", text=_truncate(text),
            meta={"page": i + 1, "chars": len(text)},
        ))
    if pdf.page_count > max_pages:
        doc.meta["truncated"] = True
    try:
        pdf.close()
    except Exception:
        pass
    doc.meta["block_count"] = len(doc.blocks)
    return doc


PARSERS = {
    ".xlsx": parse_xlsx,
    ".xls": parse_xls,
    ".docx": parse_docx,
    ".pptx": parse_pptx,
    ".pdf": parse_pdf,
}


def parse_file(path: Path, ext: str) -> ParsedDocument:
    ext = ext.lower()
    fn = PARSERS.get(ext)
    if not fn:
        raise ParseError(f"暂不支持解析 {ext}")
    return fn(Path(path))
