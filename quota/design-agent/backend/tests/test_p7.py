# -*- coding: utf-8 -*-
"""P7 测试：右侧设计助手对话（会话持久化、附件上传解析、@ 引用文件、多轮历史、确认生成、快捷确认）。"""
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
SURVEY_XLSX = DESIGN_DIR / "fixtures" / "inputs" / "机房查勘表_惠州_20261118.xlsx"

from app.main import create_app  # noqa: E402
from app.services import llm  # noqa: E402
from app.services.project_context import referenced_files_context  # noqa: E402

OPS_DEVICE_PORT_LINK = [
    {"op": "add_device", "citations": ["机房查勘表_惠州_20261118.xlsx"], "device": {
        "name": "分布式存储节点服务器-17", "vendor": "华为", "model": "C36E", "qty": 1,
        "height_u": 4, "rack": "4-15", "start_u": 31}},
    {"op": "add_port", "citations": ["机房查勘表_惠州_20261118.xlsx"], "port": {
        "local_device": "5-2机柜 CE5855-千兆接入层交换机-1（管理）", "local_port": "interface GE1/0/35",
        "peer_rack": "4-15", "peer_device": "分布式存储节点服务器-17", "peer_port": "NIC1",
        "module": "", "plane": "管理", "vlan": "200"}},
    {"op": "add_link", "citations": ["机房查勘表_惠州_20261118.xlsx"], "link": {
        "name": "管理网线", "spec": "六类网线，灰色", "qty": 1, "from_rack": "5-2",
        "from_device": "千兆接入层交换机-1（管理）", "to_rack": "4-15", "to_device": "分布式存储节点服务器-17"}},
]


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=tmp_path / "data", manifest_path=MANIFEST)
    return TestClient(app)


def _fake_chat_factory(responses):
    calls = []

    def fake_chat(messages, model=None, temperature=0.2, max_tokens=6000, timeout=None, reasoning_effort=None):
        calls.append(messages)
        idx = min(len(calls) - 1, len(responses) - 1)
        r = responses[idx]
        return {"ok": True, "content": r.get("content", ""), "reasoning": "", "usage": {"total_tokens": 100},
                "elapsed": 0.02, "model": model or "fake-model"}

    return fake_chat, calls


def test_chat_session_upload_mention_history_and_apply(client, monkeypatch):
    pid = client.post("/api/projects", json={"name": "P7 对话测试", "site": "惠州"}).json()["id"]
    # 上传并解析参考图纸作为基线
    up = client.post(f"/api/projects/{pid}/files", files=[
        ("files", (SOURCE_XLSX.name, SOURCE_XLSX.read_bytes(), "application/octet-stream"))])
    assert up.status_code == 200, up.text
    fid = up.json()[0]["id"]
    assert client.post(f"/api/files/{fid}/parse").json()["status"] == "parsed"

    # 1) 会话：自动创建，文件列表供 @ 候选
    chat = client.get(f"/api/projects/{pid}/chat").json()
    sid = chat["session_id"]
    assert chat["messages"] == []
    assert any(f["filename"] == SOURCE_XLSX.name and f["fact_count"] > 100 for f in chat["files"])

    # 2) 附件按钮：上传并同步解析（查勘表 18 条事实），并写入系统回执消息
    r = client.post(f"/api/projects/{pid}/chat/upload?session_id={sid}", files=[
        ("files", (SURVEY_XLSX.name, SURVEY_XLSX.read_bytes(), "application/octet-stream"))])
    assert r.status_code == 200, r.text
    uj = r.json()
    assert uj["files"][0]["status"] == "parsed" and uj["files"][0]["fact_count"] >= 10
    assert uj["message"]["meta"]["kind"] == "upload"
    chat2 = client.get(f"/api/projects/{pid}/chat").json()
    assert any(f["filename"] == SURVEY_XLSX.name for f in chat2["files"])
    assert chat2["messages"][-1]["meta"]["kind"] == "upload"

    # 3) @ 引用文件 + 多轮对话（假模型）
    reply1 = json.dumps({
        "reply": "依据查勘表，本期占用 4-15、4-16、5-2、5-3 机柜；已在 4-15 的 31U 规划一台 C36E 存储节点并接入管理交换机 GE1/0/35。",
        "assumptions": ["按存量 C36E 4U 配置"], "questions": [], "ops": OPS_DEVICE_PORT_LINK,
    }, ensure_ascii=False)
    reply2 = json.dumps({
        "reply": "已补充 1 张设备标签。",
        "assumptions": [], "questions": [],
        "ops": [{"op": "add_material", "citations": [SURVEY_XLSX.name], "material": {
            "类型": "标签", "规格": "设备标签", "单位": "张", "数量": 1}}],
    }, ensure_ascii=False)
    fake, calls = _fake_chat_factory([{"content": reply1}, {"content": reply2}])
    monkeypatch.setattr(llm, "chat", fake)

    m1 = client.post(f"/api/projects/{pid}/chat/messages", json={
        "session_id": sid,
        "message": f"@{SURVEY_XLSX.name} 本期占用哪些机柜？并在4-15机柜新增一台C36E存储节点（4U），管理口接千兆接入层交换机-1（管理）。",
    })
    assert m1.status_code == 200, m1.text
    j1 = m1.json()
    um, am = j1["user_message"], j1["assistant_message"]
    assert um["role"] == "user" and am["role"] == "assistant"
    assert SURVEY_XLSX.name in um["meta"]["referenced_files"]  # @ 解析生效
    meta1 = am["meta"]
    assert meta1["kind"] == "draft" and len(meta1["ops"]) == 3
    assert meta1["plan_validation"]["ok"] is True
    assert SURVEY_XLSX.name in meta1["referenced_files"]
    assert meta1["history_turns"] == 0
    # 模型实际收到的消息：上下文 + @ 引用文件摘要（含查勘表事实内容）
    sent = calls[0]
    assert sent[0]["role"] == "system"
    user_content = sent[-1]["content"]
    assert "【用户本轮 @ 引用的输入文件" in user_content
    assert SURVEY_XLSX.name in user_content
    assert "本期占用机架位置" in user_content or "江南五楼IDC机房" in user_content
    assert "【用户的新项目要求" in user_content and "@" + SURVEY_XLSX.name in user_content

    # 第二轮：多轮历史应包含上一轮 user/assistant
    m2 = client.post(f"/api/projects/{pid}/chat/messages", json={
        "session_id": sid, "message": "再加一条设备标签",
    })
    assert m2.status_code == 200, m2.text
    j2 = m2.json()
    assert j2["assistant_message"]["meta"]["history_turns"] >= 2
    sent2 = calls[1]
    roles = [x["role"] for x in sent2]
    assert roles[:3] == ["system", "user", "assistant"], roles
    assert "【用户的新项目要求" in sent2[-1]["content"]

    # 4) 确认生成：POST /api/chat/messages/{id}/apply → 变更集应用 + 校验 + 消息标记 + 回执
    ap = client.post(f"/api/chat/messages/{am['id']}/apply")
    assert ap.status_code == 200, ap.text
    aj = ap.json()
    assert aj["already_applied"] is False
    assert aj["changeset"]["status"] == "applied"
    assert aj["changeset"]["validation"]["ok"] is True
    cid = aj["changeset"]["id"]
    assert aj["message"]["meta"]["applied"] is True and aj["message"]["meta"]["applied_changeset_id"] == cid
    assert aj["assistant_message"]["meta"]["kind"] == "applied"
    assert len(calls) == 2  # apply 不调用模型
    # 幂等
    ap2 = client.post(f"/api/chat/messages/{am['id']}/apply").json()
    assert ap2["already_applied"] is True
    # 会话历史里能看到：用户 / 草稿 / 用户 / 草稿 / 回执
    msgs = client.get(f"/api/projects/{pid}/chat").json()["messages"]
    assert any(m["meta"].get("kind") == "applied" for m in msgs)
    assert any(m["role"] == "assistant" and m["meta"].get("applied_changeset_id") == cid for m in msgs)


def test_chat_confirm_shortcut_and_error_handling(client, monkeypatch):
    pid = client.post("/api/projects", json={"name": "P7 快捷确认", "site": "惠州"}).json()["id"]
    up = client.post(f"/api/projects/{pid}/files", files=[
        ("files", (SOURCE_XLSX.name, SOURCE_XLSX.read_bytes(), "application/octet-stream"))])
    fid = up.json()[0]["id"]
    client.post(f"/api/files/{fid}/parse")

    fake, calls = _fake_chat_factory([
        {"content": json.dumps({"reply": "建议在4-15的31U新增C36E并接线", "ops": OPS_DEVICE_PORT_LINK}, ensure_ascii=False)},
    ])
    monkeypatch.setattr(llm, "chat", fake)
    r = client.post(f"/api/projects/{pid}/chat/messages", json={
        "message": "在4-15机柜扩容一台C36E存储节点并接入管理交换机",
    })
    assert r.status_code == 200
    aid = r.json()["assistant_message"]["id"]
    assert len(calls) == 1
    # 用户发「确认」：不调用模型，直接复用上一条助手建议的 ops 生成
    r2 = client.post(f"/api/projects/{pid}/chat/messages", json={"message": "确认"})
    assert r2.status_code == 200, r2.text
    j2 = r2.json()
    assert j2.get("applied") is True
    assert len(calls) == 1  # 快捷路径未调模型
    assert j2["changeset"]["status"] == "applied"
    msgs = client.get(f"/api/projects/{pid}/chat").json()["messages"]
    d = next(m for m in msgs if m["id"] == aid)
    assert d["meta"]["applied"] is True and d["meta"]["applied_changeset_id"] == j2["changeset"]["id"]

    # 模型失败：返回 200 + error 消息（不丢用户消息）
    monkeypatch.setattr(llm, "chat", lambda *a, **k: {"ok": False, "error": "boom", "content": "", "reasoning": "", "model": "fake"})
    r3 = client.post(f"/api/projects/{pid}/chat/messages", json={"message": "这个项目还有哪些机房要求？"})
    assert r3.status_code == 200
    j3 = r3.json()
    assert j3.get("error") == "boom"
    assert j3["assistant_message"]["meta"]["kind"] == "error"
    assert j3["user_message"]["role"] == "user"


def test_referenced_files_context_and_static_dock_markers():
    # 纯函数：没有引用文件时返回空
    assert referenced_files_context({"files": [], "facts": []}, []) == ""
    # 静态页与编辑器产物包含右侧对话窗关键元素（附件 / @ 引用 / 折叠）
    html = (BACKEND_DIR / "app" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="chatDock"' in html and "toggleChatDock" in html
    assert "chatUploadFiles" in html and "chatPickMention" in html and "chatApply" in html
    assert 'id="chatFileInput"' in html
    editor_js = list((BACKEND_DIR / "app" / "static" / "editor" / "assets").glob("index-*.js"))
    assert editor_js, "editor bundle missing"
    txt = max(editor_js, key=lambda p: p.stat().st_size).read_text(encoding="utf-8", errors="ignore")
    assert "设计助手" in txt and "chat-dock" in txt and "chat-mention" in txt
