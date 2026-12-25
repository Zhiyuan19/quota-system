# -*- coding: utf-8 -*-
"""P4 校验器：设计计划（语义） + 产出图纸（公式/结构）两级校验。

输出统一结构::

    {
      "ok": bool,                       # 无 error 即通过
      "summary": {"total": n, "passed": n, "warnings": n, "errors": n},
      "errors": [...], "warnings": [...],
      "checks": [{"id","title","severity","status","message","sheet","details"}],
    }

校验不修改任何数据；在线编辑/生成后都会调用。
"""
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.worksheet.formula import ArrayFormula

from .port_sheets import PORT_SHEETS, normalize_sheet_name, port_sheet_names, infer_port_type

BASELINE_STATUSES = {"", "沿用", "现状", "原有"}
EXPECTED_BASE_SHEETS = [
    "修改情况", "组网", "平面图", "设备规格", "设备清单", "功耗表", "引用表", "机柜正视图",
    "布线表", "耗材表", "面板、端口、规格", "风冷舱功耗表", "IPS", "EU", "抗D",
]
EXPECTED_SHEETS = EXPECTED_BASE_SHEETS + PORT_SHEETS
RACKS_PER_ROW = 4          # 机柜正视图每行最多 4 块，超出自动换行到下一组 47U 行区
GROUP_STRIDE = 49          # 每组 49 行（标题 1 + 机架号 1 + 47 个 U 行）
RACK_NAME_COLS = ["C", "G", "K", "O"]
GRID_TOP_U = 47


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _fuzzy_known(name: str, known: list[str]) -> bool:
    n = _norm(name)
    if not n:
        return False
    for k in known:
        k = _norm(k)
        if not k:
            continue
        if n == k or n in k or k in n:
            return True
        # "5-2机柜 CE5855-千兆接入层交换机-1（管理）" vs "千兆接入层交换机-1（管理）"
        tail = n.split("机柜", 1)[-1].strip()
        if tail and (tail == k or tail in k or k in tail):
            return True
    return False


def _check(checks, cid, title, severity, items, sheet=None, pass_msg="通过"):
    """items: list[str] 违规明细；severity: error|warning|info。"""
    items = [str(x) for x in items if x]
    if items:
        status = "fail" if severity == "error" else "warn"
        msg = f"{len(items)} 项问题：" + "；".join(items[:3]) + ("…" if len(items) > 3 else "")
    else:
        status = "pass"
        msg = pass_msg
    checks.append({
        "id": cid, "title": title, "severity": severity, "status": status,
        "message": msg, "sheet": sheet, "details": items[:50], "detail_count": len(items),
    })


def _overlap(s1: int, h1: int, s2: int, h2: int) -> bool:
    lo1, hi1 = s1 - h1 + 1, s1
    lo2, hi2 = s2 - h2 + 1, s2
    return max(lo1, lo2) <= min(hi1, hi2)


def validate_plan(plan) -> list[dict]:
    """校验 DesignPlan 语义（机位边界/重叠、端口重复、布线完整、设备引用）。"""
    checks: list[dict] = []
    devices = getattr(plan, "devices", []) or []
    rack_devices = getattr(plan, "rack_devices", []) or []
    slots = getattr(plan, "rack_slots", []) or []
    ports = getattr(plan, "ports", []) or []
    links = getattr(plan, "links", []) or []
    materials = getattr(plan, "materials", []) or []
    racks = list(getattr(plan, "rack_order", []) or [])

    # 1) 机位边界（1..47U）
    bounds = []
    for s in slots:
        if s.start_u is None:
            bounds.append(f"{s.rack} 设备“{_norm(s.device)[:24]}” 缺少起始 U")
            continue
        h = max(1, int(s.height_u or 1))
        top, bottom = int(s.start_u), int(s.start_u) - h + 1
        if top > GRID_TOP_U or bottom < 1:
            bounds.append(f"{s.rack} “{_norm(s.device)[:24]}” {top}U/{h}U 超出 1-{GRID_TOP_U}U")
    _check(checks, "plan.slot_bounds", "机位 U 位边界（1-47U）", "error", bounds,
           sheet="机柜正视图", pass_msg=f"{len(slots)} 个机位均在 1-{GRID_TOP_U}U 内")

    # 2) 同机柜机位重叠
    overlaps = []
    by_rack = defaultdict(list)
    for s in slots:
        if s.start_u is not None:
            by_rack[s.rack].append(s)
    for rack, items in by_rack.items():
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                ha, hb = max(1, int(a.height_u or 1)), max(1, int(b.height_u or 1))
                if _overlap(int(a.start_u), ha, int(b.start_u), hb):
                    overlaps.append(
                        f"{rack} “{_norm(a.device)[:20]}”({a.start_u}U/{ha}U) 与 "
                        f"“{_norm(b.device)[:20]}”({b.start_u}U/{hb}U) 重叠"
                    )
    _check(checks, "plan.slot_overlap", "同机柜机位无重叠", "error", overlaps,
           sheet="机柜正视图", pass_msg=f"{len(by_rack)} 个机柜内机位无重叠")

    # 3) 机柜正视图块数（动态行组：每行 4 块，自动换行，不再限制 4 柜）
    more = []
    if not racks:
        more.append("计划中没有机柜（rack_order 为空）")
    _check(checks, "plan.rack_blocks", "机柜正视图机柜数（动态行组，无上限）", "warning", more,
           sheet="机柜正视图",
           pass_msg=f"{len(racks)} 个机柜，按每行 {RACKS_PER_ROW} 块自动换行（共 {(len(racks) + RACKS_PER_ROW - 1) // RACKS_PER_ROW} 组）")

    # 4) 机位与机柜设备（功耗表）对应
    rd_racks = defaultdict(list)
    for rd in rack_devices:
        rd_racks[_norm(rd.rack)].append(rd)
    orphan_slots = []
    for s in slots:
        if not _norm(s.rack) or _norm(s.rack) not in rd_racks:
            orphan_slots.append(f"{s.rack} “{_norm(s.device)[:24]}” 所在机柜在功耗表无设备记录")
            continue
        if not any(_fuzzy_known(s.device, [rd.device]) for rd in rd_racks[_norm(s.rack)]):
            orphan_slots.append(f"{s.rack} “{_norm(s.device)[:24]}” 未在功耗表找到同名设备")
    _check(checks, "plan.slot_rack_device_link", "机位与机柜设备清单一致", "warning", orphan_slots,
           sheet="机柜正视图", pass_msg="所有机位都能对应到机柜设备")

    # 5) 设备清单汇总重复
    dup_dev = []
    seen_dev = set()
    for d in devices:
        key = (_norm(d.name), _norm(d.model))
        if not _norm(d.name):
            dup_dev.append("存在空设备名称")
        elif key in seen_dev:
            dup_dev.append(f"设备汇总重复：{d.name} {d.model}")
        seen_dev.add(key)
    _check(checks, "plan.device_summary_unique", "设备清单汇总不重复", "warning", dup_dev,
           sheet="设备清单", pass_msg=f"{len(devices)} 条设备汇总无重复")

    # 6) 端口重复
    dup_ports = []
    seen_ports = set()
    for p in ports:
        local = _norm(p.local_device)
        lp = _norm(p.local_port)
        if not local or not lp:
            dup_ports.append(f"端口记录缺少本端设备或端口：{local or '(空)'} / {lp or '(空)'}")
            continue
        if lp.lower() in ("mgmt", "console", "combo"):
            continue  # 功能口（管理口/Console/COMBO）不编端口号，允许同设备多行同名
        key = (local, lp.lower())
        if key in seen_ports:
            dup_ports.append(f"{local} 端口重复：{lp}")
        seen_ports.add(key)
    _check(checks, "plan.port_unique", "端口不重复（分类型端口表）", "error", dup_ports,
           sheet="分类型端口表", pass_msg=f"{len(ports)} 条端口记录无重复")

    # 7) 端口完整性（对端/光模块/平面）
    port_warn = []
    for p in ports:
        if not _norm(p.local_device) or not _norm(p.local_port):
            continue
        if not _norm(p.peer_device):
            port_warn.append(f"{_norm(p.local_device)[:26]} {p.local_port} 缺少对端设备")
        if not _norm(p.peer_port):
            port_warn.append(f"{_norm(p.local_device)[:26]} {p.local_port} 缺少对端端口")
    _check(checks, "plan.port_completeness", "端口对端信息完整", "warning", port_warn,
           sheet="分类型端口表", pass_msg="端口对端设备/端口齐全")

    # 8) 布线完整性
    link_err = []
    link_warn = []
    known_devices = [d.name for d in devices] + [rd.device for rd in rack_devices] + \
                    [p.local_device for p in ports] + [p.peer_device for p in ports]
    for i, l in enumerate(links, 1):
        if not _norm(l.name):
            link_err.append(f"布线第 {i} 行缺少线缆名称")
        if not l.qty or int(l.qty) <= 0:
            link_err.append(f"布线第 {i} 行（{l.name or '未命名'}）数量必须 > 0")
        if not _norm(l.from_device) or not _norm(l.to_device):
            link_warn.append(f"布线第 {i} 行（{l.name or '未命名'}）缺少自/至设备")
        else:
            for side, dev in (("自", l.from_device), ("至", l.to_device)):
                if known_devices and not _fuzzy_known(dev, known_devices):
                    link_warn.append(f"布线第 {i} 行{side}设备“{_norm(dev)[:24]}”未在设备清单/机柜设备/端口表中出现")
    _check(checks, "plan.link_completeness", "布线表字段与数量", "error", link_err,
           sheet="布线表", pass_msg=f"{len(links)} 条布线字段/数量有效")
    _check(checks, "plan.link_endpoints", "布线两端设备可追溯", "warning", link_warn,
           sheet="布线表", pass_msg="布线两端设备均可对应到设备清单")

    # 9) 耗材
    mat_warn = []
    for i, m in enumerate(materials, 1):
        if not (m.qty and float(m.qty) > 0):
            mat_warn.append(f"附加耗材第 {i} 行（{m.category or '未分类'}）数量必须 > 0")
        if not _norm(m.category) or not _norm(m.spec):
            mat_warn.append(f"附加耗材第 {i} 行缺少类型或规格")
    _check(checks, "plan.material_validity", "附加耗材字段/数量", "warning", mat_warn,
           sheet="耗材表", pass_msg=f"{len(materials)} 条附加耗材有效")

    # 10) 机柜设备数量/高度
    rd_warn = []
    for rd in rack_devices:
        if not rd.qty or int(rd.qty) <= 0:
            rd_warn.append(f"{rd.rack} “{_norm(rd.device)[:22]}” 数量必须 > 0")
        if rd.height_u is not None and not (1 <= int(rd.height_u) <= GRID_TOP_U):
            rd_warn.append(f"{rd.rack} “{_norm(rd.device)[:22]}” 高度 {rd.height_u}U 超出 1-{GRID_TOP_U}U")
        if not _norm(rd.rack):
            rd_warn.append(f"机柜设备“{_norm(rd.device)[:22]}”缺少机柜编号")
    _check(checks, "plan.rack_device_validity", "机柜设备数量/高度/机柜编号", "warning", rd_warn,
           sheet="功耗表", pass_msg=f"{len(rack_devices)} 条机柜设备记录有效")
    return checks


def _summarize(checks: list[dict]) -> dict:
    errors = [c for c in checks if c["status"] == "fail"]
    warns = [c for c in checks if c["status"] == "warn"]
    passed = [c for c in checks if c["status"] == "pass"]
    flat_errors = []
    flat_warnings = []
    for c in errors:
        flat_errors.extend(c["details"] or [c["message"]])
    for c in warns:
        flat_warnings.extend(c["details"] or [c["message"]])
    return {
        "ok": len(errors) == 0,
        "summary": {"total": len(checks), "passed": len(passed), "warnings": len(warns), "errors": len(errors)},
        "errors": flat_errors[:100],
        "warnings": flat_warnings[:100],
        "checks": checks,
    }


def _zip_has_ref_error(path: Path) -> list[str]:
    """直接扫描 sheet xml，避免逐格加载超大隐藏表（EU 1.6 万列）。"""
    bad = []
    try:
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if name.startswith("xl/worksheets/sheet") and name.endswith(".xml"):
                    data = z.read(name)
                    if b"#REF!" in data:
                        bad.append(name)
    except Exception:
        pass
    return bad


def _is_formula(v) -> bool:
    return isinstance(v, ArrayFormula) or (isinstance(v, str) and v.startswith("="))


def _formula_text(v) -> str:
    if isinstance(v, ArrayFormula):
        return v.text
    return str(v) if isinstance(v, str) else ""


def validate_workbook(path: Path | str, plan=None, write_report: Optional[dict] = None,
                      wb=None) -> list[dict]:
    """校验生成的 xlsx：表结构、公式完整性、公式范围、与计划数量一致。

    wb 可传入进程内已缓存的 openpyxl Workbook（避免每次校验重新 load 5 秒）；传入时只读不改。
    """
    path = Path(path)
    checks: list[dict] = []
    if not path.exists():
        _check(checks, "wb.exists", "产出文件存在", "error", [f"文件不存在：{path}"])
        return checks
    if wb is None:
        try:
            wb = openpyxl.load_workbook(path, data_only=False)
        except Exception as e:
            _check(checks, "wb.open", "产出文件可打开", "error", [f"openpyxl 打开失败：{e}"])
            return checks
    _check(checks, "wb.open", "产出文件可打开", "info", [], pass_msg=f"可正常打开（{path.stat().st_size} 字节）")

    # 1) 表齐全（固定表 + 6 张分类型端口表；旧名「带内管理端口表」按别名兼容）
    norm_names = {normalize_sheet_name(n) for n in wb.sheetnames}
    missing = [n for n in EXPECTED_SHEETS if n not in norm_names]
    _check(checks, "wb.sheets", "工作表齐全（含分类型端口表）", "error",
           [f"缺少表：{', '.join(missing)}"] if missing else [],
           pass_msg=f"共 {len(wb.sheetnames)} 张表，模板表（含 {len(PORT_SHEETS)} 张分类型端口表）齐全")

    # 2) 无 #REF!
    bad = _zip_has_ref_error(path)
    _check(checks, "wb.no_ref_error", "公式无 #REF! 引用错误", "error",
           [f"含 #REF! 的表 XML：{', '.join(bad)}"] if bad else [],
           pass_msg="包内无 #REF! 公式错误")

    # 3) 引用表：每条机柜设备对应 E/F 拼装公式 + G 机架号辅助列
    if "引用表" in wb.sheetnames:
        ws = wb["引用表"]
        rows = 0
        issues = []
        r = 3
        while ws[f"B{r}"].value not in (None, ""):
            rows += 1
            e, f, g = ws[f"E{r}"].value, ws[f"F{r}"].value, ws[f"G{r}"].value
            if not (isinstance(e, str) and e.startswith("=CONCATENATE(B")):
                issues.append(f"E{r} 拼装公式缺失")
            if not (isinstance(f, str) and f.startswith("=CONCATENATE(C")):
                issues.append(f"F{r} 拼装公式缺失")
            if g in (None, ""):
                issues.append(f"G{r} 机架号辅助列为空")
            r += 1
            if r > 5000:
                break
        if plan is not None:
            exp = len(getattr(plan, "rack_devices", []) or [])
            if rows != exp:
                issues.append(f"引用表数据行 {rows} ≠ 计划机柜设备 {exp}")
        _check(checks, "wb.ref_table", "引用表拼装公式与机架辅助列", "error", issues, sheet="引用表",
               pass_msg=f"{rows} 行 E/F 拼装公式与 G 列机架号完整")

    # 4) 布线表：每条布线 30+ 公式列完整；无缺公式
    if "布线表" in wb.sheetnames:
        ws = wb["布线表"]
        formula_cols = ["A", "F", "G", "I", "P", "Q", "R", "S", "T", "U", "V", "X", "Y", "Z"]
        rows = 0
        issues = []
        r = 5
        while ws[f"B{r}"].value not in (None, ""):
            rows += 1
            for col in formula_cols:
                v = ws[f"{col}{r}"].value
                if not _is_formula(v):
                    issues.append(f"{col}{r} 公式缺失")
            if ws[f"W{r}"].value in (None, ""):
                issues.append(f"W{r} 常数 8 缺失")
            r += 1
            if r > 5000:
                break
        if plan is not None:
            exp = len(getattr(plan, "links", []) or [])
            if rows != exp:
                issues.append(f"布线表数据行 {rows} ≠ 计划布线 {exp}")
        _check(checks, "wb.cable_sheet", "布线表公式列完整", "error", issues, sheet="布线表",
               pass_msg=f"{rows} 行布线表公式列完整（A/F/G/I/P..Z + W=8）")
        last_cable_row = max(4 + rows, 5)
    else:
        last_cable_row = 5

    # 5) 耗材表：SUMIFS 引用布线表范围覆盖末行
    if "耗材表" in wb.sheetnames:
        ws = wb["耗材表"]
        issues = []
        formula_count = 0
        max_end = 0
        rng_re = re.compile(r"布线表!\$?[A-Z]+\$?\d+:\$?[A-Z]+\$?(\d+)")
        for row in ws.iter_rows(min_row=3, max_col=6):
            for c in row:
                v = c.value
                if _is_formula(v):
                    formula_count += 1
                    t = _formula_text(v)
                    for m in rng_re.finditer(t):
                        max_end = max(max_end, int(m.group(1)))
        if formula_count < 500:
            issues.append(f"耗材表公式仅 {formula_count} 条（模板原有 565 条，疑似丢失）")
        if max_end and max_end < last_cable_row:
            issues.append(f"耗材表 SUMIFS 布线表范围末行 {max_end} < 布线末行 {last_cable_row}")
        if max_end == 0:
            issues.append("耗材表未找到引用布线表的 SUMIFS 公式")
        _check(checks, "wb.material_sheet", "耗材表公式与布线范围", "error", issues, sheet="耗材表",
               pass_msg=f"耗材表保留 {formula_count} 条公式，SUMIFS 布线范围末行 {max_end} ≥ 布线末行 {last_cable_row}")

    # 5.1) 公式链闭合与未定位链路：布线表 → 耗材表 SUMIFS 命中（规格/类型/5m 档），机架号缺失单列
    if "耗材表" in wb.sheetnames and plan is not None:
        mws = wb["耗材表"]
        catalog = set()
        for r in range(3, 141):
            b = mws[f"B{r}"].value
            h = mws[f"H{r}"].value
            i = mws[f"I{r}"].value
            if b and i and h not in (None, ""):
                try:
                    catalog.add((str(b).strip(), str(i).strip(), int(float(h))))
                except Exception:
                    pass
        _rack_re = re.compile(r"^(\d{1,2})-(\d{1,2})$")
        unlocated = []
        unmatched = []
        for idx, l in enumerate(getattr(plan, "links", []) or [], 1):
            fr, tr = str(getattr(l, "from_rack", "") or "").strip(), str(getattr(l, "to_rack", "") or "").strip()
            mf, mt = _rack_re.match(fr), _rack_re.match(tr)
            if not (mf and mt):
                unlocated.append(
                    f"布线第 {idx} 行 {l.from_device or '?'}→{l.to_device or '?'}（{l.name} {l.spec}）："
                    f"机架号缺失或格式不符（{fr or '空'} / {tr or '空'}），长度留空、不计入耗材"
                )
                continue
            p, q, rr, ss = int(mf.group(1)), int(mt.group(1)), int(mf.group(2)), int(mt.group(2))
            t_col, u_row = abs(p - q), abs(rr - ss)
            v = (u_row + 1) * 0.6 if t_col == 0 else (rr + ss) * 0.6
            y = v + 8 + t_col * 2.3
            if y > 55:
                unmatched.append(
                    f"布线第 {idx} 行 {l.from_device}→{l.to_device}（{l.spec}）：长度约 {y:.1f}m > 55m，5m 档留空、耗材 SUMIFS 不命中"
                )
                continue
            bucket = int(-(-y // 5) * 5)
            if (str(l.name or "").strip(), str(l.spec or "").strip(), bucket) not in catalog:
                unmatched.append(
                    f"布线第 {idx} 行 {l.from_device}→{l.to_device}：线缆({l.name} / {l.spec} / {bucket}m) 在耗材表规格目录无对应行，耗材不会计入"
                )
        _check(checks, "wb.link_located", "未定位链路清单（机架号缺失不编值）", "warning", unlocated,
               sheet="布线表", pass_msg=f"{len(getattr(plan, 'links', []) or [])} 条布线均有合法机架号")
        _check(checks, "wb.material_closure", "布线表→耗材表 SUMIFS 闭合（类型×规格×5m档）", "error", unmatched,
               sheet="耗材表", pass_msg="全部已定位链路均能在耗材表规格目录命中（SUMIFS 闭合）")

    # 6) 机柜正视图：动态行组（每行 4 块，行组步长 49）：机架号 + 机位公式/名称
    if "机柜正视图" in wb.sheetnames:
        ws = wb["机柜正视图"]
        issues = []
        if plan is not None:
            # 与写回引擎一致：两位机架号(04-08)按自然序，其余按 plan.rack_order 插入顺序
            racks = list(dict.fromkeys(
                [r for r in (getattr(plan, "rack_order", []) or []) if r] +
                [rd.rack for rd in (getattr(plan, "rack_devices", []) or []) if rd.rack]
            ))
            if racks and all(re.fullmatch(r"\d{2}-\d{2}", str(r or "")) for r in racks):
                racks = sorted(racks, key=lambda r: re.sub(r"\d+", lambda m: m.group(0).zfill(4), r))
            slots = list(getattr(plan, "rack_slots", []) or [])
            for bi, rack in enumerate(racks):
                g, pos = divmod(bi, RACKS_PER_ROW)
                nc = RACK_NAME_COLS[pos]
                rack_row = 2 + g * GROUP_STRIDE
                val = ws[f"{nc}{rack_row}"].value
                if val != rack:
                    issues.append(f"{nc}{rack_row} 机架号“{val}” ≠ 计划“{rack}”")
            rendered = 0
            renderable = 0
            for s in slots:
                if s.start_u is None or s.rack not in racks:
                    continue
                bi = racks.index(s.rack)
                g, pos = divmod(bi, RACKS_PER_ROW)
                nc = RACK_NAME_COLS[pos]
                u_start = 3 + g * GROUP_STRIDE
                row = u_start + (47 - int(s.start_u))
                if row < u_start or row > u_start + 46:
                    continue
                renderable += 1
                rendered += 1
                v = ws[f"{nc}{row}"].value
                if v in (None, ""):
                    issues.append(f"{s.rack} {s.start_u}U 正视图 {nc}{row} 为空")
                elif isinstance(v, ArrayFormula) and "FILTER(" not in v.text:
                    issues.append(f"{nc}{row} 数组公式异常")
            if slots and renderable == 0:
                issues.append("正视图未渲染任何机位")
        _check(checks, "wb.rack_grid", "机柜正视图机架号与机位公式（动态行组）", "error", issues,
               sheet="机柜正视图", pass_msg="机柜正视图机架号/机位/数组公式正确")

    # 7) 分类型端口表：每张表行数与计划一致；同本端设备多行已合并（兼容旧名）
    actual_by_norm = {normalize_sheet_name(n): n for n in wb.sheetnames}
    port_sheets_in_wb = [n for n in actual_by_norm if n.endswith("端口表")]
    issues = []
    total_rows = 0
    exp_by_sheet: dict[str, int] = {}
    if plan is not None:
        for p in (getattr(plan, "ports", []) or []):
            sh = normalize_sheet_name(getattr(p, "port_sheet", "") or "") if getattr(p, "port_sheet", "") else ""
            if not sh.endswith("端口表"):
                sh = infer_port_type(p.local_device)
            exp_by_sheet[sh] = exp_by_sheet.get(sh, 0) + 1
    for sh in sorted(port_sheets_in_wb):
        ws = wb[actual_by_norm[sh]]
        exp = exp_by_sheet.get(sh, 0) if plan is not None else 0
        rows = 0
        groups: dict[str, list[int]] = defaultdict(list)
        last_local = ""
        scan_max = ws.max_row  # 设备块之间有空行/图例在底部，按整表扫描（图例 C 列为空不影响计数）
        for r in range(3, scan_max + 1):
            a = ws[f"A{r}"].value
            c = ws[f"C{r}"].value
            if a not in (None, ""):
                last_local = _norm(a)
            if c not in (None, ""):
                rows += 1
                groups[last_local].append(r)
        total_rows += rows
        if plan is not None and rows != exp:
            issues.append(f"{sh} 数据行 {rows} ≠ 计划 {exp}")
        if plan is not None:
            merged = {str(x) for x in ws.merged_cells.ranges}
            for local, rs in groups.items():
                if len(rs) > 1:
                    rng = f"A{rs[0]}:A{rs[-1]}"
                    if rng not in merged:
                        issues.append(f"{sh} 本端设备“{local[:20]}”端口块未合并 {rng}")
    if plan is not None:
        exp_total = len(getattr(plan, "ports", []) or [])
        if total_rows != exp_total:
            issues.append(f"分类型端口表合计行数 {total_rows} ≠ 计划端口 {exp_total}")
    _check(checks, "wb.port_sheet", "分类型端口表行数与分块合并", "error", issues, sheet="分类型端口表",
           pass_msg=f"{len(port_sheets_in_wb)} 张端口表共 {total_rows} 行，分块合并与计划一致")

    # 8) 修改情况：含变更依据 + 未修改沿用引用
    if "修改情况" in wb.sheetnames:
        ws = wb["修改情况"]
        texts = []
        for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 200), max_col=5):
            for c in row:
                if c.value not in (None, ""):
                    texts.append(str(c.value))
        joined = "\n".join(texts)
        issues = []
        if "依据：" not in joined:
            issues.append("修改情况未记录任何变更依据")
        if "未修改部分沿用" not in joined:
            issues.append("缺少未修改部分沿用参考文件说明")
        _check(checks, "wb.change_log", "修改情况变更记录与沿用声明", "warning", issues, sheet="修改情况",
               pass_msg="已记录变更依据与未修改沿用声明")
    return checks


def validate_all(plan, path: Path | str, write_report: Optional[dict] = None, wb=None) -> dict:
    checks = validate_plan(plan) + validate_workbook(path, plan=plan, write_report=write_report, wb=wb)
    return _summarize(checks)


def summarize_checks(checks: list[dict]) -> dict:
    return _summarize(checks)


def validate_workbook_only(path: Path | str, wb=None) -> dict:
    return _summarize(validate_workbook(path, plan=None, wb=wb))
