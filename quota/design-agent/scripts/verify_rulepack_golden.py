# -*- coding: utf-8 -*-
"""用迁移包自带金标准样例（完整设计表.xlsx + 组网.txt）验证规则确实嵌入 design-agent 且输出正确。

验证链路：
  1) 包内金标准期望值（PACKAGE_MANIFEST.yaml expected_selfcheck / 迁移说明：29 台 / 13 网络设备 /
     164 链路 / 128 布线 / 6 材料 / 655 物理端口 / 阻断 2）
  2) 直接调 design-agent 内置的规则内核 cad_tool（cad.pipeline.run）跑金标准输入 → 逐项对期望值
  3) 把金标准输入还原成 DesignPlan（设备清单 12 类型 + 机架正视 4 机柜）→ rulegen（桥接层）
     → ops → apply_ops → render_drawing(v3 模板) → validate_all 校验
  4) 检查 design-agent 产物：分类型端口表 6 张合计 655 行、布线 128、耗材 SUMIFS 闭合、
     机柜正视图 4 柜、公式无 #REF!；可选 LibreOffice 重算抽查
输出：reports/test_out/golden_verify/验证报告.md / verify_report.json / golden_output.xlsx
"""
from __future__ import annotations

import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import openpyxl
import yaml

from app.config import CAD_TOOL_DIR, DEFAULT_TEMPLATE
from app.services import rule_engine
from app.services.design_plan import (DesignPlan, DeviceSummary, RackDevice, RackSlot, apply_ops)
from app.services.port_sheets import PORT_SHEETS
from app.services.validator import validate_all
from app.services.workbook_writer import render_drawing

OUT_DIR = ROOT / "reports" / "test_out" / "golden_verify"
GOLDEN_XLSX = CAD_TOOL_DIR / "rulepack" / "templates" / "完整设计表.xlsx"
GOLDEN_TXT = CAD_TOOL_DIR / "rulepack" / "templates" / "组网.txt"
MANIFEST = CAD_TOOL_DIR / "rulepack" / "rulepack.yaml"


def build_plan_from_golden() -> DesignPlan:
    """用规则内核自带解析器读金标准 完整设计表.xlsx，还原成 design-agent 的 DesignPlan。"""
    rule_engine._install_cad()
    from cad.parsers.devices import parse_device_list, parse_cabinets
    from cad.pipeline import run as cad_run

    types = parse_device_list(GOLDEN_XLSX)
    cabinets = parse_cabinets(GOLDEN_XLSX)
    # 用规则内核自己跑一遍拿实例（设备名-序号 + 机柜号），保证与规则输出完全同构
    res = cad_run(template=GOLDEN_XLSX, topology=GOLDEN_TXT)
    plan = DesignPlan(project_name="金标准样例(迁移包v1.0)")
    for t in types:
        plan.devices.append(DeviceSummary(
            name=t.name, category="网络设备" if t.is_network else "服务器",
            vendor=t.vendor, model=t.model, qty=t.qty, unit=t.unit or "台", config=t.config_text,
        ))
    per_rack_idx: dict[str, int] = defaultdict(int)
    for d in res.devices:
        rack = rule_engine.normalize_rack(d.cabinet)
        if not rule_engine.rack_is_valid(rack):
            # 金标准样例已知输入冲突：存储交换机-3/-4 未在机架正视布置（机柜号待确认）
            # → 不进引用表/机柜正视图，其链路按「未定位链路」处理（长度留空、复核清单列明）
            continue
        plan.ensure_rack(rack)
        plan.rack_devices.append(RackDevice(
            rack=rack, device=d.name, model="", qty=1, unit="台",
            vendor=d.vendor, status="新增",
        ))
        i = per_rack_idx[rack]
        per_rack_idx[rack] += 1
        start_u = 44 - i * 2
        if start_u >= 1:
            plan.rack_slots.append(RackSlot(rack=rack, device=d.name, start_u=start_u, height_u=1, status="新增"))
    # 机柜正视图机柜顺序按机架号自然排序（04-08 → 04-11）
    plan.rack_order = sorted(plan.rack_order)
    return plan


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    checks: list[dict] = []

    def check(cid: str, title: str, ok: bool, detail: str = ""):
        checks.append({"id": cid, "title": title, "ok": bool(ok), "detail": str(detail)[:500]})
        print(("PASS " if ok else "FAIL ") + cid + " " + title + (" | " + str(detail)[:200] if detail else ""))

    # ---------- 1) 包内期望值（迁移包 PACKAGE_MANIFEST.yaml expected_selfcheck / README 口径）
    rp = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    exp = rp.get("expected_selfcheck") or {
        "devices": 29, "links": 164, "cables": 128, "materials": 6, "physical_ports": 655,
        "network_devices": 13, "blocking": 2,
    }
    check("manifest.expected", "金标准期望值（迁移包 README/selfcheck：29/13/164/128/6/655，阻断 2）", True,
          json.dumps(exp, ensure_ascii=False))

    # ---------- 2) 内置规则内核直接跑金标准输入
    t0 = time.time()
    run_out = rule_engine.run_rules(build_plan_from_golden(), topology_path=str(GOLDEN_TXT))
    res = run_out["result"]
    kernel_stats = {
        "devices": len(res.devices),
        "network_devices": sum(1 for d in res.devices if d.is_network),
        "links": len(res.links),
        "cables": len(res.cables),
        "physical_ports": sum(len(v) for v in res.port_tables.values()),
        "blocking": sum(1 for i in res.issues if i.level == "blocking"),
        "warnings": sum(1 for i in res.issues if i.level == "warning"),
        "materials": len(res.materials),
    }
    print("内置规则内核实跑 =", json.dumps(kernel_stats, ensure_ascii=False), "耗时 %.1fs" % (time.time() - t0))
    check("kernel.devices", "规则内核设备数 = 29 台", kernel_stats["devices"] == exp["devices"], kernel_stats["devices"])
    check("kernel.network", "网络设备 = 13 台", kernel_stats["network_devices"] == 13, kernel_stats["network_devices"])
    check("kernel.links", "链路数 = 164", kernel_stats["links"] == exp["links"], kernel_stats["links"])
    check("kernel.cables", "布线数 = 128", kernel_stats["cables"] == exp["cables"], kernel_stats["cables"])
    check("kernel.ports", "物理端口 = 655", kernel_stats["physical_ports"] == exp["physical_ports"], kernel_stats["physical_ports"])
    check("kernel.materials", "规则材料行 = 6", kernel_stats["materials"] == exp["materials"], kernel_stats["materials"])
    check("kernel.blocking", "阻断 = 2（出口交换机 25GE 实配不足，已知输入冲突）", kernel_stats["blocking"] == 2, kernel_stats["blocking"])
    port_by_dev = {k: len(v) for k, v in res.port_tables.items()}
    exp_port_pic = {"出口交换机-1": 56, "出口交换机-2": 56, "业务交换机-1": 56, "业务交换机-2": 56,
                    "存储交换机-1": 56, "存储交换机-2": 56, "存储交换机-3": 56, "存储交换机-4": 56,
                    "防火墙-1": 21, "防火墙-2": 21, "带内管理交换机-1": 55, "带内管理交换机-2": 55, "带外管理交换机-1": 55}
    check("kernel.port_profile", "逐设备端口数 = 56/55/21 口径（与 README 一致）", port_by_dev == exp_port_pic,
          f"mismatch={ {k:v for k,v in port_by_dev.items() if exp_port_pic.get(k)!=v} }")

    # ---------- 3) 走 design-agent 桥接层（rulegen）→ 写回 v3 模板 → 校验
    plan = build_plan_from_golden()
    t0 = time.time()
    rg = rule_engine.rulegen(plan, topology_path=str(GOLDEN_TXT), template_path=DEFAULT_TEMPLATE)
    print("rulegen 桥接 =", json.dumps(rg["ops_summary"], ensure_ascii=False), "ports_by_sheet =",
          json.dumps(rg["ports_by_sheet"], ensure_ascii=False), "耗时 %.1fs" % (time.time() - t0))
    check("bridge.ports_total", "桥接端口 ops 合计 = 655", rg["ops_summary"]["add_port_rows"] == 655, rg["ops_summary"])
    check("bridge.link_total", "桥接布线 ops 合计 = 128", rg["ops_summary"]["add_link_rows"] == 128, rg["ops_summary"])
    exp_by_sheet = {"出口交换机端口表": 112, "防火墙端口表": 42, "业务交换机端口表": 112,
                    "存储交换机端口表": 224, "带内管理交换机端口表": 110, "带外管理交换机端口表": 55}
    check("bridge.sheets", "分类型端口表 6 张行数 = 112/42/112/224/110/55", rg["ports_by_sheet"] == exp_by_sheet, rg["ports_by_sheet"])
    # 金标准样例已知输入冲突 #2：存储交换机-3/-4 未在机架正视布置 → 4 条链路未定位（不编值、进复核清单）
    unr = rg["checklist"]["unlocated_links"]
    un_devs = sorted({x["from"] for x in unr} | {x["to"] for x in unr})
    check("bridge.unlocated", "未定位链路 = 4（金标准已知冲突：存储交换机-3/-4 无机柜号）",
          len(unr) == 4 and "存储交换机-3" in un_devs and "存储交换机-4" in un_devs,
          {"count": len(unr), "devices": un_devs})
    check("bridge.unmapped_spec", "未收录规格 = 0", len(rg["checklist"]["unmapped_specs"]) == 0, rg["checklist"]["unmapped_specs"])

    st = apply_ops(plan, rg["ops"])
    check("bridge.apply_ops", "ops 应用到 DesignPlan 无错误", not st["errors"] and st["applied"] > 0, f"applied={st['applied']} errors={st['errors'][:2]}")
    out_xlsx = OUT_DIR / "golden_output.xlsx"
    t0 = time.time()
    wr = render_drawing(DEFAULT_TEMPLATE, plan, out_xlsx, project_name=plan.project_name,
                        source_files=["完整设计表.xlsx", "组网.txt(迁移包金标准)"])
    print("render v3 模板 = %.1fs" % (time.time() - t0), "sheets:", json.dumps(wr["sheets"].get("端口表", {}), ensure_ascii=False)[:200])
    # 读产物核对
    wb = openpyxl.load_workbook(out_xlsx, data_only=False)
    sheet_names = wb.sheetnames
    check("out.sheets", "产物含 6 张分类型端口表（带内已改名）",
          all(s in sheet_names for s in PORT_SHEETS) and "带内管理端口表" not in sheet_names, [s for s in PORT_SHEETS if s in sheet_names])
    actual_sheet_rows = {}
    for s in PORT_SHEETS:
        ws = wb[s]
        n = 0
        for r in range(3, ws.max_row + 1):
            if ws[f"C{r}"].value not in (None, ""):
                n += 1
        actual_sheet_rows[s] = n
    check("out.port_rows", "产物端口表逐表行数 = 112/42/112/224/110/55（合计 655）",
          actual_sheet_rows == exp_by_sheet and sum(actual_sheet_rows.values()) == 655, actual_sheet_rows)
    # 布线表行数
    wsb = wb["布线表"]
    n_links = 0
    r = 5
    while wsb[f"B{r}"].value not in (None, ""):
        n_links += 1
        r += 1
    check("out.link_rows", "产物布线表数据行 = 128", n_links == 128, n_links)
    # 机柜正视图 4 机柜（5 个 rack_order 中去重，实际 4 个真实机柜）
    wsr = wb["机柜正视图"]
    rack_headers = [wsr[c].value for c in ("C2", "G2", "K2", "O2")]
    check("out.rack_headers", "机柜正视图机架号 = 04-08/04-09/04-10/04-11", rack_headers == ["04-08", "04-09", "04-10", "04-11"], rack_headers)

    # ---------- 4) 设计图纸校验（含布线→耗材 SUMIFS 闭合断言）
    val = validate_all(plan, out_xlsx, wr)
    ids = {c["id"]: c for c in val["checks"]}
    print("校验:", val["summary"])
    bad = [f"{c['id']}({c['status']}):{c['message'][:120]}" for c in val["checks"] if c["status"] in ("fail",)]
    check("out.validate", "validate_all 0 error", val["ok"] is True, bad)
    check("out.closure", "布线表→耗材表 SUMIFS 闭合断言通过", ids.get("wb.material_closure", {}).get("status") == "pass",
          ids.get("wb.material_closure", {}).get("message", ""))
    loc = ids.get("wb.link_located", {})
    check("out.located", "未定位链路仅金标准已知冲突 4 条（其余 124 条均有合法机架号）",
          loc.get("status") == "warn" and loc.get("detail_count") == 4, loc.get("message", ""))
    check("out.ref", "引用表拼装公式与 G 辅助列完整", ids.get("wb.ref_table", {}).get("status") == "pass",
          ids.get("wb.ref_table", {}).get("message", ""))

    # ---------- 5) 可选：LibreOffice 重算抽查
    recalc_info = {"available": False}
    try:
        from app.services.lo_recalc import recalc_workbook, summarize_recalc, soffice_info
        info = soffice_info()
        if info.get("available"):
            rec_path = OUT_DIR / "golden_output_recalc.xlsx"
            t0 = time.time()
            recalc_workbook(out_xlsx, rec_path)
            summ = summarize_recalc(rec_path)
            wbv = openpyxl.load_workbook(rec_path, data_only=True)
            # 抽查：布线表 G/I/E、耗材表有值行数、错误值扫描
            wsbv = wbv["布线表"]
            sample = {f"{c}5": wsbv[f"{c}5"].value for c in ("B", "C", "D", "E", "G", "I", "Y", "Z")}
            err_cells = 0
            for ws_ in wbv.worksheets:
                if ws_.title == "EU":
                    continue
                for row in ws_.iter_rows(min_row=1, max_row=min(ws_.max_row, 400), max_col=min(ws_.max_column, 80)):
                    for cell in row:
                        v = cell.value
                        if isinstance(v, str) and v.startswith("#") and any(e in v for e in ("#REF!", "#VALUE!", "#NAME?", "#N/A", "#DIV/0!")):
                            err_cells += 1
            wsm = wbv["耗材表"]
            mat_nonzero = sum(1 for rr in range(3, 141) if isinstance(wsm[f"E{rr}"].value, (int, float)) and wsm[f"E{rr}"].value > 0)
            recalc_info = {"available": True, "elapsed": round(time.time() - t0, 1),
                           "sample_link_row": sample, "error_cells": err_cells,
                           "material_rows_nonzero": mat_nonzero,
                           "totals": {k: summ.get(k) for k in ("total_formula", "total_cached", "total_empty") if k in summ}}
            print("LibreOffice 重算:", json.dumps(recalc_info, ensure_ascii=False, default=str)[:400])
            check("out.recalc", "LibreOffice 重算 0 错误值且耗材有数", err_cells == 0 and mat_nonzero > 0 and sample.get("G5") not in (None, ""),
                  f"err={err_cells}, mat_nonzero={mat_nonzero}, G5={sample.get('G5')}, E5={sample.get('E5')}")
        else:
            print("LibreOffice 不可用，跳过重算抽查")
    except Exception as e:
        print("LibreOffice 重算抽查异常（不影响主验证）:", e)

    passed = sum(1 for c in checks if c["ok"])
    report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "golden_input": {"xlsx": str(GOLDEN_XLSX.name), "topology": str(GOLDEN_TXT.name)},
        "expected": exp,
        "kernel_stats": kernel_stats,
        "port_by_device": port_by_dev,
        "bridge": {"ops_summary": rg["ops_summary"], "ports_by_sheet": rg["ports_by_sheet"],
                   "checklist": {"blocking": len(rg["checklist"]["blocking"]), "warnings": len(rg["checklist"]["warnings"]),
                                 "unlocated_links": len(rg["checklist"]["unlocated_links"]),
                                 "unmapped_specs": len(rg["checklist"]["unmapped_specs"])}},
        "output": {"xlsx": str(out_xlsx), "port_rows": actual_sheet_rows, "link_rows": n_links,
                   "validation": val["summary"], "warnings": [f"{c['id']}:{c['message'][:120]}" for c in val["checks"] if c["status"] == "warn"]},
        "recalc": recalc_info,
        "checks": checks, "summary": {"total": len(checks), "passed": passed, "failed": len(checks) - passed},
    }
    (OUT_DIR / "verify_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# 规则包金标准样例验证报告", "",
             f"> 生成时间：{report['generated_at']}　输入：迁移包自带 `{GOLDEN_XLSX.name}` + `{GOLDEN_TXT.name}`",
             "", f"**结果：{passed}/{len(checks)} 项通过**", "",
             "| 项 | 检查 | 结果 | 实测 |", "| --- | --- | --- | --- |"]
    for c in checks:
        lines.append(f"| {c['id']} | {c['title']} | {'✅' if c['ok'] else '❌'} | {c['detail'][:120]} |")
    lines += ["", "## 关键实测数字", "",
              f"- 内置规则内核：{json.dumps(kernel_stats, ensure_ascii=False)}",
              f"- 分类型端口表：{json.dumps(actual_sheet_rows, ensure_ascii=False)}（合计 {sum(actual_sheet_rows.values())}）",
              f"- 布线表：{n_links} 行；校验：{json.dumps(val['summary'], ensure_ascii=False)}",
              f"- 输出文件：`{out_xlsx}`",
              f"- LibreOffice 重算：{json.dumps(recalc_info, ensure_ascii=False, default=str)[:300]}"]
    (OUT_DIR / "验证报告.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n===== 验证结果 {passed}/{len(checks)} 通过 =====")
    print("报告：", OUT_DIR / "验证报告.md")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
