# syntax=docker/dockerfile:1
#
# Culprit 的**单镜像**部署产物：后端与前端 dist 在同一个镜像里，同一个进程。
#
# ## 为什么是单镜像
#
# FDE 在客户现场要接进一个集群，交付的东西越少越好 —— 一个 `docker run`、
# 一个端口、一个容器。前端与后端分开部署意味着现场要装两个东西、配两个
# 端口、还要求现场有 Ingress 会话保持与路径改写（那正是「接不进去」的
# 最常见原因）。
#
# 后端本来就能托管 `frontend/dist`（`app/infrastructure/web/spa.py`），
# 所以这里只是把那份产物放进镜像 —— 一个进程、一个源，CORS 与代理都不
# 需要。同源还消掉了 Cookie 的 SameSite 问题：前后端不同源时，会话
# Cookie 在跨站请求里发不出去，于是登录「看起来成功」但每个请求都是
# 401 —— 现场最常见的那个「装好了但用不了」。
#
# ## 四个阶段
#
#   frontend  构前端（需要 Node）
#   backend   装 Python 依赖（需要编译器）
#   tsh       取 Teleport 客户端二进制（`AUTH_PROVIDER=teleport` 要用）
#   runtime   只带运行时 + 两份产物（不需要 Node、不需要编译器）
#
# 分开的理由不是洁癖：Node 与编译工具链会让镜像大一倍以上，而运行期
# 一个都用不上。现场镜像小 = 拉得快 = 少等几分钟。
#
# ## 目录形状是**契约**，不是随手起的
#
# 镜像里的路径保持仓库的形状：`/app/backend/app` + `/app/frontend/dist`。
# 两处代码都靠这个形状：
#
# - `spa.py::_find_repo_root` 从 `backend/app/infrastructure/web/spa.py`
#   往上找**同时**含 `backend/app` 与 `frontend/` 的目录。镜像里若只有
#   `/app/app` 与 `/app/frontend/dist`，那个标记凑不齐 —— 于是后端**不**
#   托管前端，页面导航 404（而 API 正常，于是「装好了但页面打不开」）。
# - `settings.py` 的默认数据库路径是 `parents[2] / 'data' / 'app.db'`，
#   即 `backend/app/data/app.db`。形状变了，SQLite 库就落到别处。
#
# ## 只读与降权
#
# - `USER` 不是 root（uid 10001，固定值 —— 挂 volume 时属主对得上）。
# - 前端产物在**构建期**归 root，运行期只读 —— 运行期不需要写它。
# - SQLite 库与上传目录是唯一的可写点，挂在 volume 上。
#
# ## 不装的东西
#
# - `requirements-optional.txt`（历史日志后端）**不装**。默认安装保持
#   轻量；历史日志是可选能力，FDE 现场需要时再挂进去。
# - 编译工具（gcc）不留在 runtime 层。
# - 没有任何 Kubernetes 写操作的凭证 —— 只读边界由代码保证，不靠部署。

# ─────────────────────────────────────────────────────────────────────
# 阶段 1：前端
# ─────────────────────────────────────────────────────────────────────
FROM node:22-bookworm-slim AS frontend

WORKDIR /build

# 依赖清单先拷贝并安装：源码改动时这一层命中缓存重建，只有 lockfile 变了
# 才重装依赖。FDE 现场改一行 CSS 不该触发一次完整的依赖安装。
COPY frontend/package.json frontend/pnpm-lock.yaml* ./

# corepack 提供 pnpm，版本由 package.json 的 packageManager 字段钉死。
# 用 npm 装依赖会让解析结果与开发机不同（不同的 hoist 与 peer 规则）——
# 那正是「本地好好的，镜像里白屏」的一类原因。
RUN corepack enable \
 && corepack prepare pnpm@9.15.9 --activate \
 && pnpm install --frozen-lockfile

COPY frontend/ ./

# `types:gen` 需要一个活着的后端（它从 /openapi.json 生成类型），镜像构建
# 里没有 —— 所以这里用**已经生成好的** `src/api/types.gen.ts`。
# 它在仓库里（提交进版本库），不是构建产物。
RUN pnpm build


# ─────────────────────────────────────────────────────────────────────
# 阶段 2：后端依赖
# ─────────────────────────────────────────────────────────────────────
FROM python:3.13-slim-bookworm AS backend

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /wheels

# 只有依赖清单进这一层：源码改动不会让依赖重装。
COPY backend/requirements.txt ./
# JumpServer 认证插件随镜像构建安装（第三方 entry point 包，不在
# requirements.txt 里）；只读根文件系统下运行期不能补装。
COPY plugins/culprit-auth-jumpserver ./plugins/culprit-auth-jumpserver

# 二进制 wheel —— 需要编译（cryptography、asyncssh 的部分后端），所以在
# 这一层装 gcc，编译完的 wheel 带走，runtime 层不需要编译器。
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential \
 && rm -rf /var/lib/apt/lists/* \
 && pip wheel --wheel-dir /wheels -r requirements.txt \
 && pip wheel --wheel-dir /wheels --no-deps ./plugins/culprit-auth-jumpserver


# ─────────────────────────────────────────────────────────────────────
# 阶段 3：Teleport 客户端（`tsh`）
# ─────────────────────────────────────────────────────────────────────
#
# **为什么单独一个阶段。** `tsh` 是一个 140 MB 的静态二进制，而这个镜像
# 默认路径是 `credentials` —— 不用 Teleport 的现场不该为它付体积。所以它
# 在自己的阶段里取，runtime 只 `COPY` 一个文件：不用 Teleport 的部署可以用
# `--build-arg` 之外的变体绕开，而默认镜像里 Teleport 这条路是**通的**。
#
# **此前镜像里没有 tsh**，而 compose 是唯一文档化的部署路径、根文件系统又
# `read_only`（运行期装不进任何东西）—— 于是 `AUTH_PROVIDER=teleport` 在容器
# 里必然停在「服务端没有可用的 Teleport 客户端（tsh）」。那是一条配不出来的
# 路，不是一个「可选能力」。
FROM debian:bookworm-slim AS tsh

# 版本与校验和写死在这里：改版本要同时改两个 sha256，改错了构建会失败，
# 而不是把一个错的二进制装进镜像。
#
# 两个架构都要 —— Apple Silicon 与 Graviton 宿主上 `linux-amd64` 的 tsh
# 直接 `exec format error`。校验和来自 `cdn.teleport.dev` 的 `.sha256`
# （2026-12-30 取，teleport v18.11.10）。
ARG TELEPORT_VERSION=v18.11.10
ARG TELEPORT_SHA256_AMD64=1cc1c33cf0cb9ed9c215e595b5319fc6f4cb3d60e3f018e2154134c29826745c
ARG TELEPORT_SHA256_ARM64=5dd318a2ebbbb7ffff0d2ba665e5fd7d04c00faacd3b382a3ffc66e1b5e4b437

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*

RUN set -eux; \
    case "$(dpkg --print-architecture)" in \
      amd64) arch=amd64; want="$TELEPORT_SHA256_AMD64" ;; \
      arm64) arch=arm64; want="$TELEPORT_SHA256_ARM64" ;; \
      *) echo "no Teleport client for $(dpkg --print-architecture)" >&2; exit 1 ;; \
    esac; \
    url="https://cdn.teleport.dev/teleport-${TELEPORT_VERSION}-linux-${arch}-bin.tar.gz"; \
    curl -fsSL --retry 3 -o /tmp/tsh.tar.gz "$url"; \
    echo "$want  /tmp/tsh.tar.gz" | sha256sum -c -; \
    tar -xzf /tmp/tsh.tar.gz -C /tmp teleport/tsh; \
    install -m 0755 /tmp/teleport/tsh /usr/local/bin/tsh; \
    rm -rf /tmp/tsh.tar.gz /tmp/teleport


# ─────────────────────────────────────────────────────────────────────
# 阶段 4：运行时
# ─────────────────────────────────────────────────────────────────────
FROM python:3.13-slim-bookworm AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    # 端口在这里定死一份：EXPOSE、Compose 与文档都读它。
    CULPRIT_PORT=8002

# `tini` 当 PID 1：它转发 SIGTERM 并收养孙子进程。
#
# **优雅停机靠的就是这个。** 没有 init 时，PID 1 是 uvicorn，而 uvicorn
# 默认**不**转发信号 —— 容器收到 SIGTERM 后 uvicorn 收到，容器却要等
# 10 秒后被 SIGKILL。正在写的 SSE 日志流会被腰斩，正在进行的数据库事务
# 会回滚。
#
# `curl` 是 healthcheck 用的（见下），所以留在运行时层。
RUN apt-get update \
 && apt-get install -y --no-install-recommends tini curl \
 && rm -rf /var/lib/apt/lists/*

# `tsh`（Teleport 客户端）来自上面那个阶段 —— 校验和在那里核过。
#
# `AUTH_PROVIDER=teleport` 在容器里要能真的跑起来：根文件系统是只读的，
# 运行期装不进任何东西，所以它只能在构建期进镜像。
COPY --from=tsh /usr/local/bin/tsh /usr/local/bin/tsh

# 工作目录是 `/app/backend` —— `app` 包在那里。
#
# `python -m app.server` 从 `/app` 跑会找不到模块（No module named
# 'app'），因为 Python 把**当前目录**放进 sys.path，而 `app` 在
# `/app/backend/app`。而 `start.sh` 早就踩过同一个坑（它 cd 到 backend
# 再跑）。
WORKDIR /app/backend

COPY --from=backend /wheels /wheels
COPY backend/requirements.txt /tmp/requirements.txt

# `--no-index --find-links` 只从本地 wheel 装：不联网，不在运行期拉一个
# 与构建时不同的版本。现场离线是常态。
RUN pip install --no-index --find-links=/wheels -r /tmp/requirements.txt \
 && pip install --no-index --find-links=/wheels culprit-auth-jumpserver \
 && rm -rf /wheels /tmp/requirements.txt

# 后端代码 —— 保持仓库的目录形状（见文件头的「目录形状是契约」）。
#
# **`.dockerignore` 把这行要复制的目录里的 `data/` 除掉了** ——
# `backend/app/data/` 里有加密主密钥与 SQLite 库（`ai_providers` 表存着
# 封好的模型凭据）。没有那条排除时这两样真的进过镜像：旧的
# `culprit:latest` 里 `.secret_key` 与仓库里那把哈希相同。
# 删 `.dockerignore` 里那一行之前先读 `test_dockerignore.py`。
COPY backend/app /app/backend/app

# SQLite 库落在 `backend/app/data/`（settings.py 的默认路径）。
#
# 这个目录在镜像里是**空的** —— 它不该来自构建上下文（那会把本机的库与
# 主密钥烤进去）。下面的 mkdir 建出空目录，首次启动时由 settings 建表。

# 前端产物。
COPY --from=frontend /build/dist /app/frontend/dist

# 非 root 运行。
RUN groupadd --gid 10001 culprit \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin culprit \
 && mkdir -p /app/backend/app/data \
 && chown -R 10001:10001 /app/backend/app/data \
 && chmod 755 /app

# 可写点只有这里：SQLite 库与（将来）上传物。
#
# 路径与 `settings.py` 的默认值一致：`backend/app/data/`。
VOLUME ["/app/backend/app/data"]

USER 10001:10001

EXPOSE 8002

# Healthcheck。
#
# 打 `/healthz`（不是 `/`）—— 根路径要回 SPA 的 index.html，而那要求
# 前端产物在位；`/healthz` 是后端自己的路由，不依赖前端。
#
# `--fail` 让非 2xx 算失败。`curl -f` 在 404 上也返回非 0，所以「后端在
# 跑但路由错了」也会被判为不健康 —— 那是应该被发现的。
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${CULPRIT_PORT}/healthz" || exit 1

# `tini` 在最前面：它是 PID 1，负责转发信号与收养孙子进程。
# `-g` 让信号发给整个进程组（uvicorn 起的 worker 与它自己）。
ENTRYPOINT ["/usr/bin/tini", "-g", "--"]
CMD ["python", "-m", "app.server", "--host", "0.0.0.0", "--port", "8002"]
