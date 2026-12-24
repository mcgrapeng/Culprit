"""PATH 解析：裸命令名不能直接交给 `execvp`。

**这个 bug 长什么样。** 服务端的 PATH 里排着一个当前进程**读不了**的目录
（部署机上 root 拥有的目录、mode 700 的家目录、macOS seatbelt 隔离的目录）。
`shutil.which("tsh")` 会跳过它、继续往后找，于是预检查说「tsh 已安装」；
而 `execvp` 走 PATH 时，内核对那个目录给的是 `EPERM` 而不是 `EACCES` ——
`EACCES` 会让 `execvp` 试下一个目录，`EPERM` 会让它**立刻失败**。

于是：预检通过 → 点登录 → `PermissionError` → 500「登录失败，请稍后重试」。
读者看到的只是一句「请稍后重试」，而真实原因是「你的 PATH 里有个目录不让你读」。

**修法。** 自己把裸名字解析成绝对路径（`shutil.which` 的规则），再把绝对
路径交给子进程 —— C 库不再需要走 PATH，`EPERM` 那一格就踩不到了。

这里守的是**契约**而不是内核行为：`EPERM` 由 seatbelt 这类内核策略产生，
用文件权限在测试里复现不出来（POSIX 的 `EACCES` 会让 `execvp` 继续找下一个
目录），所以断言落在「子进程拿到的是绝对路径」上 —— 那正是让内核策略不再
参与这件事的东西。
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from app.infrastructure.auth.plugins import teleport as tp


@pytest.fixture
def fake_tsh(tmp_path) -> Path:
    """A real executable on disk, named `tsh`, in its own directory."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    p = bindir / "tsh"
    p.write_text("#!/bin/sh\nexit 0\n")
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return p


# ── _resolve_binary ────────────────────────────────────────────────────────


def test_a_bare_name_resolves_to_an_absolute_path(fake_tsh, monkeypatch):
    monkeypatch.setenv("PATH", str(fake_tsh.parent))
    resolved = tp._resolve_binary("tsh")
    assert os.path.isabs(resolved)
    assert Path(resolved) == fake_tsh


def test_an_absolute_path_is_left_alone(fake_tsh, monkeypatch):
    """An operator who configured TSH_BINARY=/opt/teleport/bin/tsh meant it."""
    monkeypatch.setenv("PATH", "/nonexistent")
    assert tp._resolve_binary(str(fake_tsh)) == str(fake_tsh)


def test_a_name_that_is_not_on_path_is_returned_unchanged(monkeypatch):
    """Not-found stays the caller's problem.

    Turning "not installed" into a resolved-but-wrong path here would move
    the failure away from the check that reports it honestly.
    """
    monkeypatch.setenv("PATH", "/nonexistent")
    assert tp._resolve_binary("tsh") == "tsh"


def test_a_relative_path_with_a_separator_is_left_alone(monkeypatch):
    """`./bin/tsh` is already a path — resolving it against PATH is wrong."""
    monkeypatch.setenv("PATH", "/nonexistent")
    assert tp._resolve_binary("./bin/tsh") == "./bin/tsh"


# ── the spawn path ─────────────────────────────────────────────────────────


async def test_the_spawned_child_receives_an_absolute_path(
    fake_tsh, monkeypatch, tmp_path,
):
    """The contract that keeps the kernel policy out of it.

    `settings.tsh_binary` is the bare name here — the documented default —
    and the binary lives in a directory the process reaches only through PATH.
    The child must be handed an absolute path: that is what stops the C
    library's own PATH walk (and with it the EPERM) from happening at all.
    """
    monkeypatch.setenv("PATH", str(fake_tsh.parent))

    seen: list[str] = []
    real_exec = tp.asyncio.create_subprocess_exec

    async def spy(*cmd, **kw):
        seen.append(cmd[0])
        return await real_exec(*cmd, **kw)

    monkeypatch.setattr(tp.asyncio, "create_subprocess_exec", spy)

    await tp._run(["tsh", "version"])

    assert seen, "the child was never spawned"
    assert os.path.isabs(seen[0]), f"child got a bare name: {seen[0]!r}"
    assert Path(seen[0]) == fake_tsh


async def test_login_spawns_the_resolved_binary(fake_tsh, monkeypatch, tmp_path):
    """End to end: a PATH-resolved tsh actually runs the login.

    Before the fix this died with PermissionError; now the child runs and the
    login succeeds.
    """
    monkeypatch.setenv("PATH", str(fake_tsh.parent))
    monkeypatch.setenv("FAKE_MODE", "ok")

    # Reuse the real stub binary from the sibling suite: it speaks the
    # password-over-PTY protocol the plugin drives.
    from tests.unit.infrastructure.test_teleport_real_binary import (  # noqa: PLC0415
        TSH_STUB,
    )

    fake_tsh.write_text(TSH_STUB)
    fake_tsh.chmod(fake_tsh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    from app.infrastructure.config.settings import Settings  # noqa: PLC0415

    s = Settings(
        teleport_proxy="proxy.example.com:443",
        teleport_cluster="",
        teleport_auth="local",
        tsh_binary="tsh",
    )
    monkeypatch.setattr(tp, "get_settings", lambda: s)

    session_dir = tmp_path / "session"
    (session_dir / "tsh").mkdir(parents=True)

    identity = await tp.TeleportPlugin().login(
        "alice", {"password": "pw"}, session_dir
    )
    assert identity.username == "alice"
    assert "--user=alice" in (session_dir / "tsh" / "argv.log").read_text()


async def test_a_missing_binary_still_reports_not_installed(monkeypatch, tmp_path):
    """The honest error survives the resolution layer.

    A missing tsh must come back as `unavailable` ("not in PATH"), never as
    a PermissionError escaping as a 500.
    """
    from app.infrastructure.config.settings import Settings  # noqa: PLC0415

    monkeypatch.setenv("PATH", "/nonexistent")
    s = Settings(
        teleport_proxy="proxy.example.com:443",
        teleport_cluster="",
        teleport_auth="local",
        tsh_binary="tsh",
    )
    monkeypatch.setattr(tp, "get_settings", lambda: s)

    session_dir = tmp_path / "session"
    (session_dir / "tsh").mkdir(parents=True)

    with pytest.raises(tp.AuthError) as exc:
        await tp.TeleportPlugin().login("alice", {"password": "pw"}, session_dir)
    assert exc.value.code == "unavailable"
