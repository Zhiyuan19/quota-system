# -*- coding: utf-8 -*-
"""P6 测试：事实模型/上下文、LLM 变更规划器（假模型）、助手 plan/run API、溯源按文件分组、DWK 视觉摘要。"""
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
DESIGN_DIR = Path(__file__).resolve().parents[2]
MANIFEST = DESIGN_DIR / "templates" / "template_manifest.yaml"
SOURCE_XLSX = DESIGN_DIR / "fixtures" / "source_20261202.xlsx"

from app.main import create_app  # noqa: E402
from app.services import llm, planner  # noqa: E402
from app.services.design_plan import DesignPlan, apply_ops, plan_from_facts  # noqa: E402
from app.services.drawing_extract import extract_drawing_facts  # noqa: E402
from app.services.project_context import build_fact_model, context_text  # noqa: E402
from app.services.provenance import group_by_citation  # noqa: E402
from app.services.validator import summarize_checks, validate_plan  # noqa: E402
from app.services.vision import vision_extract_topology  # noqa: E402


@pytest.fixture(scope="module")
def base_plan():
    facts = extract_drawing_facts(SOURCE_XLSX, MANIFEST)
    return plan_from_facts([f.__dict__ for f in facts], "惠州四期", [SOURCE_XLSX.name])


def _fake_chat_factory(responses):
    """responses: list of dict(content=..., ok=True) 或函数；按调用顺序返回。"""
    calls = []

    def fake_chat(messages, model=None, temperature=0.2, max_tokens=6000, timeout=None, reasoning_effort=None):
        calls.append(messages)
        idx = min(len(calls) - 1, len(responses) - 1)
        r = responses[idx]
        if callable(r):
            r = r(messages)
        if not r.get("ok", True):
            return {"ok": True, **r}
        return {"ok": True, "content": r.get("content", ""), "reasoning": "", "usage": {"total_tokens": 100},
                "elapsed": 0.01, "model": model or "fake-model"}

    return fake_chat, calls


GOOD_OPS = [
    {"op": "add_device", "citations": ["四期方案_20261012.pptx"], "device": {
        "name": "分布式存储节点服务器-17", "vendor": "华为", "model": "C36E", "qty": 1,
        "height_u": 4, "rack": "4-15", "start_u": 31}},
    {"op": "add_port", "citations": ["四期方案_20261012.pptx"], "port": {
        "local_device": "5-2机柜 CE5855-千兆接入层交换机-1（管理）", "local_port": "interface GE1/0/35",
        "peer_rack": "4-15", "peer_device": "分布式存储节点服务器-17", "peer_port": "NIC1",
        "module": "", "plane": "管理", "vlan": "200"}},
    {"op": "add_link", "citations": ["四期方案_20261012.pptx"], "link": {
        "name": "管理网线", "spec": "六类网线，灰色", "qty": 1, "from_rack": "5-2",
        "from_device": "千兆接入层交换机-1（管理）", "to_rack": "4-15", "to_device": "分布式存储节点服务器-17"}},
]


def _model_from_base(base):
    """用假事实构造上下文模型（避免重复读盘/解析）。"""
    return build_fact_model({
        "project": {"id": "p", "name": "惠州四期", "site": "惠州"},
        "files": [{"id": "f1", "filename": "四期方案_20261012.pptx", "kind": "presentation", "ext": ".pptx",
                   "status": "parsed", "fact_count": 48},
                  {"id": "f2", "filename": SOURCE_XLSX.name, "kind": "spreadsheet", "ext": ".xlsx",
                   "status": "parsed", "fact_count": 307}],
        "facts": [
            {"category": "requirement", "name": "需求", "value": "扩容2台存储服务器", "file_id": "f1", "filename": "四期方案_20261012.pptx", "evidence": "slide:12"},
            {"category": "device_spec", "name": "存储服务器 C36E", "value": json.dumps({"设备名称": "存储服务器", "型号": "C36E", "数量": "8", "高度U": "4"}, ensure_ascii=False), "file_id": "f2", "filename": SOURCE_XLSX.name, "evidence": "sheet:设备规格!r2"},
            {"category": "material", "name": "标签 设备标签", "value": json.dumps({"类型": "标签", "规格": "设备标签", "单位": "张", "数量": 6}, ensure_ascii=False), "file_id": "f2", "filename": SOURCE_XLSX.name, "evidence": "sheet:耗材表!r1"},
            {"category": "topology_node", "name": "核心交换机", "value": json.dumps({"text": "核心交换机", "page": "P1"}, ensure_ascii=False), "file_id": "f1", "filename": "四期方案_20261012.pptx", "evidence": "visio:page:P1/shape:1"},
            {"category": "vision_summary", "name": "平面图.dwg", "value": json.dumps({"summary": "机房平面图，含4-15等机柜", "nodes": ["4-15"], "edges": []}, ensure_ascii=False), "file_id": "f2", "filename": "平面图.dwg", "evidence": "vision:dwg"},
        ],
        "base_file": {"id": "f2", "filename": SOURCE_XLSX.name},
        "base_facts": [],
        "base_plan": base,
    })


def test_fact_model_and_context(base_plan):
    model = _model_from_base(base_plan)
    racks = {r["rack"]: r for r in model["racks"]}
    assert set(racks) == {"5-2", "5-3", "4-15", "4-16"}
    # 空闲 U 段由机位占用反推：4-15 的 26-47 连续空闲
    assert (26, 47) in [tuple(x) for x in racks["4-15"]["free_ranges"]]
    assert all(u not in racks["4-15"]["occupied_u"] for u in range(26, 48))
    # 设备目录里有 C36E 且高度从机柜设备推断为 4U
    c36e = [d for d in model["device_catalog"] if d["model"] == "C36E"]
    assert c36e and c36e[0]["height_u"] == 4
    # 端口占用：两台管理交换机各 23 个端口
    assert len(model["port_devices"]) == 2
    assert all(len(v) == 23 for v in model["port_devices"].values())
    # 布线命名习惯与耗材目录
    assert any(l["name"] == "管理网线" and "六类网线，灰色" in l["spec"] for l in model["link_catalog"])
    assert any(m["category"] == "标签" for m in model["material_catalog"])
    assert model["vision_summaries"] and "4-15" in model["vision_summaries"][0]["summary"]
    assert model["conflicts"] == []
    ctx = context_text(model)
    assert "空闲U段" in ctx and "4-15" in ctx and "四期方案_20261012.pptx" in ctx
    assert "输入文件清单" in ctx and "C36E" in ctx


def test_planner_parses_valid_json_with_fake_llm(base_plan):
    fake, calls = _fake_chat_factory([{"content": json.dumps({
        "reply": "在4-15机柜31U新增存储节点并接入管理交换机",
        "assumptions": ["按存量C36E 4U配置"], "questions": [], "ops": GOOD_OPS,
    }, ensure_ascii=False)}])
    res = planner.plan_changes("扩容一台存储服务器", "【上下文】", base_plan,
                               ["四期方案_20261012.pptx", SOURCE_XLSX.name], chat_fn=fake)
    assert res["ok"], res
    assert res["repair_rounds"] == 0
    assert res["apply_stats"]["applied"] == 3 and not res["apply_stats"]["errors"]
    assert res["plan_validation"]["ok"]
    assert res["diff"]["totals"]["added"] >= 4  # 设备/机柜设备/机位/端口/布线
    assert res["citation_warnings"] == []
    assert "扩容一台存储服务器" in calls[0][1]["content"]


def test_planner_repair_round_on_bad_ops_and_bad_json(base_plan):
    # 第 1 次返回越界机位（U55），触发修复；第 2 次给出正确机位
    bad_ops = [{"op": "add_device", "citations": ["四期方案_20261012.pptx"], "device": {
        "name": "分布式存储节点服务器-17", "model": "C36E", "vendor": "华为", "qty": 1,
        "height_u": 4, "rack": "4-15", "start_u": 55}}]
    seq = [
        {"content": json.dumps({"reply": "先这样", "ops": bad_ops}, ensure_ascii=False)},
        {"content": json.dumps({"reply": "已修正到31U", "ops": GOOD_OPS[:1]}, ensure_ascii=False)},
    ]
    fake, calls = _fake_chat_factory(seq)
    res = planner.plan_changes("扩容存储", "ctx", base_plan, ["四期方案_20261012.pptx"], chat_fn=fake)
    assert res["ok"] and res["repair_rounds"] == 1
    assert "问题" in calls[1][-1]["content"]
    assert res["apply_stats"]["applied"] == 1 and res["plan_validation"]["ok"]
    # 第 1 次不是 JSON → 修复提示后第 2 次合法
    fake2, calls2 = _fake_chat_factory([
        {"content": "抱歉我会输出：这不是 JSON"},
        {"content": json.dumps({"reply": "ok", "ops": GOOD_OPS}, ensure_ascii=False)},
    ])
    res2 = planner.plan_changes("扩容", "ctx", base_plan, ["四期方案_20261012.pptx"], chat_fn=fake2)
    assert res2["ok"] and res2["repair_rounds"] == 1
    assert "无法解析为 JSON" in calls2[1][-1]["content"]


def test_planner_citation_warnings_and_question_only(base_plan):
    bad_cite = [{"op": "add_material", "citations": ["不存在的文件.docx"], "material": {
        "类型": "标签", "规格": "设备标签", "单位": "张", "数量": 2}}]
    fake, _ = _fake_chat_factory([{"content": json.dumps({"reply": "加标签", "ops": bad_cite}, ensure_ascii=False)}])
    res = planner.plan_changes("加标签", "ctx", base_plan, ["四期方案_20261012.pptx"], chat_fn=fake)
    assert res["ok"] and len(res["citation_warnings"]) == 1
    assert "不存在的文件.docx" in res["citation_warnings"][0]
    # 纯问答：无 ops、有 questions
    fake2, _ = _fake_chat_factory([{"content": json.dumps({
        "reply": "4-15 机柜空闲 U 段为 26-47", "ops": [], "questions": ["需要确认放哪台交换机？"]}, ensure_ascii=False)}])
    res2 = planner.plan_changes("4-15还有多少空位？", "ctx", base_plan, [], chat_fn=fake2)
    assert res2["ok"] and res2["ops"] == [] and res2["questions"]


def test_extract_json_object_tolerates_think_and_fences():
    txt = '<think>先想一下 {"a":1} 不是最终</think>\n```json\n{"reply":"好的","ops":[{"op":"annotate","text":"x"}]}\n```'
    assert llm.extract_json_object(txt)["reply"] == "好的"
    assert llm.extract_json_object('说明文字 {"reply":"a{b}c","ops":[]} 尾巴')["reply"] == "a{b}c"
    assert llm.extract_json_object("完全不是 JSON") is None


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=tmp_path / "data", manifest_path=MANIFEST)
    return TestClient(app)


def test_assistant_api_plan_run_and_provenance_by_file(client, monkeypatch):
    # 1) 上传并解析参考图纸（真实抽取 307 条事实）
    pid = client.post("/api/projects", json={"name": "P6 助手测试", "site": "惠州"}).json()["id"]
    up = client.post(f"/api/projects/{pid}/files",
                     files=[("files", (SOURCE_XLSX.name, SOURCE_XLSX.read_bytes(),
                                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))])
    assert up.status_code == 200, up.text
    fid = up.json()[0]["id"]
    pr = client.post(f"/api/files/{fid}/parse")
    assert pr.status_code == 200 and pr.json()["status"] == "parsed", pr.text

    # 2) 上下文接口（不调模型）
    ctx = client.get(f"/api/projects/{pid}/assistant/context").json()
    assert ctx["context_chars"] > 1000
    assert set(ctx["fact_model"]["racks"]) == {"5-2", "5-3", "4-15", "4-16"}
    assert (26, 47) in [tuple(x) for x in ctx["fact_model"]["free_ranges"]["4-15"]]

    # 3) LLM 状态接口
    info = client.get("/api/system/llm").json()
    assert "available" in info and "model" in info

    # 4) 假模型：plan 只返回建议不落库；run 用确认过的 ops 正确生成变更集
    good = json.dumps({"reply": "在4-15机柜31U新增存储节点，接入管理交换机并补管理网线",
                       "assumptions": ["按存量C36E配置"], "questions": [], "ops": GOOD_OPS}, ensure_ascii=False)
    fake, calls = _fake_chat_factory([{"content": good}])
    monkeypatch.setattr(llm, "chat", fake)
    r = client.post(f"/api/projects/{pid}/assistant/plan", json={
        "instruction": "在4-15机柜再扩容一台分布式存储节点服务器（华为C36E，4U），管理口接入千兆接入层交换机-1（管理），补充管理网线",
    })
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["baseline_file"] == SOURCE_XLSX.name
    assert len(plan["ops"]) == 3 and plan["plan_validation"]["ok"]
    assert plan["diff"]["totals"]["added"] >= 4
    assert plan["model"] == "fake-model"
    assert len(calls) == 1
    # plan 不应创建任何变更集
    assert client.get(f"/api/projects/{pid}/changesets").json() == []

    # 5) run：传入已确认 ops → 不再次调用模型，直接写回生成
    r2 = client.post(f"/api/projects/{pid}/assistant/run", json={
        "instruction": "在4-15机柜再扩容一台分布式存储节点服务器", "name": "助手生成：存储扩容",
        "ops": plan["ops"], "auto_apply": True,
    })
    assert r2.status_code == 200, r2.text
    j = r2.json()
    assert j["applied"] is True and j["changeset"]["status"] == "applied"
    assert len(calls) == 1  # 复用确认 ops，没有再调模型
    cid = j["changeset"]["id"]
    assert j["changeset"]["validation"]["ok"]
    assert "助手生成：存储扩容" in j["changeset"]["name"]
    dl = client.get(f"/api/changesets/{cid}/download")
    assert dl.status_code == 200 and len(dl.content) > 100000

    # 6) 溯源按文件反查：参考图纸对应影响的表与行
    prov = client.get(f"/api/changesets/{cid}/provenance").json()
    assert prov["by_file"], prov.keys()
    cite0 = prov["by_file"][0]["citation"]
    assert SOURCE_XLSX.name in cite0 or "四期" in cite0
    assert prov["by_file"][0]["count"] > 0 and prov["by_file"][0]["sheets"]

    # 7) run 不带 ops：走模型规划（假模型第 2 个响应）；文本问答无 ops 时不创建变更集
    fake2, calls2 = _fake_chat_factory([
        {"content": json.dumps({"reply": "4-15 空闲 U 段 26-47", "ops": [], "questions": []}, ensure_ascii=False)},
    ])
    monkeypatch.setattr(llm, "chat", fake2)
    r3 = client.post(f"/api/projects/{pid}/assistant/run", json={"instruction": "4-15 还有多少空位？"})
    assert r3.status_code == 200, r3.text
    assert r3.json()["applied"] is False and r3.json()["changeset"] is None
    assert len(calls2) == 1


def test_provenance_group_by_citation():
    entries = [
        {"sheet": "设备清单", "row_start": 4, "row_end": 4, "citation": "方案.pptx；查勘表.xlsx", "status": "新增"},
        {"sheet": "布线表", "row_start": 5, "row_end": 5, "citation": "方案.pptx", "status": "沿用"},
    ]
    groups = {g["citation"]: g for g in group_by_citation(entries)}
    assert groups["方案.pptx"]["count"] == 2 and groups["方案.pptx"]["changed"] == 1
    assert groups["查勘表.xlsx"]["count"] == 1 and groups["查勘表.xlsx"]["changed"] == 1
    assert {"sheet": "设备清单", "rows": 1} in groups["方案.pptx"]["sheets"]


def test_vision_extract_topology_uses_llm_config(monkeypatch):
    def fake_chat(messages, model=None, temperature=0.2, max_tokens=6000, timeout=None, reasoning_effort=None):
        return {"ok": True, "content": json.dumps({
            "summary": "机房平面布置图，包含4-15/4-16/5-2/5-3机柜",
            "nodes": ["4-15机柜", "5-2机柜"], "edges": ["4-15机柜 → 5-2机柜（管理网线）"],
        }, ensure_ascii=False), "reasoning": "", "usage": {}, "elapsed": 0.1, "model": "fake-vision"}
    monkeypatch.setattr(llm, "chat", fake_chat)
    res = vision_extract_topology(None, "提示", image_bytes=b"fake-png-bytes", mime="image/png")
    assert res["status"] == "ok"
    assert "4-15" in res["summary"]
    assert res["nodes"] == ["4-15机柜", "5-2机柜"]
    assert res["edges"]
