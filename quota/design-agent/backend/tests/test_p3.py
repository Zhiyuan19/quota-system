# -*- coding: utf-8 -*-
"""P3 测试：Visio vsdx/vsd 解析、DXF/DWG、视觉交叉校验、API 与事实确认。"""
import io
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
DESIGN_DIR = Path(__file__).resolve().parents[2]
MANIFEST = DESIGN_DIR / "templates" / "template_manifest.yaml"
FIXTURES = DESIGN_DIR / "fixtures"


def make_vsdx(path: Path):
    ns = "http://schemas.microsoft.com/office/visio/2012/main"
    nsr = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pages = f"""<?xml version='1.0' encoding='utf-8'?>
<Pages xmlns='{ns}' xmlns:r='{nsr}'><Page ID='0' Name='组网图' IsCustomName='1'><Rel r:id='rId1'/></Page></Pages>"""
    rels = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.microsoft.com/visio/2010/relationships/page" Target="page1.xml"/>
</Relationships>"""
    page = f"""<?xml version='1.0' encoding='utf-8'?>
<PageContents xmlns='{ns}' xmlns:r='{nsr}'>
<Shapes>
  <Shape ID='1' Type='Shape'><Cell N='PinX' V='1.5'/><Cell N='PinY' V='2'/><Text>交换机A</Text></Shape>
  <Shape ID='2' Type='Shape'><Cell N='PinX' V='3.5'/><Cell N='PinY' V='2'/><Text>服务器B</Text><Text>服务器B</Text></Shape>
  <Shape ID='3' Type='Shape'><Cell N='PinX' V='5.5'/><Cell N='PinY' V='2'/><Text>防火墙C</Text></Shape>
  <Shape ID='4' Type='Shape'><Cell N='BeginX' V='0'/><Cell N='EndX' V='1'/><Text>10GE</Text></Shape>
  <Shape ID='5' Type='Shape'><Cell N='BeginX' V='0'/><Cell N='EndX' V='1'/><Text>1GE</Text></Shape>
</Shapes>
<Connects>
  <Connect FromSheet='4' FromCell='BeginX' ToSheet='1' ToCell='PinX'/>
  <Connect FromSheet='4' FromCell='EndX' ToSheet='2' ToCell='PinX'/>
  <Connect FromSheet='5' FromCell='BeginX' ToSheet='2' ToCell='PinX'/>
  <Connect FromSheet='5' FromCell='EndX' ToSheet='3' ToCell='PinX'/>
</Connects>
</PageContents>"""
    # 唯一的 Text 取 "服务器B"；避免重复 Text 节点干扰
    page = page.replace("<Text>服务器B</Text><Text>服务器B</Text>", "<Text>服务器B</Text>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("visio/pages/pages.xml", pages)
        z.writestr("visio/pages/_rels/pages.xml.rels", rels)
        z.writestr("visio/pages/page1.xml", page)
        z.writestr("docProps/thumbnail.jpeg", b"\xff\xd8\xff\xe0demo\xff\xd9")


def test_parse_vsdx_topology_and_thumbnail(tmp_path):
    from app.services.visio_extract import extract_thumbnail, extract_topology_from_vsdx, parse_visio_file
    p = tmp_path / "net.vsdx"
    make_vsdx(p)
    topo = extract_topology_from_vsdx(p)
    assert topo["stats"] == {"page_count": 1, "node_count": 3, "edge_count": 2}
    nodes = {n["shape_id"]: n["text"] for n in topo["nodes"]}
    assert nodes == {"1": "交换机A", "2": "服务器B", "3": "防火墙C"}
    edges = {(e["src"], e["dst"], e["label"]) for e in topo["edges"]}
    assert ("交换机A", "服务器B", "10GE") in edges
    assert ("服务器B", "防火墙C", "1GE") in edges
    thumb = extract_thumbnail(p, tmp_path / "prev", "f1")
    assert thumb and Path(thumb).exists()
    doc = parse_visio_file(p, ".vsdx", tmp_path / "prev2", "f2")
    assert doc.kind == "drawing" and doc.meta["topology"]["stats"]["node_count"] == 3
    assert any(b.block_type == "visio_node" and b.text == "交换机A" for b in doc.blocks)
    assert any(b.block_type == "visio_edge" and "→" in b.text for b in doc.blocks)


def test_cross_validation_detects_conflicts():
    from app.services.vision import cross_validate
    vector = {"nodes": [{"text": "交换机A"}, {"text": "服务器B"}],
              "edges": [{"src": "交换机A", "dst": "服务器B", "label": "10GE"}]}
    vision = {"nodes": [{"name": "交换机A"}, {"name": "服务器B"}, {"name": "服务器C"}],
              "edges": [{"src": "交换机A", "dst": "服务器B", "label": "10GE"},
                        {"src": "服务器B", "dst": "服务器C", "label": "1GE"}]}
    cv = cross_validate(vector, vision)
    assert cv["status"] == "conflict"
    assert cv["matched_nodes"] == 2 and cv["matched_edges"] == 1
    assert cv["conflict_count"] == 2
    srcs = {c["source"] for c in cv["conflicts"]}
    assert srcs == {"vision_only"}
    assert cv["agreement_rate"] > 0.5
    # 完全一致 → 无冲突
    cv2 = cross_validate(vector, {"nodes": ["交换机A", "服务器B"], "edges": [{"src": "交换机A", "dst": "服务器B"}]})
    assert cv2["status"] == "ok" and cv2["conflict_count"] == 0 and cv2["agreement_rate"] == 1.0


def test_parse_dxf_and_dwg(tmp_path):
    import ezdxf
    from app.services.cad_extract import parse_dwg, parse_dxf
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_text("5-2机柜", dxfattribs={"layer": "ROOM", "insert": (1, 2)})
    msp.add_mtext("CE6855-千兆管理交换机", dxfattribs={"layer": "NET", "insert": (3, 4)})
    blk = doc.blocks.new(name="RACK-5-2")
    blk.add_text("RACK")
    msp.add_blockref("RACK-5-2", (10, 20), dxfattribs={"layer": "RACK"})
    dxf_path = tmp_path / "plan.dxf"
    doc.saveas(dxf_path)
    parsed = parse_dxf(dxf_path)
    assert parsed.kind == "drawing" and parsed.meta["format"] == "dxf"
    texts = [b.text for b in parsed.blocks if b.block_type == "cad_text"]
    assert "5-2机柜" in texts
    assert any("CE6855" in t for t in texts)
    assert any("RACK-5-2" in t for t in texts)
    assert any(b.block_type == "cad_summary" for b in parsed.blocks)
    assert "ROOM" in parsed.meta["layers"]

    dwg = FIXTURES / "inputs" / "平面布置图_20190613.dwg"
    parsed_dwg = parse_dwg(dwg, tmp_path / "prev", "dwg1")
    assert parsed_dwg.kind == "drawing"
    assert parsed_dwg.meta["dwg_version"] == "AC1027"
    if parsed_dwg.meta.get("converted_to_dxf"):
        # 已配置/探测到 DWG→DXF 转换器（LibreDWG dwg2dxf / ODA / 自定义命令）：应拿到矢量文字
        assert parsed_dwg.meta.get("converter")
        assert parsed_dwg.meta.get("needs_conversion") is not True
        assert parsed_dwg.meta.get("layers")
        assert any(b.block_type == "cad_text" for b in parsed_dwg.blocks)
    else:
        # 无转换器：仅版本/缩略图，标记待转换
        assert parsed_dwg.meta["needs_conversion"] is True
        assert "DESIGN_AGENT_DWG_CONVERTER" in (parsed_dwg.meta.get("converter_hint") or "")


@pytest.mark.skipif(sys.platform != "win32", reason="vsd→vsdm 依赖 Windows 本机 Visio COM")
def test_convert_real_vsd_with_visio(tmp_path):
    vsd = FIXTURES / "inputs" / "三期网络图_20211130.vsd"
    if not vsd.exists():
        pytest.skip("fixture vsd missing")
    visio_exe = Path(r"C:\Program Files\Microsoft Office\root\Office16\VISIO.EXE")
    if not visio_exe.exists():
        pytest.skip("Visio not installed")
    from app.services.visio_extract import parse_visio_file
    doc = parse_visio_file(vsd, ".vsd", preview_dir=tmp_path / "prev", file_id="vsd1",
                           convert_cache_dir=tmp_path / "conv")
    assert doc.meta["converted_from_vsd"] is True
    stats = doc.meta["topology"]["stats"]
    assert stats["page_count"] >= 1 and stats["node_count"] >= 10
    assert any(b.block_type == "visio_node" for b in doc.blocks)
    assert doc.meta.get("preview_path") and Path(doc.meta["preview_path"]).exists()


@pytest.fixture()
def client(tmp_path):
    from app.main import create_app
    app = create_app(data_dir=tmp_path / "data", manifest_path=MANIFEST)
    return TestClient(app)


def test_p3_api_flow(client, tmp_path):
    pid = client.post("/api/projects", json={"name": "P3图纸项目", "site": "惠州"}).json()["id"]
    vsdx = tmp_path / "组网图.vsdx"
    make_vsdx(vsdx)
    import ezdxf
    doc = ezdxf.new("R2010")
    doc.modelspace().add_text("5-2机柜", dxfattribs={"layer": "ROOM", "insert": (1, 2)})
    dxf = tmp_path / "平面.dxf"
    doc.saveas(dxf)
    files = [
        ("files", ("组网图.vsdx", vsdx.read_bytes(), "application/octet-stream")),
        ("files", ("平面.dxf", dxf.read_bytes(), "application/octet-stream")),
        ("files", ("旧图.dwg", (FIXTURES / "inputs" / "平面布置图_20190613.dwg").read_bytes(), "application/octet-stream")),
    ]
    r = client.post(f"/api/projects/{pid}/files", files=files)
    assert r.status_code == 200, r.text
    ids = {f["filename"]: f["id"] for f in r.json()}

    # vsdx 解析
    pv = client.post(f"/api/files/{ids['组网图.vsdx']}/parse")
    assert pv.status_code == 200, pv.text
    j = pv.json()
    assert j["status"] == "parsed" and j["fact_count"] >= 5
    assert j["meta"]["topology_summary"]["node_count"] == 3
    # facts 包含拓扑
    facts = client.get(f"/api/projects/{pid}/facts", params={"file_id": ids["组网图.vsdx"]}).json()
    cats = {f["category"] for f in facts}
    assert "topology_node" in cats and "topology_edge" in cats
    tn = next(f for f in facts if f["category"] == "topology_node")
    # 预览含拓扑与缩略图
    prev = client.get(f"/api/files/{ids['组网图.vsdx']}/preview").json()
    assert prev["topology"]["stats"]["edge_count"] == 2
    assert prev["preview_url"]
    assert client.get(prev["preview_url"]).status_code == 200
    # 视觉端点：未配置时返回 not_configured；已配置时真实调用 VLM（合成 vsdx 的预览不是有效图片，允许返回 error 但仍为 200 JSON）
    vr = client.post(f"/api/files/{ids['组网图.vsdx']}/vision")
    assert vr.status_code == 200 and vr.json()["vision"]["status"] in ("not_configured", "ok", "error")
    # 事实确认/忽略
    ur = client.patch(f"/api/facts/{tn['id']}", json={"status": "confirmed"})
    assert ur.status_code == 200 and ur.json()["status"] == "confirmed"
    assert client.patch(f"/api/facts/{tn['id']}", json={"status": "bad"}).status_code == 422

    # dxf 解析
    pd = client.post(f"/api/files/{ids['平面.dxf']}/parse").json()
    assert pd["status"] == "parsed" and pd["fact_count"] >= 2
    dfacts = client.get(f"/api/projects/{pid}/facts", params={"file_id": ids["平面.dxf"]}).json()
    assert any(f["category"] == "cad_text" and "5-2机柜" in f["value"] for f in dfacts)

    # dwg 解析：有转换器（LibreDWG dwg2dxf / ODA / 自定义命令）→ 转 DXF 抽图层与文字；否则仅版本+缩略图，待转换
    pg = client.post(f"/api/files/{ids['旧图.dwg']}/parse").json()
    pm = pg["meta"]["parser_meta"]
    assert pm["dwg_version"] == "AC1027"
    if pm.get("converted_to_dxf"):
        assert pg["status"] == "parsed"
        assert pm.get("converter") and pm.get("layers")
        gfacts = client.get(f"/api/projects/{pid}/facts", params={"file_id": ids["旧图.dwg"]}).json()
        assert any(f["category"] == "cad_text" for f in gfacts)
        assert any(f["category"] == "drawing_meta" for f in gfacts)
    else:
        assert pg["status"] == "pending_conversion"
        assert pm["needs_conversion"] is True
        assert any(f["category"] == "drawing_meta" and "DWG" in f["name"] for f in
                   client.get(f"/api/projects/{pid}/facts", params={"file_id": ids["旧图.dwg"]}).json())
    # 缩略图（DWG 内嵌 PNG 可提取）
    pvg = client.get(f"/api/files/{ids['旧图.dwg']}/preview").json()
    if pvg.get("preview_url"):
        assert client.get(pvg["preview_url"]).status_code == 200
