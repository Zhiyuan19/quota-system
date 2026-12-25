# -*- coding: utf-8 -*-
"""P10 测试：用户只上传「设备清单 + 机柜正视图 + 组网描述」的最小输入（运行demo_输入.xlsx），
系统自动按嵌入规则补齐 分类型端口表 / 布线表 / 耗材表 并生成完整设计图纸。"""
import sys
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
DESIGN_DIR = BACKEND_DIR.parent
MANIFEST = DESIGN_DIR / "templates" / "template_manifest_v3.yaml"
DEMO_INPUT = DESIGN_DIR / "fixtures" / "inputs" / "运行demo_输入.xlsx"

from app.main import create_app  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=tmp_path / "data", manifest_path=MANIFEST)
    return TestClient(app)


def test_minimal_input_auto_fill_generates_complete_drawing(client):
    """输入只有 设备清单 + 机架正视图 + 组网描述；无端口/布线/耗材 → 自动补齐生成完整图纸。"""
    assert DEMO_INPUT.exists(), DEMO_INPUT
    pid = client.post("/api/projects", json={"name": "运行demo输入验证", "site": ""}).json()["id"]
    with DEMO_INPUT.open("rb") as f:
        up = client.post(f"/api/projects/{pid}/files", files=[("files", (DEMO_INPUT.name, f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))])
    assert up.status_code == 200, up.text
    parsed = client.post(f"/api/projects/{pid}/parse", params={"force": "true"})
    assert parsed.status_code == 200, parsed.text
    # 输入表解析：设备 12 类 / 机柜设备 27 / 机位 27 / 组网描述 1（无端口/布线/耗材事实）
    fs = client.get(f"/api/projects/{pid}/facts/summary").json()
    bc = fs["by_category"]
    assert bc.get("device") == 12, bc
    assert bc.get("rack_device") == 27, bc
    assert bc.get("rack_slot") == 27, bc
    assert bc.get("topology_text") == 1, bc
    assert not bc.get("inband_port") and not bc.get("cable") and not bc.get("material"), bc

    # 一键生成：自动按规则补齐 端口（分类型表）/ 布线 / 耗材
    ap = client.post(f"/api/projects/{pid}/generate", json={"name": "运行demo自动补齐"})
    assert ap.status_code == 200, ap.text
    d = ap.json()
    st = d["stats"]
    assert st["device_types"] == 12 and st["devices"] == 27 and st["network_devices"] == 11, st
    assert st["links"] == 159 and st["cables"] == 124, st
    assert st["blocking"] == 0, st
    assert d["ops_summary"]["add_port_rows"] == 543, d["ops_summary"]
    assert d["ops_summary"]["add_link_rows"] == 124, d["ops_summary"]
    exp_sheets = {"出口交换机端口表": 112, "防火墙端口表": 42, "业务交换机端口表": 112,
                  "存储交换机端口表": 112, "带内管理交换机端口表": 110, "带外管理交换机端口表": 55}
    assert d["ports_by_sheet"] == exp_sheets, d["ports_by_sheet"]
    ck = d["checklist"]
    assert len(ck["unlocated_links"]) == 0, ck["unlocated_links"][:2]
    assert len(ck["unmapped_specs"]) == 0, ck["unmapped_specs"]
    val = d.get("validation") or {}
    assert val.get("ok") is True, val.get("errors")
    ids = {c["id"]: c for c in val["checks"]}
    assert ids["wb.material_closure"]["status"] == "pass"
    assert ids["wb.port_sheet"]["status"] == "pass"

    # 产物图纸核对：6 张分类型端口表合计 543 行、布线 124 行、机柜正视图 4 柜
    cs = client.get(f"/api/projects/{pid}/changesets").json()
    assert len(cs) == 1 and cs[0]["status"] == "applied"
    out_path = cs[0]["output_path"]
    assert out_path and Path(out_path).exists()
    wb = openpyxl.load_workbook(out_path, data_only=False)
    for sh, n in exp_sheets.items():
        ws = wb[sh]
        got = sum(1 for row in ws.iter_rows(min_row=3, min_col=3, max_col=3, values_only=True) if row[0] not in (None, ""))
        assert got == n, (sh, got, n)
    # 端口表样式：板卡名称（B 列）按板卡合并、本端设备居中、块间空行分隔、全表黑色边框不缺失
    wsp = wb["出口交换机端口表"]
    assert wsp["B2"].value == "板卡名称"
    assert wsp["A3"].value == "出口交换机-1" and wsp["B3"].value == "24*25G SFP+"
    assert wsp["A3"].alignment.horizontal == "center" and wsp["A3"].alignment.vertical == "center"
    assert wsp["A3"].alignment.wrap_text is True and wsp["A3"].font.sz == 10
    merges_p = {str(m) for m in wsp.merged_cells.ranges}
    assert {"B3:B26", "B27:B32", "B33:B56", "A3:A58"} <= merges_p, merges_p
    assert wsp["B27"].value == "6*100G QSFP+" and wsp["B57"].value == "Console" and wsp["B58"].value == "管理口"
    # 同一表内两台交换机之间空 2 行 + 各自独立外框
    assert wsp["A59"].value is None and wsp["C59"].value is None and wsp["A60"].value is None
    assert wsp["A61"].value == "出口交换机-2" and "A61:A116" in merges_p
    # 每个数据格都有显式黑色边框（含 D/E 等易丢失列），外框 medium、内框 thin
    for r in list(range(3, 59)) + list(range(61, 117)):
        for col in "ABCDEFGHIJ":
            bd = wsp[f"{col}{r}"].border
            sides = [bd.left, bd.right, bd.top, bd.bottom]
            assert any(s and s.style for s in sides), (col, r)
            for s in sides:
                if s and s.style:
                    assert s.color is not None and s.color.rgb == "FF000000", (col, r, s.style)
    assert wsp["A3"].border.left.style == "medium" and wsp["J3"].border.right.style == "medium"
    assert wsp["C3"].border.left.style == "thin"
    # 底部图例保留（数据较长时下移到底部，不丢）
    all_txt = " ".join(str(wsp.cell(r, c).value or "") for r in range(1, wsp.max_row + 1) for c in (8, 9))
    assert "图例" in all_txt and "本期占用" in all_txt

    wsb = wb["布线表"]
    links = sum(1 for row in wsb.iter_rows(min_row=5, min_col=2, max_col=2, values_only=True) if row[0] not in (None, ""))
    assert links == 124
    wsr = wb["机柜正视图"]
    assert [wsr[c].value for c in ("C2", "G2", "K2", "O2")] == ["04-08", "04-09", "04-10", "04-11"]
    # 机柜正视图按输入「机架正视」的真实 U 位与跨 U 高度还原（不推算）：
    # 业务交换机-2 在 04-08 的 45U（1U）→ C5（FILTER 公式）；存储交换机-2 在 04-08 的 42U → C8；
    # GPU服务器-2 在 04-10 的 10U（4U 高，输入合并区 K40:K43）→ K40:K43 跨 U 合并
    from openpyxl.worksheet.formula import ArrayFormula
    assert isinstance(wsr["C5"].value, ArrayFormula) and "FILTER(" in wsr["C5"].value.text
    assert isinstance(wsr["C8"].value, ArrayFormula)
    assert isinstance(wsr["K40"].value, ArrayFormula) and "K40:K43" in {str(m) for m in wsr.merged_cells.ranges}
    # 服务器 2U 合并保留：04-08 的应用服务器（控制）-1 在 8U → C?（04-08 第 3 块 C 列 row=3+(47-8)=42 → C42:C43）
    assert "C42:C43" in {str(m) for m in wsr.merged_cells.ranges}
    # 正视图设备单元格统一样式：居中 + 自动换行（名称/厂家型号分两行），字体一致
    for coord in ("C5", "C8", "K40"):
        cell = wsr[coord]
        assert cell.alignment.horizontal == "center" and cell.alignment.vertical == "center"
        assert cell.alignment.wrap_text is True
        assert cell.font.name == wsr["C5"].font.name and cell.font.sz == wsr["C5"].font.sz
    assert wsr.row_dimensions[5].height >= 28  # 单 U 设备两行文字留足行高
    # 设备清单按「设备类型」列示（12 行），不逐台展开实例（无 虚拟化服务器-1 这类行）
    wsd = wb["设备清单"]
    names = [wsd.cell(r, 2).value for r in range(3, wsd.max_row + 1) if wsd.cell(r, 2).value]
    assert "虚拟化服务器" in names and "虚拟化服务器-1" not in names
    assert len(names) == 12, names
    wb.close()
