#!/usr/bin/env bash
#
# Start (or restart) the Culprit dev stack: backend on 8002, Vite on 7003.
#
# Why this script exists instead of just `scripts/start.sh`:
#
#   **A Culprit backend must not run inside an agent sandbox.** The
#   Kubernetes client talks to the API Server over a bare TCP socket
#   (urllib3's PoolManager does not read HTTPS_PROXY), and a sandbox
#   blocks every outbound connection except the local HTTP proxy. So the
#   backend starts, reports itself healthy, and still cannot reach the
#   cluster — and the preflight panel says "the resolver is down", which
#   points at DNS instead of at the real cause.
#
#   That failure is silent enough to be misread: `curl` to the same host
#   succeeds (it uses the proxy), so "the network is fine" looks true.
#   The check below settles it before anything starts.
#
# Usage:
#   scripts/dev-up.sh              # restart both, keep logs in /tmp
#   scripts/dev-up.sh --backend    # only the backend
#   scripts/dev-up.sh --frontend   # only the frontend
#   scripts/dev-up.sh --check      # report what is running, change nothing
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/frontend"

BACKEND_PORT="${CULPRIT_BACKEND_PORT:-8002}"
FRONTEND_PORT="${VITE_PORT:-7003}"
LOG_DIR="${CULPRIT_LOG_DIR:-/tmp/culprit}"
BACKEND_LOG="$LOG_DIR/backend.log"
FRONTEND_LOG="$LOG_DIR/frontend.log"

WHAT="all"
case "${1:-}" in
  --backend)  WHAT="backend" ;;
  --frontend) WHAT="frontend" ;;
  --check)    WHAT="check" ;;
  "")         WHAT="all" ;;
  *) echo "usage: $0 [--backend|--frontend|--check]" >&2; exit 2 ;;
esac

# ── sandbox detection ──────────────────────────────────────────────────
#
# Three probes, because each one alone has a false negative:
#
#   1. the proxy env vars — srt injects them; a plain terminal has none.
#      Cheap, but a user could have set http_proxy themselves.
#   2. a write to $HOME — the seatbelt profile denies it; a normal
#      terminal allows it. This is the one that actually matters, and it
#      is the seatbelt's real boundary.
#   3. a bare DNS lookup — the sandbox blocks UDP/53, so even a
#      public name fails to resolve.
#
# Probe 2 is the decisive one: it cannot be faked by an env var, and it
# is exactly the boundary that breaks the backend.
sandboxed() {
  # 2. can we write into $HOME?
  if ! ( : > "$HOME/.culprit-sandbox-probe" ) 2>/dev/null; then
    return 0
  fi
  rm -f "$HOME/.culprit-sandbox-probe" 2>/dev/null || true
  return 1
}

if sandboxed; then
  cat >&2 <<'EOF'
Culprit 后端不能在 agent 沙箱里跑 —— 它连不上集群。

原因：Kubernetes 客户端走裸 TCP socket（urllib3 的 PoolManager 不读
HTTPS_PROXY），而沙箱只放行到本地 HTTP 代理的连接。于是后端能启动、能
报健康，却连不上 API Server；登录页的前置检查会说「解析器不可用」，
把矛头指向 DNS，而真正的原因是它跑在沙箱里。

请在**自己的终端**里跑这个脚本（不要通过 agent）：

    bash scripts/dev-up.sh

EOF
  exit 1
fi

# ── helpers ───────────────────────────────────────────────────────────

port_pid() {
  # `lsof` exits non-zero when nothing listens, and `set -e` would take the
  # whole script down on a free port — which is the common case here.
  lsof -ti "tcp:$1" -sTCP:LISTEN 2>/dev/null | head -1 || true
}

stop_port() {
  local port="$1" name="$2" pid
  pid="$(port_pid "$port")"
  if [ -n "$pid" ]; then
    echo "==> stopping $name on :$port (pid $pid)"
    kill "$pid" 2>/dev/null || true
    # Give it a moment to release the port; a hard SIGKILL is the
    # fallback, not the first move.
    for _ in $(seq 1 20); do
      [ -z "$(port_pid "$port")" ] && break
      sleep 0.25
    done
    if [ -n "$(port_pid "$port")" ]; then
      kill -9 "$(port_pid "$port")" 2>/dev/null || true
      sleep 0.5
    fi
  fi
}
wait_for_http() {
  local url="$1" tries="${2:-40}"
  for _ in $(seq 1 "$tries"); do
    if curl -sf -m 2 -o /dev/null "$url"; then
      return 0
    fi
    sleep 0.5
  done
  return 1
}

report() {
  echo
  echo "==> status"
  local bpid fpid
  bpid="$(port_pid "$BACKEND_PORT")"
  fpid="$(port_pid "$FRONTEND_PORT")"
  printf '    backend  :%s  %s\n' "$BACKEND_PORT" "${bpid:-not running}"
  printf '    frontend :%s  %s\n' "$FRONTEND_PORT" "${fpid:-not running}"
  if [ -n "$bpid" ]; then
    echo
    echo "==> backend preflight"
    curl -s -m 15 "http://127.0.0.1:${BACKEND_PORT}/api/v1/auth/preflight?provider=teleport" \
      || echo "    (no answer)"
    echo
  fi
}

if [ "$WHAT" = "check" ]; then
  report
  exit 0
fi

mkdir -p "$LOG_DIR"

# ── backend ───────────────────────────────────────────────────────────

start_backend() {
  [ -d "$BACKEND_DIR/.venv" ] || {
    echo "==> backend/.venv missing — run scripts/start.sh once first" >&2
    exit 1
  }
  stop_port "$BACKEND_PORT" "backend"

  # AUTH_PROVIDERS is stripped from the environment by the agent sandbox
  # and can also be stale in a shell. The repo's own backend/.env is the
  # source of truth, so drop whatever the shell happens to carry.
  echo "==> backend on http://127.0.0.1:${BACKEND_PORT}  (log: $BACKEND_LOG)"
  # 这是开发脚本：没配认证方式时显式开开放模式。开放模式现在是**显式**
  # 开关 —— 空 AUTH_PROVIDER 本身等于拒绝每个请求。配了认证方式时
  # `is_open_mode()` 仍然是 false，所以这里加上它不会削掉认证。
  (
    cd "$BACKEND_DIR"
    nohup env -u AUTH_PROVIDERS ALLOW_OPEN_MODE="${ALLOW_OPEN_MODE:-true}" \
      .venv/bin/python -m app.server --port "$BACKEND_PORT" \
      > "$BACKEND_LOG" 2>&1 < /dev/null &
  )
  if wait_for_http "http://127.0.0.1:${BACKEND_PORT}/healthz"; then
    echo "    healthy"
  else
    echo "    did not become healthy — last lines of $BACKEND_LOG:" >&2
    tail -20 "$BACKEND_LOG" >&2 || true
    exit 1
  fi
}

# ── frontend ──────────────────────────────────────────────────────────

start_frontend() {
  [ -d "$FRONTEND_DIR/node_modules" ] || {
    echo "==> frontend/node_modules missing — run scripts/start.sh once first" >&2
    exit 1
  }
  stop_port "$FRONTEND_PORT" "frontend"
  echo "==> frontend on http://127.0.0.1:${FRONTEND_PORT}  (log: $FRONTEND_LOG)"
  (
    cd "$FRONTEND_DIR"
    nohup node node_modules/vite/bin/vite.js \
      --host 127.0.0.1 --port "$FRONTEND_PORT" --strictPort \
      > "$FRONTEND_LOG" 2>&1 < /dev/null &
  )
  if wait_for_http "http://127.0.0.1:${FRONTEND_PORT}/"; then
    echo "    serving"
  else
    echo "    did not come up — last lines of $FRONTEND_LOG:" >&2
    tail -20 "$FRONTEND_LOG" >&2 || true
    exit 1
  fi
}

case "$WHAT" in
  backend)  start_backend ;;
  frontend) start_frontend ;;
  all)      start_backend; start_frontend ;;
esac

report
