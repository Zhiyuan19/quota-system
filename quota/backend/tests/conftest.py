"""pytest 共享配置: 必须在所有 app 模块导入前隔离 DATA_DIR。

放在 tests/conftest.py, pytest 收集任何测试模块之前先执行本文件。
"""
import os
import tempfile

# 仅当外部未显式指定时才隔离(便于容器内联调试)
if "QUOTA_KEEP_DB" not in os.environ:
    os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="quota-pytest-"))
# 测试默认关闭 SMTP(功能关闭场景), 开启场景在测试内 monkeypatch
os.environ.setdefault("SMTP_HOST", "smtp.invalid")
