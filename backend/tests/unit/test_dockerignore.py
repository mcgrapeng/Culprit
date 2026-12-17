"""`.dockerignore` 是**契约**，不是可选的清理工具。

## 为什么要有这个

`Dockerfile` 里有一行 `COPY backend/app /app/backend/app`，而
`backend/app/data/` 在那个目录里，装着：

* `.secret_key` —— 加密主密钥。库里封存的 AI provider key（`enc:v1:…`）
  靠它解开；它泄露了那些 key 就等于明文；
* `app.db` —— SQLite 库，`ai_providers` 表里正是那些封好的凭据。

没有 `.dockerignore` 时这两样真的进过镜像：2026-12-17 实测旧的
`culprit:latest` 里 `/app/backend/app/data/.secret_key` 与仓库里那把
**哈希相同**。任何拿到镜像的人（registry、客户的 `docker save`、CI
artifact）都能解开库里的 key。

同一批还有 `.env`：`backend/.env` 里有 Teleport 地址与 kubeconfig 路径，
`frontend/.env` 里有本机的 dev 配置 —— 两者都不该被烤进镜像。

## 为什么断言的是「字」，不是语义

`.dockerignore` 的语义（`**`、`!` 的优先级、`/` 锚定）由 Docker 自己解释。
在这里重写一遍解析器只会让测试和 Docker 的真行为分叉 —— 然后测试绿、镜像脏。
所以这里断言的是**那几行字在不在**，真正的验证是「构建一次之后
`/app/backend/app/data` 是空的」—— 那条在
`tests/integration/test_deployment_image.py::test_the_image_carries_no_secret_or_database`
（它本来就在那里构建镜像；单元测试再建一次只会与它抢同一个 daemon）。

## 这个测试守的是「不会当然地复发」

`COPY backend/app` 是**目录级**的复制：只要有人把 `data/` 从
`.dockerignore` 里删掉（比如为了让镜像带上示例数据），它就会再一次把
主密钥带进去 —— 而没有任何东西会报错。
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
DOCKERIGNORE = ROOT / ".dockerignore"
DOCKERFILE = ROOT / "Dockerfile"


@pytest.fixture(scope="module")
def ignore_lines() -> list[str]:
    if not DOCKERIGNORE.is_file():
        pytest.skip("no .dockerignore in this checkout")
    return [
        ln.strip() for ln in DOCKERIGNORE.read_text().splitlines() if ln.strip()
    ]


def _rules(lines: list[str]) -> list[str]:
    """去掉注释行（`#` 开头）之后的规则。"""
    return [ln for ln in lines if not ln.startswith("#")]


# ── 机密：一条都不能漏 ─────────────────────────────────────────────────


def test_the_data_directory_cannot_enter_the_build_context(ignore_lines):
    """`backend/app/data/` 必须被排除。

    那是 `.secret_key` 与 `app.db` 的家。`COPY backend/app` 是目录级
    复制 —— 不排它，密钥就进镜像。
    """
    rules = _rules(ignore_lines)
    assert any(
        r in ("backend/app/data", "backend/app/data/", "backend/app/data/**")
        for r in rules
    ), "backend/app/data/ 没有被排除 —— .secret_key 与 app.db 会进镜像"


def test_the_master_key_itself_is_excluded(ignore_lines):
    """`.secret_key` 按名字也要排除。

    目录被排除已经够了，但目录规则可能被别处放宽（`!backend/app/data/**`
    之类），而密钥按名字排除是最后一道 —— 它在任何位置都不该进镜像。
    """
    rules = _rules(ignore_lines)
    assert any(
        r.endswith(".secret_key") for r in rules
    ), "没有按名字排除 .secret_key —— 换个目录它就可能回来"


def test_sqlite_databases_are_excluded(ignore_lines):
    """`*.db` / `*.sqlite*` 不进行。

    库是运行时数据，由 `settings.py` 在卷上首次启动时建；把一份本机的
    库烤进镜像，等于把本机的 provider 凭据发出去。
    """
    rules = _rules(ignore_lines)
    joined = "\n".join(rules)
    assert "*.db" in joined
    assert "*.sqlite" in joined


# ── 本机环境文件 ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "path", ["backend/.env", "frontend/.env", ".env"]
)
def test_local_env_files_are_excluded(ignore_lines, path):
    """三处 `.env` 都不进镜像。

    `backend/.env` 里有 Teleport 地址与 kubeconfig 路径；`frontend/.env`
    是本机 dev 配置，而 vite 构建期会读它 —— 不排除就等于把本机配置烤进
    产物。
    """
    rules = _rules(ignore_lines)
    basename = Path(path).name
    assert any(
        r in (path, f"{path}.*", basename, f"{basename}.*", ".env", ".env.*")
        for r in rules
    ), f"{path} 不在 .dockerignore 里"


# ── 依赖与工具链 ───────────────────────────────────────────────────────


def test_node_modules_and_venv_are_excluded(ignore_lines):
    """两套依赖不进构建上下文。

    它们各自是该平台的二进制（darwin 的 esbuild 在 Linux 里没用），
    而且体积是 663M + 491M —— 现场拉镜像的每一秒都是站在机房里等。
    镜像自己在各自的阶段安装依赖。
    """
    rules = _rules(ignore_lines)
    joined = "\n".join(rules)
    assert "node_modules" in joined
    assert ".venv" in joined


def test_the_git_directory_is_excluded(ignore_lines):
    """`.git/` 不进上下文 —— 整个历史（含曾经提交过的主密钥轮换记录）。"""
    assert any(r.rstrip("/") == ".git" for r in _rules(ignore_lines))


# ── 这个文件本身为什么存在 ─────────────────────────────────────────────


def test_the_dockerfile_copies_the_directory_that_holds_the_secret():
    """*这条是前提，不是断言目标*：Dockerfile 真的在做目录级复制。

    如果哪天 `COPY backend/app` 改成逐文件复制，`.dockerignore` 的必要性
    就从「必须」变成「保险」—— 那时这条会红，提醒回来重写这组测试的
    理由。它现在红 = 下面那些排除项仍然承担着唯一的保护责任。
    """
    df = DOCKERFILE.read_text()
    assert "COPY backend/app /app/backend/app" in df


def test_the_image_does_not_need_a_data_directory_from_the_context():
    """镜像靠**自己**建 data 目录，不靠构建上下文给。

    这是「排除 data/」安全的前提：Dockerfile 里有 `mkdir -p
    /app/backend/app/data` + chown，所以镜像里那个目录是空的但存在、且
    属主对。若那几行被删了，排除 data/ 会让运行时写不进库。
    """
    df = DOCKERFILE.read_text()
    assert "mkdir -p /app/backend/app/data" in df
    assert "chown -R 10001:10001 /app/backend/app/data" in df
