"""镜像的**实弹**验证 —— 真构建、真起、真停。

## 为什么要有这个

`test_deployment_artifacts.py` 读 Dockerfile 的文本，断言那几行字在。
那是「契约」层面的检查 —— 它抓得住「有人把 `USER root` 加回去」，
抓不住「目录形状改了，于是后端不托管前端」这种**要跑起来才看得见**
的问题。

这份测试跑的是真的 docker：

1. `docker build` —— 镜像真的构建得出来吗？
2. `docker run` —— 容器真的起得来、真的健康吗？
3. `curl /` —— **前端真的被托管了吗**？（目录形状错了的话这里是 404，
   而 API 仍然正常 —— 症状是「装好了但页面打不开」。）
4. `curl /healthz` —— 后端活着吗？
5. `docker stop` —— 停机时走的是 lifespan 还是被 SIGKILL？

## 跑不动就跳过

没有 docker 的机器上这份测试整体跳过 —— 它不该让 CI 变红，但有 docker
的机器上它必须真的跑。

构建一次要几分钟，所以整个文件是**模块级**的：镜像只构建一次，所有
断言共用它。
"""
from __future__ import annotations

import shutil
import subprocess
import time

import pytest

ROOT = None  # set below


def _repo_root():
    from pathlib import Path

    return Path(__file__).resolve().parents[3]


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        r = subprocess.run(
            ["docker", "info"], capture_output=True, timeout=30,
        )
        return r.returncode == 0
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _docker_available(), reason="docker is not available here"
)


IMAGE_TAG = "culprit:test-deployment"


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=1800, **kw)


def _logs(name: str) -> str:
    """容器的**全部**输出（stdout + stderr）。

    uvicorn 的 `Shutting down` 走 stderr，应用的 `app.shutdown` 走 stdout ——
    只看一边会漏掉一半的证据。
    """
    r = _run(["docker", "logs", name])
    return (r.stdout or "") + (r.stderr or "")


@pytest.fixture(scope="module")
def image():
    """构建一次镜像。整个模块共用。"""
    root = _repo_root()
    r = _run(["docker", "build", "-t", IMAGE_TAG, "."], cwd=root)
    if r.returncode != 0:
        pytest.fail(f"docker build failed:\n{r.stdout[-4000:]}\n{r.stderr[-4000:]}")
    return IMAGE_TAG


@pytest.fixture(scope="module")
def container(image, tmp_path_factory):
    """起一个容器，测完停掉。"""
    name = "culprit-deploy-test"
    _run(["docker", "rm", "-f", name])
    r = _run([
        "docker", "run", "-d", "--name", name,
        "-p", "18099:8002",
        "-e", "API_TOKEN=deploytesttoken",
        "-e", "AUTH_PROVIDER=token",
        "-e", "ADMIN_USERS=admin",
        image,
    ])
    if r.returncode != 0:
        pytest.fail(f"docker run failed: {r.stderr[-2000:]}")

    # 等健康。healthcheck 的 start-period 是 20s，间隔 30s —— 这里直接
    # 轮询 /healthz，不等 docker 自己判定（那要 50 秒）。
    import urllib.error
    import urllib.request

    deadline = time.time() + 90
    last = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen("http://127.0.0.1:18099/healthz", timeout=3) as f:
                if f.status == 200:
                    break
        except Exception as e:  # noqa: BLE001
            last = str(e)
        time.sleep(1)
    else:
        logs = _run(["docker", "logs", name]).stdout[-3000:]
        _run(["docker", "rm", "-f", name])
        pytest.fail(f"container never became healthy ({last}):\n{logs}")

    yield name

    _run(["docker", "rm", "-f", name])


def _get(path: str) -> int:
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:18099{path}", timeout=10) as f:
            return f.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def test_the_image_builds(image):
    assert image == IMAGE_TAG


def test_the_image_carries_no_secret_or_database(image):
    """镜像里**没有** `.secret_key`，也没有 `*.db`。

    这条是 `.dockerignore` 的**真判据**：`COPY backend/app` 是目录级复制，
    而 `backend/app/data/` 在它里面 —— 装着加密主密钥（库里的 AI provider
    key 用它封存）与本机的 SQLite 库。没有 `.dockerignore` 时这两样真的
    进过镜像：实测旧的 `culprit:latest` 里 `.secret_key` 与仓库里那把
    哈希相同。

    单元测试（`test_dockerignore.py`）只能断言「那几行字在文件里」——
    只有起真镜像才能证明 Docker 照做了。放在这里而不是那里：一次构建
    就够（本模块建一次镜像，所有断言共用）。
    """
    r = _run([
        "docker", "run", "--rm", "--entrypoint", "sh", image, "-c",
        'find /app -name ".secret_key" -o -name "*.db" | head -5',
    ])
    assert r.stdout.strip() == "", f"镜像里仍然带着机密文件：\n{r.stdout}"

    # 但 data 目录本身要在（运行时往那里写 SQLite），且是空的 ——
    # 「空」说明它没从构建上下文带东西进来。
    r2 = _run([
        "docker", "run", "--rm", "--entrypoint", "sh", image, "-c",
        "ls -A /app/backend/app/data | wc -l",
    ])
    assert r2.stdout.strip() == "0", (
        f"镜像里的 data 目录不是空的（{r2.stdout.strip()} 个条目）—— "
        ".dockerignore 没生效，本机的库与主密钥被烤进去了"
    )


def test_the_container_becomes_healthy(container):
    """docker 自己也要判定为 healthy —— 不只是 `/healthz` 有响应。

    健康检查没配的话，docker 永远不判定 healthy（`Up` 而没有
    `healthy`），现场就看不出「起好了没有」。
    """
    r = _run(["docker", "inspect", "-f", "{{.State.Health.Status}}", container])
    status = r.stdout.strip()
    # `starting` 是合法的中间态 —— 健康检查的 start-period 是 20s，
    # 第一次判定之前 docker 说的是 `starting`。
    assert status in ("healthy", "starting"), (
        f"the container's health status is {status!r}, not healthy:\n{_logs(container)[-2000:]}"
    )


def test_the_health_route_answers(container):
    assert _get("/healthz") == 200


def test_the_frontend_is_served_by_the_same_process(container):
    """**关键的一条**：根路径返回 SPA 的 index.html。

    目录形状错了的话（`/app/app` 而不是 `/app/backend/app`），后端**不**
    托管前端 —— 于是 `/` 是 404 而 `/api/v1/*` 正常。症状是「装好了但
    页面打不开」，而那正是现场最容易被误判成「浏览器问题」的一类。
    """
    assert _get("/") == 200


def test_the_static_assets_are_served(container):
    """`/assets/` 下的指纹文件要真的在。

    `index.html` 引用 `/assets/index-*.js` —— 那个文件 404 的话页面是
    白屏，而 HTTP 200 的页面看起来「装好了」。
    """
    import re
    import urllib.request

    with urllib.request.urlopen("http://127.0.0.1:18099/", timeout=10) as f:
        html = f.read().decode("utf-8", "replace")
    m = re.search(r"/assets/[A-Za-z0-9._-]+\.js", html)
    assert m, "index.html references no built asset"
    assert _get(m.group(0)) == 200


def test_the_api_requires_the_token(container):
    """不设令牌时 API 是**开放**的 —— 所以镜像必须要求它。

    这条断言的是 compose/环境这一侧：容器跑起来了，且没带 token 的请求
    被拒。
    """
    assert _get("/api/v1/nodes") == 401


def test_a_bogus_api_path_is_not_the_spa(container):
    """API 前缀下的路径不回 SPA。

    回退到 index.html 会给出一个 200 + HTML —— 前端于是把 HTML 当 JSON
    解析失败，报出一个跟真实原因无关的错。
    """
    assert _get("/api/v1/definitely-not-a-route") == 404


def test_the_container_runs_as_a_non_root_user(container):
    """运行期不是 root。"""
    r = _run(["docker", "exec", container, "id", "-u"])
    assert r.stdout.strip() not in ("0", ""), r.stdout


def test_the_data_directory_is_writable(container):
    """可写点存在且归运行期用户所有。"""
    r = _run([
        "docker", "exec", container, "sh", "-c",
        "touch /app/backend/app/data/.probe && rm /app/backend/app/data/.probe",
    ])
    assert r.returncode == 0, r.stderr


def test_the_code_directory_is_not_writable_at_runtime(container):
    """代码目录在运行期**只读**。

    不是因为权限位，而是因为容器以非 root 跑、那些文件属 root。写不进去
    = 运行时无法被改。
    """
    r = _run([
        "docker", "exec", container, "sh", "-c",
        "touch /app/backend/app/__probe 2>&1",
    ])
    assert r.returncode != 0, "the code directory must not be writable at runtime"


def test_stopping_the_container_runs_the_shutdown_lifespan(container):
    """**优雅停机。**

    停机日志里必须有 `Application shutdown complete` —— 那是 FastAPI 的
    lifespan 跑完了。没走 lifespan = uvicorn 被 SIGKILL 了 = 正在写的
    SSE 流被腰斩、正在进行的数据库事务回滚。
    """
    _run(["docker", "stop", "-t", "30", container])
    logs = _logs(container)
    # uvicorn 的停机序列（stderr）。
    assert "Shutting down" in logs, logs[-2000:]
    # lifespan 跑完了（uvicorn 的收尾，stderr）。
    assert "Application shutdown complete" in logs, logs[-2000:]
    # 应用自己的关停日志（stdout，structlog）。它证明**我们**的收尾逻辑
    # 也跑了 —— 而不只是 uvicorn 的。
    assert "app.shutdown" in logs, logs[-2000:]
