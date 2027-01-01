#!/usr/bin/env bash
# Culprit 一键启动：一次命令，起前后端两个进程（开发形态）；
# 生产形态用 `bash scripts/start.sh --prod` 只起后端（单进程托管 dist）。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"
MODE="${1:-dev}"
PORT="${2:-8002}"

if [ ! -d "$BACKEND_DIR/.venv" ]; then
  echo "==> python -m venv backend/.venv"
  python3 -m venv "$BACKEND_DIR/.venv"
fi

# shellcheck source=/dev/null
source "$BACKEND_DIR/.venv/bin/activate"
if [ ! -f "$BACKEND_DIR/.venv/lib/python3.13/site-packages/fastapi/__init__.py" ] \
  && [ ! -f "$BACKEND_DIR/.venv/lib/python3.14/site-packages/fastapi/__init__.py" ]; then
  echo "==> pip install -r requirements.txt"
  pip install -q -r "$BACKEND_DIR/requirements.txt"
fi

if [ ! -f "$BACKEND_DIR/.env" ]; then
  echo "==> cp backend/.env.example backend/.env"
  cp "$BACKEND_DIR/.env.example" "$BACKEND_DIR/.env"
fi

# 这是一键本地开发脚本：默认走开放模式（不需要登录）。开放模式现在是
# **显式**开关 —— 空 AUTH_PROVIDER 本身等于拒绝每个请求（401）。这里只在
# 本地 .env 里、而且只在没配认证方式时写上它；部署形态照旧自己配。
if ! grep -qE '^[[:space:]]*(AUTH_PROVIDER|AUTH_PROVIDERS|API_TOKEN)=' "$BACKEND_DIR/.env" \
   && ! grep -qE '^[[:space:]]*ALLOW_OPEN_MODE=' "$BACKEND_DIR/.env"; then
  echo 'ALLOW_OPEN_MODE=true' >> "$BACKEND_DIR/.env"
  echo "==> 本地开发：写入 ALLOW_OPEN_MODE=true（开放模式；联网部署请改配 AUTH_PROVIDER）"
fi

if [ ! -f "$FRONTEND_DIR/.env" ]; then
  echo "VITE_API_PROXY=http://127.0.0.1:${PORT}" > "$FRONTEND_DIR/.env"
  echo "==> wrote frontend/.env (VITE_API_PROXY=http://127.0.0.1:${PORT})"
fi

if [ "$MODE" = "--prod" ]; then
  echo "==> pnpm install && pnpm build (frontend)"
  (cd "$FRONTEND_DIR" && pnpm install && pnpm build)
  echo "==> backend (single process, serving frontend/dist) on http://127.0.0.1:${PORT}"
  # cd 到 backend 再起：`app` 是后端的包，从仓库根跑 python -m app.server
  # 找不到它（ModuleNotFoundError: No module named 'app'）。开发形态那行
  # 本来就 cd 了，只有这个分支漏了 —— 于是 README 里「一条命令起单进程」
  # 那条路是断的。
  cd "$BACKEND_DIR"
  exec python -m app.server --port "$PORT"
fi

# 开发形态：后端 8002 + 前端 7004（vite 自动避开占用）。
if [ ! -d "$FRONTEND_DIR/node_modules" ]; then
  echo "==> pnpm install (frontend)"
  (cd "$FRONTEND_DIR" && pnpm install)
fi

echo "==> backend on http://127.0.0.1:${PORT}"
echo "==> frontend (vite dev) on http://127.0.0.1:7004"
(cd "$BACKEND_DIR" && python -m app.server --port "$PORT" > /tmp/culprit-backend.log 2>&1) &
BACKEND_PID=$!
trap 'kill "$BACKEND_PID" 2>/dev/null || true' EXIT INT TERM
(cd "$FRONTEND_DIR" && pnpm dev)
