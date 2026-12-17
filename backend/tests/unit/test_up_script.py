"""`scripts/up.sh` 的行为契约。

## 为什么要有

`up.sh` 是一次**有副作用**的执行：写 `.env`、调 `docker compose up`、
等容器 healthy。它错在三个地方会伤到现场：

* **把已配好的 `.env` 冲掉** —— 一个现场已经跑起来的部署，重新跑一次
  脚本就换了令牌，所有人被踢出去。
* **检查的路径和容器挂的路径不是一个** —— 脚本说「你的 kubeconfig 没问题」，
  容器挂的却是 `.env` 里另一个路径。DEPLOY.md 自己点过这个坑。
* **通了却说失败** —— 脚本里 `[ … ] && note …` 作最后一条命令时，条件为假
  会让整个脚本以 1 退出（`set -e`），于是 healthy 了却报错。CI 与任何
  自动化都会把它当失败。

三条都不会在「看代码」时显出来，所以钉住它们。

## 怎么测

不需要真 docker：`PATH` 前置一个桩 `docker`，它把调用记进日志文件并回答
`compose version` / `compose up` / `inspect` 三件事。脚本只认 `docker` 这个
命令名，所以桩能完全接管 —— 测试也就不依赖机器上有没有 Docker。
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "up.sh"
ENV_EXAMPLE = ROOT / ".env.example"
COMPOSE = ROOT / "docker-compose.yml"


pytestmark = pytest.mark.skipif(
    not SCRIPT.is_file(), reason="no scripts/up.sh in this checkout"
)


def _write_stub(bin_dir: Path, log: Path, healthy: str = "healthy") -> None:
    """一个只认 up.sh 用到的三个子命令的 docker 桩。"""
    stub = bin_dir / "docker"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        f'echo "$@" >> {log!s}\n'
        'case "$1" in\n'
        '  compose)\n'
        '    case "$2" in\n'
        '      version) echo "Docker Compose version v2.35.0"; exit 0 ;;\n'
        "      up) exit 0 ;;\n"
        '      logs) echo "(stub) container logs"; exit 0 ;;\n'
        "    esac\n"
        "    ;;\n"
        f"  inspect) echo {healthy!r}; exit 0 ;;\n"
        "esac\n"
        "exit 0\n"
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)


@pytest.fixture()
def sandbox(tmp_path: Path):
    """仓库根的**最小副本**：脚本 + .env.example + compose，加一个 docker 桩。

    复制而不是就地跑：脚本会写 `.env`、会调 compose，不能让它碰真仓库。
    且脚本用 `$(dirname $0)/..` 定位仓库根，所以按同样的相对位置摆。
    """
    (tmp_path / "scripts").mkdir()
    shutil.copy2(SCRIPT, tmp_path / "scripts" / "up.sh")
    shutil.copy2(ENV_EXAMPLE, tmp_path / ".env.example")
    shutil.copy2(COMPOSE, tmp_path / "docker-compose.yml")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "docker.log"
    _write_stub(bin_dir, log)

    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        # 一个确定没人听的端口：lsof 查它为空，桩 docker 也不真绑它。
        "CULPRIT_HOST_PORT": "59381",
    }
    # 不让宿主上的 KUBECONFIG_HOST_PATH 漏进来改变优先级。
    env.pop("KUBECONFIG_HOST_PATH", None)

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(tmp_path / "scripts" / "up.sh"), *args],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
        )

    return tmp_path, run, log


def _env_lines(sandbox: Path) -> list[str]:
    return (sandbox / ".env").read_text().splitlines()


def _value(sandbox: Path, key: str) -> str:
    for ln in _env_lines(sandbox):
        if ln.startswith(f"{key}="):
            return ln.split("=", 1)[1]
    return ""


# ── 脚本本身的形态 ─────────────────────────────────────────────────────


def test_it_is_bash_syntax_valid():
    """`bash -n` 干净。语法错是现场才发现的 —— 没有人会为「跑不起来」写单测。"""
    if shutil.which("bash") is None:
        pytest.skip("no bash")
    out = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_it_is_executable():
    """`bash scripts/up.sh` 之外还要能 `./scripts/up.sh`。"""
    assert os.access(SCRIPT, os.X_OK), "scripts/up.sh 应当可执行"


# ── 缺东西时**不起**容器，且说清缺什么 ─────────────────────────────────


def test_it_stops_before_docker_when_the_kubeconfig_is_missing(sandbox):
    """kubeconfig 不存在 → exit 2，且根本没有调 `compose up`。

    先起容器再发现挂载是空的，现场看到的是「起来了但读不到集群」——
    那比「没起来」更难查。
    """
    root, run, log = sandbox
    out = run()
    assert out.returncode == 2, out.stdout + out.stderr
    assert "kubeconfig" in out.stderr
    assert "up" not in (log.read_text().splitlines() if log.exists() else [])


def test_it_stops_before_docker_when_the_port_is_taken(sandbox):
    """端口被占 → exit 1，且不调 `compose up`。

    Compose 自己会报端口冲突，但那是创建容器之后的错 —— 现场看到的是
    「up 了一下又退出」。脚本要在前面拦住并说出是谁占的。
    """
    root, run, log = sandbox
    # 桩一个「占用者」：放一个 lsof 在 PATH 前面。
    bin_dir = root / "bin"
    lsof = bin_dir / "lsof"
    lsof.write_text(
        "#!/usr/bin/env bash\n"
        'printf "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\\n"\n'
        'printf "Python 4242 me 3u IPv4 0t0 TCP *:59381 (LISTEN)\\n"\n'
    )
    lsof.chmod(lsof.stat().st_mode | stat.S_IEXEC)

    out = run()
    both = out.stdout + out.stderr
    assert out.returncode == 1, both
    assert "59381" in both, "应当说出是哪个端口被占（现场要能自己判断要不要换）"
    assert "up" not in (log.read_text().splitlines() if log.exists() else [])


# ── .env 是「补空的」，不是「重写的」 ───────────────────────────────────


def test_it_fills_an_empty_api_token(sandbox):
    """空令牌 → 生成一个填进去，且只有一行、其它行不动。"""
    root, run, log = sandbox
    kube = root / "deploy" / "kubeconfig"
    kube.parent.mkdir()
    kube.write_text("apiVersion: v1\n")

    out = run(str(kube))
    assert out.returncode == 0, out.stdout + out.stderr

    assert len([ln for ln in _env_lines(root) if ln.startswith("API_TOKEN=")]) == 1
    assert _value(root, "API_TOKEN"), "API_TOKEN 应当被填上"
    # 注释与原文件的行数不变 —— 说明只替换了那一行，没重写整个文件。
    example = ENV_EXAMPLE.read_text().splitlines()
    kinds = [(ln.startswith("#"), ln.split("=", 1)[0] if "=" in ln else ln) for ln in example]
    got = [(ln.startswith("#"), ln.split("=", 1)[0] if "=" in ln else ln) for ln in _env_lines(root)]
    assert got == kinds, ".env 的行结构应当与 .env.example 一致（只换值，不增删行）"


def test_it_keeps_an_existing_token(sandbox):
    """已有令牌 → 原样保留，不重新生成。

    重新生成意味着已经跑起来的现场突然登录不上 —— 而脚本的定位是
    「可反复跑」。
    """
    root, run, log = sandbox
    kube = root / "deploy" / "kubeconfig"
    kube.parent.mkdir()
    kube.write_text("apiVersion: v1\n")
    (root / ".env").write_text(
        ENV_EXAMPLE.read_text().replace(
            "API_TOKEN=\n", "API_TOKEN=field-set-token-do-not-touch\n"
        )
    )

    out = run(str(kube))
    assert out.returncode == 0, out.stdout + out.stderr
    assert _value(root, "API_TOKEN") == "field-set-token-do-not-touch"


def test_the_token_is_never_echoed_when_it_was_already_set(sandbox):
    """已有令牌时不打印它 —— 屏幕上留一串凭据是最容易泄露的一条路。"""
    root, run, log = sandbox
    kube = root / "deploy" / "kubeconfig"
    kube.parent.mkdir()
    kube.write_text("apiVersion: v1\n")
    (root / ".env").write_text(
        ENV_EXAMPLE.read_text().replace("API_TOKEN=\n", "API_TOKEN=secret-token-value\n")
    )

    out = run(str(kube))
    assert "secret-token-value" not in (out.stdout + out.stderr)


# ── 参数 > 环境变量 > .env ──────────────────────────────────────────────


def test_a_path_argument_beats_the_value_in_dotenv(sandbox):
    """参数给的路径写回 .env。

    `.env.example` 带着 `KUBECONFIG_HOST_PATH=./deploy/kubeconfig` 这个默认
    值。如果 .env 里的值优先于参数，那「按报错提示传一个路径」永远不会
    生效 —— 用户照做，得到的还是同一条报错。

    写回去是必须的：compose 的 bind source 读的是 .env，不写回去就是
    「脚本检查的是 A，容器挂的是 B」。
    """
    root, run, log = sandbox
    kube = root / "deploy" / "real-kubeconfig"
    kube.parent.mkdir()
    kube.write_text("apiVersion: v1\n")

    out = run(str(kube))
    assert out.returncode == 0, out.stdout + out.stderr
    assert _value(root, "KUBECONFIG_HOST_PATH") == str(kube), (
        "参数给的路径没有写进 .env —— 容器会去挂 .env 里那个旧路径"
    )


def test_a_relative_argument_is_resolved_against_the_repo_root(sandbox):
    """相对路径按仓库根解析（compose 就是这么读的），不是按 cwd。"""
    root, run, log = sandbox
    kube = root / "deploy" / "kubeconfig"
    kube.parent.mkdir()
    kube.write_text("apiVersion: v1\n")

    out = run("./deploy/kubeconfig")
    assert out.returncode == 0, out.stdout + out.stderr
    assert _value(root, "KUBECONFIG_HOST_PATH") == "./deploy/kubeconfig"


# ── 通了就要以 0 退出 ───────────────────────────────────────────────────


def test_it_exits_zero_when_the_container_goes_healthy(sandbox):
    """healthy → exit 0。

    这条是回归：脚本原来结尾写的是 `[ "$ENV_CREATED" = 1 ] && note …`，
    而它是**最后一条命令** —— 条件为假时 `&&` 返回 1，`set -e` 于是让整个
    脚本以 1 收尾。表现是「明明起来了，脚本说失败」。
    """
    root, run, log = sandbox
    kube = root / "deploy" / "kubeconfig"
    kube.parent.mkdir()
    kube.write_text("apiVersion: v1\n")

    out = run(str(kube))
    assert out.returncode == 0, f"health 了却以 {out.returncode} 退出：\n{out.stdout}\n{out.stderr}"
    assert "起来了" in out.stdout


def test_it_calls_compose_up_exactly_once(sandbox):
    """`compose up` 只调一次 —— 重复起会把刚建的容器重建一遍。"""
    root, run, log = sandbox
    kube = root / "deploy" / "kubeconfig"
    kube.parent.mkdir()
    kube.write_text("apiVersion: v1\n")

    run(str(kube))
    ups = [ln for ln in log.read_text().splitlines() if ln.startswith("compose up")]
    assert len(ups) == 1, f"compose up 被调了 {len(ups)} 次：{ups}"


def test_a_leftover_env_with_a_missing_kubeconfig_also_exits_two(sandbox):
    """第二次跑（.env 已存在）且 kubeconfig 不在 → 也是 exit 2，不是别的。

    这一条盯的是一条容易漏的路径：`.env` 已存在时 `ENV_CREATED=0`，而
    那个分支在脚本里和新建 `.env` 是两个走向。若结尾写成
    `[ … ] && note …`，条件为假会让脚本以 1 退出 —— 那正是现场看到的
    「上次还能跑，这次说失败」，而真相只是它本来就不该起容器。
    """
    root, run, log = sandbox
    (root / ".env").write_text(ENV_EXAMPLE.read_text())

    out = run()
    both = out.stdout + out.stderr
    assert out.returncode == 2, f"已存在 .env + 缺 kubeconfig 应当 exit 2，得到 {out.returncode}：\n{both}"
    assert "kubeconfig" in both
    assert "up" not in (log.read_text().splitlines() if log.exists() else [])
