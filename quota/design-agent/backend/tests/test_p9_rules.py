# -*- coding: utf-8 -*-
"""P9 测试：分类型端口表 / 动态机柜正视图（>4 机柜）/ 规则默认填充（rulegen）/ 规则库只读可视化。"""
import json
import sys
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
DESIGN_DIR = BACKEND_DIR.parent
TEMPLATE = DESIGN_DIR / "templates" / "design_template_clean_v3.xlsx"
MANIFEST = DESIGN_DIR / "templates" / "template_manifest_v3.yaml"

from app.main import create_app  # noqa: E402
from app.services.design_plan import (  # noqa: E402
    DesignPlan, DeviceSummary, RackDevice, RackSlot, apply_ops,
)
from app.services.port_sheets import PORT_SHEETS, normalize_sheet_name  # noqa: E402
from app.services.rule_engine import normalize_rack, rulegen  # noqa: E402
from app.services.validator import validate_all  # noqa: E402
from app.services.workbook_writer import render_drawing  # noqa: E402


def _sample_plan(n_racks: int = 9) -> DesignPlan:
    plan = DesignPlan(project_name="规则测试")
    racks = ["04-08", "04-09", "04-10", "04-11", "05-01", "05-02", "06-01", "06-02", "07-01"][:n_racks]
    for r in racks:
        plan.ensure_rack(r)
    plan.devices = [
        DeviceSummary(name="业务交换机", category="网络设备", vendor="新华三", model="S6825-54HF", qty=2,
                      config="48*25GE（多模）+6*100GE（单模10km），实配光模块：48*25GE（多模）,6*100GE（单模10km）"),
        DeviceSummary(name="出口交换机", category="网络设备", vendor="新华三", model="S6825-54HF", qty=2,
                      config="14*10GE（单模10km）+4*25GE（多模）+6*100GE（单模10km），实配光模块：14*10GE（单模10km）,4*25GE（多模）,6*100GE（单模10km）"),
        DeviceSummary(name="防火墙", category="网络设备", vendor="新华三", model="F5000-M", qty=2,
                      config="8*10GE（单模10km）+8*GE 电口，实配光模块：8*10GE（单模10km）"),
        DeviceSummary(name="带内管理交换机", category="网络设备", vendor="新华三", model="S5554S-EI-D", qty=2,
                      config="48*GE 电口 + 6*10GE（单模10km），实配光模块：2*10GE（单模10km）"),
        DeviceSummary(name="带外管理交换机", category="网络设备", vendor="新华三", model="S5554S-EI-D", qty=1,
                      config="48*GE 电口 + 6*10GE（单模10km），实配光模块：2*10GE（单模10km）"),
        DeviceSummary(name="虚拟化服务器", category="服务器", vendor="超聚变", model="2288H V6", qty=2, config=""),
    ]
    assign = {"业务交换机-1": "04-08", "业务交换机-2": "04-09", "出口交换机-1": "04-10", "出口交换机-2": "04-11",
              "防火墙-1": "04-10", "防火墙-2": "04-11", "带内管理交换机-1": "04-10", "带内管理交换机-2": "04-11",
              "带外管理交换机-1": "04-11", "虚拟化服务器-1": "04-08", "虚拟化服务器-2": "04-09",
              "出口交换机-3": "05-01", "业务交换机-3": "05-02", "防火墙-3": "06-01",
              "带内管理交换机-3": "06-02", "带外管理交换机-2": "07-01"}
    for i, (k, v) in enumerate(assign.items()):
        if v in racks:
            plan.rack_devices.append(RackDevice(rack=v, device=k, model=""))
            plan.rack_slots.append(RackSlot(rack=v, device=k, start_u=40 - (i % 6) * 2, height_u=1))
    return plan


def test_template_v3_has_typed_port_sheets_and_alias():
    wb = openpyxl.load_workbook(TEMPLATE, read_only=True)
    names = wb.sheetnames
    wb.close()
    assert "带内管理交换机端口表" in names
    assert "带内管理端口表" not in names  # 已改名
    for sh in PORT_SHEETS:
        assert sh in names, sh
    assert normalize_sheet_name("带内管理端口表") == "带内管理交换机端口表"
    assert normalize_rack("4-8") == "04-08" and normalize_rack("04-11") == "04-11"


def test_rulegen_bridge_and_render_with_dynamic_9_racks(tmp_path):
    plan = _sample_plan(9)
    out = rulegen(plan, template_path=TEMPLATE)
    assert out["ops_summary"]["add_port_rows"] > 300
    assert out["ops_summary"]["add_link_rows"] > 20
    # 分类型端口表：一种网络设备一张表
    assert set(out["ports_by_sheet"]) >= {"业务交换机端口表", "出口交换机端口表", "防火墙端口表", "带内管理交换机端口表", "带外管理交换机端口表"}
    assert out["checklist"]["unlocated_links"] == []
    assert out["checklist"]["unmapped_specs"] == []

    stats = apply_ops(plan, out["ops"])
    assert not stats["errors"]
    xlsx = tmp_path / "rulegen_out.xlsx"
    wr = render_drawing(TEMPLATE, plan, xlsx, project_name="规则测试", source_files=["规则内核"])
    # 动态机柜正视图：9 机柜 = 3 组（每行 4 块换行）
    rack_info = wr["sheets"]["机柜正视图"]
    assert rack_info["racks"] == 9 and rack_info["groups"] == 3 and rack_info["slots"] >= 9
    wb = openpyxl.load_workbook(xlsx, data_only=False)
    ws = wb["机柜正视图"]
    assert [ws[c].value for c in ("C2", "G2", "K2", "O2")] == ["04-08", "04-09", "04-10", "04-11"]
    # 第二组：标题 50，机架号行 51；第三组：标题 99，机架号行 100
    assert [ws[c].value for c in ("C51", "G51")] == ["05-01", "05-02"]
    assert ws["C100"].value == "07-01"
    # 端口表分表落位
    assert wb["业务交换机端口表"]["A3"].value == "业务交换机-1"
    assert wb["出口交换机端口表"]["A3"].value == "出口交换机-1"
    assert wb["防火墙端口表"]["A3"].value == "防火墙-1"
    assert wb["存储交换机端口表"]["A3"].value is None
    # 校验：0 error；闭合断言（布线→耗材目录）通过
    val = validate_all(plan, xlsx, wr)
    assert val["ok"] is True, val["errors"]
    ids = {c["id"]: c for c in val["checks"]}
    assert ids["wb.rack_grid"]["status"] == "pass"
    assert ids["wb.port_sheet"]["status"] == "pass"
    assert ids["wb.material_closure"]["status"] == "pass"
    assert ids["wb.link_located"]["status"] == "pass"


def test_unlocated_link_is_listed_not_fabricated(tmp_path):
    plan = _sample_plan(4)
    # 把一条布线的机架号改坏 → 应进未定位清单，不写长度、不算耗材
    out = rulegen(plan, template_path=TEMPLATE)
    stats = apply_ops(plan, out["ops"])
    assert not stats["errors"]
    plan.links[0].from_rack = "待确认"
    xlsx = tmp_path / "unloc.xlsx"
    wr = render_drawing(TEMPLATE, plan, xlsx, project_name="未定位测试", source_files=["规则内核"])
    val = validate_all(plan, xlsx, wr)
    ids = {c["id"]: c for c in val["checks"]}
    assert ids["wb.link_located"]["status"] == "warn"
    assert ids["wb.link_located"]["detail_count"] >= 1
    assert ids["wb.material_closure"]["status"] == "pass"


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=tmp_path / "data", manifest_path=MANIFEST)
    return TestClient(app)


def test_rulepack_viewer_api(client):
    s = client.get("/api/rulepack/summary")
    assert s.status_code == 200
    j = s.json()
    assert j["counts"]["forms"] == 4
    assert j["counts"]["models"] >= 200
    assert j["counts"]["boards"] == 59
    assert j["counts"]["optical_modules"] >= 150
    assert j["golden"]["business_signoff_pending"] is True
    specs = client.get("/api/rulepack/specs", params={"q": "S6825"}).json()
    assert specs["count"] >= 1
    prof = client.get("/api/rulepack/specs/S6825-54HF/port-profile").json()
    assert prof["physical_ports"] == 56
    assert prof["with_module"] + prof["empty_module"] + prof["copper"] + prof["functional"] == 56
    # 2026-12-25 并入 H3C v0.2（84 个模板归并型号）+ 锐捷 v0.2（30 个固定盒式候选 / 59 块单板）
    vendors = client.get("/api/rulepack/specs").json()
    assert {"华为", "新华三", "锐捷"} <= {x["vendor"] for x in vendors["specs"]}
    assert client.get("/api/rulepack/specs", params={"q": "锐捷"}).json()["count"] >= 30
    p_h3c = client.get("/api/rulepack/specs/S6800-54HF/port-profile").json()
    assert p_h3c["physical_ports"] == 57  # 48×10GE + 6×100GE + Console + 2×MGMT
    p_rj = client.get("/api/rulepack/specs/RG-S9510-128OC2VS/port-profile").json()
    assert p_rj["physical_ports"] == 132  # 128×800GE + 2×25GE + Console + MGMT
    libs = client.get("/api/rulepack/libraries").json()
    assert any(l["id"] == "device_board_library" and l["count"] == 59 for l in libs["libraries"])
    forms = client.get("/api/rulepack/forms").json()
    assert len(forms["forms"]) == 4
    rules = client.get("/api/rulepack/rules").json()
    assert "port_allocation" in rules and "business_rules" in rules
    assert client.get("/api/rulepack/version").json()["version_binding"]
    assert client.get("/rules").status_code == 200


def _seed_rule_project(client, name: str = "规则接口测试") -> str:
    app = client.app
    pid = client.post("/api/projects", json={"name": name, "site": ""}).json()["id"]
    ts = "2026-12-24T00:00:00"
    with app.state.db.session() as conn:
        conn.execute(
            "INSERT INTO files(id, project_id, filename, stored_name, ext, size, sha256, kind, status, created_at, parsed_at, parse_meta) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            ("f1_" + pid, pid, "参考图纸.xlsx", "f1.xlsx", ".xlsx", 100, "x", "spreadsheet", "parsed", ts, ts, "{}"),
        )
        facts = [
            ("device", "业务交换机", {"设备名称": "业务交换机", "厂家": "新华三", "型号": "S6825-54HF", "总数量": 2,
                                    "配置要求": "48*25GE（多模）+6*100GE（单模10km），实配光模块：48*25GE（多模）,6*100GE（单模10km）"}),
            ("device", "出口交换机", {"设备名称": "出口交换机", "厂家": "新华三", "型号": "S6825-54HF", "总数量": 2,
                                    "配置要求": "14*10GE（单模10km）+4*25GE（多模）+6*100GE（单模10km），实配光模块：14*10GE（单模10km）,4*25GE（多模）,6*100GE（单模10km）"}),
            ("device", "防火墙", {"设备名称": "防火墙", "厂家": "新华三", "型号": "F5000-M", "总数量": 2,
                                 "配置要求": "8*10GE（单模10km）+8*GE 电口，实配光模块：8*10GE（单模10km）"}),
            ("device", "虚拟化服务器", {"设备名称": "虚拟化服务器", "厂家": "超聚变", "型号": "2288H V6", "总数量": 1, "配置要求": ""}),
        ]
        assign = [("业务交换机-1", "04-08"), ("业务交换机-2", "04-09"), ("出口交换机-1", "04-10"),
                  ("出口交换机-2", "04-11"), ("防火墙-1", "04-10"), ("防火墙-2", "04-11"),
                  ("虚拟化服务器-1", "04-08")]
        for i, (name, rack) in enumerate(assign):
            facts.append(("rack_device", name, {"机柜编号": rack, "设备": name, "厂家型号": "", "数量": 1}))
            facts.append(("rack_slot", name, {"rack": rack, "device": name, "start_u": 40 - i * 2, "height_u": 1}))
        for cat, name, val in facts:
            conn.execute(
                "INSERT INTO facts(project_id, file_id, category, name, value, evidence, confidence, status, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (pid, "f1_" + pid, cat, name, json.dumps(val, ensure_ascii=False), "test", 0.9, "extracted", ts),
            )
    return pid


def test_rulegen_api_dry_run_and_apply(client, tmp_path):
    pid = _seed_rule_project(client, "规则接口测试")
    dry = client.post(f"/api/projects/{pid}/rulegen", json={"dry_run": True})
    assert dry.status_code == 200, dry.text
    d = dry.json()
    assert d["dry_run"] is True
    assert d["ops_summary"]["add_port_rows"] > 100
    assert d["ops_summary"]["add_link_rows"] >= 1
    assert "checklist" in d and "ports_by_sheet" in d
    # dry_run 不落库
    cs0 = client.get(f"/api/projects/{pid}/changesets").json()
    assert cs0 == []
    # 确认生成
    ap = client.post(f"/api/projects/{pid}/rulegen", json={"dry_run": False})
    assert ap.status_code == 200, ap.text
    a = ap.json()
    assert a["changeset_id"]
    assert (a.get("validation") or {}).get("ok") is True, (a.get("validation") or {}).get("errors")
    cs = client.get(f"/api/projects/{pid}/changesets").json()
    assert len(cs) == 1 and cs[0]["status"] == "applied"
    # 端口按类型分表
    out_path = (a.get("write_report") or {}).get("output_path") or cs[0].get("output_path")
    assert out_path, a.keys()
    wb = openpyxl.load_workbook(out_path, read_only=True)
    assert "业务交换机端口表" in wb.sheetnames and "防火墙端口表" in wb.sheetnames
    wb.close()
    # 规则依据反查
    tr = client.get(f"/api/changesets/{a['changeset_id']}/rule-trace", params={"sheet": "布线表", "row": 5})
    assert tr.status_code == 200 and tr.json()["provenance"]


def test_user_override_layer(client):
    """用户特殊自然语言要求覆盖规则默认值：解析→确认落库→rulegen 覆盖→记录被覆盖规则值→删除回退。"""
    from app.services.rule_overrides import parse_overrides
    plan = _sample_plan(4)
    parsed = parse_overrides(
        "把 业务交换机-1 到 虚拟化服务器-1 的链路改为 LC-LC,2芯,黄色 2条", plan,
        template_path=TEMPLATE, use_llm=False,
    )
    assert parsed["ops"], parsed
    op = parsed["ops"][0]
    assert op["op"] == "override_link"
    assert op["match"] == {"from_device": "业务交换机-1", "to_device": "虚拟化服务器-1"}
    assert op["set"]["spec"] == "LC-LC,2芯,黄色" and op["set"]["qty"] == 2

    p2 = parse_overrides("把 业务交换机-1 到 虚拟化服务器-1 的链路删掉", plan, template_path=TEMPLATE, use_llm=False)
    assert p2["ops"] and p2["ops"][0]["op"] == "remove_link"

    def _find_pair(ops):
        ls = [l for o in ops if o.get("op") == "add_link" for l in o["links"]]
        return next(l for l in ls if {l["from_device"], l["to_device"]} == {"业务交换机-1", "虚拟化服务器-1"})

    base = rulegen(plan, template_path=TEMPLATE)
    target = _find_pair(base["ops"])
    assert target["spec"] == "LC-LC,OM3,2芯,天蓝色"
    out = rulegen(plan, template_path=TEMPLATE, overrides=parsed["ops"])
    ov = out["overrides_applied"]
    assert len(ov) == 1 and ov[0]["rule_value"]["spec"] == "LC-LC,OM3,2芯,天蓝色"
    assert ov[0]["user_value"]["spec"] == "LC-LC,2芯,黄色" and ov[0]["user_value"]["qty"] == 2
    tl = _find_pair(out["ops"])
    assert tl["spec"] == "LC-LC,2芯,黄色" and tl["qty"] == 2 and "用户覆盖" in tl["remark"]

    pid = _seed_rule_project(client, "覆盖层接口测试")
    r0 = client.post(f"/api/projects/{pid}/rulegen", json={"dry_run": True})
    assert r0.status_code == 200, r0.text
    t0 = _find_pair(r0.json()["ops"])
    assert t0["spec"] == "LC-LC,OM3,2芯,天蓝色"

    pv = client.post(f"/api/projects/{pid}/rule-overrides",
                     json={"text": "把 业务交换机-1 到 虚拟化服务器-1 的链路改为 LC-LC,2芯,黄色 2条",
                           "confirm": False, "use_llm": False})
    assert pv.status_code == 200, pv.text
    assert pv.json()["ops"] and pv.json()["saved"] is None
    assert client.get(f"/api/projects/{pid}/rule-overrides").json()["overrides"] == []

    sv = client.post(f"/api/projects/{pid}/rule-overrides",
                     json={"text": "把 业务交换机-1 到 虚拟化服务器-1 的链路改为 LC-LC,2芯,黄色 2条",
                           "confirm": True, "use_llm": False})
    assert sv.status_code == 200 and sv.json()["saved"]["id"]
    oid = sv.json()["saved"]["id"]
    lst = client.get(f"/api/projects/{pid}/rule-overrides").json()["overrides"]
    assert len(lst) == 1 and lst[0]["status"] == "active"

    r1 = client.post(f"/api/projects/{pid}/rulegen", json={"dry_run": True})
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["overrides_used"] == 1 and len(d1["overrides_applied"]) == 1
    assert d1["overrides_applied"][0]["rule_value"]["spec"] == "LC-LC,OM3,2芯,天蓝色"
    t1 = _find_pair(d1["ops"])
    assert t1["spec"] == "LC-LC,2芯,黄色" and t1["qty"] == 2

    ap = client.post(f"/api/projects/{pid}/rulegen", json={"dry_run": False})
    assert ap.status_code == 200, ap.text
    assert (ap.json().get("validation") or {}).get("ok") is True, (ap.json().get("validation") or {}).get("errors")

    dl = client.delete(f"/api/projects/{pid}/rule-overrides/{oid}")
    assert dl.status_code == 200
    r2 = client.post(f"/api/projects/{pid}/rulegen", json={"dry_run": True})
    assert r2.json()["overrides_used"] == 0
    t2 = _find_pair(r2.json()["ops"])
    assert t2["spec"] == "LC-LC,OM3,2芯,天蓝色"
