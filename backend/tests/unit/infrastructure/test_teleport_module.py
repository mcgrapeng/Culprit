"""Tests for Teleport tsh integration — module surface only.

We avoid actually shelling out to `tsh` in tests (CI might not have it
installed, and the network call would flake). Instead we cover the pure
guard conditions: presence of binary, missing configuration.

After Task 4 the helpers moved to `app.infrastructure.auth.plugins.teleport`;
this file keeps the PTY + MFA detection regression tests under their new
import path so the behaviour pins survive the move.

`_run_with_pty` is exercised against a benign `/bin/sh` invocation that just
echoes what it reads back, so we can prove the PTY path works without
needing a real Teleport proxy.
"""
from __future__ import annotations

import pytest

from app.infrastructure.auth.plugins.teleport import (
    _is_mfa_prompt,
    _run_with_pty,
    tsh_available,
)
from app.infrastructure.config.settings import Settings


def test_settings_exposes_teleport_configured():
    # `teleport_user` is gone (per-session field now); proxy alone is
    # enough to flip `teleport_configured` to True.
    s = Settings(
        teleport_proxy="proxy.example:443",
        teleport_cluster="pvg1", teleport_insecure=False,
    )
    assert s.teleport_configured is True
    s2 = Settings()
    assert s2.teleport_configured is False


def test_teleport_cluster_is_read_from_environment(monkeypatch):
    """Deployments (Docker/systemd/K8s) pass TELEPORT_CLUSTER as env.

    The process-level sanitizer must not swallow it; it is a setting, not a
    host shell identity. Child tsh invocations get it cleared explicitly by
    the plugin instead.
    """
    monkeypatch.setenv("TELEPORT_PROXY", "proxy.example:443")
    monkeypatch.setenv("TELEPORT_CLUSTER", "env-cluster")
    s = Settings(_env_file=None)
    assert s.teleport_proxy == "proxy.example:443"
    assert s.teleport_cluster == "env-cluster"


async def test_login_targets_the_configured_cluster(monkeypatch, tmp_path):
    """TELEPORT_CLUSTER 曾经是死配置：README 让运维填它，代码却始终用
    `_proxy_to_cluster(proxy)` 推导。多集群 proxy 上 hostname ≠ cluster，
    于是登录静默连错集群。"""
    from app.infrastructure.auth.plugins import teleport as tp

    captured: dict = {}

    async def fake_run_with_pty(cmd, lines, *, env=None, timeout=60.0, **_kw):
        captured["cmd"] = cmd
        return (0, "", "")

    monkeypatch.setattr(tp, "_run_with_pty", fake_run_with_pty)
    monkeypatch.setattr(tp, "tsh_available", lambda *_: True)
    monkeypatch.setattr(tp, "get_settings", lambda: Settings(
        teleport_proxy="proxy.example.com:443",
        teleport_cluster="prod-cluster",
        teleport_auth="local",
    ))

    await tp.TeleportPlugin().login(
        "alice", {"password": "pw", "otp": ""}, tmp_path,
    )
    assert captured["cmd"][-1] == "prod-cluster"


async def test_login_falls_back_to_proxy_hostname_when_cluster_unset(monkeypatch, tmp_path):
    from app.infrastructure.auth.plugins import teleport as tp

    captured: dict = {}

    async def fake_run_with_pty(cmd, lines, *, env=None, timeout=60.0, **_kw):
        captured["cmd"] = cmd
        return (0, "", "")

    monkeypatch.setattr(tp, "_run_with_pty", fake_run_with_pty)
    monkeypatch.setattr(tp, "tsh_available", lambda *_: True)
    monkeypatch.setattr(tp, "get_settings", lambda: Settings(
        teleport_proxy="proxy.example.com:443",
        teleport_cluster="",           # operator did not name one
        teleport_auth="local",
    ))

    await tp.TeleportPlugin().login(
        "alice", {"password": "pw", "otp": ""}, tmp_path,
    )
    assert captured["cmd"][-1] == "proxy.example.com"


def test_settings_drops_teleport_user_field():
    s = Settings()
    assert "teleport_user" not in s.model_fields


def test_tsh_available_uses_path():
    """tsh_available() must not raise even when `tsh` isn't installed."""
    # We just assert the function is callable; the binary may or may not exist
    # on the test host. Both outcomes are acceptable.
    result = tsh_available("definitely-not-on-path-xyz")
    assert result is False


@pytest.mark.asyncio
async def test_run_with_pty_feeds_stdin_through_a_real_terminal():
    """`sh` reads one line and echoes it; if we see it back, the PTY plumbing works.

    This is the regression guard for the tsh "cannot perform password login
    without a terminal" error: `_run_with_pty` must give the child a tty so
    isatty(0) is true and any password prompt gets answered.

    We use `read; echo` (one line) instead of `cat` because the helper
    intentionally leaves the PTY master open until the child exits — `cat`
    would block on EOF forever.
    """
    rc, out, _err = await _run_with_pty(
        ["/bin/sh", "-c", "read line; echo \"GOT:$line\""],
        [b"hello-from-pty"],  # contract: one bytes item per stdin line
        timeout=5.0,
    )
    assert rc == 0
    assert "GOT:hello-from-pty" in out

def test_is_mfa_prompt_detects_totp_stall():
    assert _is_mfa_prompt("Enter an OTP code from a device:\n") is True
    assert _is_mfa_prompt("please enter your MFA token") is True
    assert _is_mfa_prompt("Enter password for Teleport user bob:") is False
    assert _is_mfa_prompt("access denied") is False


def test_session_env_strips_proxy_and_host_cluster(tmp_path, monkeypatch):
    from app.infrastructure.auth.plugins.teleport import TeleportPlugin
    monkeypatch.setenv("HTTPS_PROXY", "http://srt.token@127.0.0.1:63975")
    env = TeleportPlugin._env(tmp_path)
    for k in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        assert env[k] == ""


@pytest.mark.asyncio
async def test_run_with_pty_stops_fast_on_real_otp_prompt():
    """开了 MFA、但没填验证码时：看到 OTP 提问立即返回，不干等 timeout。"""
    import time
    from app.infrastructure.auth.plugins.teleport import _is_otp_ask, _run_with_pty

    t0 = time.monotonic()
    script = (
        "printf 'Cluster requires OTP\\nPassword: ' >&2; read p; "
        "printf '\\nEnter an OTP code from a device: ' >&2; sleep 30"
    )
    rc, out, err = await _run_with_pty(
        ["/bin/sh", "-c", script], [b"pw"], timeout=8.0, stop_on_otp_prompt=True,
    )
    assert time.monotonic() - t0 < 4.0, f"stalled instead of failing fast ({time.monotonic() - t0:.1f}s)"
    assert rc != 0
    assert _is_otp_ask(out + err) is True


def test_is_otp_ask_ignores_banner_before_password_prompt():
    from app.infrastructure.auth.plugins.teleport import _is_otp_ask
    banner = "This cluster uses OTP MFA.\nEnter password for Teleport user bob:"
    assert _is_otp_ask(banner) is False
    assert _is_otp_ask("Enter an OTP code from a device:") is True


@pytest.mark.asyncio
async def test_run_with_pty_does_not_wait_for_timeout_when_child_exits_with_otp_pending():
    """填了 OTP 但 tsh 读密码后立刻退出（密码错 / DNS 不通）时，不能干等到 timeout。

    回归：2026-12-23 用户截图「一直是登录中…」——之前循环只在 pending 为空
    时才看 proc.returncode，填了 OTP 时 pending 还剩一项，于是硬等满 60 秒。
    """
    import time
    from app.infrastructure.auth.plugins.teleport import _run_with_pty

    t0 = time.monotonic()
    script = "read p; echo 'ERROR: dial tcp: lookup x: no such host' >&2; exit 1"
    rc, out, err = await _run_with_pty(
        ["/bin/sh", "-c", script], [b"pw", b"123456"], timeout=20.0,
    )
    elapsed = time.monotonic() - t0
    assert rc == 1
    assert "no such host" in err
    assert elapsed < 5.0, f"waited {elapsed:.1f}s instead of exiting when tsh died"
