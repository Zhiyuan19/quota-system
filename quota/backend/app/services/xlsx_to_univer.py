"""openpyxl Workbook → Univer IWorkbookData

Univer 只用 OSS 版（Apache-2.0）；其 xlsx 导入导出属 Pro，本项目不需要——
读写两侧都由本模块与 openpyxl 承担。后端合成工作簿后转成 IWorkbookData JSON
交给前端 Univer 渲染，避免在浏览器里再解析一次 xlsx。

索引基准转换：openpyxl 1 基 → Univer 0 基（cellData / mergeData / columnData / rowData）

字段名严格对照 @univerjs/core 0.25.1 的类型定义书写，不凭记忆：
  - IWorkbookData / IWorksheetData / ICellData / IRange / IRowData / IColumnData:
    node_modules/@univerjs/core/lib/types/sheets/typedef.d.ts
  - IStyleData / IStyleBase / IColorStyle / IBorderData / IBorderStyleData:
    node_modules/@univerjs/core/lib/types/types/interfaces/i-style-data.d.ts
  - 对齐/换行/边框等枚举:
    node_modules/@univerjs/core/lib/types/types/enum/{text-style,border-style-types}.d.ts
要点：cellData 是「行→列→单元格」两级键对象（非二维数组）；值/公式用 v/f 互斥；
合并用 startRow/startColumn/endRow/endColumn；尺寸用 w/h；样式缩写 bl/it/fs/cl/bg/bd/ht/vt/tb/n。
"""
from __future__ import annotations

import json
import re

from openpyxl import Workbook
from openpyxl.utils import column_index_from_string
from openpyxl.worksheet.worksheet import Worksheet

# 默认尺寸（与 Univer 默认一致，避免前端出现巨大空白）
DEFAULT_COL_WIDTH = 88
DEFAULT_ROW_HEIGHT = 24

# 每个 sheet 至少给这么多行列，防止空 sheet 渲染成 1x1
MIN_ROW_COUNT = 30
MIN_COL_COUNT = 12

# 顶层 IWorkbookData 的必填项（@univerjs/core 0.25.1 起为 required）。
# 取值与 Univer 自身 getEmptySnapshot() 一致：appVersion = 包版本，locale = zhCN。
UNIVER_APP_VERSION = "0.25.1"
UNIVER_LOCALE = "zhCN"

_COORD_RE = re.compile(r"^([A-Z]+)(\d+)$")

# 对齐枚举：openpyxl 为字符串，Univer 为数字
# （HorizontalAlign: LEFT=1 CENTER=2 RIGHT=3 JUSTIFIED=4 BOTH=5 DISTRIBUTED=6）
_H_ALIGN = {
    "left": 1,
    "center": 2,
    "right": 3,
    "justify": 4,
    "centerContinuous": 5,
    "distributed": 6,
}
# （VerticalAlign: TOP=1 MIDDLE=2 BOTTOM=3）
_V_ALIGN = {"top": 1, "center": 2, "bottom": 3}
# （WrapStrategy.WRAP）
_WRAP = 3

# 边框线型：openpyxl 字符串 → BorderStyleTypes 数字枚举
# （NONE=0 THIN=1 HAIR=2 DOTTED=3 DASHED=4 DASH_DOT=5 DASH_DOT_DOT=6 DOUBLE=7
#   MEDIUM=8 MEDIUM_DASHED=9 MEDIUM_DASH_DOT=10 MEDIUM_DASH_DOT_DOT=11
#   SLANT_DASH_DOT=12 THICK=13）
_BORDER_STYLE = {
    "thin": 1,
    "hair": 2,
    "dotted": 3,
    "dashed": 4,
    "dashDot": 5,
    "dashDotDot": 6,
    "double": 7,
    "medium": 8,
    "mediumDashed": 9,
    "mediumDashDot": 10,
    "mediumDashDotDot": 11,
    "slantDashDot": 12,
    "thick": 13,
}

# IBorderData 的四条边：openpyxl 属性名 → Univer 缩写键
_BORDER_SIDES = (("left", "l"), ("right", "r"), ("top", "t"), ("bottom", "b"))


def _split_coord(coord: str) -> tuple[int, int]:
    """'B3' → (row0, col0)，均为 0 基。"""
    m = _COORD_RE.match(coord)
    if not m:
        raise ValueError(f"非法坐标: {coord}")
    col_letters, row_digits = m.group(1), m.group(2)
    return int(row_digits) - 1, column_index_from_string(col_letters) - 1


def _rgb(color) -> str | None:
    """openpyxl Color → Univer IColorStyle.rgb（'#RRGGBB'）。

    只接受显式 rgb 颜色。theme / indexed 颜色需解析工作簿主题或索引调色板，
    超出本转换器范围，返回 None 由调用方按"无颜色"处理（回落 Univer 默认）。
    """
    if color is None or getattr(color, "type", None) != "rgb":
        return None
    value = color.rgb
    if not isinstance(value, str):
        return None
    digits = value[-6:]  # 去掉 ARGB 的 alpha 前导
    if len(digits) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in digits):
        return None
    return "#" + digits.upper()


def _style_payload(cell) -> dict:
    """openpyxl 单元格样式 → Univer IStyleData。

    只转换 Univer OSS 能表达的维度：加粗、斜体、字号、字色、填充色、四边边框、
    水平/垂直对齐、自动换行、数字格式。返回空 dict 表示该单元格无有效样式。
    """
    style: dict = {}

    font = cell.font
    if font is not None:
        if font.bold:
            style["bl"] = 1
        if font.italic:
            style["it"] = 1
        if font.size:
            style["fs"] = font.size
        font_rgb = _rgb(font.color)
        if font_rgb:
            style["cl"] = {"rgb": font_rgb}

    fill = cell.fill
    if fill is not None and fill.fill_type == "solid":
        bg_rgb = _rgb(fill.fgColor)
        if bg_rgb:
            style["bg"] = {"rgb": bg_rgb}

    border = cell.border
    if border is not None:
        bd: dict = {}
        for attr, key in _BORDER_SIDES:
            side = getattr(border, attr, None)
            if side is None or not side.style:
                continue
            style_code = _BORDER_STYLE.get(side.style)
            if style_code is None:
                continue
            bd[key] = {"s": style_code, "cl": {"rgb": _rgb(side.color) or "#000000"}}
        if bd:
            style["bd"] = bd

    align = cell.alignment
    if align is not None:
        ht = _H_ALIGN.get(align.horizontal) if align.horizontal else None
        if ht is not None:
            style["ht"] = ht
        vt = _V_ALIGN.get(align.vertical) if align.vertical else None
        if vt is not None:
            style["vt"] = vt
        if align.wrap_text:
            style["tb"] = _WRAP

    if cell.number_format and cell.number_format != "General":
        style["n"] = {"pattern": cell.number_format}

    return style


def _style_key(cell) -> str | None:
    """单元格样式的内容指纹；无有效样式返回 None。

    以 _style_payload 的规范化 JSON 作 key，使同一样式在工作簿内只存一份，
    供顶层 styles 复引用（Univer 的 styles 是工作簿级，非单 sheet 级）。
    """
    payload = _style_payload(cell)
    if not payload:
        return None
    return json.dumps(payload, sort_keys=True)


def _worksheet_to_sheet(
    ws: Worksheet, sheet_id: str, styles: dict, style_ids: dict
) -> dict:
    """单个 openpyxl Worksheet → Univer IWorksheetData（Partial）。

    调用方义务：styles / style_ids 是工作簿级共享字典，本函数就地写入，
    以保证样式跨 sheet 去重、id 全局唯一。
    """
    cell_data: dict = {}
    max_row = 0
    max_col = 0

    for row in ws.iter_rows():
        for cell in row:
            value = cell.value
            if value is None:
                continue
            row_idx = cell.row - 1
            col_idx = cell.column - 1
            max_row = max(max_row, row_idx)
            max_col = max(max_col, col_idx)

            entry: dict = {}
            if isinstance(value, str) and value.startswith("="):
                entry["f"] = value            # 公式单元格不写值字段
            else:
                entry["v"] = value

            style_key = _style_key(cell)
            if style_key is not None:
                style_id = style_ids.get(style_key)
                if style_id is None:
                    style_id = f"s{len(style_ids) + 1}"
                    style_ids[style_key] = style_id
                    styles[style_id] = _style_payload(cell)
                entry["s"] = style_id

            cell_data.setdefault(row_idx, {})[col_idx] = entry

    merge_data = []
    for merged in ws.merged_cells.ranges:
        start, end = str(merged).split(":")
        start_row, start_col = _split_coord(start)
        end_row, end_col = _split_coord(end)
        merge_data.append({
            "startRow": start_row,
            "startColumn": start_col,
            "endRow": end_row,
            "endColumn": end_col,
        })

    column_data: dict = {}
    for letter, dim in ws.column_dimensions.items():
        if dim.width is None:
            continue
        column_data[column_index_from_string(letter) - 1] = {"w": dim.width}

    row_data: dict = {}
    for row_idx, dim in ws.row_dimensions.items():
        if dim.height is None:
            continue
        row_data[row_idx - 1] = {"h": dim.height}

    return {
        "id": sheet_id,
        "name": ws.title,
        "rowCount": max(max_row + 1, MIN_ROW_COUNT),
        "columnCount": max(max_col + 1, MIN_COL_COUNT),
        "defaultColumnWidth": DEFAULT_COL_WIDTH,
        "defaultRowHeight": DEFAULT_ROW_HEIGHT,
        "mergeData": merge_data,
        "cellData": cell_data,
        "rowData": row_data,
        "columnData": column_data,
    }


def workbook_to_univer_snapshot(
    wb: Workbook,
    workbook_id: str = "quota-budget",
    name: str = "预算表.xlsx",
) -> dict:
    """openpyxl Workbook → Univer IWorkbookData（JSON 可序列化 dict）。

    调用方义务：wb 须以 data_only=False 加载（否则公式只剩缓存值，公式字段会丢）；
    返回值可直接交给前端 univerAPI.createWorkbook()。
    """
    styles: dict = {}
    style_ids: dict = {}
    sheets: dict = {}
    sheet_order: list = []

    for idx, ws in enumerate(wb.worksheets):
        sheet_id = f"sheet{idx + 1}"
        sheets[sheet_id] = _worksheet_to_sheet(ws, sheet_id, styles, style_ids)
        sheet_order.append(sheet_id)

    return {
        "id": workbook_id,
        "name": name,
        "appVersion": UNIVER_APP_VERSION,
        "locale": UNIVER_LOCALE,
        "sheetOrder": sheet_order,
        "sheets": sheets,
        "styles": styles,
    }
