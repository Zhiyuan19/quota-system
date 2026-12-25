"""预算生成工具必须把「临时部署口径」传给脚本。

2026-11-13 线上问题：用户在对话里确认了「临时部署计入」，也调了
`quota_set_temp_policy(include)`，但生成出来的表三甲没有临时机房段落、
也没有拆除行 —— 因为 `quota_generate_budget` 调子进程时压根没传 `--temp-policy`，
脚本默认取 `exclude`。会话里的 `temp_policy` 成了摆设。
"""
import asyncio
import json
from types import SimpleNamespace



def _mod():
    """延迟导入：避免 pytest 收集阶段就把 app.agent.hermes.tools.quota 加载进来，
    与那些 sys.path 指向 app/agent/hermes 的测试（顶层 tools.quota）产生双包冲突。"""
    import app.agent.hermes.tools.quota.quota_budget as mod
    return mod


def _run(coro):
    return asyncio.run(coro)


def _fake_session(tmp_path, policy):
    f = tmp_path / "rack.xlsx"
    f.write_bytes(b"not a real xlsx")
    return SimpleNamespace(
        id=1,
        file_path=str(f),
        project_name="测试项目",
        temp_policy=policy,
        equipment_confirmed=[{"name": "GPU 服务器", "quantity": 1, "_confirmed": True}],
        materials_raw=[],
        materials_confirmed={},
        odf_summary={},
        status="questioning",
    )


def _capture(monkeypatch):
    """拦掉子进程，只记下命令行；stdout 按 temp-policy 模拟真实脚本的打印。"""
    box = {}

    class FakeProc:
        returncode = 0
        stderr = ""

        def __init__(self, include: bool):
            self.stdout = ("  [临时部署] 清单 16 项，共 101 台 → ['A1栋4F综合机房12']\n"
                           if include else "")

    def fake_run(cmd, **kw):
        box["cmd"] = cmd
        include = "--temp-policy" in cmd and cmd[cmd.index("--temp-policy") + 1] == "include"
        return FakeProc(include)

    monkeypatch.setattr(_mod().subprocess, "run", fake_run)
    return box


def _patch_ctx(monkeypatch, session):
    class FakeDB:
        async def flush(self):
            return None

        async def execute(self, *a, **kw):
            class R:
                def scalars(self):
                    return self

                def all(self):
                    return []

            return R()

        def add(self, *a, **kw):
            return None

    m = _mod()
    monkeypatch.setattr(m, "db_ctx", SimpleNamespace(get=lambda: FakeDB()))
    monkeypatch.setattr(m, "session_ctx", SimpleNamespace(get=lambda: session))
    monkeypatch.setattr(m, "install_methods_ctx", SimpleNamespace(get=lambda: []))


def test_include_policy_is_passed_to_script(tmp_path, monkeypatch):
    session = _fake_session(tmp_path, "include")
    _patch_ctx(monkeypatch, session)
    box = _capture(monkeypatch)

    res = json.loads(_run(_mod()._generate_budget({})))

    cmd = box["cmd"]
    assert "--temp-policy" in cmd
    assert cmd[cmd.index("--temp-policy") + 1] == "include"
    # 临时清单只能从原图纸读，--rack 必须在
    assert "--rack" in cmd
    assert res["temp_policy"] == "include"
    assert "A1栋4F综合机房12" in res["temp_deployment"]


def test_exclude_policy_when_not_confirmed(tmp_path, monkeypatch):
    session = _fake_session(tmp_path, "")
    _patch_ctx(monkeypatch, session)
    box = _capture(monkeypatch)

    res = json.loads(_run(_mod()._generate_budget({})))

    cmd = box["cmd"]
    assert cmd[cmd.index("--temp-policy") + 1] == "exclude"
    assert res["temp_policy"] == "exclude"
    assert "exclude" in res["temp_deployment"]


def test_returns_temp_note_so_model_need_not_guess(tmp_path, monkeypatch):
    """工具回包里要带临时部署实际计列情况，模型才不会自己去猜/去查映射表。"""
    session = _fake_session(tmp_path, "include")
    _patch_ctx(monkeypatch, session)
    _capture(monkeypatch)

    res = json.loads(_run(_mod()._generate_budget({})))
    assert res["ok"] is True
    assert "101 台" in res["temp_deployment"]
