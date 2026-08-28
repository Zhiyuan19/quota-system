#!/bin/sh
# quota backend 启动前的数据初始化脚本
# 逻辑:
#  1. /app/data/quota.db 不存在            → 从镜像模板复制(全新部署)
#  2. 存在 但 quota_entries 表缺失/为空     → 视为损坏空库, 用模板覆盖(升级自愈)
#  3. 存在 且有定额数据                     → 保留(正常数据, 不动)
set -e

DATA_DIR="/app/data"
DB="$DATA_DIR/quota.db"
TEMPLATE="/app/quota.db.bak"

mkdir -p "$DATA_DIR/uploads"

if [ ! -f "$DB" ]; then
  cp "$TEMPLATE" "$DB"
  echo "[init] 已从镜像模板初始化 quota.db (全新部署)"
  exit 0
fi

# 已存在 → 检查定额数据完整性
# 用 python 检测 quota_entries 表行数(避免依赖 sqlite3 CLI)
QUOTA_COUNT=$(python - <<'PYEOF'
import sqlite3, sys
try:
    conn = sqlite3.connect("/app/data/quota.db")
    n = conn.execute("SELECT COUNT(*) FROM quota_entries").fetchone()[0]
    print(n)
except Exception:
    print("-1")
PYEOF
)

case "$QUOTA_COUNT" in
  ""|"-1"|"0")
    echo "[init] quota.db 存在但定额数据为空(旧版残留空库), 用镜像模板覆盖重建"
    cp "$TEMPLATE" "$DB"
    ;;
  *)
    echo "[init] quota.db 已有定额数据 ($QUOTA_COUNT 条), 保留现有数据"
    ;;
esac
