"""运行时数据不进版本库 —— 主密钥与 SQLite 库。

`backend/app/data/.secret_key` 是**加密主密钥**：库里的 API key 用它封存
（`enc:v1:…`），它泄露了那些 key 就等于没了 —— 一份数据库备份 + 这个
文件就足以拿走所有配好的模型凭据，而那些凭据能花钱。

它进过版本库（`a1c3c4b9`，2026-12-11），所以密钥已经轮换过。**轮换只
保护了「以后」** —— 历史里那份还在，任何拿到过仓库副本的人都能解开当时
写进库的 key。

所以这里守两件事：

* `.secret_key` 与 `*.db` 都不被 git 追踪；
* `.gitignore` 确实盖住了那个目录 —— 否则「不被追踪」只是这一次的运气。

**这个测试不扫历史** —— 改历史要 `git filter-repo`，那是另一个决定，
不是每次跑测试都该做的事。它守的是「从现在起不再进来」。
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
DATA_DIR = REPO / "backend" / "app" / "data"


def tracked_files() -> set[str]:
    """Files git currently tracks, relative to the repo root."""
    out = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO, capture_output=True, text=True, check=True,
    )
    return set(out.stdout.splitlines())


def gitignore_lines() -> list[str]:
    gi = REPO / ".gitignore"
    if not gi.exists():
        return []
    return [ln.strip() for ln in gi.read_text().splitlines() if ln.strip()]


@pytest.mark.skipif(not (REPO / ".git").exists(), reason="不在 git 仓库里")
class TestRuntimeDataIsNotTracked:
    def test_the_master_key_is_not_tracked(self):
        # 密钥一旦被追踪，它就在每个人的克隆里 —— 而「加密」只对没有密钥
        # 的人有意义。
        tracked = tracked_files()
        assert "backend/app/data/.secret_key" not in tracked, (
            "加密主密钥被 git 追踪了 —— 它泄露了，库里封存的 API key 就等于明文"
        )

    def test_no_database_file_is_tracked(self):
        # 库里有封存的凭据、旧记录、用户的收藏。它是运行时数据。
        offenders = [f for f in tracked_files() if f.endswith((".db", ".sqlite", ".sqlite3"))]
        assert not offenders, f"数据库文件被 git 追踪了：{offenders}"

    def test_the_data_directory_is_gitignored(self):
        # 「不被追踪」和「不会被追踪」是两件事 —— 后者靠 .gitignore。
        # 忘了加这一行，某天 `git add .` 就把它带进去了。
        lines = gitignore_lines()
        assert "backend/app/data/" in lines, (
            ".gitignore 没有忽略 backend/app/data/ —— 数据库与主密钥都在那里"
        )


@pytest.mark.skipif(not (REPO / ".git").exists(), reason="不在 git 仓库里")
class TestThereIsOnlyOneDataDirectory:
    """数据目录只有一处：包根那个。

    2026-12-11 之前数据跟着工作目录走，于是从仓库根跑后端会**另外**长出
    一棵 `backend/data/` 树 —— 两份库，两份会话目录，而哪一份被读取决于
    进程从哪儿启动。

    症状是「我刚配的模型不见了」：配置写进了 A 库，后端读的是 B 库。
    而 B 库看起来完全正常（有数据、有 provider），所以更难自查。
    """

    def test_the_database_path_is_anchored_at_the_package_root(self):
        from app.infrastructure.config.settings import get_settings

        url = get_settings().database_url
        assert "/backend/app/data/app.db" in url.replace("\\", "/"), (
            f"数据库不在 backend/app/data/ 下：{url}"
        )
        # 仓库根那个 data/ 是改造前的残留 —— 不是「更正确」的那个。
        assert "/backend/data/app.db" not in url.replace("\\", "/"), (
            "数据库指回了 backend/data/ —— 那是 2026-12-11 改造之前的残留目录"
        )

    def test_the_session_directory_is_anchored_at_the_package_root(self):
        # PACKAGE_DATA_ROOT, not SESSIONS_ROOT: the test suite redirects
        # SESSIONS_ROOT to a tmp dir (see conftest's _isolate_env), so
        # asserting on it would check the tmp path, not the real one.
        from app.infrastructure.auth.session import PACKAGE_DATA_ROOT

        resolved = str((PACKAGE_DATA_ROOT / "sessions").resolve()).replace("\\", "/")
        assert "/backend/app/data/sessions" in resolved, (
            f"会话目录不在 backend/app/data/sessions 下：{resolved}"
        )
