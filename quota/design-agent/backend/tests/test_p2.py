# -*- coding: utf-8 -*-
"""P2 测试：ChangeSet 原语 → DesignPlan → 确定性写回模板 xlsx → API 全流程。"""
import io
import sys
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient
from openpyxl.worksheet.formula import ArrayFormula

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
DESIGN_DIR = Path(__file__).resolve().parents[2]
MANIFEST = DESIGN_DIR / "templates" / "template_manifest_v3.yaml"
TEMPLATE = Path(__file__).resolve().parents[1].parent / "templates" / "design_template_clean_v3.xlsx"

from app.main import create_app  # noqa: E402
from app.services.design_plan import DesignPlan, apply_ops, plan_from_facts  # noqa: E402
from app.services.workbook_writer import render_drawing  # noqa: E402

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
    {"op": "add_port", "port": {
        "local_device": "千兆管理交换机-1", "local_port": "interface GE1/0/2",
        "peer_rack": "5-2", "peer_device": "存储服务器-2", "peer_port": "NIC1",
        "module": "10GE多模", "plane": "管理", "vlan": "200"}},
    {"op": "add_link", "link": {
        "name": "管理网线", "spec": "六类网线，灰色", "qty": 1,
        "from_rack": "5-2", "from_device": "千兆管理交换机-1",
        "to_rack": "5-2", "to_device": "存储服务器-1"}},
    {"op": "add_link", "link": {
        "name": "管理网线", "spec": "六类网线，灰色", "qty": 1,
        "from_rack": "5-2", "from_device": "千兆管理交换机-1",
        "to_rack": "4-15", "to_device": "存储服务器-2"}},
    {"op": "add_material", "material": {"类型": "标签", "规格": "设备标签", "单位": "张", "数量": 10}},
]


def _s(v):
    return v.text if isinstance(v, ArrayFormula) else v


def test_apply_ops_and_render(tmp_path):
    plan = DesignPlan(project_name="测试项目")
    stats = apply_ops(plan, SAMPLE_OPS)
    assert stats["applied"] == 7 and not stats["errors"]
    assert stats["by_type"]["add_device"] == 2 and stats["by_type"]["add_link"] == 2
    assert plan.rack_order == ["5-2"]

    out = tmp_path / "out.xlsx"
    wr = render_drawing(TEMPLATE, plan, out, project_name="测试项目", source_files=["参考图纸.xlsx"])
    assert out.exists() and wr["plan_summary"]["rack_slots"] == 2
    wb = openpyxl.load_workbook(out, data_only=False)

    # 设备清单：分类行 + 设备行 + 引用备注
    ws = wb["设备清单"]
    assert ws["A3"].value == "1.服务器"
    assert ws["B4"].value == "存储服务器" and ws["D4"].value == "C36X" and ws["F4"].value == 2
    assert "方案" not in (ws["N4"].value or "")
    assert "【新增】" in ws["N4"].value and "任务书.docx P2" in ws["N4"].value
    assert ws["A5"].value == "2.网络设备" and ws["B6"].value == "千兆管理交换机"

    # 功耗表：按机柜合并
    ws = wb["功耗表"]
    assert ws["A4"].value == "5-2" and ws["B4"].value == "存储服务器" and ws["F4"].value == "4U"
    assert ws["B5"].value == "千兆管理交换机" and ws["F5"].value == "1U"
    assert "A4:A5" in {str(r) for r in ws.merged_cells.ranges}

    # 引用表：机架合并 + E/F/G 公式与辅助列
    ws = wb["引用表"]
    assert ws["B3"].value == "存储服务器" and ws["C3"].value == "华为" and ws["D3"].value == "C36X"
    assert str(ws["E3"].value).startswith("=CONCATENATE(B3")
    assert ws["G3"].value == "5-2" and ws["G4"].value == "5-2"
    assert "A3:A4" in {str(r) for r in ws.merged_cells.ranges}

    # 机柜正视图：跨 U 合并 + 空白安全数组公式 + 索引 + 状态底色
    ws = wb["机柜正视图"]
    assert ws["C2"].value == "5-2"
    assert "C6:C9" in {str(r) for r in ws.merged_cells.ranges}
    assert isinstance(ws["C6"].value, ArrayFormula)
    assert "FILTER(引用表!$E:$E,引用表!$G:$G=C$2)" in ws["C6"].value.text
    assert ws["E6"].value == 1 and ws["E10"].value == 2
    assert ws["C10"].value is not None
    assert ws["C6"].fill.fgColor.rgb == "FFFF0000"  # 新增设备按图例标红
    assert ws["U40"].value is None and "U40:U41" in {str(r) for r in ws.merged_cells.ranges}

    # 分类型端口表：一种网络设备一张表；本端设备合并 + 端口/对端/备注
    ws = wb["千兆管理交换机端口表"]
    assert ws["A3"].value == "千兆管理交换机-1" and ws["C3"].value == "interface GE1/0/1"
    assert ws["E3"].value == "存储服务器-1" and ws["I3"].value == "200"
    assert ws["C4"].value == "interface GE1/0/2" and "【新增端口】" in ws["J3"].value
    assert "A3:A4" in {str(r) for r in ws.merged_cells.ranges}

    # 布线表：数据行 + 公式列（A/E/F/G/P..Z）
    ws = wb["布线表"]
    assert ws["A2"].value == "测试项目本期布线表"
    assert ws["B5"].value == "管理网线" and ws["D5"].value == 1
    assert "_xlfn.XLOOKUP" in ws["G5"].value
    assert ws["P5"].value.startswith("=IF(") and ws["Z5"].value.startswith("=IF(")
    assert ws["W5"].value == 8
    assert ws["B6"].value == "管理网线"

    # 耗材表：公式范围统一到 5..40，追加耗材
    ws = wb["耗材表"]
    assert ws["E3"].value.startswith("=SUMIFS(布线表!$D$5:$D$40")
    assert any(ws.cell(r, 2).value == "标签" and ws.cell(r, 5).value == 10 for r in range(149, 152))

    # 修改情况：变更日志 + 未修改部分引用说明
    ws = wb["修改情况"]
    texts = [str(ws.cell(r, 3).value or "") for r in range(1, 40)]
    joined = "\n".join(texts)
    assert "新增设备：存储服务器 C36X ×2" in joined
    assert "未修改部分沿用输入参考文件：参考图纸.xlsx" in joined


def test_plan_from_facts_baseline_and_render(tmp_path):
    from app.services.drawing_extract import extract_drawing_facts
    from dataclasses import asdict
    facts = [asdict(f) for f in extract_drawing_facts(DESIGN_DIR / "fixtures" / "source_20261202.xlsx", MANIFEST)]
    plan = plan_from_facts(facts, "惠州四期基线")
    assert len(plan.devices) == 4
    assert len(plan.rack_devices) == 26
    assert len(plan.rack_slots) == 26
    assert len(plan.ports) >= 40
    assert len(plan.links) == 24
    assert plan.rack_order == ["5-2", "5-3", "4-15", "4-16"]
    # 在基线上做修改：把一台设备搬到新 U 位
    target = plan.rack_slots[0].device
    old_rack = plan.rack_slots[0].rack
    stats = apply_ops(plan, [{"op": "move_device_slot", "citations": ["任务书.docx"],
                              "device": {"name": target, "rack": old_rack, "start_u": 24, "height_u": 1}}])
    assert stats["applied"] == 1 and not stats["errors"]
    out = tmp_path / "baseline.xlsx"
    wr = render_drawing(TEMPLATE, plan, out, project_name=plan.project_name, source_files=["source_20261202.xlsx"])
    assert wr["plan_summary"]["racks"] == ["5-2", "5-3", "4-15", "4-16"]
    assert wr["sheets"]["机柜正视图"]["slots"] == 26
    assert wr["sheets"]["端口表"]["带内管理交换机端口表"]["rows"] >= 40
    wb = openpyxl.load_workbook(out, data_only=False)
    ws = wb["机柜正视图"]
    assert [ws[c].value for c in ("C2", "G2", "K2", "O2")] == ["5-2", "5-3", "4-15", "4-16"]
    assert wb["设备清单"]["B4"].value == "存储服务器"
    assert wb["布线表"]["B5"].value == "管理网线"
    # 端口表基线端口已重建，且底部手工图例保留（分类型端口表：分布在对应类型表）
    pws = next(wb[n] for n in wb.sheetnames if n.endswith("端口表") and wb[n]["A3"].value)
    assert pws["A3"].value.startswith("5-2机柜") and str(pws["C3"].value).startswith("interface")
    assert pws["H70"].value == "图例：" and pws["I71"].value == "原有端口" and pws["I73"].value == "本期占用"


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=tmp_path / "data", manifest_path=MANIFEST)
    return TestClient(app)


def test_changeset_api_flow(client):
    pid = client.post("/api/projects", json={"name": "惠州新增项目", "site": "惠州"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/changesets", json={
        "name": "新增存储与端口", "ops": SAMPLE_OPS, "include_baseline": False,
    })
    assert r.status_code == 200, r.text
    cs = r.json()
    assert cs["status"] == "draft" and cs["apply_stats"]["applied"] == 7
    assert cs["plan_summary"]["rack_slots"] == 2 and cs["plan_summary"]["links"] == 2
    cid = cs["id"]

    listed = client.get(f"/api/projects/{pid}/changesets").json()
    assert len(listed) == 1 and listed[0]["id"] == cid
    assert client.get(f"/api/changesets/{cid}").json()["status"] == "draft"
    assert client.get(f"/api/changesets/{cid}/download").status_code == 404

    r = client.post(f"/api/changesets/{cid}/apply")
    assert r.status_code == 200, r.text
    applied = r.json()
    assert applied["status"] == "applied" and applied["output_name"].endswith(".xlsx")
    assert applied["write_report"]["sheets"]["机柜正视图"]["slots"] == 2

    dl = client.get(f"/api/changesets/{cid}/download")
    assert dl.status_code == 200 and dl.content[:2] == b"PK"
    out_wb = openpyxl.load_workbook(io.BytesIO(dl.content), data_only=False)
    assert out_wb["设备清单"]["B4"].value == "存储服务器"
    assert out_wb["机柜正视图"]["C2"].value == "5-2"
    assert "_xlfn.XLOOKUP" in out_wb["布线表"]["G5"].value

    # 产出图纸在线预览（网格/合并/公式）
    pv = client.get(f"/api/changesets/{cid}/workbook", params={"sheet": "机柜正视图"})
    assert pv.status_code == 200
    pvj = pv.json()
    assert pvj["sheet"] == "机柜正视图"
    assert len(pvj["sheets"]) >= 21
    assert "C6:C9" in pvj["merges"]
    assert pvj["grid"][5][2].get("f", "").startswith("=IF($E6")
    pv2 = client.get(f"/api/changesets/{cid}/workbook", params={"sheet": "设备清单"}).json()
    assert pv2["grid"][3][1].get("v") == "存储服务器"

    # 错误操作：记录错误但不崩溃；全错返回 400
    r = client.post(f"/api/projects/{pid}/changesets", json={
        "name": "坏操作", "ops": [{"op": "unknown_x"}], "include_baseline": False,
    })
    assert r.status_code == 200 and r.json()["apply_stats"]["errors"]
    bad = r.json()["id"]
    r2 = client.post(f"/api/changesets/{bad}/apply")
    assert r2.status_code == 400
    assert client.get("/api/changesets/nope").status_code == 404
