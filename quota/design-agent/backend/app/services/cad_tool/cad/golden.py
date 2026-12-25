"""金标准对照：把派生结果与真表材料/布线口径逐项比对（不是逐格 diff）。"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import openpyxl

from .models import RunResult
from .parsers.structure import _norm, parse_structure

# 规格串末尾的长度段：`，10m` / `, 2.5 m` / `，长度待确认`
_LEN_TAIL = re.compile(r"[，,]\s*(\d+(?:\.\d+)?\s*m|长度待确认|待确认)\s*$")


def strip_length(spec: str) -> str:
    """去掉规格串末尾的长度段，用于「长度待确认」时按不含长度的规格比对。"""
    return _LEN_TAIL.sub("", spec or "").strip()


def read_material_baseline(template: str | Path) -> list[dict]:
    wb = openpyxl.load_workbook(template, data_only=True)
    name = next((n for n in wb.sheetnames if _norm(n).startswith("材料表")), None)
    if not name:
        return []
    ws = wb[name]
    out: list[dict] = []
    for r in range(3, ws.max_row + 1):
        kind = ws.cell(r, 2).value
        if not kind:
            continue
        out.append(
            {
                "kind": str(kind).strip(),
                "spec": str(ws.cell(r, 3).value or "").strip(),
                "unit": str(ws.cell(r, 4).value or "").strip(),
                "qty": int(ws.cell(r, 5).value or 0),
            }
        )
    return out


def _key(kind: str, spec: str) -> tuple[str, str]:
    """规格串归一：真表里半角/全角逗号混用，只做标点归一，不改内容。"""
    norm = (spec or "").replace("，", ",").replace(" ", "").strip()
    return (kind.strip(), norm)


def compare_materials(result: RunResult, template: str | Path) -> dict:
    """材料表对照。

    长度待确认模式（v3.4）：本工具材料表规格串写成 `…，长度待确认`、且按不含长度的规格归并，
    与真表「按长度分行」不同基数。此时**按 kind + 去长度前缀聚合真表**再比，
    判的是「同规格线缆总条数」是否一致，长度本身标 SKIPPED（本期不测算）。
    """
    baseline = read_material_baseline(template)
    length_pending = any("长度待确认" in (m.spec or "") for m in result.materials)

    if length_pending:
        b_group: dict[tuple[str, str], int] = defaultdict(int)
        for b in baseline:
            b_group[_key(b["kind"], strip_length(b["spec"]))] += b["qty"]
        o_group: dict[tuple[str, str], int] = defaultdict(int)
        for m in result.materials:
            o_group[_key(m.kind, strip_length(m.spec))] += m.qty
        rows: list[dict] = []
        matched = mismatch = 0
        for key, qty in b_group.items():
            val = o_group.get(key)
            if val is None:
                status, delta = "missing", -qty
            elif val == qty:
                status, delta = "match", 0
                matched += 1
            else:
                status, delta = "mismatch", val - qty
                mismatch += 1
            rows.append(
                {
                    "kind": key[0],
                    "spec": f"{key[1]}（各长度合计）" if key[1] else "",
                    "baseline": qty,
                    "ours": val,
                    "delta": delta,
                    "status": status,
                }
            )
        extra = [
            {"kind": k, "spec": f"{s}（各长度合计）" if s else "", "baseline": None, "ours": q, "delta": q, "status": "extra"}
            for (k, s), q in o_group.items()
            if (k, s) not in b_group
        ]
        return {
            "rows": rows + extra,
            "matched": matched,
            "mismatched": mismatch,
            "missing": len([r for r in rows if r["status"] == "missing"]),
            "extra": len(extra),
            "baseline_total": len(b_group),
            "length_pending": True,
            "note": "长度本期不测算：真表按长度分行聚合为「各长度合计」后比对数量；长度维度 SKIPPED",
        }

    ours = {_key(m.kind, m.spec): m.qty for m in result.materials}
    rows: list[dict] = []
    matched = mismatch = 0
    seen: set[tuple[str, str]] = set()
    for b in baseline:
        key = _key(b["kind"], b["spec"])
        seen.add(key)
        val = ours.get(key)
        if val is None:
            status, delta = "missing", -b["qty"]
        elif val == b["qty"]:
            status, delta = "match", 0
            matched += 1
        else:
            status, delta = "mismatch", val - b["qty"]
            mismatch += 1
        rows.append({"kind": b["kind"], "spec": b["spec"], "baseline": b["qty"], "ours": val, "delta": delta, "status": status})
    extra = [
        {"kind": k, "spec": s, "baseline": None, "ours": q, "delta": q, "status": "extra"}
        for (k, s), q in ours.items()
        if _key(k, s) not in seen
    ]
    return {
        "rows": rows + extra,
        "matched": matched,
        "mismatched": mismatch,
        "missing": len([r for r in rows if r["status"] == "missing"]),
        "extra": len(extra),
        "baseline_total": len(baseline),
        "length_pending": False,
    }


def fidelity_report(before: str | Path, after: str | Path) -> dict:
    a = {s["name"]: s for s in parse_structure(before)["sheets"]}
    b = {s["name"]: s for s in parse_structure(after)["sheets"]}
    checks: list[dict] = []
    for name, meta in a.items():
        other = b.get(name)
        if not other:
            checks.append({"sheet": name, "check": "exists", "ok": False})
            continue
        checks.append({"sheet": name, "check": "merges", "ok": sorted(meta["merges"]) == sorted(other["merges"])})
        checks.append({"sheet": name, "check": "col_widths", "ok": meta["col_widths"] == other["col_widths"]})
        checks.append({"sheet": name, "check": "headers", "ok": meta["headers"] == other["headers"]})
    failed = [c for c in checks if not c["ok"]]
    return {"total": len(checks), "failed": failed, "ok": not failed}
