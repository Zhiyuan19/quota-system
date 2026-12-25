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
合并用 startRow/startColumn/endRow/endColumn；尺寸用 w/h；样式缩写 ff/bl/it/fs/cl/bg/bd/ht/vt/tb/n。

字体族 ff：取值是 openpyxl 的 font.name（单名，如 "宋体"）。Univer 侧在
engine-render 的 normalizeFontFamily 里按逗号切分并规范化，且渲染时自动追加自己的
DEFAULT_FONTFACE_PLANE 兜底字体串，故**不必**写 "宋体, SimSun, sans-serif" 这类
兜底列表——单名即可，兜底由 Univer 承担。

单位换算：Univer 的 columnData[].w / rowData[].h 是**像素**，而 openpyxl 的
column_dimensions[].width 是「字符数」、row_dimensions[].height 是「磅」（point）。
直接透传会把 5 字符宽的列压成 5px（"序号" 被裁），行高平均矮 25%。故一律经
_excel_col_width_to_px / _excel_row_height_to_px 换算。

颜色：Univer 的 IColorStyle 只有 {rgb, th}，**没有 tint 字段**；且 Excel 的 theme 属性索引
与 Univer 的 ThemeColorType 枚举方向相反，直接把 Excel 的索引塞进 th 会黑白颠倒。因此
theme / indexed 颜色一律在这里解析成 rgb（见 _ColorResolver），解析失败返回 None 回落
Univer 默认，不影响 /preview 可用性。

已知偏离（有意不实现的字段）：
  - `tabColor` 不输出：模板当前 14 张表均无标签色，Univer 侧留空即默认行为。
  - `zoomRatio` 不输出：该字段在 @univerjs/core 0.25.1 已标注 `@deprecated`，输出无意义。
  - `tr`（文字旋转）不输出：实测模板 14 张表无一个格子设置 textRotation（取值集合为空），
    输出无意义；日后模板若真用到再按同版 ITextRotation 类型定义补。
日后模板若真需要还原这些项，再按同版类型定义补。
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
import zipfile

from openpyxl import Workbook
from openpyxl.utils import column_index_from_string
from openpyxl.worksheet.formula import ArrayFormula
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
_HEX6_RE = re.compile(r"^[0-9A-Fa-f]{6}$")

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

# ECMA-376 内置 indexed 调色板（索引 0-63）。索引 64/65 是「系统前景/背景色」，
# 不是固定色值，本模块诚实返回 None（降级 Univer 默认），不猜。
_INDEXED_PALETTE: tuple[str, ...] = (
    "000000", "FFFFFF", "FF0000", "00FF00", "0000FF", "FFFF00", "FF00FF", "00FFFF",
    "000000", "FFFFFF", "FF0000", "00FF00", "0000FF", "FFFF00", "FF00FF", "00FFFF",
    "800000", "008000", "000080", "808000", "800080", "008080", "C0C0C0", "808080",
    "9999FF", "993366", "FFFFCC", "CCFFFF", "660066", "FF8080", "0066CC", "CCCCFF",
    "000080", "FF00FF", "FFFF00", "00FFFF", "800080", "800000", "008080", "0000FF",
    "00CCFF", "CCFFFF", "CCFFCC", "FFFF99", "99CCFF", "FF99CC", "CC99FF", "FFCC99",
    "3366FF", "33CCCC", "99CC00", "FFCC00", "FF9900", "FF6600", "666699", "969696",
    "003366", "339966", "003300", "333300", "993300", "993366", "333399", "333333",
)

# theme1.xml 里 <a:clrScheme> 子元素的**文档顺序**。
_THEME_SCHEME_ORDER = (
    "dk1", "lt1", "dk2", "lt2",
    "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
    "hlink", "folHlink",
)

# clrScheme 名 → 文档顺序下标。
_THEME_POS_BY_NAME = {tag: i for i, tag in enumerate(_THEME_SCHEME_ORDER)}

# Excel theme 属性索引的顺序 —— 注意与 ECMA clrScheme 的文档顺序不同：前两对互换
# （文档顺序是 dk1,lt1,dk2,lt2,...，而 Excel 的 theme="0" 指 lt1、theme="1" 指 dk1）。
# 若不做这个交换，模板默认的黑字(theme="1")会被解析成白色 → 白底白字不可见。
_EXCEL_THEME_ORDER = (
    "lt1", "dk1", "lt2", "dk2",
    "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
    "hlink", "folHlink",
)


def _excel_col_width_to_px(chars: float) -> int:
    """Excel 列宽单位是"字符数"，Univer 的 w 是像素。

    MDW(最大数字宽度) ≈ 7px（Calibri/宋体 11pt），另加 5px 单元格内边距。
    """
    return int(round(chars * 7 + 5))


def _excel_row_height_to_px(points: float) -> int:
    """Excel 行高单位是磅(point)，Univer 的 h 是像素。96dpi / 72pt = 4/3。"""
    return int(round(points * 4 / 3))


def _apply_tint(hex_rgb: str, tint: float) -> str:
    """对 #RRGGBB 应用 Excel 语义的 tint（分量按 0-255 计算）。

    tint < 0 变暗：c * (1 + tint)
    tint > 0 变亮：c + (255 - c) * tint
    tint == 0 原色
    """
    r = int(hex_rgb[0:2], 16)
    g = int(hex_rgb[2:4], 16)
    b = int(hex_rgb[4:6], 16)
    if tint:
        if tint < 0:
            r, g, b = (c * (1 + tint) for c in (r, g, b))
        else:
            r, g, b = (c + (255 - c) * tint for c in (r, g, b))
        r, g, b = (max(0, min(255, int(round(c)))) for c in (r, g, b))
    return "#%02X%02X%02X" % (r, g, b)


class _ColorResolver:
    """把 openpyxl 的 Color 解析成 Univer IColorStyle.rgb（'#RRGGBB'）。

    Univer 的 IColorStyle 只有 {rgb, th} 且没有 tint 字段，所以 theme/indexed 颜色必须在
    后端解析成 rgb 再交给前端。需要工作簿的 theme1.xml（wb.loaded_theme），故按工作簿
    构造一次、在整次转换里复用。

    任何解析失败（theme 缺失/残缺、indexed 越界或属系统色、色值非法）一律返回 None，
    由调用方按"无颜色"处理，保证 /preview 不会因为颜色解析而 500。
    """

    def __init__(self, wb: Workbook):
        self._scheme = self._parse_theme(getattr(wb, "loaded_theme", None))

    @staticmethod
    def _parse_theme(theme_xml) -> list[str] | None:
        """从 theme1.xml 取出 clrScheme 的 12 个色值（按文档顺序）。

        每个子元素取 <a:srgbClr val="..."/> 的 val，或 <a:sysClr lastClr="..."/> 的 lastClr。
        调色板不完整（任一槽位缺失）即整体判定解析失败，返回 None。
        """
        if not theme_xml:
            return None
        try:
            text = theme_xml.decode("utf-8", "replace") if isinstance(theme_xml, bytes) else theme_xml
            scheme_xml = re.search(r"<a:clrScheme\b.*?</a:clrScheme>", text, re.S)
            if scheme_xml is None:
                return None
            colors: list[str | None] = [None] * len(_THEME_SCHEME_ORDER)
            for child in re.finditer(r"<a:(\w+)>(.*?)</a:\1>", scheme_xml.group(0), re.S):
                pos = _THEME_POS_BY_NAME.get(child.group(1))
                if pos is None:
                    continue
                inner = child.group(2)
                hit = re.search(r'srgbClr[^>]*\bval="([0-9A-Fa-f]{6})"', inner)
                if hit is None:
                    hit = re.search(r'sysClr[^>]*\blastClr="([0-9A-Fa-f]{6})"', inner)
                if hit is not None:
                    colors[pos] = hit.group(1)
            return colors if all(c is not None for c in colors) else None
        except Exception:
            return None

    def _theme_color(self, index, tint) -> str | None:
        if self._scheme is None or not isinstance(index, int):
            return None
        if not 0 <= index < len(_EXCEL_THEME_ORDER):
            return None
        pos = _THEME_POS_BY_NAME[_EXCEL_THEME_ORDER[index]]
        return _apply_tint(self._scheme[pos], tint or 0.0)

    def _indexed_color(self, index, tint) -> str | None:
        if not isinstance(index, int) or not 0 <= index < len(_INDEXED_PALETTE):
            return None
        return _apply_tint(_INDEXED_PALETTE[index], tint or 0.0)

    def resolve(self, color) -> str | None:
        """openpyxl Color → '#RRGGBB'；无颜色或无法解析时返回 None。"""
        if color is None:
            return None
        color_type = getattr(color, "type", None)
        tint = getattr(color, "tint", 0.0)
        if color_type == "rgb":
            value = getattr(color, "rgb", None)
            if not isinstance(value, str):
                return None
            digits = value[-6:]  # 去掉 ARGB 的 alpha 前导
            if not _HEX6_RE.match(digits):
                return None
            digits = digits.upper()
            return _apply_tint(digits, tint) if tint else "#" + digits
        if color_type == "theme":
            return self._theme_color(getattr(color, "theme", None), tint)
        if color_type == "indexed":
            return self._indexed_color(getattr(color, "indexed", None), tint)
        return None


def _split_coord(coord: str) -> tuple[int, int]:
    """'B3' → (row0, col0)，均为 0 基。"""
    m = _COORD_RE.match(coord)
    if not m:
        raise ValueError(f"非法坐标: {coord}")
    col_letters, row_digits = m.group(1), m.group(2)
    return int(row_digits) - 1, column_index_from_string(col_letters) - 1


def _style_payload(cell, resolver: _ColorResolver) -> dict:
    """openpyxl 单元格样式 → Univer IStyleData。

    只转换 Univer OSS 能表达的维度：字体族、加粗、斜体、字号、字色、填充色、四边边框、
    水平/垂直对齐、自动换行、数字格式。

    注意：本函数对未显式设置样式的单元格通常也返回非空 dict —— openpyxl 对它们同样
    返回默认字体（约 11pt），于是 ``fs`` 总会出现。取舍：这里**有意不做**「默认样式不写
    s」的优化，判定"工作簿默认字体"需读 styles.xml 的 cellStyleXfs，误判会让整表掉字体，
    收益（约 14% payload）远小于风险。
    """
    style: dict = {}

    font = cell.font
    if font is not None:
        if font.bold:
            style["bl"] = 1
        if font.italic:
            style["it"] = 1
        if font.name:
            # IStyleBase.ff（fontFamily）：单填 openpyxl 的字体名，Univer 渲染时
            # 自行追加兜底字体（见模块 docstring）。name 为 None（未显式设字体）时不写该字段。
            style["ff"] = font.name
        if font.size:
            style["fs"] = font.size
        font_rgb = resolver.resolve(font.color)
        if font_rgb:
            style["cl"] = {"rgb": font_rgb}

    fill = cell.fill
    if fill is not None and fill.fill_type == "solid":
        bg_rgb = resolver.resolve(fill.fgColor)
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
            bd[key] = {"s": style_code, "cl": {"rgb": resolver.resolve(side.color) or "#000000"}}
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


def _style_key_and_payload(cell, resolver: _ColorResolver) -> tuple[str | None, dict]:
    """一次算出单元格样式的 (内容指纹 key, payload)。

    以 _style_payload 的规范化 JSON 作 key，使同一样式在工作簿内只存一份，供顶层
    styles 复引用（Univer 的 styles 是工作簿级，非单 sheet 级）。无有效样式时 key 为 None。
    payload 一并返回，避免对新样式重复计算两遍。
    """
    payload = _style_payload(cell, resolver)
    if not payload:
        return None, {}
    return json.dumps(payload, sort_keys=True), payload


def _has_visible_style(cell) -> bool:
    """单元格是否携带「可见样式」：边框 / 填充 / 非 General 数字格式 / 显式对齐。

    用来筛选"有样式无值"的单元格：这类格在 Excel 里是可见的（预留行边框、色带里的空格），
    必须产出 entry；但不能把所有空白的带样式格都写进去——实测模板有 4 万余个空白格只挂了
    一个默认字体 size=11.0，全写会白涨约 0.5MB。故这里只看上述四项，**刻意不看字体**：
    字号/加粗/字色在没有内容时本就不可见。

    维度需与 _style_payload 保持一致（字体除外，理由见上）。
    """
    border = cell.border
    if border is not None:
        for attr, _ in _BORDER_SIDES:
            side = getattr(border, attr, None)
            if side is not None and side.style:
                return True

    fill = cell.fill
    if fill is not None and fill.fill_type == "solid":
        return True

    if cell.number_format and cell.number_format != "General":
        return True

    align = cell.alignment
    if align is not None and (align.horizontal or align.vertical or align.wrap_text):
        return True

    return False


# 名字词边界用的"标识符字符"：中文、字母、数字、下划线、点号（名字本身可含点号），
# 另加 $ —— $ 只出现在单元格引用里（如 $D$13），把它算作标识符字符可防止
# 名字恰好是某个引用中段（如 D13 ⊂ $D$13）时被误替换。
_IDENT_CHARS = "0-9A-Za-z_\u4e00-\u9fff.$"
# 匹配定义名称时的左右边界：左侧不得是标识符字符或工作表名前缀 !（避免命中更长名字/
# 引用的中段），右侧不得是标识符字符、!（表名前缀，如 表四设备!）或 (（函数调用，如 SUM(）。
_DEFINED_NAME_RE_LEFT = rf"(?<![{_IDENT_CHARS}!])"
_DEFINED_NAME_RE_RIGHT = rf"(?![{_IDENT_CHARS}!(])"


def expand_defined_names(formula: str, name_to_ref: dict[str, str]) -> str:
    """把公式里的 Excel 定义名称展开成 A1 引用。

    为什么需要：Univer(OSS) 不解析定义名称，含名字的公式一律 #NAME?。
    本项目的 574 个名字全是 RANGE 类型、refers_to 为纯 A1 引用，
    故展开是确定性变换，无需 Univer 支持任何新特性。

    调用方义务：只用于**快照**路径。下载的 xlsx 必须保留定义名称
    （Excel 自己能解析），不要把本函数用到 generate_budget / budget_workbook。

    关键实现点：
    - **按名字长度降序替换** —— 有 105 个名字是其它名字的前缀
      （如 安全生产费 ⊂ 安全生产费.公式2），顺序错了会破坏长名字
    - 跳过双引号字符串字面量（Excel 用 "" 转义引号）
    - 名字后紧跟 ! （工作表名前缀）或 ( （函数调用）时不替换
    - 名字前是标识符字符 / ! / . 时不替换（避免命中长名字的中段）
    - 中文按标识符字符处理
    - 只展开 RANGE 类型的名字（调用方保证 name_to_ref 里只有 RANGE）；
      FUNCTION/CONSTANT 类型的 refers_to 是公式或常量，展开成文本无意义

    取舍：替换用**一次正则扫描原串**完成（不逐个名字反复改写已替换过的文本），
    故替换结果中即使出现与名字同形的片段（如引用里的 表五）也不会被二次替换。
    """
    if not name_to_ref or not formula.startswith("="):
        return formula

    # 交替分支按长度降序排列：正则在同一位置优先匹配靠前的分支，
    # 于是长名字总先于其前缀命中（如 安全生产费.公式2 先于 安全生产费）。
    alternatives = "|".join(
        re.escape(n) for n in sorted(name_to_ref, key=len, reverse=True) if n
    )
    if not alternatives:
        return formula
    pattern = re.compile(_DEFINED_NAME_RE_LEFT + "(" + alternatives + ")" + _DEFINED_NAME_RE_RIGHT)

    # 按 " 切分：Excel 用 "" 表示字面量里的一个引号，故切分后再用 " 连接可精确还原原串
    # （不会把引号翻倍）；奇数下标段落在字符串字面量内，跳过不替换。
    parts = formula.split('"')
    for i in range(0, len(parts), 2):
        if parts[i]:
            parts[i] = pattern.sub(lambda m: name_to_ref[m.group(1)], parts[i])
    return '"'.join(parts)


def _range_names_from(defined) -> dict[str, str]:
    """openpyxl 的定义名称集合（workbook 级或 worksheet 级）→ {名字: refers_to}。

    只收 RANGE 类型（refers_to 是 A1 引用或区间）；FUNCTION/CONSTANT 等类型跳过
    （其 refers_to 是公式/常量，展开成文本无意义），type 为 ERROR 的（refers_to 是
    破损的 #REF!）同样跳过。refers_to 的前导 "=" 去掉后再用。

    健壮性：集合为 None、取不到 attr_text、attr_text 为空 → 跳过该名字，
    保证 /preview 不因定义名称取用失败而 500。
    """
    result: dict[str, str] = {}
    if not defined:
        return result
    try:
        items = list(defined.items())
    except Exception:
        return result
    for key, definition in items:
        try:
            if getattr(definition, "type", "RANGE") != "RANGE":
                continue
            name = getattr(definition, "name", None) or key
            ref = getattr(definition, "attr_text", "") or ""
            if isinstance(ref, str) and ref.startswith("="):
                ref = ref[1:]
            if name and ref:
                result[name] = ref
        except Exception:
            continue
    return result


def _defined_name_map(wb: Workbook) -> dict[str, str]:
    """工作簿级（全局，localSheetId 为 None）定义名称 → refers_to。

    注意：本模板另有 15 个工作表级（localSheetId 非 None）名字，openpyxl 把它们挂在
    各自的 Worksheet.defined_names 上，**不在** wb.defined_names 里，故还需
    _sheet_defined_name_map 逐表补齐（见 workbook_to_univer_snapshot）。
    """
    return _range_names_from(getattr(wb, "defined_names", None))


def _sheet_defined_name_map(ws: Worksheet) -> dict[str, str]:
    """工作表级（localSheetId 指向本表）定义名称 → refers_to。"""
    return _range_names_from(getattr(ws, "defined_names", None))


# ---------------------------------------------------------------------------
# Excel 外部工作簿引用（[n]Sheet!Ref）→ 合成隐藏表 _ext{n}
#
# 模板的 8 个定义名称指向外部工作簿（[1]/[2]Data!…），而 Univer 不读
# xl/externalLinks：名称展开后公式里留下 [n]Data!… 前缀，预览里报 #NAME?。
# 外部工作簿本机没有，但它的缓存值完整保存在模板 xl/externalLinks/externalLink{n}.xml
# 的 <sheetDataSet> 里（openpyxl 加载时也把它解析到 wb._external_links）。
# 故把这些值搬进一张合成的隐藏表 _ext{n}，并把名字改写成指向本地 —— 公式结构一个字符都不改。
# ---------------------------------------------------------------------------

# 外部引用前缀：[1]Data!$AV$98:$IG$100 → 捕获 "1" 与 "Data!$AV$98:$IG$100"
_EXTERNAL_REF_RE = re.compile(r"^\[(\d+)\](.+)$")
# 合成表名前缀：_ext1 / _ext2（分别对应 externalLink1 / externalLink2）
_EXT_SHEET_PREFIX = "_ext"
# 公式里对合成表的引用形态：_ext1!A1 / _ext12!$B$2
_EXT_SHEET_REF_RE = re.compile(rf"{_EXT_SHEET_PREFIX}(\d+)!")


def _local_tag(tag: str) -> str:
    """去掉 ElementTree 展开的命名空间前缀：'{ns}sheetData' → 'sheetData'。"""
    return tag.rsplit("}", 1)[-1]


def _convert_external_value(t: str | None, raw):
    """按 <c> 的 t 属性把外部缓存值定类型。

    t 为 None 或 "n" → 数值：先试 int 再试 float，都失败则保留原字符串；
    其余（str/s/inlineStr/b…）→ 字符串。注意 '00'（本模板里 t="str"）必须留成字符串，
    不能凭"看起来像数字"转成 0，否则会破坏工料机编号这类前导零数据。
    """
    if raw is None:
        return None
    if t in (None, "n"):
        for cast in (int, float):
            try:
                return cast(raw)
            except (TypeError, ValueError):
                continue
        return raw
    return str(raw)


def parse_external_link_cache(path) -> dict[int, dict[str, dict[tuple[int, str], object]]]:
    """解析 xlsx 的 xl/externalLinks/externalLink{n}.xml，取出外部工作簿的缓存值。

    返回 {link_index: {外部工作表名: {(行号, 列字母): 值}}}
    为什么需要：Univer 不读外部链接；而 Excel 的外部链接缓存（<sheetDataSet>）
    完整保存在文件里，可据此在快照中重建这些数据。
    调用方义务：只用于**快照**路径，不要改动工作簿本身。

    健壮性：路径不存在 / 不是 zip / 单个 link 的 XML 结构不符 → 跳过，绝不抛异常。
    sheetId → 工作表名用 <sheetNames> 的文档顺序做 0 基下标
    （自证：本模板唯一含值的 sheetData sheetId=2 对齐 sheetNames[2]='Data'，
    与 8 个名字里的 "Data!" 完全一致）。
    """
    result: dict[int, dict[str, dict[tuple[int, str], object]]] = {}
    try:
        archive = zipfile.ZipFile(path)
    except Exception:
        return result
    try:
        for member in archive.namelist():
            match = re.match(r"xl/externalLinks/externalLink(\d+)\.xml$", member)
            if not match:
                continue
            try:
                data = _parse_external_link_xml(archive.read(member))
            except Exception:
                continue
            if data:
                result[int(match.group(1))] = data
    except Exception:
        return result
    finally:
        archive.close()
    return result


def _parse_external_link_xml(xml_bytes: bytes) -> dict[str, dict[tuple[int, str], object]]:
    """单个 externalLink{n}.xml → {工作表名: {(行, 列字母): 值}}。

    结构不符时抛异常，交由 parse_external_link_cache 跳过该 link。
    """
    root = ET.fromstring(xml_bytes)
    sheet_names = [
        element.get("val")
        for element in root.iter()
        if _local_tag(element.tag) == "sheetName" and element.get("val") is not None
    ]
    sheets: dict[str, dict[tuple[int, str], object]] = {}
    for sheet_data in root.iter():
        if _local_tag(sheet_data.tag) != "sheetData":
            continue
        try:
            sheet_name = sheet_names[int(sheet_data.get("sheetId"))]
        except (TypeError, ValueError, IndexError):
            sheet_name = str(sheet_data.get("sheetId"))
        for row in sheet_data:
            if _local_tag(row.tag) != "row":
                continue
            try:
                row_number = int(row.get("r"))
            except (TypeError, ValueError):
                continue
            for cell in row:
                if _local_tag(cell.tag) != "cell":
                    continue
                coord = _COORD_RE.match(cell.get("r") or "")
                if not coord:
                    continue
                raw = next(
                    (node.text for node in cell if _local_tag(node.tag) == "v"), None
                )
                if raw is None:
                    continue
                sheets.setdefault(sheet_name, {})[
                    (row_number, coord.group(1).upper())
                ] = _convert_external_value(cell.get("t"), raw)
    return sheets


def _external_cache_from_workbook(
    wb: Workbook,
) -> dict[int, dict[str, dict[tuple[int, str], object]]]:
    """从已加载的 Workbook 取外部链接缓存（与 parse_external_link_cache 同构）。

    用 wb 而非重新打开 xlsx：调用方（/preview）传进来的就是 openpyxl Workbook，
    它**不保留源文件路径**（wb.path 是内部部件路径 /xl/workbook.xml），但 openpyxl
    加载时已把 <sheetDataSet> 解析到 wb._external_links（load_workbook 默认 allow
    keep_links=True）。任何结构异常都跳过，绝不抛异常。
    """
    result: dict[int, dict[str, dict[tuple[int, str], object]]] = {}
    links = getattr(wb, "_external_links", None)
    if not links:
        return result
    for index, link in enumerate(links, start=1):
        try:
            book = getattr(link, "externalBook", None)
            if book is None:
                continue
            names_holder = getattr(book, "sheetNames", None)
            sheet_names = (
                list(getattr(names_holder, "sheetName", []) or [])
                if names_holder is not None
                else []
            )
            sheets: dict[str, dict[tuple[int, str], object]] = {}
            data_set = getattr(book, "sheetDataSet", None)
            for sheet_data in getattr(data_set, "sheetData", None) or []:
                try:
                    sheet_name = sheet_names[int(sheet_data.sheetId)]
                except (TypeError, ValueError, IndexError):
                    sheet_name = str(getattr(sheet_data, "sheetId", ""))
                for row in getattr(sheet_data, "row", None) or []:
                    try:
                        row_number = int(row.r)
                    except (TypeError, ValueError):
                        continue
                    for cell in getattr(row, "cell", None) or []:
                        coord = _COORD_RE.match(getattr(cell, "r", None) or "")
                        if not coord:
                            continue
                        raw = getattr(cell, "v", None)
                        if raw is None:
                            continue
                        sheets.setdefault(sheet_name, {})[
                            (row_number, coord.group(1).upper())
                        ] = _convert_external_value(getattr(cell, "t", None), raw)
            if sheets:
                result[index] = sheets
        except Exception:
            continue
    return result


def _rewrite_external_ref(ref: str, external_sheets: dict[int, str]) -> str:
    """'[n]Sheet!Ref' → '_extn!Ref'，并把 n（及其外部工作表名）登记进 external_sheets。

    非外部引用原样返回。external_sheets 是 {link_index: 外部工作表名}，供
    workbook_to_univer_snapshot 决定合成表该搬哪张外部表的值。
    """
    match = _EXTERNAL_REF_RE.match(ref)
    if not match:
        return ref
    index = int(match.group(1))
    rest = match.group(2)
    if "!" in rest:
        sheet_name, a1 = rest.split("!", 1)
    else:
        sheet_name, a1 = "", rest
    external_sheets.setdefault(index, sheet_name)
    return f"{_EXT_SHEET_PREFIX}{index}!{a1}"


def _build_external_sheet(
    sheet_id: str,
    cells: dict[tuple[int, str], object] | None,
) -> dict:
    """把外部链接缓存格按原始行列坐标铺进一张合成隐藏表（坐标各减 1 转 0 基）。"""
    cell_data: dict = {}
    max_row = -1
    max_col = -1
    for (row_number, col_letters), value in (cells or {}).items():
        try:
            col_index = column_index_from_string(col_letters) - 1
        except Exception:
            continue
        row_index = row_number - 1
        if row_index < 0 or col_index < 0:
            continue
        cell_data.setdefault(row_index, {})[col_index] = {"v": value}
        max_row = max(max_row, row_index)
        max_col = max(max_col, col_index)
    return {
        "id": sheet_id,
        "name": sheet_id,
        "hidden": 1,
        "rowCount": max(max_row + 1, MIN_ROW_COUNT),
        "columnCount": max(max_col + 1, MIN_COL_COUNT),
        "defaultColumnWidth": DEFAULT_COL_WIDTH,
        "defaultRowHeight": DEFAULT_ROW_HEIGHT,
        "freeze": {},
        "mergeData": [],
        "cellData": cell_data,
        "rowData": {},
        "columnData": {},
    }


def _referenced_external_links(sheets: dict) -> set[int]:
    """扫描已写出的公式串，收集实际被引用的合成表下标（_ext{n} 里的 n）。

    为什么要扫描而非按登记合成：模板的 8 个指向外部的名字里，全局名指向 [2]、集成工作量
    细表的局部同名指向 [1]（Excel 作用域下局部覆盖全局），于是展开后的 18 个公式全部命中
    局部名、只引用 _ext1；[2] 的候选表没有任何公式引用，合成出来是纯冗余。
    故先把候选 link 登记在册，最后只对该集合里的 link 建表。
    """
    found: set[int] = set()
    for sheet in sheets.values():
        for row in sheet["cellData"].values():
            for cell in row.values():
                formula = cell.get("f")
                if formula:
                    found.update(int(m) for m in _EXT_SHEET_REF_RE.findall(formula))
    return found


def _worksheet_to_sheet(
    ws: Worksheet,
    sheet_id: str,
    styles: dict,
    style_ids: dict,
    resolver: _ColorResolver,
    name_to_ref: dict[str, str],
) -> dict:
    """单个 openpyxl Worksheet → Univer IWorksheetData（Partial）。

    调用方义务：styles / style_ids 是工作簿级共享字典，本函数就地写入，
    以保证样式跨 sheet 去重、id 全局唯一；resolver 按工作簿构造一次后传入。
    name_to_ref 是**本表生效**的定义名称映射（全局名 ∪ 本表工作表级名，同名时局部覆盖
    全局，与 Excel 作用域一致），由 workbook_to_univer_snapshot 逐表构造，用
    expand_defined_names 把公式里的定义名称展开成 A1 引用，弥补 Univer 不解析定义名称。
    """
    cell_data: dict = {}
    max_row = 0
    max_col = 0

    for row in ws.iter_rows():
        for cell in row:
            value = cell.value
            if value is None and not _has_visible_style(cell):
                continue                       # 空值且无可见样式：不产出
            row_idx = cell.row - 1
            col_idx = cell.column - 1

            entry: dict = {}
            if value is not None:
                max_row = max(max_row, row_idx)
                max_col = max(max_col, col_idx)
                formula_text = None
                if isinstance(value, ArrayFormula):
                    formula_text = value.text
                elif isinstance(value, str) and value.startswith("="):
                    formula_text = value
                if formula_text is not None:
                    # 公式单元格不写值字段；定义名称在此展开成 A1 引用
                    # （design-agent 模板有数组公式 INDEX(FILTER(...))，同样取其 .text）
                    # openpyxl 读 xlsx 会给新函数加 _xlfn./_xlws. 前缀（XLOOKUP/FILTER），
                    # Univer 公式引擎认的是不带前缀的函数名，去掉后再交给前端重算。
                    formula_text = re.sub(r"_xlfn\._xlws\.", "", formula_text)
                    formula_text = re.sub(r"_xlfn\.", "", formula_text)
                    entry["f"] = expand_defined_names(formula_text, name_to_ref)
                else:
                    entry["v"] = value

            style_key, style_payload = _style_key_and_payload(cell, resolver)
            if style_key is not None:
                style_id = style_ids.get(style_key)
                if style_id is None:
                    style_id = f"s{len(style_ids) + 1}"
                    style_ids[style_key] = style_id
                    styles[style_id] = style_payload
                entry["s"] = style_id

            if not entry:
                continue                       # 既不产出值也无有效样式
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

    # 取 max(有值范围, ws.max_row/max_column, MIN_*)：
    # 模板声明的 used range 比有值范围大得多（表一/表二 max_row=125 而内容仅到 29 行，
    # 表五 133/30）。保留 ws.max_row 是为了与 Excel 的 used range 一致——Excel 同样会
    # 显示这些空行（仅有网格线，无边框/填充）。
    # 代价：预览下方会出现较大空区。已在 Task 4 的验收清单里列为需目视确认项。
    row_count = max(max_row + 1, ws.max_row or 0, MIN_ROW_COUNT)
    column_count = max(max_col + 1, ws.max_column or 0, MIN_COL_COUNT)

    column_data: dict = {}
    for letter, dim in ws.column_dimensions.items():
        if not letter.isalpha():
            continue                           # 分组列键（如 "A:C"）无法转列号，跳过
        col_idx = column_index_from_string(letter) - 1
        if not 0 <= col_idx < column_count:
            continue                           # Excel 幽灵列：渲染不到，纯死重
        item: dict = {}
        if dim.width is not None:
            item["w"] = _excel_col_width_to_px(dim.width)
        if dim.hidden:
            item["hd"] = 1                     # BooleanNumber: 1 = 隐藏
        if item:
            column_data[col_idx] = item

    row_data: dict = {}
    for row_idx, dim in ws.row_dimensions.items():
        r0 = row_idx - 1
        if not 0 <= r0 < row_count:
            continue
        item = {}
        if dim.height is not None:
            item["h"] = _excel_row_height_to_px(dim.height)
        if dim.hidden:
            item["hd"] = 1
        if item:
            row_data[r0] = item

    freeze: dict = {}
    if ws.freeze_panes:
        try:
            f_row, f_col = _split_coord(ws.freeze_panes)
        except ValueError:
            f_row, f_col = 0, 0
        if f_row or f_col:
            freeze = {
                "xSplit": f_col,
                "ySplit": f_row,
                "startRow": f_row,
                "startColumn": f_col,
            }

    return {
        "id": sheet_id,
        "name": ws.title,
        "hidden": 1 if ws.sheet_state in ("hidden", "veryHidden") else 0,
        "rowCount": row_count,
        "columnCount": column_count,
        "defaultColumnWidth": DEFAULT_COL_WIDTH,
        "defaultRowHeight": DEFAULT_ROW_HEIGHT,
        "freeze": freeze,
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
    resolver = _ColorResolver(wb)
    # 定义名称解析按 Excel 作用域做：全局名对所有表生效，工作表级名（localSheetId）
    # 只在自己那张表生效且覆盖同名全局名。两类都只收 RANGE 类型（见 _range_names_from）。
    # 外部引用（[n]Sheet!Ref）在构造映射时即改写成指向合成隐藏表 _ext{n}，并登记**候选**
    # link（index → 外部工作表名）；真正合成哪些表以下方的公式扫描结果为准。
    external_sheets: dict[int, str] = {}
    global_names = {
        key: _rewrite_external_ref(value, external_sheets)
        for key, value in _defined_name_map(wb).items()
    }

    skipped: list[str] = []
    for idx, ws in enumerate(wb.worksheets):
        # design-agent 模板隐藏表 EU 有 1,291,840 个实例单元格（16,157 列 ×84 行），
        # 转成 Univer 快照会撑爆 JSON；超过 5 万格的表在预览里跳过（数据仍在 xlsx 原表）。
        if len(getattr(ws, "_cells", {}) or {}) > 50000:
            skipped.append(ws.title)
            continue
        sheet_id = f"sheet{idx + 1}"
        local_names = {
            key: _rewrite_external_ref(value, external_sheets)
            for key, value in _sheet_defined_name_map(ws).items()
        }
        name_to_ref = {**global_names, **local_names}
        sheets[sheet_id] = _worksheet_to_sheet(
            ws, sheet_id, styles, style_ids, resolver, name_to_ref
        )
        sheet_order.append(sheet_id)

    # 🔧 模板坏冻结修正（不能改模板本身：tests/test_write_table_4_material.py 有 md5 守护）。
    # 预算模板.xlsx 的「表四主材」冻结窗格被误设为 C104（ySplit=103）：冻结区吞掉整个
    # 数据区，Univer 渲染出的这张表没有滚动条、无法滚动。该表表头到第 8 行（第 9 行起
    # 才是数据段），按「表四设备 = B12（冻结其全部表头 + A 列）」的同款意图修正为 C9
    # （冻结 1–8 行 + A/B 两列）。加 ySplit>8 的条件是为了不动将来有人修复模板后的正确值。
    material_sheet = next((s for s in sheets.values() if s.get("name") == "表四主材"), None)
    if material_sheet and material_sheet.get("freeze", {}).get("ySplit", 0) > 8:
        material_sheet["freeze"] = {
            "xSplit": 2, "ySplit": 8, "startRow": 8, "startColumn": 2,
        }

    # 只为**实际被某个公式引用**的 link 追加合成的外部缓存表（隐藏）：Univer 不读外部链接，
    # 只能把缓存值搬进来；未被引用的候选 link 不产出表（避免冗余的重复 payload）。
    # 某个 link 被引用但缓存缺失 → 合成一张空表（Univer 算不出结果，但不会崩）。
    referenced_links = _referenced_external_links(sheets)
    if referenced_links:
        cache = _external_cache_from_workbook(wb)
        for link_index in sorted(referenced_links):
            ext_sheet_name = external_sheets.get(link_index)
            sheet_id = f"{_EXT_SHEET_PREFIX}{link_index}"
            cells = (cache.get(link_index) or {}).get(ext_sheet_name) if ext_sheet_name else None
            if cells is None:
                # 缓存缺失或名字里没带工作表名：退回合并该 link 的全部外部表
                merged: dict[tuple[int, str], object] = {}
                for part in (cache.get(link_index) or {}).values():
                    merged.update(part)
                cells = merged
            sheets[sheet_id] = _build_external_sheet(sheet_id, cells)
            sheet_order.append(sheet_id)

    return {
        "id": workbook_id,
        "name": name,
        "appVersion": UNIVER_APP_VERSION,
        "locale": UNIVER_LOCALE,
        "sheetOrder": sheet_order,
        "sheets": sheets,
        "styles": styles,
        "_skipped_sheets": skipped,
    }
