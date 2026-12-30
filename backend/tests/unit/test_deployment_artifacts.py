"""部署产物的**契约**测试。

## 为什么要有这个

Dockerfile 与 docker-compose.yml 是**代码**，但它们不在 Python 的测试
覆盖范围里 —— 于是它们会悄悄漂：

- 有人把 `USER root` 加回去（为了「让挂载好写」），容器就又能写宿主
  的文件了，而没有任何测试会红。
- 有人把 kubeconfig 的 `:ro` 去掉，为了「让 exec 插件能用」—— 而
  exec 插件要的就是**读**。
- 有人把 healthcheck 删掉，于是 `docker compose ps` 永远显示
  `Up` 而没有 `healthy`，现场看不出「起好了没有」。
- 有人改了目录形状（`/app/app` 而不是 `/app/backend/app`），后端就
  不托管前端了 —— 页面导航 404 而 API 正常，症状是「装好了但页面打不开」。

这些都不是「看起来不对」而是**行为变了**。所以用测试钉住。

## 读文件还是解析 YAML

读文本 + 断言关键行。YAML 解析器在这个仓库里不是依赖（后端不装
pyyaml），而为一个测试引入一个依赖不划算 —— 而这些断言本来就是关于
**那几行字**的（「有没有 `USER 10001`」），不是关于 YAML 语义的。

`docker compose config` 的**真**校验由另一条测试跑（它需要 docker）。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = ROOT / "Dockerfile"
COMPOSE = ROOT / "docker-compose.yml"
ENV_EXAMPLE = ROOT / ".env.example"
DEPLOY_DOC = ROOT / "DEPLOY.md"


@pytest.fixture(scope="module")
def dockerfile() -> str:
    if not DOCKERFILE.is_file():
        pytest.skip("no Dockerfile in this checkout")
    return DOCKERFILE.read_text()


@pytest.fixture(scope="module")
def compose() -> str:
    if not COMPOSE.is_file():
        pytest.skip("no docker-compose.yml in this checkout")
    return COMPOSE.read_text()


# ── 降权 ───────────────────────────────────────────────────────────────


def test_the_image_does_not_run_as_root(dockerfile):
    """容器不以 root 运行。

    一个 root 容器 + 客户集群的只读 kubeconfig = 凭证在容器逃逸时直接
    被读走。uid 固定（10001）而不是随机的 —— 挂 volume 时属主要能对上。
    """
    assert re.search(r"^USER\s+\d+:\d+", dockerfile, re.M), (
        "the image must declare a numeric USER (not root)"
    )
    assert not re.search(r"^USER\s+root", dockerfile, re.M)


def test_the_uid_is_fixed_so_volume_ownership_matches(dockerfile):
    assert "10001" in dockerfile


def test_the_container_drops_all_capabilities(compose):
    """服务不需要任何一种 capability。

    `no-new-privileges` 一起上：它让 setuid 二进制无法提权。
    """
    assert "no-new-privileges:true" in compose
    assert re.search(r"cap_drop:\s*\n\s*-\s*ALL", compose)


# ── 只读挂载 ───────────────────────────────────────────────────────────


def test_the_kubeconfig_is_mounted_read_only(compose):
    """客户集群的凭证是**只读**挂载。

    服务本身只读它，但挂成 `:ro` 之后连「万一有代码写了」都不可能。
    """
    assert re.search(
        r"source:\s*\$\{KUBECONFIG_HOST_PATH[^}]*\}\s*\n\s*target:\s*/app/kubeconfig\s*\n\s*read_only:\s*true",
        compose,
    ), "the kubeconfig mount must be read_only"


def test_the_kubeconfig_path_in_the_container_is_fixed(compose):
    """容器内的路径固定为 `/app/kubeconfig`。

    宿主机路径可配（现场不同），容器内路径不变 —— 那是 compose 与
    `KUBECONFIG_PATH` 环境变量之间的约定。
    """
    assert "KUBECONFIG_PATH: /app/kubeconfig" in compose


def test_the_root_filesystem_is_read_only_with_a_tmpfs(compose):
    """容器根文件系统只读（03-TEST-SUITE-AUDIT 遗留 2）。

    可写层能藏东西：运行期任何一处忘了写卷的落盘都会悄悄成功、重启即失，
    而攻击者拿到「代码 + 工具链可写」也更容易落地。只读根文件系统 + 数据卷
    把「哪里能写」变成一份白名单。`/tmp` 是 tmpfs（tempfile 要它）。
    """
    assert len(re.findall(r"^\s*read_only:\s*true\s*$", compose, re.M)) >= 2, (
        "compose 必须给 culprit 设 read_only: true（与 kubeconfig 挂载各一处）"
    )
    assert re.search(r"tmpfs:\s*\n\s*-\s*/tmp\b", compose), "tmpfs 必须挂 /tmp"


def test_preflight_env_file_lands_on_the_data_volume(compose):
    """根文件系统只读之后，前置准备写的 `.env` 必须有可写的地方。

    `WORKDIR /app/backend` 下的 `.env` 落不到只读层里 —— 所以 compose 用
    `CULPRIT_ENV_FILE` 把它指到 data 卷（与 SQLite 库同一个可写点）。
    """
    assert re.search(
        r"CULPRIT_ENV_FILE:\s*/app/backend/app/data/\.env", compose
    ), "compose 必须把 CULPRIT_ENV_FILE 指到 data 卷"


def test_resolve_env_file_honours_the_override(monkeypatch, tmp_path):
    """`env_file_path()` 与 Settings 读同一个环境变量（见 config/env.py）。

    `env_file.env_file_path` 本身被 conftest 换成了临时路径（防止测试写开发机
    的 backend/.env），所以这里测的是共享解析函数本身；而 `env_file_path`
    只是它的一行委托。
    """
    from app.infrastructure.config.env import resolve_env_file

    target = tmp_path / "custom.env"
    monkeypatch.setenv("CULPRIT_ENV_FILE", str(target))
    assert resolve_env_file() == target
    monkeypatch.delenv("CULPRIT_ENV_FILE")
    assert resolve_env_file() == Path.cwd() / ".env"


def test_the_data_directory_is_a_volume_not_the_container_layer(compose):
    """SQLite 库在**卷**上，不在容器可写层里。

    在可写层里的话，容器一重启用户与收藏夹全没了 —— 而且没有报错
    （数据确实写成功了，只是跟着容器一起没了）。
    """
    assert re.search(
        r"source:\s*culprit-data\s*\n\s*target:\s*/app/backend/app/data",
        compose,
    )


# ── 健康检查与优雅停机 ─────────────────────────────────────────────────


def test_the_image_declares_a_healthcheck(dockerfile):
    """镜像里必须有 HEALTHCHECK。

    `docker compose ps` 的 `healthy` 那一列就是它给的 —— 现场靠它判断
    「起好了没有」。
    """
    assert re.search(r"^HEALTHCHECK", dockerfile, re.M)


def test_the_healthcheck_hits_the_backends_own_route(dockerfile):
    """打 `/healthz`，不是 `/`。

    `/` 要回 SPA 的 index.html，而那要求前端产物在位 —— 用它做健康检查
    的话，「前端没构建好」会表现成「后端不健康」，而真相不是那样。
    """
    assert "/healthz" in dockerfile


def test_the_compose_file_declares_a_healthcheck_too(compose):
    """Compose 里**也**写一份。

    Compose 的健康检查会**覆盖**镜像层的那一份 —— 所以生效的是这里写的，
    这里不写就等于镜像里那份可能不生效。
    """
    assert "healthcheck:" in compose
    assert "/healthz" in compose


def test_the_stop_grace_period_is_long_enough(compose):
    """停机宽限期 ≥ 10 秒。

    uvicorn 自己的默认是 10 秒；给到 30 秒是为了让「正在写一条长日志」
    的那次请求有机会写完 —— 超时之后 Docker 才 SIGKILL。
    """
    m = re.search(r"stop_grace_period:\s*(\d+)s", compose)
    assert m, "no stop_grace_period declared"
    assert int(m.group(1)) >= 10


def test_the_container_has_an_init_that_forwards_signals(dockerfile):
    """`tini` 当 PID 1。

    没有 init 时 PID 1 是 uvicorn，而 uvicorn 默认**不**转发信号 ——
    容器收到 SIGTERM 后 uvicorn 收到，容器却要等 10 秒后被 SIGKILL。
    正在写的 SSE 日志流会被腰斩。
    """
    assert "tini" in dockerfile
    assert re.search(r'^ENTRYPOINT\s+\["/usr/bin/tini"', dockerfile, re.M)


# ── 单镜像 ─────────────────────────────────────────────────────────────


def test_one_image_serves_both_the_backend_and_the_frontend(dockerfile):
    """**单镜像**：前端产物在后端那个镜像里。

    两个镜像意味着现场要装两个东西、配两个端口，还要 Ingress 会话保持与
    路径改写 —— 那正是「接不进去」的最常见原因。
    """
    assert re.search(
        r"^COPY --from=frontend .*/dist\s+/app/frontend/dist", dockerfile, re.M
    ), "the built frontend must be copied into the runtime image"


def test_the_runtime_stage_carries_no_node_and_no_compiler(dockerfile):
    """运行期不需要 Node，也不需要编译器。

    留着它们会让镜像大一倍以上，而现场拉镜像的时间就是 FDE 在客户机房
    里站着等的时间。
    """
    runtime = dockerfile.split("FROM python:3.13-slim-bookworm AS runtime")[-1]
    assert "node:" not in runtime
    assert "build-essential" not in runtime
    assert "gcc" not in runtime


def test_the_directory_layout_matches_what_the_code_expects(dockerfile):
    """镜像里的路径必须是 `/app/backend/app` + `/app/frontend/dist`。

    两处代码都靠这个形状：
    - `spa.py::_find_repo_root` 找**同时**含 `backend/app` 与 `frontend/`
      的目录。形状不对 → 后端不托管前端 → 页面导航 404（而 API 正常，
      症状是「装好了但页面打不开」）。
    - `settings.py` 的默认数据库路径是 `backend/app/data/app.db`。
    """
    assert re.search(r"^COPY backend/app\s+/app/backend/app", dockerfile, re.M)
    assert "/app/backend/app/data" in dockerfile


def test_the_backend_runs_from_the_directory_that_holds_the_package(dockerfile):
    """`python -m app.server` 要从 `/app/backend` 跑。

    从 `/app` 跑会 `ModuleNotFoundError: No module named 'app'` ——
    Python 把**当前目录**放进 sys.path，而包在 `/app/backend/app`。
    （`scripts/start.sh` 早就踩过同一个坑。）
    """
    assert re.search(r"^WORKDIR\s+/app/backend", dockerfile, re.M)


# ── 可选依赖不进来 ─────────────────────────────────────────────────────


def test_the_optional_history_backend_is_not_installed(dockerfile):
    """默认镜像**不装**历史日志后端。

    默认安装必须保持轻量 —— 那是「零新增必需依赖」这条约束在现场的样子。
    历史日志是可选能力，需要时再改 Dockerfile（DEPLOY.md 里写了怎么改）。
    """
    runtime_and_deps = dockerfile.split("FROM python:3.13-slim-bookworm AS backend")[-1]
    assert "requirements-optional.txt" not in runtime_and_deps


def test_the_default_requirements_gain_no_history_dependency():
    """`backend/requirements.txt` 里没有历史日志后端的依赖。

    VictoriaLogs 走的是普通 HTTP，用的是**已经在**的 `httpx` —— 所以它
    连可选依赖都不需要。
    """
    req = (ROOT / "backend" / "requirements.txt").read_text().lower()
    for pkg in ("victorialogs", "victoria-logs", "loki", "opensearch", "elasticsearch"):
        assert pkg not in req, f"{pkg} must not be a default dependency"


# ── 不做数据库迁移 ─────────────────────────────────────────────────────


def test_no_alembic_or_migration_tooling_is_introduced():
    """这个切片**不引入数据库迁移**。

    Culprit 的库是一个 SQLite 文件，schema 由启动时的建表语句负责。
    引入迁移工具链意味着现场升级要跑一次 `alembic upgrade head` ——
    而「升级步骤忘了执行」是现场事故的经典来源。
    """
    req = (ROOT / "backend" / "requirements.txt").read_text().lower()
    assert "alembic" not in req
    assert not (ROOT / "backend" / "alembic.ini").exists()
    assert not (ROOT / "backend" / "migrations").exists()


# ── 现场接入说明 ───────────────────────────────────────────────────────


def test_the_env_example_exists_and_marks_the_token_required():
    """`.env.example` 必须说清令牌是必填的。

    不填令牌 = 开放的 API = 客户集群的日志与镜像名对所有人可见。
    """
    assert ENV_EXAMPLE.is_file()
    text = ENV_EXAMPLE.read_text()
    assert "API_TOKEN=" in text
    assert "KUBECONFIG_HOST_PATH=" in text


def test_the_compose_file_refuses_to_start_without_a_token(compose):
    """`API_TOKEN` 缺失时 `docker compose up` **直接失败**。

    用 `${API_TOKEN:?...}` 而不是给个默认值 —— 默认值会让「忘了填」
    变成一次开放部署，而那正是要避免的事故。
    """
    assert re.search(r"\$\{API_TOKEN:\?", compose)


def test_the_deployment_guide_exists_and_covers_the_field_questions():
    """`DEPLOY.md` 要回答现场真正会问的那几个问题。"""
    assert DEPLOY_DOC.is_file()
    text = DEPLOY_DOC.read_text()
    for topic in ("只读", "API_TOKEN", "TRUSTED_PROXY_IPS", "healthz"):
        assert topic in text, f"DEPLOY.md should mention {topic}"


# ── 一键接入 ──────────────────────────────────────────────────────


def test_the_one_command_entry_point_exists_and_is_executable():
    """现场那条「一条命令」真的存在。

    前面那些断言守的是「容器里发生了什么」，这一条守的是现场的**入口**：
    一个新来的人照着文档敲的第一行。它不存在的话，三条命令就又回到
    手填 .env、手打 token 那一套 —— 那是这一轮要拆的墙。
    """
    up = ROOT / "scripts" / "up.sh"
    assert up.is_file(), "scripts/up.sh 不存在"
    assert os.access(up, os.X_OK), "scripts/up.sh 应当可执行"


def test_the_one_command_does_not_create_cluster_credentials():
    """一键接入**不碰**客户集群。

    它只碰本机文件与 Docker。若它开始调 kubectl（建 ServiceAccount /
    create token），就把「只读边界」从服务延伸到了安装器：一个安装脚本
    拿着集群写入权，而这个产品最硬的那句话是「代码里没有一条会改集群
    的路径」。
    """
    up = (ROOT / "scripts" / "up.sh").read_text()
    # 只查「作为命令被调用」的样子 —— 注释里提到 kubectl 是允许的（它要告诉
    # 读者那三条命令在 DEPLOY.md 里）。
    code = [
        ln for ln in up.splitlines()
        if not ln.lstrip().startswith("#") and ln.strip()
    ]
    joined = "\n".join(code)
    assert "kubectl create" not in joined, "up.sh 不应创建集群资源（那是 DEPLOY.md 第一步里人工做的）"
    assert "create token" not in joined, "up.sh 不应向集群要令牌"


def test_the_compose_default_auth_provider_is_a_registered_plugin(compose):
    """Compose 的 `AUTH_PROVIDER` 默认值必须是真实存在的登录方式。

    历史坑：插件注册表删掉了 `token` 之后，compose 还写着
    `AUTH_PROVIDER: ${AUTH_PROVIDER:-token}` —— 现场照默认起容器，登录页
    每个 `/auth/login` 都 503，而启动日志与 compose 文件里没有任何提示。
    这里把默认值和注册表绑在一起：默认 id 必须在 `REGISTRY` 里。
    """
    from app.infrastructure.auth.plugins import REGISTRY

    m = re.search(r"AUTH_PROVIDER:\s*\$\{AUTH_PROVIDER:-([A-Za-z0-9_]+)\}", compose)
    assert m, "compose 应当为 AUTH_PROVIDER 给出一个显式默认值"
    assert m.group(1) in REGISTRY, (
        f"compose 默认 AUTH_PROVIDER={m.group(1)!r} 不在认证插件注册表 {sorted(REGISTRY)} 里"
    )


def test_the_deployment_guide_mentions_the_one_command():
    """文档里写了它 —— 否则脚本存在但没人知道。"""
    text = DEPLOY_DOC.read_text()
    assert "scripts/up.sh" in text, "DEPLOY.md 应当给出脚本的用法"


def test_both_readmes_mention_the_one_command():
    """两份 README 都要提 —— 它们是对等的，不是互为翻译。"""
    for name in ("README.md", "README.zh-CN.md"):
        path = ROOT / name
        if not path.is_file():
            continue
        assert "scripts/up.sh" in path.read_text(), f"{name} 应当给出脚本的用法"


# ── 认证交付面 ─────────────────────────────────────────────────────────
#
# compose 是**唯一文档化的部署路径**，而根文件系统是 `read_only: true` ——
# 运行期装不进任何东西。所以「镜像里没有的」与「compose 里没有的」在容器里
# 都是**不可补的**：不是「可选能力」，是配不出来的路。


def test_the_image_ships_the_teleport_client(dockerfile):
    """`tsh` 必须在镜像里。

    `AUTH_PROVIDER=teleport` 时 `teleport.py` 找不到 tsh 就报「服务端没有可用的
    Teleport 客户端（tsh）」—— 而只读根文件系统意味着读者**无法**自己装一个。
    此前镜像只装 `tini curl`，于是 Teleport 在唯一文档化的部署路径上必然停在
    这句话。
    """
    assert re.search(r"^COPY --from=\w+ /usr/local/bin/tsh /usr/local/bin/tsh\s*$",
                     dockerfile, re.M), \
        "runtime 阶段必须把 tsh 放进 /usr/local/bin"


def test_the_teleport_download_is_checksum_verified(dockerfile):
    """下载的二进制必须核对校验和。

    这是一个从 CDN 拉的 140 MB 可执行文件，直接进镜像 —— 校验和不对时构建
    **失败**，而不是把一个错的二进制装进客户环境。
    """
    assert "sha256sum -c -" in dockerfile, "tsh 下载必须过 sha256sum -c"
    assert re.search(r"TELEPORT_SHA256_AMD64=[0-9a-f]{64}", dockerfile), \
        "amd64 校验和必须写死（不是 latest 漂移）"
    assert re.search(r"TELEPORT_SHA256_ARM64=[0-9a-f]{64}", dockerfile), \
        "arm64 校验和必须写死"


def test_the_teleport_stage_covers_both_architectures(dockerfile):
    """两个架构都要有。

    Apple Silicon 与 Graviton 宿主上只备 amd64 会在构建期就 `exec format error`
    —— 那是「arm64 机器上装不起来」，不是降级。
    """
    assert "amd64)" in dockerfile and "arm64)" in dockerfile, \
        "tsh 阶段必须按 dpkg 架构选资产，且两个架构都要有"


def test_compose_passes_through_the_multi_provider_switch(compose):
    """`AUTH_PROVIDERS` 是「多种登录方式并存」唯一的开关。

    此前 compose 只透传单个 `AUTH_PROVIDER` —— 登录页选第二种方式这条路在容器
    里根本配不出来。
    """
    assert "AUTH_PROVIDERS:" in compose, \
        "compose 必须透传 AUTH_PROVIDERS（多种方式并存）"


def test_compose_passes_through_the_teleport_settings(compose):
    """Teleport 的三个必要设置都要能配。

    缺 `TELEPORT_PROXY` 时登录页只会说「服务端未配置 Teleport」，而读者在
    `.env` 里配了也没用 —— compose 没透传它。
    """
    for key in ("TELEPORT_PROXY:", "TELEPORT_AUTH:", "TELEPORT_CLUSTER:"):
        assert key in compose, f"compose 必须透传 {key}"


def test_compose_passes_through_the_single_file_plugin(compose):
    """README 承诺的「写一个文件就能接一种登录方式」要能在容器里配出来。"""
    assert "AUTH_PLUGIN_FILE:" in compose, "compose 必须透传 AUTH_PLUGIN_FILE"


def test_compose_passes_through_the_credentials_settings(compose):
    """credentials 插件的安全开关也要能配（默认拒绝明文 http）。"""
    for key in ("CREDENTIALS_ALLOW_HTTP:", "CREDENTIALS_ALLOW_PRIVATE_NETWORK:",
                "CREDENTIALS_EXEC_BIN_DIRS:"):
        assert key in compose, f"compose 必须透传 {key}"
