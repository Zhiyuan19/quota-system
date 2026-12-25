# -*- coding: utf-8 -*-
"""P1 后端测试：解析器 + 图纸抽取 + API 全流程。"""
import io
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DESIGN_DIR = Path(__file__).resolve().parents[2]
FIXTURES = DESIGN_DIR / "fixtures"
MANIFEST = DESIGN_DIR / "templates" / "template_manifest.yaml"

from app.main import create_app  # noqa: E402
from app.services.drawing_extract import extract_drawing_facts, looks_like_design_drawing  # noqa: E402
from app.services.facts import extract_facts  # noqa: E402
from app.services.parsers import parse_file  # noqa: E402


# ------------------------------------------------------------------ 解析器
def test_parse_xlsx_survey():
    doc = parse_file(FIXTURES / "inputs" / "机房查勘表_惠州_20261118.xlsx", ".xlsx")
    assert doc.kind == "spreadsheet"
    assert doc.meta["sheet_count"] >= 1
    assert any(b.block_type == "sheet_header" for b in doc.blocks)
    assert any(b.block_type == "sheet_row" for b in doc.blocks)
    facts = extract_facts(doc, "机房查勘表_惠州_20261118.xlsx")
    cats = {f.category for f in facts}
    assert "project" in cats and "site" in cats


def test_parse_xlsx_skips_hidden_sheet_and_rows(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "可见表"
    ws.append(["设备名称", "数量", "型号"])
    ws.append(["交换机A", 2, "SW-1"])
    ws.append(["隐藏行设备", 9, "SW-H"])
    ws.row_dimensions[3].hidden = True
    ws_hidden = wb.create_sheet("隐藏表")
    ws_hidden["A1"] = "江南某机房秘密"
    ws_hidden.sheet_state = "hidden"
    p = tmp_path / "visible.xlsx"
    wb.save(p)
    doc = parse_file(p, ".xlsx")
    assert "隐藏表" in doc.meta["skipped_hidden_sheets"]
    all_text = "\n".join(b.text for b in doc.blocks)
    assert "交换机A" in all_text and "SW-1" in all_text
    assert "隐藏行设备" not in all_text and "江南某机房秘密" not in all_text
    facts = extract_facts(doc, "visible.xlsx")
    assert any(f.category == "survey_item" for f in facts)


def test_parse_pptx_real_sample():
    doc = parse_file(FIXTURES / "inputs" / "四期方案_20261012.pptx", ".pptx")
    assert doc.kind == "presentation"
    assert doc.meta["slide_count"] == 47
    assert len(doc.blocks) > 100
    assert any("天翼视联存储第四期扩容" in b.text for b in doc.blocks if b.block_type == "slide")
    facts = extract_facts(doc, "四期方案_20261012.pptx")
    assert any(f.category == "requirement" for f in facts)


def test_parse_docx_and_pdf(tmp_path):
    from docx import Document
    d = Document()
    d.add_paragraph("本项目新增 8 台存储服务器，接入 5-2 机柜。")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "设备"
    t.cell(0, 1).text = "数量"
    t.cell(1, 0).text = "存储服务器"
    t.cell(1, 1).text = "8"
    docx_path = tmp_path / "任务书.docx"
    d.save(docx_path)
    doc = parse_file(docx_path, ".docx")
    assert doc.kind == "document"
    assert any("新增 8 台存储服务器" in b.text for b in doc.blocks)
    assert any(b.block_type == "table_row" for b in doc.blocks)
    assert any(f.category == "requirement" for f in extract_facts(doc, "任务书.docx"))

    import pymupdf
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Huizhou storage expansion: add 4 servers, 10GE uplink.")
    pdf_path = tmp_path / "req.pdf"
    pdf.save(pdf_path)
    pdf.close()
    pdoc = parse_file(pdf_path, ".pdf")
    assert pdoc.kind == "pdf"
    assert pdoc.meta["page_count"] == 1
    assert "storage expansion" in pdoc.blocks[0].text


# ------------------------------------------------------------------ 参考图纸结构化抽取
def test_design_drawing_extract():
    src = FIXTURES / "source_20261202.xlsx"
    assert looks_like_design_drawing(src, MANIFEST)
    facts = extract_drawing_facts(src, MANIFEST)
    by_cat = {}
    for f in facts:
        by_cat.setdefault(f.category, []).append(f)
    assert len(by_cat.get("device_spec", [])) == 4
    assert len(by_cat.get("device", [])) == 4
    assert len(by_cat.get("rack_device", [])) == 26
    assert len(by_cat.get("device_index", [])) == 26
    assert len(by_cat.get("rack_slot", [])) == 26
    assert len(by_cat.get("inband_port", [])) >= 40
    assert len(by_cat.get("cable", [])) >= 20
    assert len(by_cat.get("material", [])) >= 1
    slot = by_cat["rack_slot"][0]
    assert slot.evidence.startswith("sheet:机柜正视图!")
    assert '"rack"' in slot.value and '"height_u"' in slot.value
    # 合并区跨 U 高度（V3流媒体服务器 2U / 存储节点服务器 4U）
    heights = {2: 0, 4: 0}
    for f in by_cat["rack_slot"]:
        import json
        v = json.loads(f.value)
        if v["height_u"] in heights:
            heights[v["height_u"]] += 1
    assert heights[2] >= 1, heights
    assert heights[4] >= 8, heights


# ------------------------------------------------------------------ API 全流程
@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=tmp_path / "data", manifest_path=MANIFEST)
    return TestClient(app)


def test_health_and_index(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    r = client.get("/")
    assert r.status_code == 200 and "输入文件中心" in r.text


def test_project_file_flow(client):
    from openpyxl import Workbook
    p = client.post("/api/projects", json={"name": "惠州四期扩容", "site": "惠州"}).json()
    pid = p["id"]
    assert client.get("/api/projects").json()[0]["id"] == pid

    wb = Workbook()
    ws = wb.active
    ws.title = "查勘"
    ws.append(["机房名称", "设备", "数量"])
    ws.append(["江南五楼IDC机房", "存储服务器", 8])
    bio = io.BytesIO()
    wb.save(bio)
    files = [
        ("files", ("查勘表.xlsx", bio.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
        ("files", ("旧网络图.png", b"fake-png-bytes", "image/png")),
    ]
    r = client.post(f"/api/projects/{pid}/files", files=files)
    assert r.status_code == 200, r.text
    uploaded = r.json()
    assert len(uploaded) == 2
    xlsx_id = next(f["id"] for f in uploaded if f["filename"].endswith(".xlsx"))
    vsd_id = next(f["id"] for f in uploaded if f["filename"].endswith(".png"))

    # 解析 xlsx
    r = client.post(f"/api/files/{xlsx_id}/parse")
    assert r.status_code == 200
    parsed = r.json()
    assert parsed["status"] == "parsed" and parsed["block_count"] > 0 and parsed["fact_count"] > 0

    # 图片 → pending_p3（视觉阶段待接）
    r = client.post(f"/api/files/{vsd_id}/parse")
    assert r.json()["status"] == "pending_p3"

    # 文件列表带事实数
    files_list = client.get(f"/api/projects/{pid}/files").json()
    fx = next(f for f in files_list if f["id"] == xlsx_id)
    assert fx["status"] == "parsed" and fx["fact_count"] == parsed["fact_count"]

    # 事实 / 汇总
    facts = client.get(f"/api/projects/{pid}/facts", params={"file_id": xlsx_id}).json()
    assert len(facts) == parsed["fact_count"]
    assert any(f["category"] == "survey_item" for f in facts)
    summary = client.get(f"/api/projects/{pid}/facts/summary").json()
    assert summary["total_facts"] == parsed["fact_count"]
    assert summary["by_file"][xlsx_id] == parsed["fact_count"]

    # 预览
    prev = client.get(f"/api/files/{xlsx_id}/preview").json()
    assert prev["file"]["filename"] == "查勘表.xlsx"
    assert prev["block_total"] == parsed["block_count"]
    assert any("江南五楼IDC机房" in b["text"] for b in prev["blocks"])

    # 下载
    dl = client.get(f"/api/files/{xlsx_id}/download")
    assert dl.status_code == 200 and dl.content == bio.getvalue()

    # 批量解析
    r = client.post(f"/api/projects/{pid}/parse", params={"force": "true"})
    assert r.status_code == 200 and len(r.json()) == 2

    # 删除
    assert client.delete(f"/api/files/{xlsx_id}").status_code == 200
    assert len(client.get(f"/api/projects/{pid}/facts").json()) == 0


def test_upload_rejects_unknown_ext(client):
    pid = client.post("/api/projects", json={"name": "T"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/files", files=[("files", ("x.exe", b"MZ", "application/octet-stream"))])
    assert r.status_code == 400
