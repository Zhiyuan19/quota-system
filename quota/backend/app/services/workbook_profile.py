"""工作簿结构画像 —— 让 agent「看懂」任意格式的图纸，而不是逐格读。

为什么需要它：图纸的表头千变万化（单行表头、两行合并表头、并排多组列、
表头在第 1 行或第 4 行、机房写在 sheet 名或数据格里）。每个具体问题都写一段
专用解析代码是维护不住的。这里把「一本书」抽象成可查询的结构：

    sheets[]: {name, kind, rows, cols, header_row, data_start, room_hint,
               columns[]: {i, name, concept, samples[], fill_rate},
               sections[]: 分组标题行（如「RMSW 到计算网核心」）}

`concept` 是列的语义（机房/机架/设备/线缆类型/规格/数量/长度/走线方式/备注…），
查询时用语义而不是列号，于是不同版式的图纸都能用同一套问法。

画像按 (路径, mtime) 缓存（见 services/sheet_cache），一次构建、反复查询。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.services.sheet_cache import load_sheets

# ── 列语义字典：别名按「越具体越靠前」排列，先命中先返回 ──
CONCEPTS: list[tuple[str, tuple[str, ...]]] = [
    ("走线方式", ("走线方式", "走线", "敷设方式", "布放方式", "安装方式")),
    ("机房", ("所在机房", "所属机房", "机房名称", "机房", "局站", "安装位置", "位置")),
    ("机架", ("机架编号", "机柜编号", "机架号", "机柜号", "对应图纸机架", "系统机架号", "机架")),
    ("设备", ("设备名称", "上架设备名称", "设备", "网元名称", "网元")),
    ("线缆类型", ("电缆名称", "线缆名称", "类型", "名称", "器材名称", "物料名称")),
    ("规格", ("电缆规格", "规格程式", "规格型号", "规格", "型号")),
    ("数量", ("数量(条)", "数量（条）", "条数", "总数量", "数量", "台数", "合计数量")),
    ("长度", ("替换后长度", "主干长度", "分支长度", "总长度", "距离(m)", "距离（m）",
              "距离", "长度")),
    ("ODF", ("odf", "光分配架", "光纤分配架")),
    ("端口", ("端口", "端口号", "端口数量")),
    ("备注", ("备注", "说明", "备注信息")),
    ("单位", ("单位",)),
    ("序号", ("序号", "编号")),
]

# sheet 类型（只影响展示排序与默认提示，不影响能否查询）
SHEET_KINDS: list[tuple[str, tuple[str, ...]]] = [
    ("布线", ("布线", "线缆", "跳线", "布放")),
    ("耗材", ("耗材", "材料")),
    ("设备", ("设备清单", "设备表", "设备")),
    ("机房", ("功耗", "功率", "用电", "机柜")),
    ("网管", ("网管", "资源", "台账")),
    ("索引", ("索引", "汇总", "统计")),
]

# 走线方式归一：原名 → 标准名（未命中保留原文）
ROUTING_STYLES: list[tuple[str, tuple[str, ...]]] = [
    ("上走线", ("上走线", "走线架上", "桥架上", "顶部走线", "架空")),
    ("下走线", ("下走线", "地板下", "活动地板", "地板内", "底下走线")),
    ("桥架/线槽", ("桥架", "线槽", "槽道", "走线架", "线架")),
    ("穿管", ("穿管", "管内", "线管", "pvc管")),
    ("明线", ("明线", "明敷", "沿墙")),
    ("暗线", ("暗线", "暗敷", "预埋")),
]

_HEADER_SCAN = 40          # 表头最多往下找 40 行
_MIN_HEADER_HITS = 2       # 至少命中 2 个语义列才算表头
_SAMPLE_ROWS = 40          # 每列取多少行做样例/填充率统计


def norm(v) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        # 快路径：没有换行/连续空白就不用跑正则（画像要扫几十万格，这里很关键）
        s = v.strip()
        if "\n" not in s and "\r" not in s and "  " not in s:
            return s
        return re.sub(r"\s+", " ", s.replace("\n", " ")).strip()
    s = str(v)
    if s.lower() == "nan":
        return ""
    return re.sub(r"\s+", " ", s.replace("\n", " ")).strip()


def compact(v) -> str:
    return re.sub(r"[\s()（）\[\]【】:：/·._-]+", "", norm(v)).lower()


# 「跨机房距离」「本机房线长」「走线架号」这类列名里含关键词但语义不是关键词本身
_QTY_GUARD = re.compile(r"距离|长度|线长|数量|条数|编号|号|个数|占比|是否|方向")
_ROOM_TAIL = re.compile(r"机房\s*\d*$")


def concept_of(name: str) -> str:
    """列名 → 语义。先精确（去括号后相等），再按最长别名做包含匹配。

    「跨机房距离」不能算机房、「走线架号」不能算走线方式 —— 含度量/编号词时降级为
    该列的真实语义（长度 / 机架），靠 _QTY_GUARD 拦住。
    """
    c = compact(name)
    if not c:
        return ""
    for concept, aliases in CONCEPTS:
        for a in aliases:
            if compact(a) == c:
                return concept

    best, best_len = "", 0
    for concept, aliases in CONCEPTS:
        for a in aliases:
            ac = compact(a)
            if len(ac) < 2 or ac not in c:
                continue
            if concept == "机房" and not _ROOM_TAIL.search(c):
                continue          # 「跨机房距离」「本机房线长」不算机房列
            if _QTY_GUARD.search(c) and concept in ("机房", "走线方式", "设备", "线缆类型"):
                continue
            if len(ac) > best_len:
                best, best_len = concept, len(ac)
    return best


def sheet_kind(name: str) -> str:
    for kind, keys in SHEET_KINDS:
        if any(k in name for k in keys):
            return kind
    return "其他"


def normalize_routing_style(text: str) -> str:
    """走线方式归一：'走线架上走线' / '地板下走线' → '上走线' / '下走线'。"""
    t = norm(text).lower()
    if not t:
        return ""
    for std, keys in ROUTING_STYLES:
        if any(k.lower() in t for k in keys):
            return std
    return norm(text)


def to_number(v) -> float | None:
    """把 '48' / '48条' / '1,200' 转成数字；转不了返回 None。"""
    s = norm(v).replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group())
    except ValueError:
        return None


# ── 机房名比较（去项目前缀，容忍「知识城A3栋3F数据机房01」vs「A3栋3F数据机房01」）──
_ROOM_TEXT_RE = re.compile(r"(?:数据)?机房\s*\d+|布线间|走线间|电力室|电池室")
_ROOM_CORE_RE = re.compile(r"(?:[a-z]?\d+[a-z]?栋)?[^栋]{0,10}(?:数据)?机房\s*\d+|布线间|走线间")


def room_match(a: str, b: str) -> bool:
    ca, cb = compact(a), compact(b)
    if not ca or not cb:
        return False
    ma, mb = _ROOM_CORE_RE.search(ca), _ROOM_CORE_RE.search(cb)
    ka = ma.group(0) if ma else ca
    kb = mb.group(0) if mb else cb
    return ka in kb or kb in ka or (len(ka) >= 4 and ka[-4:] == kb[-4:])


# ── 按取值反推列语义（表头被合并/错位时兜底）──
_ROUTING_SET = {"上走线", "下走线", "桥架/线槽", "穿管", "明线", "暗线"}


def infer_concept_by_values(samples: list[str], current: str) -> str:
    """表头不可信时用取值反推：一列全是「上走线/下走线」→ 走线方式；全是机房名 → 机房。

    「不同格式的工作簿」经常出现表头缺失/错位（例如装架图布线表里那列标题写着
    「是否同机柜」，值却是上走线），只看表头会失手。仅当当前语义为空或「备注」时改写，
    不覆盖明确识别出来的语义。
    """
    vals = [s for s in samples if s]
    if len(vals) < 3:
        return current
    routing = sum(1 for v in vals if normalize_routing_style(v) in _ROUTING_SET)
    rooms = sum(1 for v in vals if _ROOM_TEXT_RE.search(v))
    # 走线方式取值高度特征化（上走线/下走线/桥架…），命中率过半就采信，
    # 即使表头被识别成了「是否同机柜」这类词
    if routing / len(vals) >= 0.5:
        return "走线方式"
    if current in ("", "备注") and rooms / len(vals) >= 0.5:
        return "机房"
    return current


@dataclass
class Column:
    index: int
    name: str
    concept: str = ""
    samples: list[str] = field(default_factory=list)
    fill_rate: float = 0.0

    def to_dict(self) -> dict:
        return {"index": self.index, "name": self.name, "concept": self.concept,
                "fill_rate": round(self.fill_rate, 2), "samples": self.samples[:5]}


@dataclass
class SheetProfile:
    name: str
    kind: str
    rows: int
    cols: int
    header_row: int
    data_start: int
    room_hint: str = ""
    title: str = ""
    columns: list[Column] = field(default_factory=list)
    sections: list[dict] = field(default_factory=list)   # [{row, text}]

    def concept_cols(self, concept: str) -> list[Column]:
        return [c for c in self.columns if c.concept == concept]

    def to_dict(self) -> dict:
        return {
            "sheet": self.name, "kind": self.kind, "rows": self.rows, "cols": self.cols,
            "header_row": self.header_row, "room_hint": self.room_hint,
            "columns": [c.to_dict() for c in self.columns if c.concept or c.fill_rate > 0.1],
            "concepts": sorted({c.concept for c in self.columns if c.concept}),
        }


@dataclass
class WorkbookProfile:
    path: str
    sheets: list[SheetProfile] = field(default_factory=list)

    def find(self, pattern: str) -> list[SheetProfile]:
        """按 sheet 名匹配：支持 * ? 通配（不锚定，'布线表*' 也能命中「业务布线表（…）」）。"""
        if not pattern:
            return list(self.sheets)
        if "*" in pattern or "?" in pattern:
            rx = re.compile(re.escape(pattern).replace(r"\*", ".*").replace(r"\?", "."))
            return [s for s in self.sheets if rx.search(s.name)]
        exact = [s for s in self.sheets if s.name == pattern]
        return exact or [s for s in self.sheets if pattern in s.name]

    def to_dict(self, only: str | None = None) -> dict:
        sheets = self.find(only) if only else self.sheets
        return {"path": self.path, "sheet_count": len(self.sheets),
                "sheets": [s.to_dict() for s in sheets]}


_NUM_CELL = re.compile(r"^[\d.,%+\-]+$")
_GRID_ROWS = 160      # 表头/样例只需要前 160 行


def _grid(df) -> list[list[str]]:
    """把前若干行转成规整的二维字符串数组（比逐格 iloc 快一个量级）。"""
    rows = df.head(min(len(df), _GRID_ROWS)).values.tolist()
    return [[norm(v) for v in row] for row in rows]


def _header_score(cells: list[str], i: int) -> float:
    """表头打分：语义命中加分，纯数字格/超长格/靠下位置扣分。

    为什么不能只数「命中几个语义列」：数据行里也常有「上走线」「A2栋…机房02」这种值，
    会被误判成表头。纯数字格（序号/数量/距离）是数据行最强的反信号。
    """
    nonempty = [c for c in cells if c]
    if len(nonempty) < 2:
        return -1e9
    hits = sum(2 for c in nonempty
               if len(c) <= 16 and not _NUM_CELL.match(c) and concept_of(c))
    nums = sum(1 for c in nonempty if _NUM_CELL.match(c))
    longs = sum(1 for c in nonempty if len(c) > 16)
    return hits - 1.2 * nums - 1.0 * longs - 0.25 * i


def _detect_header(grid: list[list[str]]) -> tuple[int, int, list[str]]:
    """找表头行；支持「两行表头」（父行 + 子行）合并成 '自/机架编号'。

    返回 (header_row, data_start, column_names)。
    """
    best, best_score = -1, -1e9
    for i in range(min(_HEADER_SCAN, len(grid))):
        sc = _header_score(grid[i], i)
        if sc > best_score:
            best, best_score = i, sc

    # 两行表头时，子行（机架编号/设备…）的语义命中可能比父行还多。
    # 若上一行同样是「表头样」（≥2 个语义列、无纯数字格、都是短标签），以上一行为父表头。
    if best > 0:
        prev = grid[best - 1]
        nonempty = [c for c in prev if c]
        if (len(nonempty) >= 3
                and sum(1 for c in nonempty if concept_of(c)) >= 2
                and not any(_NUM_CELL.match(c) for c in nonempty)
                and all(len(c) <= 12 for c in nonempty)):
            best -= 1

    if best < 0 or best_score < _MIN_HEADER_HITS:
        best = next((i for i, row in enumerate(grid[:_HEADER_SCAN]) if any(row)), None)
        if best is None:
            return 0, 0, []
        return best, best + 1, list(grid[best])

    parent = list(grid[best])
    data_start = best + 1
    child: list[str] = []

    # 子表头：父列为空、或与父列不同名的短标签（自 → 机架编号/设备；至 → 机架编号/设备）
    if data_start < len(grid):
        nxt = grid[data_start]
        labels = 0
        nums = 0
        for j, c in enumerate(nxt):
            if not c:
                continue
            if _NUM_CELL.match(c):
                nums += 1
                continue
            p = parent[j] if j < len(parent) else ""
            if not p or (len(c) <= 12 and compact(c) != compact(p)):
                labels += 1
        if labels >= 2 and nums <= 1:
            child = nxt
            data_start += 1

    cols: list[str] = []
    width = max(len(parent), len(child))
    for j in range(width):
        p = parent[j] if j < len(parent) else ""
        c = child[j] if j < len(child) else ""
        if p and c and compact(p) != compact(c):
            cols.append(f"{p}/{c}")
        else:
            cols.append(p or c)
    return best, data_start, cols


def _sheet_room_hint(name: str, grid: list[list[str]], header_row: int) -> str:
    """机房线索：优先标题行里的「…机房NN」，否则退回 sheet 名括号里的内容。"""
    for row in grid[:max(1, header_row + 1)]:
        for c in row:
            m = re.search(r"[一-龥A-Za-z0-9]{2,}?(?:数据)?机房\s*\d+", c)
            if m:
                return m.group()
    m = re.search(r"（(.+?)）|\((.+?)\)", name)
    return (m.group(1) or m.group(2)) if m else ""


def _sections(df, data_start: int) -> list[dict]:
    """分组标题行：只有第 1 列有字、其它列全空的长文本行（如「Spine交换机(4楼)」）。"""
    out: list[dict] = []
    end = min(data_start + 300, len(df))
    if end <= data_start:
        return out
    block = df.iloc[data_start:end]
    first = block.iloc[:, 0].astype(str).tolist()
    others = block.iloc[:, 1:].notna().sum(axis=1).tolist()
    for k in range(len(first)):
        text = norm(first[k])
        if text and len(text) >= 4 and others[k] == 0:
            out.append({"row": data_start + k, "text": text[:60]})
    return out


def _profile_sheet(name: str, df) -> SheetProfile:
    grid = _grid(df)
    header_row, data_start, col_names = _detect_header(grid)
    rows, cols_n = df.shape
    sp = SheetProfile(name=name, kind=sheet_kind(name), rows=rows, cols=cols_n,
                      header_row=header_row, data_start=data_start,
                      room_hint=_sheet_room_hint(name, grid, header_row))
    if grid:
        sp.title = next((c for c in grid[0] if c), "")

    sample_end = min(data_start + _SAMPLE_ROWS, len(grid))
    for j, cname in enumerate(col_names):
        if j >= cols_n:
            break
        samples, filled, raw_vals = [], 0, []
        for i in range(data_start, sample_end):
            v = grid[i][j] if j < len(grid[i]) else ""
            if not v:
                continue
            filled += 1
            raw_vals.append(v)
            if len(samples) < 8 and v not in samples:
                samples.append(v[:40])
        total = max(1, sample_end - data_start)
        concept = concept_of(cname)
        # 反推要用「实际出现的值」而不是去重样例：一列只有一种取值（全是上走线）时
        # 去重后只剩 1 个样例，会被样本数不足的判断挡掉
        concept = infer_concept_by_values(raw_vals[:60], concept)
        sp.columns.append(Column(index=j, name=cname, concept=concept,
                                 samples=samples, fill_rate=filled / total))
    sp.sections = _sections(df, data_start)
    return sp


def profile_workbook(path: str) -> WorkbookProfile:
    """构建（或复用）整本工作簿的结构画像。

    115 张表的图纸扫一遍约 1~2 s，按 (路径, mtime) 缓存，避免每次提问都重扫。
    """
    key = _cache_key(path)
    with _lock:
        hit = _cache.get(key)
    if hit is not None:
        return hit

    sheets = load_sheets(path)
    wp = WorkbookProfile(path=path)
    for name, df in sheets.items():
        if df is None or df.empty:
            continue
        try:
            wp.sheets.append(_profile_sheet(name, df))
        except Exception:
            continue

    with _lock:
        _cache[key] = wp
        _order.append(key)
        while len(_order) > 2:
            _cache.pop(_order.pop(0), None)
    return wp


_cache: dict[tuple, WorkbookProfile] = {}
_order: list[tuple] = []
_lock = __import__("threading").Lock()


def _cache_key(path: str) -> tuple:
    from pathlib import Path
    p = Path(path)
    try:
        st = p.stat()
        return (str(p.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(p), 0, 0)


def clear_profile_cache() -> None:
    with _lock:
        _cache.clear()
        _order.clear()
