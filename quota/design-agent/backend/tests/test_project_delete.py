# -*- coding: utf-8 -*-
"""项目删除：级联清理关联表记录与磁盘产物。"""
import io
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DESIGN_DIR = Path(__file__).resolve().parents[2]
MANIFEST = DESIGN_DIR / "templates" / "template_manifest.yaml"

from app.main import create_app  # noqa: E402


@pytest.fixture
def app_and_client(tmp_path):
    app = create_app(data_dir=tmp_path / "data", manifest_path=MANIFEST)
    return app, TestClient(app)


def test_delete_project_cascades_db_and_disk(app_and_client):
    from openpyxl import Workbook

    app, client = app_and_client
    p = client.post("/api/projects", json={"name": "待删项目", "site": "惠州"}).json()
    pid = p["id"]

    wb = Workbook()
    ws = wb.active
    ws.title = "查勘"
    ws.append(["机房名称", "设备", "数量"])
    ws.append(["江南五楼IDC机房", "存储服务器", 8])
    bio = io.BytesIO()
    wb.save(bio)
    files = client.post(
        f"/api/projects/{pid}/files",
        files=[("files", ("查勘表.xlsx", bio.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    ).json()
    fid = files[0]["id"]
    assert client.post(f"/api/files/{fid}/parse").status_code == 200

    # 直接落一条对话会话与消息（chat_send 会调模型，这里只验证删除级联）
    with app.state.db.session() as conn:
        conn.execute(
            "INSERT INTO chat_sessions(id, project_id, title, created_at, updated_at) VALUES (?,?,?,?,?)",
            ("sess-test", pid, "t", "2026-01-01T00:00:00", "2026-01-01T00:00:00"),
        )
        conn.execute(
            "INSERT INTO chat_messages(session_id, project_id, role, content, meta_json, created_at) VALUES (?,?,?,?,?,?)",
            ("sess-test", pid, "user", "hi", "{}", "2026-01-01T00:00:00"),
        )

    data_dir = Path(app.state.data_dir)
    upload_dir = data_dir / "uploads" / pid
    assert any(upload_dir.iterdir())

    # 删除前：项目/文件/事实都在
    assert client.get(f"/api/projects/{pid}").status_code == 200
    assert client.get(f"/api/projects/{pid}/files").json()[0]["id"] == fid
    assert client.get(f"/api/projects/{pid}/facts").json()

    r = client.delete(f"/api/projects/{pid}")
    assert r.status_code == 200 and r.json()["deleted"] == pid

    # 删除后：项目 404、列表里没有、文件 404
    assert client.get(f"/api/projects/{pid}").status_code == 404
    assert all(x["id"] != pid for x in client.get("/api/projects").json())
    assert client.get(f"/api/files/{fid}").status_code == 404

    # 关联表已清空
    with app.state.db.session() as conn:
        for table, col in (("files", "project_id"), ("documents", "project_id"), ("facts", "project_id"),
                           ("change_sets", "project_id"), ("chat_sessions", "project_id"),
                           ("chat_messages", "project_id")):
            n = conn.execute(f"SELECT COUNT(*) c FROM {table} WHERE {col}=?", (pid,)).fetchone()["c"]
            assert n == 0, f"{table} 仍有 {n} 行"

    # 磁盘：上传目录与缩略图已清理
    assert not upload_dir.exists()
    assert not list((data_dir / "previews").glob(f"{fid}_thumb*"))


def test_delete_missing_project_returns_404(app_and_client):
    _app, client = app_and_client
    r = client.delete("/api/projects/not-a-real-id")
    assert r.status_code == 404
