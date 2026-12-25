# -*- coding: utf-8 -*-
"""P4 测试：校验器、语义 Diff、溯源、在线编辑/撤销/公式保护、试点方案校验。"""
import io
import json
import sys
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
DESIGN_DIR = Path(__file__).resolve().parents[2]
MANIFEST = DESIGN_DIR / "templates" / "template_manifest_v3.yaml"

from app.main import create_app  # noqa: E402
from app.services.design_plan import (  # noqa: E402
    DesignPlan, DeviceSummary, LinkRow, PortRow, RackDevice, RackSlot, apply_ops, plan_from_facts,
)
from app.services.diff import diff_plans  # noqa: E402
from app.services.provenance import build_marks, entries_for_cell, summarize_provenance  # noqa: E402
from app.services.validator import summarize_checks, validate_plan  # noqa: E402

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
    {"op": "add_port", "citations": ["四期方案_20261012.pptx P20"], "port": {
        "local_device": "5-2机柜 CE5855-千兆接入层交换机-3（管理）", "local_port": "interface GE1/0/1",
        "peer_rack": "江南局IDC机房(5F)*4-15", "peer_device": "分布式存储节点服务器-17",
        "peer_port": "NIC1", "module": "10GE多模", "plane": "管理", "vlan": "200"}},
    {"op": "add_port", "citations": ["四期方案_20261012.pptx P20"], "port": {
        "local_device": "5-2机柜 CE5855-千兆接入层交换机-3（管理）", "local_port": "interface GE1/0/2",
        "peer_rack": "江南局IDC机房(5F)*4-15", "peer_device": "分布式存储节点服务器-18",
        "peer_port": "NIC1", "module": "10GE多模", "plane": "管理", "vlan": "200"}},
    {"op": "add_link", "citations": ["四期方案_20261012.pptx P20"], "link": {
        "name": "管理网线", "spec": "六类网线，灰色", "qty": 1,
        "from_rack": "5-2", "from_device": "千兆接入层交换机-3（管理）",
        "to_rack": "4-15", "to_device": "分布式存储节点服务器-17"}},
    {"op": "add_link", "citations": ["四期方案_20261012.pptx P20"], "link": {
        "name": "管理网线", "spec": "六类网线，灰色", "qty": 1,
        "from_rack": "5-2", "from_device": "千兆接入层交换机-3（管理）",
        "to_rack": "4-15", "to_device": "分布式存储节点服务器-18"}},
    {"op": "add_material", "material": {"类型": "标签", "规格": "设备标签", "单位": "张", "数量": 6}},
]

SAMPLE_OPS = [
    {"op": "add_device", "citations": ["任务书.docx P2"], "device": {
        "name": "存储服务器", "model": "C36X", "vendor": "华为", "qty": 2, "height_u": 4,
        "rack": "5-2", "start_u": 44}},
    {"op": "add_device", "citations": ["查勘表.xlsx"], "device": {
        "name": "千兆管理交换机", "model": "CE5855", "vendor": "华为", "qty": 2, "height_u": 1,
        "rack": "5-2", "start_u": 40}},
    {"op": "add_port", "citations": ["方案.pptx P20"], "port": {
        "local_device": "千兆管理交换机-1", "local_port": "interface GE1/0/1",
        "peer_rack": "5-2", "peer_device": "存储服务器-1", "peer_port": "NIC1",
        "module": "10GE多模", "plane": "管理", "vlan": "200"}},
    {"op": "add_link", "citations": ["方案.pptx P20"], "link": {
        "name": "管理网线", "spec": "六类网线，灰色", "qty": 1,
        "from_rack": "5-2", "from_device": "千兆管理交换机-1",
        "to_rack": "5-2", "to_device": "存储服务器-1"}},
]


def test_validator_plan_rules_and_diff():
    plan = DesignPlan(project_name="坏计划", rack_order=["5-2"])
    plan.devices = [DeviceSummary(name="服务器A"), DeviceSummary(name="服务器A")]
    plan.rack_devices = [RackDevice(rack="5-2", device="服务器A", height_u=4, qty=1),
                         RackDevice(rack="5-2", device="服务器B", height_u=1, qty=0)]
    plan.rack_slots = [RackSlot(rack="5-2", device="服务器A", start_u=44, height_u=4),
                       RackSlot(rack="5-2", device="服务器B", start_u=42, height_u=2),
                       RackSlot(rack="5-2", device="偏界", start_u=48, height_u=1)]
    plan.ports = [PortRow(local_device="交换机-1", local_port="GE1/0/1", peer_device="服务器A", peer_port="NIC1"),
                  PortRow(local_device="交换机-1", local_port="ge1/0/1", peer_device="服务器A", peer_port="NIC1"),
                  PortRow(local_device="交换机-1", local_port="GE1/0/2")]
    plan.links = [LinkRow(name="", qty=0, from_device="不存在设备", to_device="服务器A")]
    checks = validate_plan(plan)
    res = summarize_checks(checks)
    ids = {c["id"] for c in checks if c["status"] == "fail"}
    assert {"plan.slot_bounds", "plan.slot_overlap", "plan.port_unique", "plan.link_completeness"} <= ids
    assert not res["ok"]
    assert any("重叠" in e for e in res["errors"])
    assert any("重复" in e for e in res["errors"])
    assert any("超出 1-47U" in e for e in res["errors"])
    # 端口/汇总/布线端点的 warning 不阻断
    warn_ids = {c["id"] for c in checks if c["status"] == "warn"}
    assert "plan.device_summary_unique" in warn_ids and "plan.port_completeness" in warn_ids

    # 语义 Diff
    base = DesignPlan(project_name="演练", rack_order=["5-2"])
    base.devices = [DeviceSummary(name="服务器A", qty=1)]
    base.rack_devices = [RackDevice(rack="5-2", device="服务器A", height_u=4, qty=1)]
    base.rack_slots = [RackSlot(rack="5-2", device="服务器A", start_u=44, height_u=4)]
    base.ports = [PortRow(local_device="交换机-1", local_port="GE1/0/1", peer_device="服务器A")]
    new = DesignPlan(project_name="演练", rack_order=["5-2"])
    new.devices = [DeviceSummary(name="服务器A", qty=2, status="新增"),
                   DeviceSummary(name="服务器B", qty=1, status="新增")]
    new.rack_devices = [RackDevice(rack="5-2", device="服务器A", height_u=4, qty=1),
                        RackDevice(rack="5-2", device="服务器B", height_u=2, qty=1, status="新增")]
    new.rack_slots = [RackSlot(rack="5-2", device="服务器A", start_u=44, height_u=4),
                      RackSlot(rack="5-2", device="服务器B", start_u=40, height_u=2, status="新增")]
    new.ports = [PortRow(local_device="交换机-1", local_port="GE1/0/1", peer_device="服务器A"),
                 PortRow(local_device="交换机-1", local_port="GE1/0/2", peer_device="服务器B", status="新增",
                         remark="【新增端口】 依据：方案 P20")]
    new.links = [LinkRow(name="网线", qty=1, from_device="交换机-1", to_device="服务器B",
                         status="新增", remark="【新增布线】 依据：方案 P20")]
    new.materials = []
    d = diff_plans(base, new)
    assert d["has_changes"] and d["totals"]["added"] >= 5 and d["totals"]["changed"] >= 1
    kinds = {g["kind"]: g for g in d["groups"]}
    assert kinds["device_summary"]["counts"]["added"] == 1
    assert kinds["device_summary"]["counts"]["changed"] == 1
    p_added = kinds["port"]["added"][0]
    assert p_added["citations"] == ["方案 P20"]
    assert kinds["link"]["added"][0]["citations"] == ["方案 P20"]

    # provenance 工具
    prov = [{"sheet": "设备清单", "row_start": 4, "row_end": 4, "cols": list("ABCDEFGHIJKLMN"),
             "kind": "device_summary", "key": "服务器B", "status": "新增", "citation": "方案.pptx P20",
             "remark": "【新增】 依据：方案.pptx P20"},
            {"sheet": "设备清单", "row_start": 3, "row_end": 3, "cols": ["A"], "kind": "device_summary",
             "key": "服务器A", "status": "沿用", "citation": "参考.xlsx", "remark": ""}]
    ent = entries_for_cell(prov, "设备清单", "D4")
    assert len(ent) == 1 and ent[0]["key"] == "服务器B"
    marks = build_marks(prov, "设备清单")
    assert marks["B4"]["status"] == "新增" and "A3" not in marks
    summary = summarize_provenance(prov)
    assert summary["changed_cells_rows"] == 1 and summary["entry_count"] == 2


def test_pilot_ops_pass_plan_validation_on_baseline():
    from app.services.drawing_extract import extract_drawing_facts
    facts = extract_drawing_facts(DESIGN_DIR / "fixtures" / "source_20261202.xlsx", MANIFEST)
    base = plan_from_facts([f.__dict__ for f in facts], "惠州四期扩容试点", ["source_20261202.xlsx"])
    base_res = summarize_checks(validate_plan(base))
    assert base_res["ok"], base_res["errors"]
    import copy
    plan = copy.deepcopy(base)
    stats = apply_ops(plan, PILOT_OPS)
    assert stats["applied"] == len(PILOT_OPS) and not stats["errors"], stats
    res = summarize_checks(validate_plan(plan))
    assert res["ok"], res["errors"]
    assert res["summary"]["warnings"] == 0, res["warnings"]
    d = diff_plans(base, plan)
    kinds = {g["kind"]: g for g in d["groups"]}
    assert kinds["device_summary"]["counts"]["added"] == 3     # 新增 2 台存储节点 + 1 台管理交换机
    assert kinds["device_summary"]["counts"]["changed"] == 0   # 基线汇总是型号大类，新增独立设备名不并入旧行
    assert kinds["rack_device"]["counts"]["added"] == 3
    assert kinds["rack_slot"]["counts"]["added"] == 3
    assert kinds["port"]["counts"]["added"] == 2
    assert kinds["link"]["counts"]["added"] == 2
    assert kinds["material"]["counts"]["added"] == 1
    # 体积校验：4-15 U31/U37 与 5-2 U3 不与基线重叠
    assert any(s.device.startswith("分布式存储节点服务器-17") and s.start_u == 31 for s in plan.rack_slots)
    assert any(s.device.startswith("千兆接入层交换机-3（管理）") and s.start_u == 3 for s in plan.rack_slots)


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=tmp_path / "data", manifest_path=MANIFEST)
    return TestClient(app)


def test_p4_api_diff_validation_provenance_and_online_edit(client):
    pid = client.post("/api/projects", json={"name": "P4 编辑测试", "site": "惠州"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/changesets", json={
        "name": "P4 在线编辑验证", "ops": SAMPLE_OPS, "include_baseline": False,
    })
    assert r.status_code == 200, r.text
    cs = r.json()
    cid = cs["id"]
    assert cs["diff"]["has_changes"] and cs["plan_validation"]["ok"]
    assert cs["include_baseline"] is False

    r = client.post(f"/api/changesets/{cid}/apply")
    assert r.status_code == 200, r.text
    applied = r.json()
    assert applied["status"] == "applied"
    val = applied["validation"]
    assert val["ok"], val["errors"]
    assert val["summary"]["errors"] == 0 and val["summary"]["total"] >= 19

    # Diff / 校验 / 溯源接口
    d = client.get(f"/api/changesets/{cid}/diff").json()
    assert d["totals"]["added"] >= 6 and d["online_edits_count"] == 0
    kinds = {g["kind"]: g for g in d["groups"]}
    assert kinds["device_summary"]["added"][0]["citations"] == ["任务书.docx P2"]
    v = client.get(f"/api/changesets/{cid}/validation").json()
    assert v["ok"] and v["scope"] == "plan+workbook"
    pv = client.get(f"/api/changesets/{cid}/provenance", params={"sheet": "设备清单"}).json()
    assert pv["summary"]["entry_count"] > 0
    e4 = [e for e in pv["entries"] if e["row_start"] == 4][0]
    assert e4["kind"] == "device_summary" and e4["status"] == "新增"
    assert "任务书.docx P2" in e4["citation"]

    # 预览带改动标记
    grid = client.get(f"/api/changesets/{cid}/workbook", params={"sheet": "设备清单"}).json()
    assert grid["marks"]["G4"]["status"] == "新增" and grid["edits_count"] == 0

    # 单格信息 + 溯源
    cell = client.get(f"/api/changesets/{cid}/cell", params={"sheet": "设备清单", "coord": "G4"}).json()
    assert cell["value"] is None and not cell["is_formula"] and cell["mark"]["status"] == "新增"
    assert cell["provenance"][0]["citation"] == "任务书.docx P2"

    # 1) 普通单元格在线编辑：空 → 文本
    r = client.post(f"/api/changesets/{cid}/cells", json={
        "sheet": "设备清单", "coord": "G4", "value": "扩容存储配置：双控 256G",
        "note": "试点手工补充配置要求", "editor": "试点用户",
    })
    assert r.status_code == 200, r.text
    ed = r.json()
    assert ed["cell"]["value"] == "扩容存储配置：双控 256G"
    assert ed["edit"]["old_value"] is None and ed["edit"]["new_value"] == "扩容存储配置：双控 256G"
    assert ed["edit"]["note"] == "试点手工补充配置要求"
    assert ed["validation"]["ok"], ed["validation"]["errors"]
    eid1 = ed["edit"]["id"]
    rev_files = list(Path(applied["output_path"]).parent.glob("revisions/*.xlsx"))
    assert rev_files, "编辑前必须生成备份版本"

    # 落盘验证 + 历史 + 单元格标记
    dl = client.get(f"/api/changesets/{cid}/download")
    wb = openpyxl.load_workbook(io.BytesIO(dl.content), data_only=False)
    assert wb["设备清单"]["G4"].value == "扩容存储配置：双控 256G"
    hist = client.get(f"/api/changesets/{cid}/edits").json()
    assert hist["count"] == 1 and hist["edits"][0]["editor"] == "试点用户"
    cell2 = client.get(f"/api/changesets/{cid}/cell", params={"sheet": "设备清单", "coord": "G4"}).json()
    assert cell2["mark"]["status"] == "已编辑" and cell2["edits"][0]["id"] == eid1

    # 2) 公式保护：未解锁 400；解锁后可改公式
    r = client.post(f"/api/changesets/{cid}/cells", json={
        "sheet": "引用表", "coord": "E3", "value": "破坏公式",
    })
    assert r.status_code == 400 and "公式单元格" in r.json()["detail"]
    r = client.post(f"/api/changesets/{cid}/cells", json={
        "sheet": "引用表", "coord": "E3", "formula": '=CONCATENATE(B3,"/",F3)',
        "allow_formula": True, "note": "调整拼接分隔符",
    })
    assert r.status_code == 200, r.text
    eid2 = r.json()["edit"]["id"]
    assert r.json()["cell"]["formula"] == '=CONCATENATE(B3,"/",F3)'
    assert client.get(f"/api/changesets/{cid}/validation").json()["ok"]

    # 3) 合并区从属格拒绝
    r = client.post(f"/api/changesets/{cid}/cells", json={
        "sheet": "引用表", "coord": "A4", "value": "x",
    })
    assert r.status_code == 400 and "左上角 A3" in r.json()["detail"]

    # 4) 撤销普通单元格编辑；再撤销/冲突保护
    r = client.post(f"/api/changesets/{cid}/edits/{eid1}/revert")
    assert r.status_code == 200, r.text
    rv = r.json()
    assert rv["reverted_edit_id"] == eid1 and rv["cell"]["value"] is None
    # 已被撤销覆盖的旧记录再次撤销 → 冲突（当前值不等于该编辑的新值）
    r2 = client.post(f"/api/changesets/{cid}/edits/{eid2}/revert")
    assert r2.status_code == 200 and "CONCATENATE(B3" in (r2.json()["cell"]["formula"] or "")
    r3 = client.post(f"/api/changesets/{cid}/edits/{eid2}/revert")
    assert r3.status_code == 409

    hist2 = client.get(f"/api/changesets/{cid}/edits").json()
    assert hist2["count"] == 4  # 2 次编辑 + 2 次撤销
    # 最终落盘：G4 回到空，E3 回到原公式
    final_wb = openpyxl.load_workbook(io.BytesIO(client.get(f"/api/changesets/{cid}/download").content))
    assert final_wb["设备清单"]["G4"].value is None
    assert str(final_wb["引用表"]["E3"].value).startswith("=CONCATENATE(B3,CHAR(10),F3)")
    assert client.get(f"/api/changesets/{cid}/validation").json()["ok"]
    pv2 = client.get(f"/api/changesets/{cid}/provenance").json()
    assert pv2["summary"]["online_edit_count"] == 4
    assert client.get(f"/api/changesets/{cid}/diff").json()["online_edits_count"] == 4


def test_libreoffice_status_and_recalc_service(client, tmp_path):
    """LibreOffice headless：状态接口 + 最小公式重算副本（未安装时跳过）。"""
    st = client.get("/api/system/libreoffice")
    assert st.status_code == 200
    info = st.json()
    assert "available" in info and "soffice" in info
    if not info.get("available"):
        pytest.skip("本机未安装 LibreOffice")
    from app.services.lo_recalc import recalc_workbook, summarize_recalc
    src = tmp_path / "mini.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "计算"
    ws["A1"] = 2
    ws["A2"] = 3
    ws["A3"] = "=A1+A2"
    ws["A4"] = "=SUM(A1:A2)*2"
    wb.save(src)
    out = tmp_path / "mini.recalc.xlsx"
    r = recalc_workbook(src, out)
    assert r["ok"], r
    assert out.exists() and r["output_size"] > 0
    vals = openpyxl.load_workbook(out, data_only=True)["计算"]
    assert vals["A3"].value == 5 and vals["A4"].value == 10
    s = summarize_recalc(out)
    assert s["ok"] and s["formula_cells_scanned"] == 2 and s["computed_nonempty"] == 2
    # 原文件不被修改：重算前无缓存值
    assert openpyxl.load_workbook(src, data_only=True)["计算"]["A3"].value is None


def test_workbook_cache_batch_edit_and_univer_snapshot(client):
    """性能修复：Workbook 缓存命中、批量编辑保存、Univer 快照（公式去 _xlfn 前缀、跳过 EU）。"""
    from app.services.workbook_store import workbook_store
    pid = client.post("/api/projects", json={"name": "缓存与Univer测试", "site": "惠州"}).json()["id"]
    cs = client.post(f"/api/projects/{pid}/changesets", json={
        "name": "缓存/批量/Univer", "ops": SAMPLE_OPS, "include_baseline": False,
    }).json()
    cid = cs["id"]
    ap = client.post(f"/api/changesets/{cid}/apply")
    assert ap.status_code == 200, ap.text
    assert ap.json()["validation"]["ok"]

    # 1) 缓存命中：apply 后已经持有 Workbook，后续切表/单元格/校验不再读盘
    loads_before = workbook_store.stats["loads"]
    hits_before = workbook_store.stats["hits"]
    for sheet in ("设备清单", "机柜正视图", "带内管理交换机端口表", "布线表", "耗材表"):
        wb = client.get(f"/api/changesets/{cid}/workbook", params={"sheet": sheet})
        assert wb.status_code == 200
    for coord in ("G4", "N4", "B4"):
        c = client.get(f"/api/changesets/{cid}/cell", params={"sheet": "设备清单", "coord": coord})
        assert c.status_code == 200
    v = client.get(f"/api/changesets/{cid}/validation").json()
    assert v["ok"] and v["scope"] == "plan+workbook"
    assert workbook_store.stats["loads"] == loads_before, "切表/点格/校验不应重新 load 工作簿"
    assert workbook_store.stats["hits"] > hits_before

    # 2) Univer 快照：公式去 _xlfn/_xlws 前缀、隐藏超重表 EU 跳过、进程内缓存
    s1 = client.get(f"/api/changesets/{cid}/univer-snapshot")
    assert s1.status_code == 200, s1.text
    sj = s1.json()
    assert sj["skipped_sheets"] == ["EU"]
    snap = sj["snapshot"]
    names = [snap["sheets"][sid]["name"] for sid in snap["sheetOrder"]]
    assert "设备清单" in names and "EU" not in names and len(names) >= 20
    all_f = []
    for sh in snap["sheets"].values():
        for cols in (sh.get("cellData") or {}).values():
            for cell in cols.values():
                if cell.get("f"):
                    all_f.append(cell["f"])
    assert all_f and all("_xlfn" not in f for f in all_f)
    assert any("XLOOKUP(" in f for f in all_f) and any("FILTER(" in f for f in all_f)
    builds = workbook_store.stats["snapshot_builds"]
    s2 = client.get(f"/api/changesets/{cid}/univer-snapshot")
    assert s2.status_code == 200 and workbook_store.stats["snapshot_builds"] == builds  # 第二次命中缓存

    # 3) 批量编辑：一次落盘 2 格，备份一次，校验通过；快照缓存失效后反映新值
    r = client.post(f"/api/changesets/{cid}/cells/batch", json={
        "edits": [
            {"sheet": "设备清单", "coord": "G4", "value": "Univer批量配置A"},
            {"sheet": "设备规格", "coord": "U2", "value": "Univer批量备注B"},
        ],
        "note": "Univer 批量保存测试", "editor": "tester",
    })
    assert r.status_code == 200, r.text
    bj = r.json()
    assert bj["saved"] == 2 and bj["validation"]["ok"], bj
    assert len(bj["edits"]) == 2 and bj["revision_file"]
    hist = client.get(f"/api/changesets/{cid}/edits").json()
    assert hist["count"] == 2 and hist["edits"][0]["note"] == "Univer 批量保存测试"
    dl = client.get(f"/api/changesets/{cid}/download")
    wb = openpyxl.load_workbook(io.BytesIO(dl.content), data_only=False)
    assert wb["设备清单"]["G4"].value == "Univer批量配置A"
    assert wb["设备规格"]["U2"].value == "Univer批量备注B"
    # 批量保存不能绕过公式保护
    r2 = client.post(f"/api/changesets/{cid}/cells/batch", json={
        "edits": [{"sheet": "引用表", "coord": "E3", "value": "破坏公式"}],
    })
    assert r2.status_code == 400 and "公式单元格" in r2.json()["detail"]
    assert openpyxl.load_workbook(io.BytesIO(client.get(f"/api/changesets/{cid}/download").content))["引用表"]["E3"].value.startswith("=CONCATENATE")
    s3 = client.get(f"/api/changesets/{cid}/univer-snapshot").json()["snapshot"]
    cell_g4 = s3["sheets"]["sheet5"]["cellData"]["3"]["6"]
    assert cell_g4.get("v") == "Univer批量配置A"
