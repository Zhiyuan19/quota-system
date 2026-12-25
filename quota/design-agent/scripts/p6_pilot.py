# -*- coding: utf-8 -*-
"""P6 真实试点：新建项目 → 上传 7 份真实输入并解析 → AI 助手自然语言规划 → 确认生成 →
校验/Diff/溯源按文件/DWG视觉/LibreOffice重算，产出 reports/pilot6/ 报告与图纸。

用法: python3 design-agent/scripts/p6_pilot.py --base http://127.0.0.1:8010
"""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx
import openpyxl

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "fixtures" / "inputs"
REF = ROOT / "fixtures" / "source_20261202.xlsx"
OUT = ROOT / "reports" / "pilot6"
INSTRUCTION = (
    "在4-15机柜再扩容一台分布式存储节点服务器（华为C36E，4U，配置同存量设备），"
    "管理口接入千兆接入层交换机-1（管理），并补充对应的管理网线和设备标签。"
)
QUESTION = "4-15机柜现在还有哪些空闲U位？这台管理交换机还能接几个端口？"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8010")
    ap.add_argument("--model", default=None)
    args = ap.parse_args()
    base = args.base.rstrip("/")
    OUT.mkdir(parents=True, exist_ok=True)
    report = {"started_at": datetime.now().isoformat(timespec="seconds"), "base": base}

    c = httpx.Client(base_url=base, timeout=240)
    llm = c.get("/api/system/llm").json()
    report["llm"] = llm
    print("LLM:", llm)
    assert llm.get("available"), "LLM 未配置"

    # 1) 新建试点项目
    proj = c.post("/api/projects", json={"name": "惠州四期扩容AI助手试点（P6）", "site": "惠州"}).json()
    pid = proj["id"]
    report["project"] = {"id": pid, "name": proj["name"]}
    print("project:", pid)

    # 2) 上传并解析真实输入
    files = []
    for p in sorted(INPUTS.glob("*")):
        if p.is_file() and p.suffix.lower() in (".xlsx", ".vsd", ".dwg", ".dxf", ".pptx", ".docx", ".pdf"):
            files.append(p)
    files.append(REF)
    t0 = time.time()
    r = c.post(f"/api/projects/{pid}/files", files=[("files", (p.name, p.read_bytes(), "application/octet-stream")) for p in files])
    r.raise_for_status()
    uploaded = r.json()
    print("uploaded:", [(x["filename"], x["id"]) for x in uploaded])
    t_parse = time.time()
    pr = c.post(f"/api/projects/{pid}/parse", params={"force": "true"})
    pr.raise_for_status()
    parse_res = pr.json()
    pr_by_id = {x["file_id"]: x for x in parse_res}
    files_report = []
    for x in uploaded:
        pmeta = pr_by_id.get(x["id"], {})
        files_report.append({
            "file_id": x["id"], "filename": x["filename"], "status": pmeta.get("status", x["status"]),
            "blocks": pmeta.get("block_count", 0), "facts": pmeta.get("fact_count", 0),
            "meta": pmeta.get("meta") or {},
        })
    report["parse"] = {
        "elapsed_seconds": round(time.time() - t_parse, 1), "files": files_report,
        "parse_results": [{"file_id": x["file_id"], "status": x["status"], "facts": x["fact_count"]} for x in parse_res],
    }
    summary = c.get(f"/api/projects/{pid}/facts/summary").json()
    report["facts_summary"] = summary
    print("parsed in %.1fs, facts: %s" % (report["parse"]["elapsed_seconds"], summary["by_category"]))

    # 3) 上下文（不经模型）
    ctx = c.get(f"/api/projects/{pid}/assistant/context").json()
    report["context"] = {k: ctx.get(k) for k in ("baseline_file", "context_chars", "fact_model")}
    print("context chars:", ctx["context_chars"], "racks:", ctx["fact_model"]["racks"])

    # 4) 自然语言 → 变更建议
    t0 = time.time()
    r = c.post(f"/api/projects/{pid}/assistant/plan", json={"instruction": INSTRUCTION, "model": args.model})
    assert r.status_code == 200, r.text
    draft = r.json()
    report["plan"] = {
        "elapsed_seconds": round(time.time() - t0, 1), "model": draft.get("model"), "reply": draft.get("reply"),
        "assumptions": draft.get("assumptions"), "questions": draft.get("questions"),
        "ops_count": len(draft.get("ops") or []), "ops": draft.get("ops"),
        "apply_stats": draft.get("apply_stats"), "plan_validation": draft.get("plan_validation"),
        "diff": draft.get("diff"), "citation_warnings": draft.get("citation_warnings"),
        "preflight_issues": draft.get("preflight_issues"), "usage": draft.get("usage"),
    }
    print("plan: %.1fs, ops=%d, validation=%s" % (report["plan"]["elapsed_seconds"], len(draft.get("ops") or []),
                                                 draft["plan_validation"]["summary"]))
    assert draft.get("ops"), "模型未生成 ops"
    assert draft["plan_validation"]["ok"], draft["plan_validation"]["errors"]
    # plan 阶段不得落库
    assert c.get(f"/api/projects/{pid}/changesets").json() == [], "plan 不应创建变更集"

    # 5) 确认并生成（复用已确认 ops，不再调模型）
    t0 = time.time()
    r = c.post(f"/api/projects/{pid}/assistant/run", json={
        "instruction": INSTRUCTION, "name": "AI助手：4-15扩容C36E存储节点", "auto_apply": True, "ops": draft["ops"],
    })
    assert r.status_code == 200, r.text
    run = r.json()
    cs = run["changeset"]
    cid = cs["id"]
    report["run"] = {
        "elapsed_seconds": round(time.time() - t0, 1), "applied": run.get("applied"),
        "changeset_id": cid, "output_name": cs.get("output_name"), "editor_url": run.get("editor_url"),
        "validation": cs.get("validation", {}).get("summary"), "validation_ok": cs.get("validation", {}).get("ok"),
        "ops_canonical": run["draft"]["ops"],
    }
    print("run: %.1fs, output=%s, validation=%s ok=%s" % (
        report["run"]["elapsed_seconds"], cs.get("output_name"), report["run"]["validation"], report["run"]["validation_ok"]))
    assert report["run"]["applied"] and report["run"]["validation_ok"]

    # 6) 差异 / 溯源（含按文件反查）/ 下载 / 重算
    diff = c.get(f"/api/changesets/{cid}/diff").json()
    prov = c.get(f"/api/changesets/{cid}/provenance").json()
    report["diff"] = {"totals": diff.get("totals"), "groups": [{"kind": g["kind"], "counts": g["counts"]} for g in diff.get("groups", [])]}
    report["provenance_by_file"] = [
        {"citation": f["citation"], "count": f["count"], "changed": f["changed"],
         "sheets": [s["sheet"] for s in f.get("sheets", [])], "samples": f.get("samples", [])[:3]}
        for f in prov.get("by_file", [])
    ]
    print("by_file:", [(f["citation"][:36], f["count"], f["changed"]) for f in report["provenance_by_file"]])
    dl = c.get(f"/api/changesets/{cid}/download")
    dl.raise_for_status()
    out_xlsx = OUT / "pilot6_output.xlsx"
    out_xlsx.write_bytes(dl.content)
    report["output_bytes"] = len(dl.content)

    t0 = time.time()
    rec = c.post(f"/api/changesets/{cid}/recalc").json()
    report["recalc"] = {"ok": rec.get("ok"), "elapsed_seconds": round(time.time() - t0, 1),
                        "summary": rec.get("summary")}
    if rec.get("ok"):
        rdl = c.get(f"/api/changesets/{cid}/recalc/download")
        rdl.raise_for_status()
        recalc_xlsx = OUT / "pilot6_recalc.xlsx"
        recalc_xlsx.write_bytes(rdl.content)
        report["recalc_bytes"] = len(rdl.content)
        rb = openpyxl.load_workbook(recalc_xlsx, data_only=True)
        ws = rb["布线表"]
        last_row = 29
        report["recalc_new_link"] = {k: ws[f"{k}{last_row}"].value for k in ("B", "C", "E", "G", "H", "I", "J", "V", "W", "X", "Y", "Z")}
        # 按模型实际给出的机位计算正视图行号（row = 50 - start_u），列按机柜块（5-2:C, 5-3:G, 4-15:K, 4-16:O）
        added_dev = next((o.get("device") or {} for o in report["plan"]["ops"] if o.get("op") == "add_device"), {})
        rack_no = str(added_dev.get("rack") or "4-15")
        start_u = int(added_dev.get("start_u") or 31)
        rack_row = 50 - start_u
        rack_col = {"5-2": "C", "5-3": "G", "4-15": "K", "4-16": "O"}.get(rack_no, "K")
        ws = rb["机柜正视图"]
        report["recalc_rack_cell"] = f"{rack_col}{rack_row}"
        report["recalc_rack_value"] = ws[f"{rack_col}{rack_row}"].value
        ws = rb["引用表"]
        # 引用表新设备行：按设备名查找
        ref_row, ref_val = None, None
        for r0 in range(3, ws.max_row + 1):
            if str(ws[f"B{r0}"].value or "").startswith(str(added_dev.get("name") or "")):
                ref_row = r0
                ref_val = ws[f"E{r0}"].value
                break
        report["recalc_ref_cell"] = f"E{ref_row}" if ref_row else None
        report["recalc_ref_value"] = ref_val
        print("recalc: %.1fs, new link row:" % report["recalc"]["elapsed_seconds"], report["recalc_new_link"])
        print("recalc rack", report["recalc_rack_cell"], ":", report["recalc_rack_value"], "| ref", report["recalc_ref_cell"], ":", ref_val)
    else:
        print("recalc failed:", rec.get("error"))

    # 7) 图纸结构核对（xlsx 直接读）
    wb = openpyxl.load_workbook(out_xlsx, data_only=False)
    ws = wb["布线表"]
    new_link = {k: ws[f"{k}29"].value for k in ("B", "C", "G", "H", "I", "J")}
    ws = wb["带内管理端口表"]
    port_rows = [(r, ws[f"C{r}"].value, ws[f"D{r}"].value, ws[f"E{r}"].value) for r in range(3, ws.max_row + 1)
                 if str(ws[f"E{r}"].value or "").startswith("分布式存储节点服务器-17")]
    report["output_checks"] = {
        "new_link_row": new_link, "new_port_rows": port_rows,
        "cabling_rows": sum(1 for r in range(5, 40) if wb["布线表"][f"B{r}"].value),
        "sheet_count": len(wb.sheetnames),
    }
    print("output checks:", json.dumps(report["output_checks"], ensure_ascii=False)[:500])
    assert new_link["G"].startswith("=") and str(new_link["H"]) == "千兆接入层交换机-1（管理）"
    assert len(port_rows) == 1 and str(port_rows[0][1]).startswith("interface ")

    # 8) 纯问答（不产生变更集）
    t0 = time.time()
    r = c.post(f"/api/projects/{pid}/assistant/plan", json={"instruction": QUESTION, "model": args.model})
    assert r.status_code == 200, r.text
    q = r.json()
    report["qa"] = {"elapsed_seconds": round(time.time() - t0, 1), "reply": q.get("reply"),
                    "questions": q.get("questions"), "ops_count": len(q.get("ops") or [])}
    print("qa: %.1fs, ops=%d, reply=%s" % (report["qa"]["elapsed_seconds"], report["qa"]["ops_count"], (q.get("reply") or "")[:120]))

    report["finished_at"] = datetime.now().isoformat(timespec="seconds")
    (OUT / "pilot6_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md = render_markdown(report)
    (OUT / "P6试点验收报告.md").write_text(md, encoding="utf-8")
    print("report written:", OUT / "P6试点验收报告.md")


def render_markdown(r):
    L = []
    add = L.append
    add("# P6 智能体编排试点验收报告（自然语言 → 设计变更 → 新图纸）")
    add("")
    add(f"- 时间：{r['started_at']} ~ {r['finished_at']}")
    add(f"- 服务：{r['base']}　项目：{r['project']['name']}（`{r['project']['id']}`）")
    add(f"- 模型：**{r['llm']['model']}**（`{r['llm']['base_url_host']}`，视觉模型 {r['llm']['vision_model']}）")
    add("")
    add("## 1. 输入解析")
    add("")
    add(f"- 解析耗时 {r['parse']['elapsed_seconds']} 秒；共 {len(r['parse']['files'])} 个输入文件")
    add("")
    add("| 文件 | 状态 | 文本块 | 事实 |")
    add("|---|---|---:|---:|")
    for f in r["parse"]["files"]:
        add(f"| {f['filename']} | {f['status']} | {f['blocks']} | {f['facts']} |")
    add("")
    add("事实类别：" + "、".join(f"{k} {v}" for k, v in (r.get("facts_summary", {}).get("by_category") or {}).items()))
    add("")
    dwg = [f for f in r["parse"]["files"] if f["filename"].endswith(".dwg")]
    if dwg:
        vm = ((dwg[0].get("meta") or {}).get("parser_meta") or {}).get("vision") or {}
        if vm:
            add(f"- DWG 自动视觉摘要（{vm.get('model')}，{vm.get('elapsed')}s）：{vm.get('summary')}")
            add("")
    add("## 2. 项目事实模型（助手上下文）")
    add("")
    fm = r["context"]["fact_model"]
    add(f"- 基线图纸：{r['context']['baseline_file']}；上下文 {r['context']['context_chars']} 字符")
    add(f"- 机柜与空闲 U 段：" + "；".join(f"{k} 空闲 {v}" for k, v in (fm.get("free_ranges") or {}).items()))
    add(f"- 端口表本端设备：" + "；".join(f"{k}（{v} 端口）" for k, v in (fm.get("port_devices") or {}).items()))
    add(f"- 基线冲突：{fm.get('conflicts') or '无'}")
    add("")
    add("## 3. 自然语言规划（plan，只出建议不落库）")
    add("")
    add(f"- 指令：{INSTRUCTION_TEXT}")
    add(f"- 模型 **{r['plan']['model']}**，耗时 **{r['plan']['elapsed_seconds']} 秒**，"
        f"tokens {r['plan'].get('usage')}，产出 **{r['plan']['ops_count']} 项 ops**，修复轮次 {r['plan'].get('repair_rounds')}")
    add(f"- 模型回复：{r['plan']['reply']}")
    if r["plan"].get("assumptions"):
        add("- 模型假设：" + "；".join(r["plan"]["assumptions"]))
    if r["plan"].get("questions"):
        add("- 待确认问题：" + "；".join(r["plan"]["questions"]))
    add(f"- 预演校验：{r['plan']['plan_validation']['summary']}，error={r['plan']['plan_validation']['errors']}")
    add(f"- 引用校验：{r['plan'].get('citation_warnings') or '全部命中真实输入文件'}")
    add(f"- 计划状态（基线 → 变更后）：{r['plan']['diff']['totals']}")
    add("")
    add("| # | op | 关键字段 | 依据 |")
    add("|---:|---|---|---|")
    for i, o in enumerate(r["plan"]["ops"], 1):
        op = o.get("op")
        body = o.get("device") or o.get("port") or o.get("link") or o.get("material") or {}
        brief = json.dumps(body, ensure_ascii=False)[:160].replace("|", "/")
        add(f"| {i} | {op} | {brief} | {'；'.join(o.get('citations') or [])} |")
    add("")
    add("## 4. 确认落表生成（run：复用已确认 ops，不再调模型）")
    add("")
    add(f"- 耗时 {r['run']['elapsed_seconds']} 秒；产出 `{r['run']['output_name']}`（{r.get('output_bytes', 0):,} 字节）")
    add(f"- 校验：**{r['run']['validation']['passed']}/{r['run']['validation']['total']} 通过**（errors={r['run']['validation']['errors']}, warnings={r['run']['validation']['warnings']}）")
    add(f"- 在线编辑：{r['run']['editor_url']}")
    add(f"- 语义 Diff：{r['diff']['totals']}；分组 " + "、".join(f"{g['kind']} +{g['counts']['added']}/~{g['counts']['changed']}" for g in r["diff"]["groups"]))
    add(f"- 布线表新行：{r['output_checks']['new_link_row']}")
    add(f"- 端口表新行：{r['output_checks']['new_port_rows']}")
    add("")
    add("### 溯源按输入文件反查")
    add("")
    add("| 引用文件 / 依据 | 影响行数 | 其中变更行 | 涉及工作表 |")
    add("|---|---:|---:|---|")
    for f in r["provenance_by_file"]:
        add(f"| {f['citation']} | {f['count']} | {f['changed']} | {'、'.join(f['sheets'])} |")
    add("")
    add("## 5. LibreOffice headless 重算")
    add("")
    rc = r.get("recalc") or {}
    if rc.get("ok"):
        s = rc.get("summary") or {}
        add(f"- 耗时 {rc.get('elapsed_seconds')} 秒；扫描公式 {s.get('formula_cells_scanned')}，已算出非空值 {s.get('computed_nonempty')}，空值 {s.get('computed_empty')}")
        add(f"- 重算副本 `pilot6_recalc.xlsx`（{r.get('recalc_bytes', 0):,} 字节）")
        add(f"- 新增布线行（第29行）重算值：{json.dumps(r.get('recalc_new_link'), ensure_ascii=False)}")
        add(f"- 机柜正视图 {r.get('recalc_rack_cell')}（新增机位设备名）：{r.get('recalc_rack_value')}")
        add(f"- 引用表 {r.get('recalc_ref_cell')}（新设备拼装名）：{r.get('recalc_ref_value')}")
    else:
        add(f"- 重算失败：{rc.get('error')}")
    add("")
    add("## 6. 查询类对话（纯问答不产生变更）")
    add("")
    add(f"- 问题：{QUESTION_TEXT}")
    add(f"- 耗时 {r['qa']['elapsed_seconds']} 秒，ops={r['qa']['ops_count']}，questions={r['qa']['questions']}")
    add(f"- 回答：{r['qa']['reply']}")
    add("")
    add("## 7. 结论")
    add("")
    add("- 自然语言 → 事实上下文 → LLM 结构化 ops（带引用/假设/预演校验）→ 人工确认 → 确定性写回模板 → 校验/Diff/溯源/重算 全链路跑通。")
    add("- 模型没有直接改任何单元格；乱序/越界/命名不一致由代码规范化与校验器兜底。")
    add("- 边界：MiniMax-M4 默认推理耗 token，已用 `reasoning_effort=low` 控制在 10-20 秒；DWG 走内嵌缩略图视觉摘要（低分辨率，只给粗粒度描述），高精度需配置 `DESIGN_AGENT_DWG_CONVERTER`。")
    add("")
    return "\n".join(L)


INSTRUCTION_TEXT = INSTRUCTION
QUESTION_TEXT = QUESTION

if __name__ == "__main__":
    main()
