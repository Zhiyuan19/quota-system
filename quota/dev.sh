#!/usr/bin/env bash
# quota 本地开发一键启停（在 WSL Ubuntu-22.04 内运行）
#
#   ./dev.sh start     启动后端(8000) + 前端(5173)
#   ./dev.sh stop      停止两者
#   ./dev.sh restart   重启
#   ./dev.sh status    查看端口与进程
#   ./dev.sh logs      跟踪两边日志
#
# 前端必须用 nvm 里的 Node 22：系统 /usr/bin/node 是 v12，Vite 8 起不来。
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"
NODE_BIN="$HOME/.nvm/versions/node/v22.23.2/bin"
LOG_DIR="${TMPDIR:-/tmp}"
BACKEND_LOG="$LOG_DIR/quota-backend.log"
FRONTEND_LOG="$LOG_DIR/quota-frontend.log"

BACKEND_PORT=8000
FRONTEND_PORT=5173

port_pid() { ss -ltnp 2>/dev/null | awk -v p=":$1" '$4 ~ p {print}' | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2; }

start_backend() {
  if [ -n "$(port_pid "$BACKEND_PORT")" ]; then
    echo "后端已在 ${BACKEND_PORT}（pid=$(port_pid "$BACKEND_PORT")），跳过"
    return
  fi
  cd "$BACKEND_DIR" || exit 1
  setsid nohup ./.venv/bin/python -m uvicorn app.main:app \
    --host 0.0.0.0 --port "$BACKEND_PORT" < /dev/null > "$BACKEND_LOG" 2>&1 &
  for _ in $(seq 1 40); do
    sleep 1
    if curl -sf -m 2 "http://127.0.0.1:${BACKEND_PORT}/api/health" > /dev/null; then
      echo "后端就绪  http://localhost:${BACKEND_PORT}  (log: $BACKEND_LOG)"
      return
    fi
  done
  echo "后端起不来，看日志：$BACKEND_LOG"; tail -20 "$BACKEND_LOG"
}

start_frontend() {
  if [ -n "$(port_pid "$FRONTEND_PORT")" ]; then
    echo "前端已在 ${FRONTEND_PORT}（pid=$(port_pid "$FRONTEND_PORT")），跳过"
    return
  fi
  if [ ! -x "$NODE_BIN/node" ]; then
    echo "找不到 Node 22：$NODE_BIN（试 nvm install 22）"; return 1
  fi
  cd "$FRONTEND_DIR" || exit 1
  if [ ! -d node_modules ]; then
    echo "前端依赖缺失，先装：cd frontend && $NODE_BIN/npm install"
    return 1
  fi
  PATH="$NODE_BIN:$PATH" setsid nohup "$NODE_BIN/node" node_modules/vite/bin/vite.js \
    --host 0.0.0.0 --port "$FRONTEND_PORT" < /dev/null > "$FRONTEND_LOG" 2>&1 &
  for _ in $(seq 1 40); do
    sleep 1
    if curl -sf -m 2 "http://127.0.0.1:${FRONTEND_PORT}/" > /dev/null; then
      echo "前端就绪  http://localhost:${FRONTEND_PORT}  (log: $FRONTEND_LOG)"
      return
    fi
  done
  echo "前端起不来，看日志：$FRONTEND_LOG"; tail -20 "$FRONTEND_LOG"
}

stop_all() {
  for p in "$BACKEND_PORT" "$FRONTEND_PORT"; do
    pid="$(port_pid "$p")"
    if [ -n "$pid" ]; then
      kill "$pid" 2>/dev/null && echo "已停止 :$p (pid=$pid)"
    else
      echo ":$p 未在运行"
    fi
  done
}

status_all() {
  echo "── 进程 ──"
  pgrep -af "uvicorn app.main|vite.js" | sed 's/^/  /' || echo "  （无）"
  echo "── 端口 ──"
  ss -ltnp 2>/dev/null | grep -E ":($BACKEND_PORT|$FRONTEND_PORT)\b" | sed 's/^/  /' || echo "  （无监听）"
  echo "── 探活 ──"
  echo -n "  backend  /api/health: "
  curl -s -m 3 "http://127.0.0.1:${BACKEND_PORT}/api/health" || echo "无响应"
  echo -n "  frontend /:           "
  curl -s -o /dev/null -w "HTTP %{http_code}\n" -m 3 "http://127.0.0.1:${FRONTEND_PORT}/" || echo "无响应"
}

case "${1:-start}" in
  start)   start_backend; start_frontend ;;
  stop)    stop_all ;;
  restart) stop_all; sleep 2; start_backend; start_frontend ;;
  status)  status_all ;;
  logs)    tail -n 40 -f "$BACKEND_LOG" "$FRONTEND_LOG" ;;
  *)       echo "用法: $0 {start|stop|restart|status|logs}"; exit 1 ;;
esac
