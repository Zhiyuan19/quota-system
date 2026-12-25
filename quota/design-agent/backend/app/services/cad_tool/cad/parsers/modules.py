"""光模块技术参数字典：横向参数字典（首列参数名、其后每型号一列）。

字典版式（v3.8）：
    每个 sheet 一个速率系列（sheet 名即系列名，如 `800G系列` → `800GE`），
    **同一 sheet 内可有多个子表块**（如 `100G系列` 的 表1 <2KM / 表2 ≥2KM / 表3 CFP2）。
    块以「封装」行为起点、以「表 N｜…」小标题行或下一个「封装」行为分界，
    块内 A 列为参数名、其后每型号一列。解析不再受行数上限截断。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import openpyxl

SERIES_SPEED = {
    "800G系列": "800GE",
    "400G系列": "400GE",
    "200G系列": "200GE",
    "100G系列": "100GE",
    "40G系列": "40GE",
    "25G系列": "25GE",
    "10G系列": "10GE",
    "GE系列": "GE",
}


@dataclass
class ModuleEntry:
    series: str
    speed: str
    package: str
    model: str
    connector: str
    media: str
    max_distance_text: str
    max_distance_m: int | None

    @property
    def is_mpo(self) -> bool:
        c = re.sub(r"^DUAL\s+", "", (self.connector or "").strip(), flags=re.IGNORECASE)
        return c.upper().startswith("MPO")


def _parse_distance(text: str) -> int | None:
    """从「最大传输距离」原文取一个保守的整数米值。

    取值优先级：
      1. 文本声明了 OM3 档 → 取 OM3 可达距离（`550~1000m` 取区间下界 550，不取上限）；
      2. 否则取首个 km 值（注意 km 必须整体匹配，不能把 `2km` 的 `2m` 误当米）；
      3. 否则取首个 m 值。
    解析不到（如多介质混写、无数字）返回 None——不猜、不兜底。
    """
    if not text:
        return None
    t = str(text)
    # OM3 档：兼容 `OM3` / `OM3/OM4`；数值到单位之间允许换行、括号与直径描述
    m = re.search(
        r"OM3(?:/OM4)?[\s\S]{0,80}?(\d+(?:\.\d+)?)(?:\s*[~～]\s*(\d+(?:\.\d+)?))?\s*(m|km)",
        t,
    )
    if m:
        v = float(m.group(1))
        return int(v * 1000) if m.group(3) == "km" else int(v)
    m = re.search(r"(\d+(?:\.\d+)?)\s*km", t)
    if m:
        return int(float(m.group(1)) * 1000)
    m = re.search(r"(\d+(?:\.\d+)?)\s*m(?![a-zA-Z])", t)
    if m:
        return int(float(m.group(1)))
    return None


def _row_values(ws, r: int) -> list:
    return [ws.cell(r, c).value for c in range(2, ws.max_column + 1)]


def _split_blocks(ws) -> list[dict[str, list]]:
    """把一个 sheet 按子表块切开：每块内 key（A 列参数名）→ 该行各型号列的值。"""
    blocks: list[dict[str, list]] = []
    cur: dict[str, list] = {}
    for r in range(1, ws.max_row + 1):
        raw = ws.cell(r, 1).value
        key = str(raw).strip() if raw is not None else ""
        if not key:
            continue
        if key.startswith("表"):
            # 子表小标题行（如「表 2｜100GE系列…」）：结束当前块
            if cur:
                blocks.append(cur)
                cur = {}
            continue
        if key == "封装":
            if cur:
                blocks.append(cur)
            cur = {"封装": _row_values(ws, r)}
            continue
        if cur:
            cur[key] = _row_values(ws, r)
    if cur:
        blocks.append(cur)
    return blocks


def load_dictionary(path: str | Path) -> list[ModuleEntry]:
    path = Path(path)
    if not path.exists():
        return []
    wb = openpyxl.load_workbook(path, data_only=True)
    out: list[ModuleEntry] = []
    for ws in wb.worksheets:
        speed = SERIES_SPEED.get(ws.title.replace(" ", ""), "")
        for block in _split_blocks(ws):
            models = block.get("型号") or []
            for i, model in enumerate(models):
                if model is None or str(model).strip() == "":
                    continue
                pkg = (block.get("封装") or [])[i] if i < len(block.get("封装") or []) else ""
                conn = (block.get("连接器类型") or [])[i] if i < len(block.get("连接器类型") or []) else ""
                media = (block.get("光纤类型") or [])[i] if i < len(block.get("光纤类型") or []) else ""
                dist = (block.get("最大传输距离") or [])[i] if i < len(block.get("最大传输距离") or []) else ""
                out.append(
                    ModuleEntry(
                        series=ws.title,
                        speed=speed,
                        package=str(pkg or ""),
                        model=str(model),
                        connector=str(conn or ""),
                        media=str(media or ""),
                        max_distance_text=str(dist or ""),
                        max_distance_m=_parse_distance(dist),
                    )
                )
    return out


def select(entries: list[ModuleEntry], speed: str, media: str) -> ModuleEntry | None:
    """按速率 + 介质选型；同条件多型号时取最大传输距离最小者（够用即可，不猜型号级差异）。"""
    cands = [e for e in entries if e.speed == speed and media in e.media]
    if not cands:
        return None
    cands.sort(key=lambda e: (e.max_distance_m or 10**9, e.model))
    return cands[0]
