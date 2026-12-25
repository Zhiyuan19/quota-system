# -*- coding: utf-8 -*-
"""P8 测试：内容驱动的通用结构化抽取（非标准命名）+ 无标准图纸时的聚合基线。"""
import json
import sys
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
DESIGN_DIR = Path(__file__).resolve().parents[2]
MANIFEST = DESIGN_DIR / "templates" / "template_manifest_v3.yaml"
TEMPLATE = DESIGN_DIR / "templates" / "design_template_clean_v3.xlsx"
SOURCE_XLSX = DESIGN_DIR / "fixtures" / "source_20261202.xlsx"

from app.main import create_app  # noqa: E402
from app.services.generic_facts import generic_extract_facts, plan_from_all_facts  # noqa: E402
from app.services.table_extract import (  # noqa: E402
    TableData, _cable_rows, _is_serial_only, _split_port_device, _strip_serial,
    extract_generic_tables, pick_role, tables_from_spreadsheet,
)
from app.services.validator import validate_all  # noqa: E402
from app.services.workbook_writer import render_drawing  # noqa: E402


# ------------------------------------------------------------------ 单元：工具函数
def test_strip_serial_and_split_port_device():
    assert _strip_serial("L1 01-06*C36E--存储节点-6 mgmt") == "01-06*C36E--存储节点-6 mgmt"
    assert _strip_serial("2 01-01*CE5855-1 1/0/17") == "01-01*CE5855-1 1/0/17"
    assert _split_port_device("1/0/17 01-06*C36E--存储节点-6 mgmt") == (
        "1/0/17", "01-06*C36E--存储节点-6 mgmt")
    assert _split_port_device("01-06*C36E--存储节点-6 SLOT4-1") == ("", "01-06*C36E--存储节点-6 SLOT4-1")
    assert _is_serial_only("L1") and _is_serial_only("3") and not _is_serial_only("01-01")


def test_table_col_alias_priority_and_after():
    t = TableData(source="t", header=["线缆名称", "自机架编号", "自设备", "至机架编号", "至设备",
                                       "列1(自)", "列2(至)"], rows=[])
    # after 跳过前 n 列，用于重复列名
    assert t.col("设备", after=2) == 2
    assert t.col("设备", after=4) == 4
    assert t.col("设备", after=40) is None
    # 辅助列（列1(自)）不参与「自」的包含匹配：命中的是语义列「自机架编号」
    assert t.col("自") == 1
    assert t.col("自机架编号") == 1


# ------------------------------------------------------------------ 单元：非标准命名表格
def _make_nonstandard_xlsx(p: Path):
    """模拟 LLD：sheet 名与列名都不按设计图纸标准，但语义明确。"""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "1.1配置清单"
    ws.append(["设备配置清单"])
    ws.append(["产品名称", "产品型号", "产品描述", "数量", "单位", "厂家"])
    ws.append(["存储节点", "C36E", "4U 36盘位", 4, "台", "华为"])
    ws.append(["光模块", "OMXD30000", "SFP+-10G", 16, "个", "华为"])
    ws.append(["光模块", "OMXD30000", "SFP+-10G", 96, "个", "华为"])
    ws2 = wb.create_sheet("5.交换机端口表")
    ws2.append(["本端设备", "本端端口", "对端设备机架号", "对端设备", "对端端口", "光模块"])
    ws2.append(["0101-CE68-1", "40GE1/0/1", "0102", "0102-CE68-2", "40GE2/0/1", ""])
    ws2.append(["0101-CE68-1", "10GE1/0/1", "0101", "72芯ODF", "1/0/1", "SFP-10G"])
    ws3 = wb.create_sheet("2.2 IP地址划分")
    ws3.append(["网段", "用途"])
    ws3.append(["10.0.0.0/24", "管理"])
    # 隐藏 sheet 不应被抽取
    wsh = wb.create_sheet("隐藏表")
    wsh.append(["设备名称", "型号", "数量"])
    wsh.append(["秘密设备", "X1", 9])
    wsh.sheet_state = "hidden"
    wb.save(p)


def test_generic_extract_from_nonstandard_xlsx(tmp_path):
    p = tmp_path / "b5618b062a0a4bce.xlsx"
    _make_nonstandard_xlsx(p)
    tables, facts = extract_generic_tables(p, ".xlsx")
    srcs = [t.source for t in tables]
    assert any("1.1配置清单" in s for s in srcs) and any("5.交换机端口表" in s for s in srcs)
    assert not any("隐藏表" in s for s in srcs)
    cats = Counter(f.category for f in facts)
    assert cats["device_spec"] == 3
    assert cats["inband_port"] == 2
    spec = [json.loads(f.value) for f in facts if f.category == "device_spec"]
    assert any(v.get("型号") == "C36E" and int(v.get("总数量") or 0) == 4 for v in spec)
    port = [json.loads(f.value) for f in facts if f.category == "inband_port"]
    assert any(v["local_device"] == "0101-CE68-1" and v["local_port"] == "40GE1/0/1"
               and v["peer_device"] == "0102-CE68-2" for v in port)


def test_generic_extract_ignores_numbered_titles_and_reads_tables_below(tmp_path):
    """含数字的标题行（如「1.1 配置清单」）不被当作表头，真正表头在其下方仍能找到。"""
    import openpyxl
    p = tmp_path / "titled.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["1.1 配置清单"])
    ws.append(["说明：本清单为扩容配置", "", "", ""])
    ws.append(["产品名称", "产品型号", "产品描述", "数量"])
    ws.append(["存储节点", "C36E", "4U 36盘位", 2])
    ws.append(["光模块", "OMXD30000", "SFP+-10G", 8])
    wb.save(p)
    tables, facts = extract_generic_tables(p, ".xlsx")
    assert tables and tables[0].header[:4] == ["产品名称", "产品型号", "产品描述", "数量"]
    specs = [json.loads(f.value) for f in facts if f.category == "device_spec"]
    assert len(specs) == 2 and any(v.get("型号") == "C36E" for v in specs)


def test_generic_extract_from_pdf_real_upload_if_available():
    """真实 PDF 设计图（本机 uploads 目录存在时）：非 mapping 文本也能抽出 rack_device/cable/port。"""
    up = Path("C:/Users/linzy/AppData/Local/design-agent-data/uploads/501e8482808a4fd7")
    pdf = up / "3f45647c4f014942.pdf"
    if not pdf.exists():
        pytest.skip("真实 PDF 样本不在本机")
    cats = Counter(f.category for f in generic_extract_facts(pdf, ".pdf")[1])
    assert cats["rack_device"] >= 14
    assert cats["cable"] >= 42
    assert cats["inband_port"] >= 48


def test_generic_extract_from_pdf_text_grid(tmp_path):
    """无框线 PDF：按表头文字区间做文本网格还原，抽取端口事实。"""
    pymupdf = pytest.importorskip("pymupdf")
    p = tmp_path / "3f45647c4f014942.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    headers = ["本端设备", "本端设备端口", "对端设备机架号", "对端设备", "对端设备端口", "光模块"]
    xs = [40, 180, 330, 440, 560, 690]
    y = 70
    for x, h in zip(xs, headers):
        page.insert_text((x, y), h, fontname="china-s", fontsize=10)
    rows = [
        ["0101-CE68-1", "40GE1/0/1", "0102", "0102-CE68-2", "40GE2/0/1", ""],
        ["0101-CE68-1", "10GE1/0/1", "0101", "72芯ODF", "1/0/1", "SFP-10G"],
    ]
    for i, r in enumerate(rows, 1):
        for x, v in zip(xs, r):
            if v:
                page.insert_text((x, y + i * 22), v, fontname="china-s", fontsize=9)
    doc.save(str(p))
    doc.close()
    tables, facts = extract_generic_tables(p, ".pdf")
    assert tables and facts
    ports = [json.loads(f.value) for f in facts if f.category == "inband_port"]
    assert len(ports) == 2
    assert ports[0]["local_device"] == "0101-CE68-1" and ports[0]["local_port"] == "40GE1/0/1"
    assert ports[0]["peer_rack"] == "0102" and ports[0]["peer_device"] == "0102-CE68-2"
    assert ports[1]["peer_device"] == "72芯ODF" and ports[1]["module"] == "SFP-10G"


def test_standard_drawing_cable_rows_columns():
    """标准图纸布线表（两行合并表头 + 自/至 机架/设备 四列 + 辅助列）通用抽取不串列。"""
    tables = tables_from_spreadsheet(SOURCE_XLSX)
    cab = [t for t in tables if "布线表" in t.source][0]
    assert pick_role(cab) == "cable"
    rows = _cable_rows(cab)
    assert len(rows) == 24
    v = rows[0]["vals"]
    assert v["线缆名称"] == "管理网线"
    assert v["自机架"] and v["至机架"]
    assert v["自设备"] == "千兆接入层交换机-1（管理）"
    assert v["至设备"].startswith("分布式存储节点服务器")
    assert all(r["vals"]["自机架"] for r in rows)
    assert all(r["vals"]["至设备"] for r in rows)


# ------------------------------------------------------------------ 聚合基线计划
def test_plan_from_all_facts_merges_qty_and_dedups_rack_device():
    """聚合基线：物料型 device_spec 不算设备、机柜本体不算设备、端口去重、无 U 位时推算机位。"""
    facts = [
        {"category": "device_spec", "name": "OMXD30000", "value": json.dumps(
            {"设备名称": "OMXD30000", "型号": "OMXD30000", "总数量": 16,
             "配置要求": "光模块-SFP+-10G-多模模块"}, ensure_ascii=False)},
        {"category": "device_spec", "name": "OMXD30000", "value": json.dumps(
            {"设备名称": "OMXD30000", "型号": "OMXD30000", "总数量": 96,
             "配置要求": "光模块-SFP+-10G-多模模块"}, ensure_ascii=False)},
        {"category": "device_spec", "name": "存储节点 C36E", "value": json.dumps(
            {"设备名称": "存储节点", "型号": "C36E", "总数量": 2, "配置要求": "4U 36盘位"}, ensure_ascii=False)},
        {"category": "rack_device", "name": "01-01 综合机柜", "value": json.dumps(
            {"机柜编号": "01-01", "设备": "综合机柜", "厂家型号": "", "数量": 1}, ensure_ascii=False)},
        {"category": "rack_device", "name": "01-01 综合机柜", "value": json.dumps(
            {"机柜编号": "01-01", "设备": "综合机柜", "厂家型号": "2000×600×1200", "数量": 1,
             "单位": "架"}, ensure_ascii=False)},
        {"category": "rack_device", "name": "01-01 业务交换机-1", "value": json.dumps(
            {"机柜编号": "01-01", "设备": "业务交换机-1", "厂家型号": "CE6855-48S6Q-HI",
             "数量": 1, "单位": "台"}, ensure_ascii=False)},
        {"category": "inband_port", "name": "p1", "value": json.dumps(
            {"local_device": "A", "local_port": "interface GE1/0/1", "peer_device": "B"}, ensure_ascii=False)},
        {"category": "inband_port", "name": "p2", "value": json.dumps(
            {"local_device": "A", "local_port": "interface GE1/0/1", "peer_device": "C"}, ensure_ascii=False)},
    ]
    plan = plan_from_all_facts(facts, "聚合测试", ["a.xlsx"])
    names = [d.name for d in plan.devices]
    assert "OMXD30000" not in names          # 光模块是组件，不是设备
    assert "综合机柜" not in names           # 机柜本体不是设备
    assert "业务交换机-1" in names and "存储节点" in names
    assert len(plan.devices) == 2
    assert len(plan.rack_devices) == 1 and plan.rack_devices[0].device == "业务交换机-1"
    assert len(plan.rack_slots) == 1         # 无 U 位事实 → 按设备顺序推算机位
    assert len(plan.ports) == 1
    assert plan.source_refs == ["a.xlsx"]


def test_fold_rack_components_drops_cabinet_and_folds_materials():
    """设备安装表：综合机柜不进机柜设备，服务器下的硬盘/内存子行折进备注。"""
    from app.services.table_extract import TableData, _rack_device_rows
    t = TableData(
        source="page:2/grid:3", title="本期工程设备安装表",
        header=["机列号", "设备名称", "规格", "单位", "数量", "备注"],
        rows=[
            ["01-06", "综合机柜", "2000×600×1200", "架", "", ""],
            ["01-06", "业务交换机-3", "CE6855-48S6Q-HI", "台", "1", ""],
            ["01-06", "存储型机架服务器-6", "C36E", "台", "1", ""],
            ["01-06", "存储型机架服务器-6", "960GB SSD硬盘", "块", "2", "占用1、2槽"],
            ["01-06", "存储型机架服务器-6", "8T企业级硬盘", "块", "27", "占用3-29槽"],
        ],
    )
    rows = _rack_device_rows(t)
    assert [r["vals"]["设备"] for r in rows] == ["业务交换机-3", "存储型机架服务器-6"]
    srv = rows[1]["vals"]
    assert srv["厂家型号"] == "C36E" and srv["数量"] == 1 and srv["单位"] == "台"
    assert "960GB SSD硬盘2块" in srv["备注"] and "8T企业级硬盘27块" in srv["备注"]


def test_bom_hierarchy_splits_whole_devices_components_and_licenses(monkeypatch):
    """配置清单 BOM 层级：整机进设备、组件折进配置要求、License/安装材料分流（规则层，不调 LLM）。"""
    monkeypatch.setenv("DESIGN_AGENT_LLM_PARSE", "0")
    from app.services.table_extract import TableData, _bom_rows
    t = TableData(
        source="sheet:1.1配置清单", title="配置清单",
        header=["", "", "序号", "BOM编码", "产品型号", "产品描述", "生产周期", "现有数量", "新增数量", "合计数量"],
        rows=[
            ["", "", "1", "", "存储", "", "", "", "", ""],
            ["", "", "1.1", "01800032", "分布式存储9000S(V300R006)", "", "", "", "", ""],
            ["", "", "1.1.1", "", "OceanStor 9000S", "", "", "", "", ""],
            ["", "", "", "", "C36E 节点", "", "", "", "", ""],
            ["", "", "", "02351XLH", "9000V5-C36E-D", "C36E(AC/240VDC, 4U 36盘位, 含滑轨)", "365", "0", "4", "4"],
            ["", "", "", "", "硬盘", "", "", "", "", ""],
            ["", "", "", "02351SRM", "SATA-8T3T-A22", "8TB 7.2K RPM SATA硬盘单元(3.5\")", "365", "0", "108", "108"],
            ["", "", "", "", "可扩展接口卡", "", "", "", "", ""],
            ["", "", "", "03023VUA", "10GEPCIE301", "10Gb/s双口卡 SFP28 PCIE 3.0 X8", "6", "0", "8", "8"],
            ["", "", "1.2", "01800032", "分布式存储软件(V300R006)", "", "", "", "", ""],
            ["", "", "1.2.1", "", "软件", "", "", "", "", ""],
            ["", "", "", "88033HLU", "9000LIC-DFS", "OceanStor DFS 基本软件包", "N/A", "0", "4", "4"],
            ["", "", "1.3", "01800032", "万兆交换机(存储交换机)(V300R006)", "", "", "", "", ""],
            ["", "", "1.3.1", "", "交换机及其组件", "", "", "", "", ""],
            ["", "", "", "02350RTC", "CE6855-HI-B-B0A", "CE6855-48S6Q-HI交换机(48*万兆SFP+)", "42", "0", "2", "2"],
            ["", "", "", "02318169", "OMXD30000", "光模块-SFP+-10G-多模模块(850nm,0.3km,LC)", "3", "0", "96", "96"],
            ["", "", "1.3.2", "", "安装材料", "", "", "", "", ""],
            ["", "", "", "14130347", "N0DLCPC00", "光跳线-DLC/PC-DLC/PC-多模-10m", "6", "0", "40", "40"],
        ],
    )
    items = _bom_rows(t)
    by_kind = {}
    for it in items:
        by_kind.setdefault(it["vals"]["_kind"], []).append(it["vals"])
    devices = {v["型号"]: v for v in by_kind["device"]}
    assert set(devices) == {"9000V5-C36E-D", "CE6855-HI-B-B0A"}
    c36e = devices["9000V5-C36E-D"]
    assert c36e["总数量"] == 4 and c36e["高度U"] == "4"
    assert "8TB 7.2K RPM SATA硬盘单元×27" in c36e["配置要求"]
    assert "10Gb/s双口卡 SFP28 PCIE 3.0 X8×2" in c36e["配置要求"]
    ce = devices["CE6855-HI-B-B0A"]
    assert ce["总数量"] == 2 and "光模块-SFP+-10G-多模模块×48" in ce["配置要求"]
    assert [v["规格"] for v in by_kind["material"]] == ["光跳线-DLC/PC-DLC/PC-多模-10m（N0DLCPC00）"]
    assert by_kind["license"][0]["名称"] == "9000LIC-DFS"


def test_pdf_grid_cell_rows_fills_merged_cells():
    """矢量线网格：某列内部缺横线即判定纵向合并，文本向下填充到合并区每一行。"""
    from app.services.table_extract import _grid_cell_rows
    xs = [0.0, 30.0, 120.0]
    ys = [0.0, 20.0, 40.0, 60.0]
    # 外框 + 内部两条横线只覆盖设备名称列（x>=30）：机列号列无内部横线 → 3 行合并为一格
    hh = [(0.0, 120.0, 0.0), (30.0, 120.0, 20.0), (30.0, 120.0, 40.0), (0.0, 120.0, 60.0)]
    words = [
        (2, 5, 20, 15, "01-06"),       # 机列号：纵向合并覆盖 3 行，文本落在首行也要填满 3 行
        (40, 0, 100, 18, "交换机-1"),
        (40, 22, 100, 38, "服务器-6"),
        (35, 42, 110, 58, "960GB硬盘"),
    ]
    rows = _grid_cell_rows(xs, ys, hh, words)
    assert rows[0] == ["01-06", "交换机-1"]
    assert rows[1] == ["01-06", "服务器-6"]
    assert rows[2] == ["01-06", "960GB硬盘"]


def test_pdf_grid_header_merges_two_row_header():
    from app.services.table_extract import _split_grid_header
    rows = [
        ["本期工程设备安装表", "", ""],
        ["机列号", "设备名称", "规格"],
        ["01-01", "业务交换机-1", "CE6855-48S6Q-HI"],
    ]
    title, header, body = _split_grid_header(rows)
    assert title == "本期工程设备安装表"
    assert header == ["机列号", "设备名称", "规格"]
    assert body == [["01-01", "业务交换机-1", "CE6855-48S6Q-HI"]]



# ------------------------------------------------------------------ API：无标准图纸端到端
@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=tmp_path / "data", manifest_path=MANIFEST)
    return TestClient(app)


def _make_full_nonstandard_xlsx(p: Path):
    """非标准命名 xlsx：设备配置、机柜安装、端口表三张语义表（无 drawing_mode）。"""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "1.1配置清单"
    ws.append(["设备配置清单"])
    ws.append(["产品名称", "产品型号", "产品描述", "数量", "单位", "厂家"])
    ws.append(["存储节点", "C36E", "4U 36盘位", 2, "台", "华为"])
    ws.append(["光模块", "OMXD30000", "SFP+-10G", 16, "个", "华为"])
    ws2 = wb.create_sheet("2.1机柜安装表")
    ws2.append(["机柜编号", "设备", "厂家型号", "数量", "单位", "单台高度", "备注"])
    ws2.append(["01-01", "业务交换机-1", "CE6855-48S6Q-HI", 1, "台", 1, ""])
    ws2.append(["01-01", "存储节点", "C36E", 1, "台", 4, ""])
    ws3 = wb.create_sheet("5.交换机端口表")
    ws3.append(["本端设备", "本端端口", "对端设备机架号", "对端设备", "对端端口", "光模块"])
    ws3.append(["01-01-CE68-1", "40GE1/0/1", "01-02", "01-02-CE68-2", "40GE2/0/1", ""])
    ws3.append(["01-01-CE68-1", "10GE1/0/1", "01-01", "72芯ODF", "1/0/1", "SFP-10G"])
    wb.save(p)


def test_nonstandard_project_builds_aggregate_baseline_and_fills_template(client, tmp_path):
    p = tmp_path / "b5618b062a0a4bce.xlsx"
    _make_full_nonstandard_xlsx(p)
    pid = client.post("/api/projects", json={"name": "非标文件项目", "site": "广州"}).json()["id"]
    up = client.post(f"/api/projects/{pid}/files",
                     files=[("files", (p.name, p.read_bytes(),
                                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))])
    assert up.status_code == 200, up.text
    fid = up.json()[0]["id"]
    pr = client.post(f"/api/files/{fid}/parse")
    assert pr.status_code == 200 and pr.json()["status"] == "parsed", pr.text
    meta = pr.json()["meta"]
    # 非标准命名的文件也走通用结构化抽取
    assert meta.get("drawing_mode") is False
    assert meta.get("generic_table_count", 0) >= 2
    assert meta.get("generic_fact_count", 0) >= 4

    ctx = client.get(f"/api/projects/{pid}/assistant/context").json()
    assert ctx["baseline_mode"] == "aggregate"
    assert ctx["baseline_file"] is None
    assert ctx["baseline_sources"] == [p.name]
    fm = ctx["fact_model"]
    assert fm["counts"]["devices"] == 2
    assert fm["counts"]["rack_devices"] == 2
    assert fm["counts"]["ports"] == 2
    assert set(fm["racks"]) == {"01-01", "01-02"}
    assert "聚合" in (ctx.get("context") or "")

    cs = client.post(f"/api/projects/{pid}/changesets",
                     json={"name": "聚合基线生成", "ops": [], "include_baseline": True})
    assert cs.status_code == 200, cs.text
    csj = cs.json()
    assert csj["baseline_mode"] == "aggregate"
    assert csj["baseline_file_id"] is None
    assert csj["plan_summary"]["device_summaries"] == 2
    assert csj["plan_summary"]["rack_devices"] == 2
    assert csj["plan_summary"]["ports"] == 2
    ap = client.post(f"/api/changesets/{csj['id']}/apply")
    assert ap.status_code == 200, ap.text
    apj = ap.json()
    wr = apj["write_report"]
    sheets = wr["sheets"]
    assert sheets["设备规格"]["rows"] == 2
    assert sheets["设备清单"]["rows"] >= 3
    assert sheets["功耗表"]["rows"] == 2
    assert sum(v["rows"] for v in sheets["端口表"].values()) == 2
    assert sheets["机柜正视图"]["racks"] == 2
    val = apj.get("validation") or {}
    assert val.get("ok") is True, val.get("errors")
    out = Path(wr["output_path"])
    assert out.exists()


def test_aggregate_render_and_validate_no_error(tmp_path):
    """聚合基线直接渲染模板 + validate_all：0 error。"""
    p = tmp_path / "nonstd.xlsx"
    _make_full_nonstandard_xlsx(p)
    _, facts = generic_extract_facts(p, ".xlsx")
    plan = plan_from_all_facts([{"category": f.category, "name": f.name, "value": f.value,
                                 "evidence": f.evidence} for f in facts], "非标渲染", [p.name])
    out = tmp_path / "out.xlsx"
    wr = render_drawing(TEMPLATE, plan, out, project_name="非标渲染", source_files=[p.name])
    val = validate_all(plan, out, wr)
    assert val["ok"] is True, val.get("errors")
    assert val["summary"]["errors"] == 0
    assert sum(v["rows"] for v in wr["sheets"]["端口表"].values()) == 2


# ------------------------------------------------------------------ 阴性用例：非结构化表格不误抽
def test_survey_and_room_list_tables_produce_no_facts(tmp_path):
    """工勘汇总（CPU/磁盘/内存/网口指标列）与机房地址清单（机架位置+服务器类型）不是耗材/设备/机位表。"""
    import openpyxl
    p = tmp_path / "survey.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "机房地址"
    ws.append(["局点", "地市", "机房地址", "机房位置", "原有设备机架位置", "服务器类型", "裸容量（T）", "交换机"])
    ws.append(["省视频云局点", "省公司", "广州市白云区机场路2788号", "东城IDC3楼", "18-22机架",
               "5288V3*11", "3168", "CE5855-48T4S2Q-EI*2"])
    ws2 = wb.create_sheet("工勘汇总")
    ws2.append(["CPU型号", "CPU颗数", "磁盘类型", "磁盘型号", "磁盘大小/数量", "磁盘寿命",
                "HDD盘类型", "HDD单盘容量TB", "HDD数量", "内存类型", "内存总量GB",
                "型号,千兆网口*数量", "RAID卡型号", "数量"])
    ws2.append(["E5-2620 V4", "2", "sas", "/", "960,2", "已过保", "SATA", "8", "36", "DDR4", "128",
                "板载，2", "LSI3008", "9602"])
    wb.save(p)
    tables, facts = extract_generic_tables(p, ".xlsx")
    assert len(tables) == 2
    assert facts == [], [f.category for f in facts]


def test_summary_table_with_rack_and_place_is_not_rack_device(tmp_path):
    """方案汇总表（硬件设备/所需机柜/计划部署机房，无数量列）不应被当成机柜设备表。"""
    import openpyxl
    p = tmp_path / "summary.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["业务类型", "所属地市", "硬件设备", "新增功耗（KW）", "所需空间(U)",
               "所需机柜（3.2KW机柜(47U)）", "计划部署机房"])
    ws.append(["慧眼存量", "东莞", "8台接入交换机，25台XC通用服务器", "21.8", "116", "7", "大朗IDC楼四楼"])
    wb.save(p)
    tables, facts = extract_generic_tables(p, ".xlsx")
    assert facts == [], [f.category for f in facts]
    assert pick_role(tables[0]) is None


def test_plan_from_all_facts_filters_legacy_material_specs_generically():
    """旧口径 device_spec 里混入的物料/许可（无项目专属型号清单）按描述主体+单位通用过滤。"""
    facts = [
        {"category": "device_spec", "name": "SATA-8T3T-A22", "value": json.dumps(
            {"设备名称": "SATA-8T3T-A22", "型号": "SATA-8T3T-A22", "总数量": 108,
             "配置要求": "8TB 7.2K RPM SATA硬盘单元(3.5\")"}, ensure_ascii=False)},
        {"category": "device_spec", "name": "OMXD30000", "value": json.dumps(
            {"设备名称": "OMXD30000", "型号": "OMXD30000", "总数量": 16,
             "配置要求": "光模块-SFP+-10G-多模模块(850nm,0.3km,LC)"}, ensure_ascii=False)},
        {"category": "device_spec", "name": "9000LIC-DFS", "value": json.dumps(
            {"设备名称": "9000LIC-DFS", "型号": "9000LIC-DFS", "总数量": 4,
             "配置要求": "OceanStor DFS 基本软件包"}, ensure_ascii=False)},
        {"category": "device_spec", "name": "存储节点", "value": json.dumps(
            {"设备名称": "存储节点", "型号": "XXX-C36E-D", "总数量": 4,
             "配置要求": "C36E(AC/240VDC, 4U 36盘位, 32G内存, 双CPU, 含滑轨)；单台配置：8TB SATA硬盘单元×27、光模块×4"},
            ensure_ascii=False)},
        {"category": "device_spec", "name": "万兆交换机", "value": json.dumps(
            {"设备名称": "万兆交换机", "型号": "SW-48X", "总数量": 2,
             "配置要求": "48口万兆交换机(含电源)；单台配置：光模块×48"}, ensure_ascii=False)},
    ]
    plan = plan_from_all_facts(facts, "泛化测试", ["a.xlsx"])
    names = [d.name for d in plan.devices]
    assert names == ["存储节点", "万兆交换机"]
    assert all(d.category == "服务器" for d in plan.devices[:1])
    # 括号里的「内存」、以及「；单台配置：…硬盘/光模块」的组件汇总都不把整机误判成物料
    assert plan.devices[0].category == "服务器"


def test_bom_hierarchy_without_bom_code_column(monkeypatch):
    """层级式清单没有 BOM 编码列时同样能按 序号/分组/叶子 还原整机与组件。"""
    monkeypatch.setenv("DESIGN_AGENT_LLM_PARSE", "0")
    from app.services.table_extract import TableData, _bom_rows
    t = TableData(
        source="sheet:清单", title="设备清单",
        header=["序号", "产品型号", "产品描述", "数量", "单位"],
        rows=[
            ["1", "服务器", "", "", ""],
            ["1.1", "存储节点", "", "", ""],
            ["", "NODE-X1", "4U 机架服务器(含滑轨)", "2", "台"],
            ["", "硬盘", "", "", ""],
            ["", "HDD-8T", "8TB SATA硬盘单元", "16", "块"],
            ["2", "交换机", "", "", ""],
            ["", "SW-48X", "48口万兆交换机", "4", "台"],
        ],
    )
    items = _bom_rows(t)
    devs = {it["vals"]["型号"]: it["vals"] for it in items if it["vals"]["_kind"] == "device"}
    assert set(devs) == {"NODE-X1", "SW-48X"}
    assert devs["NODE-X1"]["总数量"] == 2
    assert "8TB SATA硬盘单元×8" in devs["NODE-X1"]["配置要求"]


def test_cable_normalization_matches_material_catalog():
    """布线表线缆名称/规格/长度必须落到耗材表目录（多模光纤/单模光纤/管理网线 + 目录规格 + 5 的倍数）。"""
    from app.services.generic_facts import _norm_cable_catalog
    r = _norm_cable_catalog({"线缆名称": "尾纤", "规格": "2*10", "备注": "多模,LC-LC", "距离m": 10.0})
    assert r == {"type": "多模光纤", "spec": "LC-LC,OM4,2芯,天蓝色", "length": 10}
    r = _norm_cable_catalog({"线缆名称": "尾纤", "规格": "2*3", "备注": "多模,LC-LC", "距离m": 3.0})
    assert r["length"] == 5          # 3m 向上取整到目录的 5m 档
    r = _norm_cable_catalog({"线缆名称": "超五类线", "规格": "10", "备注": "", "距离m": 10.0})
    assert r == {"type": "管理网线", "spec": "六类网线，灰色", "length": 10}
    assert _norm_cable_catalog({"线缆名称": "地线", "规格": "ZRVV 1KV- 1×4mm2", "备注": "黄绿双色", "距离m": 3.0}) is None


def test_plan_normalizes_links_and_moves_non_catalog_cables_to_materials():
    """布线表设备名对齐引用表、线缆名称/规格对齐耗材表；目录外的地线转耗材不留在布线表。"""
    facts = [
        {"category": "rack_device", "name": "01-01 业务交换机-1", "value": json.dumps(
            {"机柜编号": "01-01", "设备": "业务交换机-1", "厂家型号": "CE6855-48S6Q-HI", "数量": 1, "单位": "台"}, ensure_ascii=False)},
        {"category": "rack_device", "name": "01-06 存储型机架服务器-6", "value": json.dumps(
            {"机柜编号": "01-06", "设备": "存储型机架服务器-6", "厂家型号": "C36E", "数量": 1, "单位": "台"}, ensure_ascii=False)},
        {"category": "rack_device", "name": "01-01 存储节点-1", "value": json.dumps(
            {"机柜编号": "01-01", "设备": "存储节点-1", "厂家型号": "C36E", "数量": 1, "单位": "台", "来源": "设备面板图"}, ensure_ascii=False)},
        {"category": "cable", "name": "尾纤 2*10", "value": json.dumps(
            {"线缆名称": "尾纤", "规格": "2*10", "数量": 2, "距离m": 10.0,
             "自机架": "01-01", "自设备": "CE6855-1 1/0/24", "至机架": "01-06", "至设备": "C36E--存储节点-6 SLOT4-1",
             "备注": "多模,LC-LC"}, ensure_ascii=False)},
        {"category": "cable", "name": "地线", "value": json.dumps(
            {"线缆名称": "地线", "规格": "本期工程地线布缆表 ZRVV 1KV- 1×4mm2", "数量": 1, "距离m": 3.0,
             "自机架": "01-06", "自设备": "CE6855-3", "至机架": "01-06", "至设备": "机柜地线排", "备注": "黄绿双色"}, ensure_ascii=False)},
    ]
    plan = plan_from_all_facts(facts, "线缆归一路由", ["a.pdf"])
    assert len(plan.links) == 1
    lk = plan.links[0]
    assert lk.name == "多模光纤" and lk.spec == "LC-LC,OM4,2芯,天蓝色" and lk.length_m == 10
    assert lk.from_device == "业务交换机-1" and lk.to_device == "存储型机架服务器-6"
    names = {rd.device for rd in plan.rack_devices}
    assert {lk.from_device, lk.to_device} <= names     # 必须能在引用表里找到
    assert any(m.category == "地线" and m.qty == 1 for m in plan.materials)


def test_rack_elevation_extracts_real_u_positions(tmp_path):
    """机柜立面页：按标尺格线换算 U 位，识别「型号（名称）」、并排窄设备与「型号/名称」双行标签。"""
    import pymupdf
    from app.services.rack_elevation import extract_rack_elevation_facts
    pdf_path = tmp_path / "elev.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=600)
    page.insert_text((30, 40), "机架编号:05-01", fontsize=9, fontname="china-s")
    fx0, fx1, fy0, fy1 = 30, 180, 50, 470
    page.draw_rect(pymupdf.Rect(fx0, fy0, fx1, fy1), color=(0, 0, 0), width=0.8)
    step = 9.0
    n = 40
    bx = fx1 - 12  # 右侧 U 位标尺
    for i in range(n + 1):
        y = fy0 + 10 + i * step
        page.draw_line((bx, y), (fx1, y), color=(0, 0, 0), width=0.5)
    # 设备 1：1U，型号（名称）
    y1 = fy0 + 10 + 5 * step
    page.draw_rect(pymupdf.Rect(fx0 + 12, y1, fx1 - 14, y1 + step), color=(0, 0, 0), width=0.8)
    page.insert_text((fx0 + 22, y1 + 6.5), "SW-X1（核心交换机-1）", fontsize=6, fontname="china-s")
    # 设备 2：2U，两行标签（型号 + 名称）
    y2 = fy0 + 10 + 9 * step
    page.draw_rect(pymupdf.Rect(fx0 + 12, y2, fx1 - 14, y2 + 2 * step), color=(0, 0, 0), width=0.8)
    page.insert_text((fx0 + 22, y2 + 6), "R660", fontsize=6, fontname="china-s")
    page.insert_text((fx0 + 22, y2 + 14), "数据库服务器", fontsize=6, fontname="china-s")
    doc.save(pdf_path)
    doc.close()
    fs = extract_rack_elevation_facts(pdf_path)
    devs = [json.loads(f.value) for f in fs if f.category == "rack_device"]
    slots = [json.loads(f.value) for f in fs if f.category == "rack_slot"]
    by_name = {d["设备"]: d for d in devs}
    assert by_name["核心交换机-1"]["厂家型号"] == "SW-X1"
    assert by_name["核心交换机-1"]["顶U"] == n - 5 and by_name["核心交换机-1"]["单台高度"] == 1
    assert by_name["数据库服务器"]["厂家型号"] == "R660"
    assert by_name["数据库服务器"]["顶U"] == n - 9 and by_name["数据库服务器"]["单台高度"] == 2
    assert {s["device"] for s in slots} == {"核心交换机-1", "数据库服务器"}


def test_rack_elevation_generalizes_layout_variants(tmp_path):
    """立面解析泛化：左侧 U 标尺、拆分表头「机柜编号:」「07-02」、斜杠标签「型号/名称」也能识别。"""
    import pymupdf
    from app.services.rack_elevation import extract_rack_elevation_facts
    pdf_path = tmp_path / "elev_variant.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=560)
    page.insert_text((28, 40), "机柜编号:", fontsize=9, fontname="china-s")
    page.insert_text((78, 40), "07-02", fontsize=9, fontname="china-s")
    fx0, fx1, fy0, fy1 = 28, 178, 50, 450
    page.draw_rect(pymupdf.Rect(fx0, fy0, fx1, fy1), color=(0, 0, 0), width=0.8)
    step, n = 9.0, 40
    for i in range(n + 1):  # 标尺在机柜左侧
        y = fy0 + 10 + i * step
        page.draw_line((fx0 + 4, y), (fx0 + 12, y), color=(0, 0, 0), width=0.5)
    y1 = fy0 + 10 + 5 * step
    page.draw_rect(pymupdf.Rect(fx0 + 20, y1, fx1 - 8, y1 + step), color=(0, 0, 0), width=0.8)
    page.insert_text((fx0 + 30, y1 + 6.5), "SW-9/核心交换机-9", fontsize=6, fontname="china-s")
    doc.save(pdf_path)
    doc.close()
    fs = extract_rack_elevation_facts(pdf_path)
    devs = [json.loads(f.value) for f in fs if f.category == "rack_device"]
    assert len(devs) == 1
    d = devs[0]
    assert d["机柜编号"] == "07-02"
    assert d["设备"] == "核心交换机-9" and d["厂家型号"] == "SW-9"
    assert d["顶U"] == n - 5 and d["单台高度"] == 1
