#!/usr/bin/env bash
# 一键跑前端 E2E。等价于 `python3 -m pytest -q`，只是先做可用性自检。
set -euo pipefail
cd "$(dirname "$0")"

echo "== 依赖自检（必须是系统 python3，不是 backend/.venv）=="
python3 - <<'PY'
import importlib.metadata as m
import sys

print("python", sys.version.split()[0])
for pkg in ("pytest", "playwright", "PyJWT"):
    try:
        print(f"  {pkg} {m.version(pkg)}")
    except Exception:
        print(f"  {pkg} 缺失！")
PY

echo "== 真实数据源自检（隔离后端会把它复制到 tmp）=="
if [ ! -f ../data/quota.db ]; then
  echo "缺少 ../data/quota.db"; exit 1
fi
ls -l ../data/quota.db

echo "== 跑测试 =="
exec python3 -m pytest -q "$@"
