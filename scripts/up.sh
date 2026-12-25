#!/usr/bin/env bash
#
# Culprit 现场接入的**一条命令**：准备 .env、起容器、等到健康。
#
#   bash scripts/up.sh                      # kubeconfig 用 .env 里的值
#   bash scripts/up.sh ~/deploy/kubeconfig  # 用参数给的路径
#
# 它把 DEPLOY.md「三条命令」里那两步手写的换成可复核的一次执行：
#
#   cp .env.example .env      →  生成 API_TOKEN（32 字节随机）并写进 .env
#   $EDITOR .env              →  kubeconfig 路径从参数/环境变量取，校验文件存在
#   docker compose up -d      →  起之前先看端口，起来之后等 healthy
#
# ## 它**不**做什么
#
# - **不创建 ServiceAccount**。那要在客户集群上跑三条 kubectl 命令，需要
#   集群凭证 —— 这个脚本只碰本机文件与 Docker。
# - **不重写已有 .env**。已填的令牌与其它配置原样保留，只补空掉的必填项。
# - **不改 .env 之外的任何文件**。
#
# ## 退出码
#
#   0  已起好且 healthy
#   1  端口被别的进程占着，或 compose up 失败 / 容器没起来
#   2  缺 docker / 缺 compose / kubeconfig 路径不存在或不可读
#   3  容器起来了但不健康，或等健康超时
#
# 详细的分步说明在 DEPLOY.md。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/.env"
ENV_EXAMPLE="$ROOT/.env.example"
COMPOSE_FILE="$ROOT/docker-compose.yml"
HOST_PORT="${CULPRIT_HOST_PORT:-8002}"
WAIT_SECONDS=120

say()  { printf '==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
die()  { printf '!! %s\n' "$*" >&2; exit "${2:-1}"; }

# 令牌生成：python3 → openssl → /dev/urandom。现场机器不一定有 python3，
# 而为了生成一个随机串让整个接入停住是不值得的。
make_token() {
  if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
  elif command -v openssl >/dev/null 2>&1; then
    openssl rand -base64 32 | tr '+/' '-_' | tr -d '=\n'
  else
    head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n'
  fi
}

# 把 .env 里某个键的值原样取出来（去掉首尾的引号与空白）。不 eval。
env_value() {
  grep -E "^[[:space:]]*$1=" "$ENV_FILE" | head -1 | cut -d= -f2- \
    | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^["'\'']//' -e 's/["'\'']$//'
}

# 把某个键写成给定值：替换第一处，没有就追加。只动那一行。
env_set() {
  local key="$1" val="$2" tmp
  tmp="$(mktemp)"
  awk -v k="$key" -v v="$val" '
    BEGIN{done=0}
    $0 ~ "^[[:space:]]*" k "=" && !done { print k "=" v; done=1; next }
    { print }
    END { if (!done) print k "=" v }
  ' "$ENV_FILE" > "$tmp"
  mv "$tmp" "$ENV_FILE"
  chmod 600 "$ENV_FILE"
}

# ── 前置：docker 与 compose ────────────────────────────────────────────
command -v docker >/dev/null 2>&1 || die "找不到 docker —— 这个脚本只走 Compose 那条路（见 DEPLOY.md）" 2
docker compose version >/dev/null 2>&1 || die "docker compose 不可用（需要 Compose v2）" 2
[ -f "$COMPOSE_FILE" ] || die "找不到 $COMPOSE_FILE —— 请在仓库根跑这个脚本" 2

# ── 端口：被别的进程占着就别往下走了 ───────────────────────────────────
# Compose 会自己报端口冲突，但那是容器创建之后的错 —— 现场看到的是
# 「up 了一下又退出」，而不是「8002 被谁占了」。先看，先说人话。
#
# lsof 在精简的 Linux 上可能没有：退化成 ss，两个都没有就跳过这一步
# （交给 compose 报错），不要因为「查端口」这个辅助动作让脚本挂掉。
port_owner() {
  if command -v lsof >/dev/null 2>&1; then
    lsof -nP -iTCP:"$HOST_PORT" -sTCP:LISTEN 2>/dev/null \
      | awk 'NR==2{print $1" (pid "$2")"}'
  elif command -v ss >/dev/null 2>&1; then
    ss -ltnp 2>/dev/null | awk -v p=":$HOST_PORT" '$4 ~ p"$" {print $6}'
  fi
}
owner="$(port_owner || true)"
if [ -n "$owner" ]; then
  note "端口 $HOST_PORT 已被 $owner 占用"
  die "换一个端口：CULPRIT_HOST_PORT=9000 bash scripts/up.sh   （或停掉占用者）" 1
fi

# ── .env：已存在就保留，只补空的必填项 ─────────────────────────────────
ENV_CREATED=0
if [ -f "$ENV_FILE" ]; then
  say ".env 已存在 —— 保留，只补空掉的必填项"
else
  [ -f "$ENV_EXAMPLE" ] || die "找不到 $ENV_EXAMPLE" 2
  cp "$ENV_EXAMPLE" "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  ENV_CREATED=1
  say "已从 .env.example 创建 .env（权限 600）"
fi

api_token="$(env_value API_TOKEN)"
if [ -z "$api_token" ]; then
  api_token="$(make_token)"
  env_set API_TOKEN "$api_token"
  say "已生成 API_TOKEN 写入 .env —— 登录时用这个值："
  note "$api_token"
else
  note "API_TOKEN 已设置（不打印）"
fi

# ── kubeconfig 路径：参数 > 环境变量 > .env 里的值 ─────────────────────
#
# 顺序是故意的。.env.example 里带了一个 `./deploy/kubeconfig` 默认值，
# 如果 .env 的值优先于参数，那「按提示传路径」永远不会生效 —— 用户照着
# 报错去做，得到的还是同一条报错。
env_kube="$(env_value KUBECONFIG_HOST_PATH)"
if [ $# -ge 1 ] && [ -n "$1" ]; then
  kube_path="$1"; kube_source="参数"
elif [ -n "${KUBECONFIG_HOST_PATH:-}" ]; then
  kube_path="$KUBECONFIG_HOST_PATH"; kube_source="KUBECONFIG_HOST_PATH"
else
  kube_path="${env_kube:-./deploy/kubeconfig}"; kube_source=".env"
fi

case "$kube_path" in
  \~/*) kube_path="$HOME/${kube_path#\~/}" ;;
esac
# 相对路径按仓库根解析（与 compose 里 source: ${KUBECONFIG_HOST_PATH:-./deploy/kubeconfig} 一致）。
case "$kube_path" in
  /*) kube_abs="$kube_path" ;;
  *)  kube_abs="$ROOT/${kube_path#./}" ;;
esac

if [ ! -f "$kube_abs" ]; then
  note "找不到 kubeconfig（来源：${kube_source}）：${kube_abs}"
  note "先把客户集群的只读凭证放好（三条 kubectl 命令见 DEPLOY.md 第一步），或传路径："
  die "bash scripts/up.sh /abs/path/to/kubeconfig" 2
fi
[ -r "$kube_abs" ] || die "kubeconfig 不可读：$kube_abs" 2
note "kubeconfig（来源：${kube_source}）：${kube_abs}"

# .env 里那一行要写的是**生效的那个**路径。参数或环境变量覆盖了它时必须写
# 回去 —— compose 的 bind source 读的是 .env，不写回去就是「脚本检查的是 A，
# 容器挂的是 B」，而那正是 DEPLOY.md 自己点名的那个坑。
if [ "$env_kube" != "$kube_path" ]; then
  env_set KUBECONFIG_HOST_PATH "$kube_path"
  say "已把 KUBECONFIG_HOST_PATH=$kube_path 写进 .env"
fi

# ── 起 ─────────────────────────────────────────────────────────────────
say "docker compose up -d"
( cd "$ROOT" && docker compose up -d ) || die "docker compose up 失败（上面是它的输出）" 1

# ── 等健康 ─────────────────────────────────────────────────────────────
# docker 的 State.Health 是唯一可信的「起好了没有」：compose 的 healthy
# 列就是它。curl 打 /healthz 成功不代表那个容器就是我们刚起的。
say "等健康（最多 ${WAIT_SECONDS}s）"
deadline=$(( $(date +%s) + WAIT_SECONDS ))
status=""
while [ "$(date +%s)" -lt "$deadline" ]; do
  status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' culprit 2>/dev/null || echo missing)"
  case "$status" in
    healthy|unhealthy|exited|dead) break ;;
  esac
  sleep 2
done

case "$status" in
  healthy)
    say "起来了 —— http://127.0.0.1:${HOST_PORT}"
    note "浏览器打开后用集群凭据登录（AUTH_PROVIDER）；.env 里的 API_TOKEN 是脚本用的 Bearer 闸"
    if [ "$ENV_CREATED" = "1" ]; then
      note "本次新建了 .env（里面是刚生成的令牌，记下来）"
    fi
    ;;
  unhealthy)
    printf '!! 容器起来了但不健康 —— 看它自己的输出：\n' >&2
    ( cd "$ROOT" && docker compose logs culprit | tail -30 ) >&2 || true
    exit 3
    ;;
  exited|dead|missing)
    printf '!! 容器没起来（状态：%s）—— 上面是 compose 的输出\n' "$status" >&2
    ( cd "$ROOT" && docker compose logs culprit | tail -30 ) >&2 || true
    exit 1
    ;;
  *)
    printf '!! 等了 %ss 还没 healthy（当前：%s）\n' "$WAIT_SECONDS" "$status" >&2
    ( cd "$ROOT" && docker compose logs culprit | tail -30 ) >&2 || true
    exit 3
    ;;
esac
