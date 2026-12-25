# -*- coding: utf-8 -*-
"""机架立面图（设备面板图 / 设备摆放图）解析：PDF 矢量文字 + 图元 → 每台设备的机柜、U 位、高度。

适用对象：工程图纸里的「机柜立面/设备面板」页，典型特征：
  * 每列一个机柜，顶部有「机架编号:01-01」这类表头；
  * 机柜右侧有一列 U 位标尺（等距短横线，1U ≈ 10pt），标尺上的数字（10/20/30/40）自顶向下递增；
  * 设备画成横向矩形框，框内写「型号（中文名称）」或「型号 / 中文名称」；
  * 底部有「机架保护地」条、图例区（原有设备/新增设备/相关设备…）。

只做几何与文字解析，不判断设备是新增还是原有（由 generic_facts 结合安装表判定）。
"""
from __future__ import annotations

import re
from typing import Optional

from .facts import FactDraft

_RACK_HDR_RE = re.compile(r"^(?:机架|机柜)(?:编号|号)\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9\-_]*)$")
_RACK_HDR_LABEL_RE = re.compile(r"^(?:机架|机柜)(?:编号|号)\s*[:：]?$")
_MODEL_LINE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-._/()（）]*$")
_NOISE_EXACT = {"电口", "光口", "光", "口", "电源", "进", "出", "进/出", "千兆电口千兆光口",
                "机架保护地", "原有设备", "新增设备", "相关设备", "本期涉及设备"}
_NOISE_RE = re.compile(r"^(接|配).*(空开|电源)|^接\d|电口|光口|^[A-Za-z]?\d{1,2}$|^[\d.×xX*/=-]+$")
_MAX_TOP_U = 47  # 模板机柜正视图行 3..49 对应 47U..1U（超出部分模板画不下）


def _s(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _rects(page) -> list[tuple[float, float, float, float]]:
    """页面里的矩形（来自 re 图元，或 4~6 段线组成的闭合矩形路径），像素坐标去重。"""
    out: list[tuple[float, float, float, float]] = []
    seen: set[tuple[int, int, int, int]] = set()

    def add(r):
        x0, y0, x1, y1 = float(r[0]), float(r[1]), float(r[2]), float(r[3])
        if x1 - x0 < 3 or y1 - y0 < 3:
            return
        k = (round(x0), round(y0), round(x1), round(y1))
        if k in seen:
            return
        seen.add(k)
        out.append((x0, y0, x1, y1))

    try:
        drawings = page.get_drawings()
    except Exception:
        return out
    for it in drawings:
        items = it.get("items", [])
        for item in items:
            try:
                if item[0] == "re":
                    add(item[1])
                elif item[0] == "qu":
                    q = item[1]
                    add(q.rect if hasattr(q, "rect") else q)
            except Exception:
                continue
        try:
            if 3 <= len(items) <= 8 and it.get("rect") is not None:
                add(it["rect"])
        except Exception:
            continue
    return out


def _h_segments(page) -> list[tuple[float, float, float]]:
    """水平线段 (x0, x1, y)。"""
    out: list[tuple[float, float, float]] = []
    try:
        drawings = page.get_drawings()
    except Exception:
        return out
    for it in drawings:
        for item in it.get("items", []):
            try:
                if item[0] == "l":
                    a, b = item[1], item[2]
                    if abs(a.y - b.y) <= 0.6 and abs(a.x - b.x) > 1:
                        out.append((min(a.x, b.x), max(a.x, b.x), (a.y + b.y) / 2.0))
                elif item[0] == "re":
                    r = item[1]
                    out.append((r.x0, r.x1, r.y0))
                    out.append((r.x0, r.x1, r.y1))
                elif item[0] == "qu":
                    r = item[1].rect if hasattr(item[1], "rect") else item[1]
                    out.append((r.x0, r.x1, r.y0))
                    out.append((r.x0, r.x1, r.y1))
            except Exception:
                continue
    return out


def _cluster(vals: list[float], tol: float = 1.0) -> list[float]:
    out: list[list[float]] = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def _series_from_ys(ys: list[float]) -> list[float]:
    """从一组 y 值里贪心挑出等距序列（U 位标尺刻度），返回格线边界。"""
    ys = _cluster(ys, tol=1.2)
    if len(ys) < 5:
        return []
    diffs = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
    step = sorted(diffs)[len(diffs) // 2]
    if step < 4 or step > 40:
        return []
    seq = [ys[0]]
    for y in ys[1:]:
        d = y - seq[-1]
        if abs(d - step) <= max(1.0, 0.35 * step):
            seq.append(y)
        elif d > 1.4 * step:
            break
    return seq if len(seq) >= 5 else []


def _ruler_boundaries(frame, hsegs: list[tuple[float, float, float]]) -> list[float]:
    """找机柜 U 位标尺的等距横线（不限定左/右，取最长的一列等距刻度），返回格线边界列表。"""
    fx0, fy0, fx1, fy1 = frame
    cands = []
    for x0, x1, y in hsegs:
        if not (fy0 <= y <= fy1):
            continue
        if x0 < fx0 + 2 or x1 > fx1 + 15:
            continue
        if 3 <= (x1 - x0) <= 50:
            cands.append((x0, x1, y))
    if len(cands) < 5:
        return []
    # 按 (x0,x1) 聚类分桶：同一把标尺的刻度共享一对竖边
    buckets: list[dict] = []
    for x0, x1, y in cands:
        hit = None
        for b in buckets:
            if abs(b["x0"] - x0) <= 2.5 and abs(b["x1"] - x1) <= 2.5:
                hit = b
                break
        if hit is None:
            hit = {"x0": x0, "x1": x1, "ys": []}
            buckets.append(hit)
        hit["ys"].append(y)
    best: list[float] = []
    for b in buckets:
        seq = _series_from_ys(b["ys"])
        if len(seq) > len(best):
            best = seq
    return best


def _parse_label(lines: list[str]) -> tuple[str, str]:
    """设备框内文字 → (设备名称, 型号)。支持「型号（名称）」「型号 / 名称」两种写法。"""
    lines = [x for x in lines if x]
    if not lines:
        return "", ""
    if len(lines) == 1:
        s = lines[0]
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9\-._/]*)\s*[（(]([^（）()]+)[）)]$", s)
        if m:
            return m.group(2).strip(), m.group(1).strip()
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9\-._]*)\s*[/／]\s*([\u4e00-\u9fa5][^/／]*)$", s)
        if m and re.search(r"\d", m.group(1)):
            return m.group(2).strip(), m.group(1).strip()
        return s, ""
    model = ""
    names: list[str] = []
    for ln in lines:
        if not model and re.search(r"\d", ln) and _MODEL_LINE_RE.match(ln):
            model = ln
            continue
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9\-._/]*)\s*[（(]([^（）()]+)[）)]$", ln)
        if m and not model:
            model, ln = m.group(1).strip(), m.group(2).strip()
        names.append(ln)
    return " ".join(names).strip(), model


def _box_label(words: list, box) -> tuple[str, str]:
    x0, y0, x1, y1 = box
    picked = []
    for w in words:
        wx0, wy0, wx1, wy1, txt = w[0], w[1], w[2], w[3], str(w[4])
        xc, yc = (wx0 + wx1) / 2.0, (wy0 + wy1) / 2.0
        if not (x0 - 2 <= xc <= x1 + 2 and y0 - 5 <= yc <= y1 + 5):
            continue
        t = _s(txt)
        if not t or t in _NOISE_EXACT or _NOISE_RE.search(t):
            continue
        picked.append((wy0, wx0, t))
    if not picked:
        return "", ""
    picked.sort(key=lambda x: (x[0], x[1]))
    lines: list[list[tuple[float, float, str]]] = []
    for item in picked:
        if lines and abs(item[0] - lines[-1][0][0]) <= 4.0:
            lines[-1].append(item)
        else:
            lines.append([item])
    texts: list[str] = []
    for ln in lines:
        ln.sort(key=lambda x: x[1])
        joined = "".join(t for _, _, t in ln)
        if joined and joined not in texts:
            texts.append(joined)
    return _parse_label(texts)


def _extract_page(page, page_no: int) -> list[FactDraft]:
    try:
        words = [w for w in page.get_text("words") if str(w[4]).strip()]
    except Exception:
        return []
    headers = []
    for i, w in enumerate(words):
        txt = _s(w[4]).replace(" ", "")
        m = _RACK_HDR_RE.match(txt)
        if m:
            headers.append((m.group(1), (w[0] + w[2]) / 2.0, w[1], w[3]))
            continue
        # 「机架编号：」与编号分成两个文字块的情况：向右找同行的编号词
        if _RACK_HDR_LABEL_RE.match(txt):
            best = None
            for w2 in words[i + 1:]:
                if abs((w2[1] + w2[3]) / 2.0 - (w[1] + w[3]) / 2.0) > 4:
                    continue
                if w2[0] < w[0]:
                    continue
                t2 = _s(w2[4]).replace(" ", "")
                if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-_]{1,}", t2) and re.search(r"\d", t2):
                    if best is None or w2[0] < best[0]:
                        best = w2
            if best is not None:
                headers.append((_s(best[4]).replace(" ", ""), (best[0] + best[2]) / 2.0, w[1], w[3]))
    if not headers:
        return []
    rects = _rects(page)
    hsegs = _h_segments(page)
    facts: list[FactDraft] = []
    for rack, hx, hy0, hy1 in headers:
        frames = [r for r in rects
                  if r[1] >= hy1 - 6 and r[0] - 50 <= hx <= r[2] + 50 and (r[2] - r[0]) >= 60
                  and (r[3] - r[1]) >= 200]
        if not frames:
            continue
        frame = min(frames, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
        fx0, fy0, fx1, fy1 = frame
        bounds = _ruler_boundaries(frame, hsegs)
        if len(bounds) < 5:
            continue
        n_slots = len(bounds) - 1
        step = (bounds[-1] - bounds[0]) / n_slots
        # 设备框：在机柜内、宽度占机柜 45%~95%、高度 ≥ 0.6U、避开标尺
        cands = []
        for (x0, y0, x1, y1) in rects:
            w, h = x1 - x0, y1 - y0
            if x0 < fx0 + 8 or x1 > fx1 - 2:
                continue
            if y0 < bounds[0] - 2 or y1 > bounds[-1] + 2:
                continue
            if w < (fx1 - fx0) * 0.45 or w > (fx1 - fx0) * 0.95:
                continue
            if h < step * 0.55:
                continue
            cands.append((x0, y0, x1, y1))
        if not cands:
            continue
        cx0 = sorted(c[0] for c in cands)[len(cands) // 2]
        cx1 = sorted(c[2] for c in cands)[len(cands) // 2]
        wide = [c for c in cands if abs(c[0] - cx0) <= 6 and abs(c[2] - cx1) <= 6]
        if not wide:
            continue

        def slot_span(y0, y1):
            i0 = min(range(len(bounds)), key=lambda i: abs(bounds[i] - y0))
            i1 = min(range(len(bounds)), key=lambda i: abs(bounds[i] - y1))
            return min(i0, i1), max(i0, i1)  # 占用边界区间 [k0, k1)，0-based 格号 k0..k1-1

        devices: list[tuple[str, str, int, int, int]] = []  # name, model, top_u, height, qty
        covered_cells: set[int] = set()
        for box in sorted(wide, key=lambda b: b[1]):
            name, model = _box_label(words, box)
            if not name:
                continue
            k0, k1 = slot_span(box[1], box[3])
            h = max(1, k1 - k0)
            start_u = n_slots - k0  # 自底向上编号：最底一格 = 1U
            covered_cells.update(range(k0, k1))
            if start_u > _MAX_TOP_U:
                continue  # 超出模板 47U 画不下，跳过该框（避免越界机位）
            devices.append((name, model, start_u, h, 1))
        # 并排的窄设备框（如两个千兆光电转换器并排占同一 U）：并成一条设备记录
        narrow = []
        for (x0, y0, x1, y1) in rects:
            w, h = x1 - x0, y1 - y0
            if x0 < cx0 - 2 or x1 > cx1 + 2:
                continue
            if y0 < bounds[0] - 2 or y1 > bounds[-1] + 2:
                continue
            if w <= (fx1 - fx0) * 0.45 and w >= (fx1 - fx0) * 0.18 and step * 0.6 <= h <= step * 1.6:
                narrow.append((x0, y0, x1, y1))
        groups: dict[int, list] = {}
        for b in narrow:
            yc = (b[1] + b[3]) / 2.0
            key = min(range(len(bounds) - 1), key=lambda i: abs((bounds[i] + bounds[i + 1]) / 2.0 - yc))
            groups.setdefault(key, []).append(b)
        for key, boxes in groups.items():
            if key in covered_cells:
                continue
            union = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                     max(b[2] for b in boxes), max(b[3] for b in boxes))
            if (union[2] - union[0]) < (cx1 - cx0) * 0.45:
                continue
            labels = []
            for b in sorted(boxes, key=lambda x: x[0]):
                nm, md = _box_label(words, b)
                if nm:
                    labels.append((nm, md))
            if not labels:
                continue
            name = "、".join(x[0] for x in labels)
            model = labels[0][1] if len(labels) == 1 else ""
            if n_slots - key <= _MAX_TOP_U:
                devices.append((name, model, n_slots - key, 1, len(labels)))
        if not devices:
            continue
        devices.sort(key=lambda d: (-d[2], d[0]))  # 自上而下（U 大的在上）
        for name, model, start_u, h, qty in devices:
            vals = {
                "机柜编号": rack, "设备": name, "厂家型号": model,
                "数量": qty, "单位": "台", "单台高度": h, "备注": "",
                "来源": "设备面板图", "顶U": start_u,
            }
            import json as _json
            facts.append(FactDraft(
                category="rack_device", name=f"{rack} {name}"[:120],
                value=_json.dumps(vals, ensure_ascii=False),
                evidence=f"page:{page_no}:elevation:{rack}", confidence=0.85,
            ))
            slot = {"rack": rack, "device": name, "start_u": start_u, "height_u": h, "来源": "设备面板图"}
            facts.append(FactDraft(
                category="rack_slot", name=f"{rack} {name}"[:120],
                value=_json.dumps(slot, ensure_ascii=False),
                evidence=f"page:{page_no}:elevation:{rack}", confidence=0.85,
            ))
    return facts


def extract_rack_elevation_facts(path) -> list[FactDraft]:
    """对 PDF 逐页找「机柜立面/设备面板」图，返回 rack_device + rack_slot 事实。"""
    try:
        import pymupdf as _pdf
    except Exception:
        try:
            import fitz as _pdf  # type: ignore
        except Exception:
            return []
    try:
        doc = _pdf.open(str(path))
    except Exception:
        return []
    out: list[FactDraft] = []
    try:
        for i in range(min(doc.page_count, 40)):
            page = doc.load_page(i)
            try:
                out.extend(_extract_page(page, i + 1))
            except Exception:
                continue
    finally:
        try:
            doc.close()
        except Exception:
            pass
    return out
