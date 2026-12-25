# -*- coding: utf-8 -*-
"""P4 试点验收脚本：真实输入（方案 PPTX / 查勘表 / 工勘表 / Visio 网络图 / DWG / 参考图纸）
→ 多源解析与事实抽取 → 参考图纸基线重建 → P4 试点扩容变更集 → 确定性写回新图纸
→ 计划+图纸校验 → 语义 Diff → 单元格在线编辑（含公式保护）→ 溯源统计 → 产出 xlsx + 验收报告。

用法（后端 8010 已启动）::

    python3 design-agent/scripts/pilot_run.py --base http://127.0.0.1:8010

产物写到 design-agent/reports/pilot/（pilot_output.xlsx / pilot_report.json / 试点验收报告.md）。
"""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

DESIGN_DIR = Path(__file__).resolve().parents[1]
FIX = DESIGN_DIR / "fixtures"
INPUTS = FIX / "inputs"

PILOT_OPS = [
    {"op": "add_device", "citations": ["四期方案_20261012.pptx P12", "机房查勘表_惠州_20261118.xlsx"],
     "device": {"name": "分布式存储节点服务器-17", "model": "C36E", "vendor": "华为", "qty": 1,
                "height_u": 4, "rack": "4-15", "start_u": 31}},
    {"op": "add_device", "citations": ["四期方案_20261012.pptx P12"],
     "device": {"name": "分布式存储节点服务器-18", "model": "C36E", "vendor": "华为", "qty": 1,
                "height_u": 4, "rack": "4-15", "start_u": 37}},
    {"op": "add_device", "citations": ["四期方案_20261012.pptx P18"],
     "device": {"name": "千兆接入层交换机-3（管理）", "model": "CE5855-48T4S2Q-EI", "vendor": "华为",
                "qty": 1, "height_u": 1, "rack": "5-2", "start_u": 3, "category": "网络设备"}},
    {"op": "add_port", "citations": ["四期方案_20261012.pptx P20", "机房查勘表_惠州_20261118.xlsx"], "port": {
        "local_device": "5-2机柜 CE5855-千兆接入层交换机-3（管理）", "local_port": "interface GE1/0/1",
        "peer_rack": "江南局IDC机房(5F)*4-15", "peer_device": "分布式存储节点服务器-17",
        "peer_port": "NIC1", "module": "10GE多模", "plane": "管理", "vlan": "200"}},
    {"op": "add_port", "citations": ["四期方案_20261012.pptx P20", "机房查勘表_惠州_20261118.xlsx"], "port": {
        "local_device": "5-2机柜 CE5855-千兆接入层交换机-3（管理）", "local_port": "interface GE1/0/2",
        "peer_rack": "江南局IDC机房(5F)*4-15", "peer_device": "分布式存储节点服务器-18",
        "peer_port": "NIC1", "module": "10GE多模", "plane": "管理", "vlan": "200"}},
    {"op": "add_link", "citations": ["四期方案_20261012.pptx P20", "机房查勘表_惠州_20261118.xlsx"], "link": {
        "name": "管理网线", "spec": "六类网线，灰色", "qty": 1,
        "from_rack": "5-2", "from_device": "千兆接入层交换机-3（管理）",
        "to_rack": "4-15", "to_device": "分布式存储节点服务器-17"}},
    {"op": "add_link", "citations": ["四期方案_20261012.pptx P20", "机房查勘表_惠州_20261118.xlsx"], "link": {
        "name": "管理网线", "spec": "六类网线，灰色", "qty": 1,
        "from_rack": "5-2", "from_device": "千兆接入层交换机-3（管理）",
        "to_rack": "4-15", "to_device": "分布式存储节点服务器-18"}},
    {"op": "add_material", "citations": ["四期方案_20261012.pptx P12"], "material": {
        "类型": "标签", "规格": "设备标签", "单位": "张", "数量": 6}},
]


def _files_to_upload():
    return [
        (INPUTS / "四期方案_20261012.pptx", "四期方案_20261012.pptx"),
        (INPUTS / "机房查勘表_惠州_20261118.xlsx", "机房查勘表_惠州_20261118.xlsx"),
        (INPUTS / "机房工勘登记表_20261110.xlsx", "机房工勘登记表_20261110.xlsx"),
        (INPUTS / "三期网络图_20211130.vsd", "三期网络图_20211130.vsd"),
        (INPUTS / "平面布置图_20190613.dwg", "平面布置图_20190613.dwg"),
        (FIX / "source_20261202.xlsx", "2026年天翼视联存储第四期扩容项目-惠州-设计图纸20261202.xlsx"),
    ]


def _check(client: httpx.Client, r: httpx.Response, what: str) -> dict:
    if r.status_code >= 400:
        raise RuntimeError(f"{what} 失败 HTTP {r.status_code}: {r.text[:500]}")
    return r.json() if r.content else {}


def run(base: str, project_name: str, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"started_at": datetime.now().isoformat(timespec="seconds"), "base": base, "project_name": project_name}
    with httpx.Client(base_url=base, timeout=240.0) as client:
        health = _check(client, client.get("/api/health"), "健康检查")
        report["health"] = health
        proj = _check(client, client.post("/api/projects", json={"name": project_name, "site": "惠州"}), "创建项目")
        pid = proj["id"]
        report["project"] = {"id": pid, "name": proj["name"], "site": proj.get("site")}

        # 1) 上传多源输入
        files_payload = []
        for path, name in _files_to_upload():
            files_payload.append(("files", (name, path.read_bytes(), "application/octet-stream")))
        uploaded = _check(client, client.post(f"/api/projects/{pid}/files", files=files_payload), "上传文件")
        report["uploaded"] = [{"id": x["id"], "filename": x["filename"], "kind": x["kind"], "size": x["size"]} for x in uploaded]

        # 2) 解析全部（PPTX / XLSX / VSD / DWG）
        t0 = time.time()
        parsed = _check(client, client.post(f"/api/projects/{pid}/parse", params={"force": "true"}), "批量解析")
        report["parse_seconds"] = round(time.time() - t0, 1)
        report["parse"] = [{
            "filename": next((u["filename"] for u in uploaded if u["id"] == x["file_id"]), x["file_id"]),
            "status": x["status"], "kind": x["kind"], "block_count": x["block_count"],
            "fact_count": x["fact_count"], "error": x.get("error"),
            "topology_summary": (x.get("meta") or {}).get("topology_summary"),
            "drawing_mode": (x.get("meta") or {}).get("drawing_mode"),
            "dwg_version": (x.get("meta") or {}).get("dwg_version"),
        } for x in parsed]
        summary = _check(client, client.get(f"/api/projects/{pid}/facts/summary"), "事实汇总")
        report["facts_summary"] = summary

        # 3) 创建变更集（真实输入 → ops → 基线重建 + 扩容）
        cs = _check(client, client.post(f"/api/projects/{pid}/changesets", json={
            "name": "P4 试点：四期扩容（2 存储节点 + 1 管理交换机 + 端口/布线/耗材）",
            "ops": PILOT_OPS, "include_baseline": True,
        }), "创建变更集")
        cid = cs["id"]
        report["changeset"] = {
            "id": cid, "name": cs["name"], "status": cs["status"],
            "baseline_file_id": cs.get("baseline_file_id"), "source_refs": cs.get("source_refs"),
            "apply_stats": cs.get("apply_stats"), "plan_summary": cs.get("plan_summary"),
            "plan_validation": cs.get("plan_validation", {}).get("summary"),
            "draft_diff_totals": (cs.get("diff") or {}).get("totals"),
        }

        # 4) 写回模板生成新图纸 + 计划/图纸全量校验
        t0 = time.time()
        applied = _check(client, client.post(f"/api/changesets/{cid}/apply"), "写回生成图纸")
        report["apply_seconds"] = round(time.time() - t0, 1)
        validation = applied["validation"]
        report["output"] = {
            "name": applied["output_name"], "path": applied.get("output_path"),
            "size": Path(applied["output_path"]).stat().st_size if applied.get("output_path") else None,
        }
        report["validation"] = {
            "ok": validation["ok"], "summary": validation["summary"],
            "errors": validation["errors"], "warnings": validation["warnings"],
            "checks": [{"id": c["id"], "title": c["title"], "status": c["status"], "message": c["message"]}
                       for c in validation["checks"]],
        }
        report["write_report_sheets"] = (applied.get("write_report") or {}).get("sheets")
        report["write_warnings"] = (applied.get("write_report") or {}).get("warnings")
        report["write_notes"] = (applied.get("write_report") or {}).get("notes")

        # 5) 语义 Diff + 溯源总览
        diff = _check(client, client.get(f"/api/changesets/{cid}/diff"), "差异接口")
        report["diff"] = {
            "totals": diff["totals"], "baseline": diff["baseline"], "current": diff["current"],
            "groups": [{"kind": g["kind"], "counts": g["counts"],
                        "titles": [x.get("title") or x.get("summary") or "" for x in (g["added"] + g["changed"] + g["removed"])][:12]}
                       for g in diff["groups"]],
        }
        prov = _check(client, client.get(f"/api/changesets/{cid}/provenance"), "溯源接口")
        report["provenance_before_edit"] = {
            "entry_count": prov["summary"]["entry_count"],
            "changed_rows": prov["summary"]["changed_cells_rows"],
            "online_edit_count": prov["summary"]["online_edit_count"],
            "sheets": [{"sheet": x["sheet"], "rows": x["rows"], "changed_rows": x["changed_rows"],
                        "citations": x["citations"][:4]} for x in prov["summary"]["sheets"]],
        }

        # 6) 在线编辑：找一个新增设备行里空的“配置要求”单元格（设备清单 G 列）
        grid = _check(client, client.get(f"/api/changesets/{cid}/workbook", params={"sheet": "设备清单"}), "读取设备清单")
        target_coord = None
        for r in range(4, len(grid["grid"]) + 1):
            item = grid["grid"][r - 1][6] if len(grid["grid"][r - 1]) > 6 else {}
            if not item.get("f") and (item.get("v") in (None, "")):
                target_coord = f"G{r}"
                break
        if not target_coord:
            target_coord = "G4"
        before = _check(client, client.get(f"/api/changesets/{cid}/cell", params={"sheet": "设备清单", "coord": target_coord}), "读取单元格")
        new_text = "试点补充：扩容存储节点，双控/512GB缓存/4×25GE前端+2×100GE后端"
        note = "试点：补充扩容节点配置要求"
        edited = _check(client, client.post(f"/api/changesets/{cid}/cells", json={
            "sheet": "设备清单", "coord": target_coord, "value": new_text, "note": note, "editor": "试点工程师",
        }), "在线编辑单元格")
        # 公式保护验证
        formula_resp = client.post(f"/api/changesets/{cid}/cells", json={
            "sheet": "引用表", "coord": "E3", "value": "试图覆盖公式",
        })
        report["online_edit"] = {
            "sheet": "设备清单", "coord": target_coord, "before": before.get("value"),
            "after": edited["cell"]["value"], "note": note,
            "edit_id": edited["edit"]["id"], "revision_file": edited.get("revision_file"),
            "validation_after_edit_ok": edited["validation"]["ok"],
            "validation_after_edit_summary": edited["validation"]["summary"],
            "formula_protection_status": formula_resp.status_code,
            "formula_protection_detail": formula_resp.json().get("detail") if formula_resp.content else None,
        }

        # 7) 编辑后复核：校验 / Diff / 溯源 / 历史 / 下载落盘
        val2 = _check(client, client.get(f"/api/changesets/{cid}/validation"), "编辑后校验")
        diff2 = _check(client, client.get(f"/api/changesets/{cid}/diff"), "编辑后差异")
        prov2 = _check(client, client.get(f"/api/changesets/{cid}/provenance"), "编辑后溯源")
        edits = _check(client, client.get(f"/api/changesets/{cid}/edits"), "编辑历史")
        report["post_edit"] = {
            "validation_ok": val2["ok"], "validation_summary": val2["summary"],
            "diff_online_edits_count": diff2["online_edits_count"],
            "provenance_online_edit_count": prov2["summary"]["online_edit_count"],
            "edits_count": edits["count"],
        }
        dl = client.get(f"/api/changesets/{cid}/download")
        dl.raise_for_status()
        out_xlsx = out_dir / "pilot_output.xlsx"
        out_xlsx.write_bytes(dl.content)
        report["pilot_output"] = str(out_xlsx)
        report["pilot_output_bytes"] = len(dl.content)

        # 8) 编辑后读取单元格，确认溯源含在线编辑依据
        cell_after = _check(client, client.get(f"/api/changesets/{cid}/cell", params={"sheet": "设备清单", "coord": target_coord}), "编辑后单元格")
        report["edited_cell_trace"] = {
            "mark": cell_after.get("mark"),
            "edits": [{"id": e["id"], "note": e["note"], "editor": e["editor"],
                       "old": e["old_state"], "new": e["new_state"]} for e in cell_after.get("edits", [])],
            "provenance_citations": [p.get("citation") for p in cell_after.get("provenance", [])],
        }

        # 9) LibreOffice headless 重算：验证公式能否算出结果（只生成重算副本，不改原产出）
        recalc = _check(client, client.post(f"/api/changesets/{cid}/recalc"), "LibreOffice重算")
        report["recalc"] = recalc
        if recalc.get("ok"):
            dlr = client.get(f"/api/changesets/{cid}/recalc/download")
            dlr.raise_for_status()
            recalc_xlsx = out_dir / "pilot_recalc.xlsx"
            recalc_xlsx.write_bytes(dlr.content)
            report["pilot_recalc"] = str(recalc_xlsx)
            report["pilot_recalc_bytes"] = len(dlr.content)

    report["finished_at"] = datetime.now().isoformat(timespec="seconds")
    (out_dir / "pilot_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "试点验收报告.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def render_markdown(r: dict) -> str:
    lines = []
    add = lines.append
    add(f"# 设计图纸辅助生成智能体 · P4 试点验收报告")
    add("")
    add(f"- 验收时间：{r['started_at']} ~ {r['finished_at']}")
    add(f"- 试点项目：{r['project']['name']}（{r['project']['site']}，项目 ID `{r['project']['id']}`）")
    add(f"- 变更集：{r['changeset']['name']}（ID `{r['changeset']['id']}`）")
    add(f"- 产出图纸：`{r['output']['name']}`（{r['output']['size']:,} 字节，本报告同目录 `pilot_output.xlsx`）")
    add("")
    add("## 1. 多源输入与解析")
    add("")
    add("| 文件 | 类型 | 状态 | 文本块 | 事实 | 说明 |")
    add("|---|---|---|---:|---:|---|")
    for x in r["parse"]:
        extra = []
        if x.get("topology_summary"):
            ts = x["topology_summary"]
            extra.append(f"拓扑 {ts.get('page_count')} 页 / {ts.get('node_count')} 节点 / {ts.get('edge_count')} 连线")
        if x.get("dwg_version"):
            extra.append(f"DWG {x['dwg_version']}")
        if x.get("error"):
            extra.append(x["error"])
        add(f"| {x['filename']} | {x['kind']} | {x['status']} | {x['block_count']} | {x['fact_count']} | {'；'.join(extra) or '-'} |")
    add("")
    add(f"解析耗时 {r['parse_seconds']} 秒；项目事实合计 {r['facts_summary']['total_facts']} 条。")
    add("")
    add("## 2. 基线重建与变更应用")
    add("")
    ps = r["changeset"].get("plan_summary") or {}
    add(f"- 基线参考图纸：{', '.join(r['changeset'].get('source_refs') or [])}")
    add(f"- 变更操作：{r['changeset']['apply_stats']['applied']} 项全部应用成功，错误 {len(r['changeset']['apply_stats']['errors'])} 项")
    add(f"- 变更后计划规模：设备汇总 {ps.get('device_summaries')} / 机柜设备 {ps.get('rack_devices')} / 机位 {ps.get('rack_slots')} / 端口 {ps.get('ports')} / 布线 {ps.get('links')} / 机柜 {', '.join(ps.get('racks') or [])}")
    add(f"- 生成耗时 {r['apply_seconds']} 秒")
    add("")
    add("## 3. 校验结果（计划 + 产出图纸）")
    add("")
    v = r["validation"]
    s = v["summary"]
    add(f"**整体：{'通过' if v['ok'] else '存在错误'}** — 检查 {s['total']} 项：通过 {s['passed']}、告警 {s['warnings']}、错误 {s['errors']}")
    add("")
    add("| 检查项 | 状态 | 说明 |")
    add("|---|---|---|")
    for c in v["checks"]:
        st = "通过" if c["status"] == "pass" else ("告警" if c["status"] == "warn" else "错误")
        add(f"| {c['title']} | {st} | {c['message'].replace('|', '/')} |")
    add("")
    if v["errors"]:
        add("错误明细：")
        for e in v["errors"][:10]:
            add(f"- {e}")
        add("")
    add("## 4. 语义 Diff（旧图基线 → 新项目图纸）")
    add("")
    t = r["diff"]["totals"]
    add(f"- 新增 {t['added']} 项 / 修改 {t['changed']} 项 / 删除 {t['removed']} 项 / 在线编辑 {t.get('log_entries', 0)} 条日志")
    add(f"- 基线：设备 {r['diff']['baseline']['devices']}、机柜设备 {r['diff']['baseline']['rack_devices']}、机位 {r['diff']['baseline']['rack_slots']}、端口 {r['diff']['baseline']['ports']}、布线 {r['diff']['baseline']['links']}")
    add(f"- 当前：设备 {r['diff']['current']['devices']}、机柜设备 {r['diff']['current']['rack_devices']}、机位 {r['diff']['current']['rack_slots']}、端口 {r['diff']['current']['ports']}、布线 {r['diff']['current']['links']}")
    add("")
    add("| 分组 | 新增 | 修改 | 删除 | 代表项 |")
    add("|---|---:|---:|---:|---|")
    for g in r["diff"]["groups"]:
        if g["kind"] == "change_log":
            continue
        add(f"| {g['kind']} | {g['counts']['added']} | {g['counts']['changed']} | {g['counts']['removed']} | {'；'.join(g['titles'][:3])[:160]} |")
    add("")
    add("## 5. 在线编辑（单元格级）")
    add("")
    oe = r["online_edit"]
    add(f"- 编辑位置：`{oe['sheet']}!{oe['coord']}`（原值：{oe['before']!r} → 新值：{oe['after']!r}）")
    add(f"- 修改备注：{oe['note']}；编辑记录 #{oe['edit_id']}；备份版本 `{oe['revision_file']}`")
    add(f"- 保存后校验：{'通过' if oe['validation_after_edit_ok'] else '未通过'}（{oe['validation_after_edit_summary']}）")
    add(f"- 公式保护：对 `引用表!E3` 未解锁写入返回 HTTP {oe['formula_protection_status']}，提示“{oe['formula_protection_detail']}”")
    add(f"- 编辑后复核：校验 {'通过' if r['post_edit']['validation_ok'] else '未通过'}；编辑历史 {r['post_edit']['edits_count']} 条；Diff 在线编辑计数 {r['post_edit']['diff_online_edits_count']}；溯源计数 {r['post_edit']['provenance_online_edit_count']}")
    add("")
    rc = r.get("recalc") or {}
    add("## 6. LibreOffice headless 重算验证")
    add("")
    if rc.get("ok"):
        rs = rc.get("summary") or {}
        add(f"- 引擎：`{rc.get('soffice')}`，耗时 {rc.get('elapsed_seconds')} 秒")
        add(f"- 重算副本：`pilot_recalc.xlsx`（{r.get('pilot_recalc_bytes', 0):,} 字节；原产出不被修改）")
        add(f"- 扫描公式 {rs.get('formula_cells_scanned')} 个：已算出非空值 {rs.get('computed_nonempty')} 个，空值 {rs.get('computed_empty')} 个")
        add("")
        add("| 单元格 | 公式 | 重算值 |")
        add("|---|---|---|")
        for x in (rs.get("samples") or [])[:16]:
            add(f"| {x.get('sheet')}!{x.get('coord')} | {str(x.get('formula') or '').replace('|', '/')[:80]} | {str(x.get('value'))[:60]} |")
        add("")
        add("| 工作表 | 公式数 | 已算出值 | 空值 |")
        add("|---|---:|---:|---:|")
        for k, v in (rs.get("by_sheet") or {}).items():
            add(f"| {k} | {v['formulas']} | {v['computed']} | {v['empty']} |")
    else:
        add(f"- 重算未完成：{rc.get('error')}")
    add("")
    add("## 7. 溯源")
    add("")
    pb = r["provenance_before_edit"]
    add(f"- 写回阶段生成行级溯源条目 {pb['entry_count']} 条，覆盖变更行 {pb['changed_rows']} 行；在线编辑后溯源在线编辑计数 {r['post_edit']['provenance_online_edit_count']}")
    add("")
    add("| 工作表 | 记录行数 | 变更行数 | 引用依据 |")
    add("|---|---:|---:|---|")
    for x in pb["sheets"]:
        add(f"| {x['sheet']} | {x['rows']} | {x['changed_rows']} | {'；'.join(x['citations'])[:180]} |")
    add("")
    add("## 8. 结论与边界")
    add("")
    ok = r["validation"]["ok"] and r["post_edit"]["validation_ok"] and r["post_edit"]["edits_count"] >= 1 and bool(rc.get("ok"))
    add(f"- **试点结论：{'通过' if ok else '需整改'}**。已跑通「多源输入 → 事实 → 旧图基线 → 结构化变更 → 确定性写回 → 校验 / Diff / 溯源 → 在线编辑（备份+可撤销）→ 新图纸导出」全链路。")
    add("- 边界：原始产出 xlsx 仍由 openpyxl 写出（样式/合并结构保持模板口径），公式缓存值通过「LibreOffice 重算」生成独立重算副本；DWG 仅解析版本/缩略图，实体转 DXF 需配置 `DESIGN_AGENT_DWG_CONVERTER`；VLM 识图需配置视觉模型环境变量。")
    add("- 在线入口：`http://127.0.0.1:8010/` → 选择试点项目 → 图纸工作台 → 在线编辑 / 预览。")
    add("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8010")
    ap.add_argument("--project-name", default="惠州四期扩容试点（P4验收）")
    ap.add_argument("--out-dir", default=str(DESIGN_DIR / "reports" / "pilot"))
    args = ap.parse_args()
    try:
        report = run(args.base, args.project_name, Path(args.out_dir))
    except Exception as e:
        print("PILOT FAILED:", e, file=sys.stderr)
        raise
    print(json.dumps({
        "project_id": report["project"]["id"], "changeset_id": report["changeset"]["id"],
        "output": report["output"]["name"], "validation_ok": report["validation"]["ok"],
        "validation_summary": report["validation"]["summary"],
        "diff_totals": report["diff"]["totals"],
        "online_edit": {k: report["online_edit"][k] for k in ("sheet", "coord", "edit_id", "validation_after_edit_ok", "formula_protection_status")},
        "post_edit": report["post_edit"], "pilot_output": report["pilot_output"],
        "recalc_ok": (report.get("recalc") or {}).get("ok"),
        "recalc_elapsed": (report.get("recalc") or {}).get("elapsed_seconds"),
        "recalc_summary": {k: (report.get("recalc") or {}).get("summary", {}).get(k) for k in ("formula_cells_scanned", "computed_nonempty", "computed_empty")},
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
