"""TeleportPlugin: per-session tsh credentials via the AuthPlugin contract.

We mock the subprocess layer (`_run_with_pty` / `_list_kube_clusters` /
`_current_context`) so the tests stay fast and don't shell out to a real
Teleport proxy. The plugin's job is to assemble the right command/env and
classify the failure mode — that contract is what these tests pin down.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.infrastructure.auth.plugins.base import AuthError
from app.infrastructure.auth.plugins.teleport import TeleportPlugin


@pytest.fixture()
def plugin(monkeypatch, tmp_path):
    from app.infrastructure.config.settings import get_settings
    monkeypatch.setenv("TELEPORT_PROXY", "proxy.example:443")
    monkeypatch.setenv("TELEPORT_AUTH", "local")
    # These tests are about the CLASSIFICATION of tsh's output, not about
    # whether tsh is installed. `login()` checks for the binary before it
    # runs anything, so on a machine without `tsh` (a CI runner, a fresh
    # checkout) it raised "not in PATH" and every assertion about the
    # failure mode below was never reached — the suite passed locally and
    # failed in CI for a reason that has nothing to do with the code.
    #
    # The binary's presence is its own test (`test_teleport_module.py` and
    # `tsh_available` itself); stubbing it here keeps this file about the
    # plugin's contract. Same stub the sibling file already uses.
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport.tsh_available", lambda *a, **k: True,
    )
    get_settings.cache_clear()
    yield TeleportPlugin()
    get_settings.cache_clear()


async def _fake_clusters(env: dict) -> list[str]:
    return ["c1"]


async def test_login_passes_username_and_session_env(plugin, tmp_path, monkeypatch):
    captured = {}

    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        captured["cmd"] = cmd
        captured["env"] = env or {}
        captured["lines"] = lines
        return 0, "ok", ""

    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._list_kube_clusters",
                        _fake_clusters)
    ident = await plugin.login("bob", {"password": "pw", "otp": ""}, tmp_path)
    assert ident.username == "bob"
    assert "--user=bob" in captured["cmd"]
    assert "--mfa-mode=otp" not in captured["cmd"]
    assert captured["env"]["TELEPORT_HOME"] == str(tmp_path / "tsh")
    assert captured["env"]["KUBECONFIG"] == str(tmp_path / "kubeconfig.yaml")
    # The host's Teleport identity must not leak into the session login.
    assert captured["env"]["TELEPORT_KUBE_CLUSTER"] == ""
    assert captured["env"]["TELEPORT_CLUSTER"] == ""
    assert captured["lines"] == [b"pw"]

async def test_login_with_otp_forces_otp_mfa_mode(plugin, tmp_path, monkeypatch):
    """OTP given → tsh must not fall into a webauthn ceremony the code can't answer."""
    captured = {}

    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        captured["cmd"] = cmd
        return 0, "ok", ""

    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._list_kube_clusters",
                        _fake_clusters)
    await plugin.login("bob", {"password": "pw", "otp": "123456"}, tmp_path)
    assert "--mfa-mode=otp" in captured["cmd"]


async def test_login_refuses_an_auth_mode_it_cannot_drive(plugin, tmp_path, monkeypatch):
    """TELEPORT_AUTH 透传给了 tsh，但只有 local/password 能走通。

    oidc/saml 之类要浏览器交互，而这里只有 PTY 里的两行输入 —— 不拦就会等到
    超时，然后报「用户名或密码错误」，那是关于用户密码的假事实。
    """
    from app.infrastructure.config.settings import get_settings

    monkeypatch.setenv("TELEPORT_AUTH", "oidc")
    get_settings.cache_clear()

    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        raise AssertionError("tsh must not be launched for an unsupported auth mode")

    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": ""}, tmp_path)
    assert ei.value.code == "unavailable"
    assert "local" in ei.value.message and "oidc" in ei.value.message
    # 不能把代理地址之类的配置泄漏给未认证的调用方。
    assert "proxy.example" not in ei.value.message


async def test_login_refuses_an_empty_auth_mode(plugin, tmp_path, monkeypatch):
    """空 TELEPORT_AUTH 比 oidc 更糟：它会传给 `tsh --auth=` 并永远走不通。"""
    from app.infrastructure.config.settings import get_settings

    monkeypatch.setenv("TELEPORT_AUTH", "")
    get_settings.cache_clear()
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": ""}, tmp_path)
    assert ei.value.code == "unavailable"


async def test_login_rejects_a_non_ascii_otp_as_invalid_credentials(
    plugin, tmp_path, monkeypatch,
):
    """非 ASCII 的 otp 曾经在 `otp.encode("ascii")` 抛 UnicodeEncodeError → 500。"""
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        raise AssertionError("tsh must not be launched with an unusable code")

    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    for bad in ("一二三四五六", "12345６", "12a456"):
        with pytest.raises(AuthError) as ei:
            await plugin.login("bob", {"password": "pw", "otp": bad}, tmp_path)
        assert ei.value.code == "invalid_credentials", bad


async def test_login_env_paths_are_absolute(plugin, tmp_path, monkeypatch):
    """`tsh kube login` copies TELEPORT_HOME into the kubeconfig's exec block,
    and the Kubernetes SDK runs that exec with CWD = the kubeconfig's own
    directory. A relative path resolves against the wrong directory, tsh finds
    no profile ("Having problems with relogin"), and every API call 403s.
    """
    captured = {}

    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        captured["env"] = env or {}
        return 0, "ok", ""

    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    monkeypatch.chdir(tmp_path)
    await plugin.login("bob", {"password": "pw", "otp": ""}, Path("rel/session"))
    assert os.path.isabs(captured["env"]["TELEPORT_HOME"])
    assert os.path.isabs(captured["env"]["KUBECONFIG"])


async def test_login_maps_mfa_prompt(plugin, tmp_path, monkeypatch):
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 124, "Enter an OTP code from a device:", "timeout"
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": ""}, tmp_path)
    assert ei.value.code == "mfa_required"


async def test_login_maps_a_security_key_prompt_to_mfa_required(
    plugin, tmp_path, monkeypatch,
):
    """只用安全密钥的账号：tsh 说「Tap your security key」，那也是 MFA 要求。

    没有这条关键词的话它会落成 invalid_credentials（「用户名或密码错误」）——
    关于用户密码的假事实。
    """
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 1, "Tap your security key", ""
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": ""}, tmp_path)
    assert ei.value.code == "mfa_required"


async def test_login_maps_bad_otp(plugin, tmp_path, monkeypatch):
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 1, "Enter an OTP code from a device:\ninvalid", ""
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": "000000"}, tmp_path)
    assert ei.value.code == "bad_otp"


async def test_login_reports_a_real_tsh_failure_without_quoting_tsh(
    plugin, tmp_path, monkeypatch,
):
    """tsh prints the OTP prompt before it resolves the target cluster.

    A failed login therefore contains "Enter an OTP code" AND a real error.
    Classifying by the prompt alone blames the user's code for it — which is
    exactly how a wrong TELEPORT_CLUSTER looked like a bad one-time code.

    But the message must not QUOTE tsh: this endpoint is unauthenticated,
    and tsh's own words carry file paths, proxy names and cluster names.
    The raw text stays in the server log.
    """
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 1, "", (
            "Enter password for Teleport user bob:\n"
            "Enter an OTP code from a device:\n"
            '\x1b[31mERROR: \x1b[0mremote cluster "cluster-a" is not found'
        )
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": "123456"}, tmp_path)
    assert ei.value.code == "invalid_credentials"
    assert "一次性码" not in ei.value.message
    assert "is not found" not in ei.value.message
    assert "cluster-a" not in ei.value.message


# Real tsh v18.10.0 output, captured against proxy.example.com on
# 2026-11-03. The order is the point: tsh asks for the one-time code FIRST
# and only then reports the failure, so a classifier that keys on "the output
# mentions an OTP" turns every unrelated error into "wrong code".
TSH_UNKNOWN_REMOTE_CLUSTER = (
    "Enter password for Teleport user alice:\n"
    "Enter an OTP code from a device:\n"
    '\x1b[31mERROR: \x1b[0mremote cluster "cluster-a" is not found'
)
TSH_UNREGISTERED_KUBE_CLUSTER = (
    "Enter password for Teleport user alice:\n"
    "Enter an OTP code from a device:\n"
    '\x1b[31mERROR: \x1b[0mKubernetes cluster '
    '"proxy.example.com-cluster-a" is not registered in this Teleport '
    "cluster; you can list registered Kubernetes clusters using 'tsh kube ls'"
)


@pytest.mark.parametrize(
    "output", [TSH_UNKNOWN_REMOTE_CLUSTER, TSH_UNREGISTERED_KUBE_CLUSTER]
)
async def test_real_tsh_failures_are_not_reported_as_a_wrong_code(
    plugin, tmp_path, monkeypatch, output
):
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 1, "", output
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": "123456"}, tmp_path)
    assert ei.value.code == "invalid_credentials"
    assert "一次性码" not in ei.value.message
    # The user sees tsh's own words, not a guess.
    assert "ERROR" not in ei.value.message


async def test_tsh_error_text_is_extracted_without_ansi_codes():
    from app.infrastructure.auth.plugins.teleport import _tsh_error

    assert _tsh_error(TSH_UNKNOWN_REMOTE_CLUSTER) == (
        'remote cluster "cluster-a" is not found'
    )
    assert "not registered" in _tsh_error(TSH_UNREGISTERED_KUBE_CLUSTER)
    assert _tsh_error("Enter an OTP code from a device:\n") == ""


async def test_login_still_reports_bad_otp_when_tsh_refuses_the_code(
    plugin, tmp_path, monkeypatch,
):
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 1, "", "Enter an OTP code from a device:\nERROR: invalid one-time password"
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": "123456"}, tmp_path)
    assert ei.value.code == "bad_otp"


async def test_login_reports_a_missing_tsh_binary(plugin, tmp_path, monkeypatch):
    """No `tsh` on PATH → say so, instead of failing as a wrong password.

    The plugin checks for the binary before it runs anything, so a server
    without `tsh` must report "unavailable" — a configuration fact the
    operator can act on — rather than "invalid credentials", which sends
    the user to re-type a password that was never the problem.

    The fixture stubs the binary check for every other test in this file,
    so without this one the branch would go untested.
    """
    from app.infrastructure.config.settings import get_settings

    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport.tsh_available", lambda *a, **k: False,
    )
    # 运维把 TSH_BINARY 配成了一条绝对路径：这条消息会回到**未认证**的登录
    # 调用方，回显它等于把服务端目录结构告诉对方。
    monkeypatch.setenv("TSH_BINARY", "/opt/teleport/bin/tsh")
    get_settings.cache_clear()

    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        raise AssertionError("tsh must not be run when it is not installed")

    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": ""}, tmp_path)
    assert ei.value.code == "unavailable"
    assert "tsh" in ei.value.message
    assert "/opt/teleport/bin/tsh" not in ei.value.message
    get_settings.cache_clear()


async def test_list_clusters_reports_kube_ls_failure_as_unavailable(
    plugin, tmp_path, monkeypatch,
):
    """A failed `tsh kube ls` must not read as "zero clusters".

    Returning [] made /auth/login answer `kube_clusters: [], clusters_error:
    null`; the frontend then walked straight into an empty console instead of
    showing the retryable cluster-enumeration error.
    """
    import app.infrastructure.auth.plugins.teleport as tp
    from app.infrastructure.auth.plugins.base import Identity

    monkeypatch.setattr(tp, "tsh_available", lambda *a, **k: True)

    async def fake_run(cmd, *, stdin=None, env=None, timeout=60.0):
        return (1, "", "ERROR: forbidden")

    monkeypatch.setattr(tp, "_run", fake_run)

    with pytest.raises(AuthError) as ei:
        await plugin.list_clusters(Identity("alice"), tmp_path)
    assert ei.value.code == "unavailable"


async def test_list_clusters_reports_malformed_output_as_unavailable(
    plugin, tmp_path, monkeypatch,
):
    import app.infrastructure.auth.plugins.teleport as tp
    from app.infrastructure.auth.plugins.base import Identity

    monkeypatch.setattr(tp, "tsh_available", lambda *a, **k: True)

    async def fake_run(cmd, *, stdin=None, env=None, timeout=60.0):
        return (0, "not-json", "")

    monkeypatch.setattr(tp, "_run", fake_run)

    with pytest.raises(AuthError) as ei:
        await plugin.list_clusters(Identity("alice"), tmp_path)
    assert ei.value.code == "unavailable"


async def test_list_clusters_keeps_genuinely_empty_result(
    plugin, tmp_path, monkeypatch,
):
    import app.infrastructure.auth.plugins.teleport as tp
    from app.infrastructure.auth.plugins.base import Identity

    monkeypatch.setattr(tp, "tsh_available", lambda *a, **k: True)

    async def fake_run(cmd, *, stdin=None, env=None, timeout=60.0):
        return (0, "[]", "")

    monkeypatch.setattr(tp, "_run", fake_run)

    assert await plugin.list_clusters(Identity("alice"), tmp_path) == []


async def test_acquire_runs_kube_login(plugin, tmp_path, monkeypatch):
    captured = {}

    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        captured["cmd"] = cmd
        (tmp_path / "kubeconfig.yaml").write_text("apiVersion: v1\nkind: Config\n")
        return 0, "", ""
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._current_context",
                        lambda session_dir: "c1")
    from app.infrastructure.auth.plugins.base import Identity
    kc = await plugin.acquire(Identity(username="bob"), "c1", tmp_path)
    assert captured["cmd"][:3] == ["tsh", "kube", "login"]
    assert "c1" in captured["cmd"]
    assert kc.yaml.startswith(b"apiVersion")
    assert kc.context == "c1"


async def _resolver_ok(*_a, **_k):
    return True


async def _resolver_dead(*_a, **_k):
    return False


async def test_login_dns_failure_is_reported_as_unreachable_not_wrong_password(
    plugin, tmp_path, monkeypatch,
):
    """真实 tsh v18 的 DNS 失败输出（2026-12-23 实测）。

    这是网络/前置条件问题，不是密码问题：不能返回 invalid_credentials
    （401「请检查用户名、密码」），否则用户会反复重输正确的密码。
    同时不能把 tsh 原文（内部域名、路径）回给未认证客户端。

    解析器正常（对照名解析得出来）时，文案才指向内网 / VPN。
    """
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 1, "", (
            'ERROR: Get "https://proxy.example.com:443/webapi/ping/local": '
            "dial tcp: lookup proxy.example.com: no such host"
        )
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport.resolver_works", _resolver_ok,
    )
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": ""}, tmp_path)
    assert ei.value.code == "teleport_unreachable"
    assert "内网" in ei.value.message or "VPN" in ei.value.message
    assert "proxy.example.com" not in ei.value.message
    assert "no such host" not in ei.value.message


async def test_login_dns_failure_with_a_dead_resolver_is_not_blamed_on_vpn(
    plugin, tmp_path, monkeypatch,
):
    """同一个 `no such host`，解析器不可用时不能让读者去查 VPN。

    2026-12-24 现场：服务进程跑在限制网络的沙箱里，连公网域名都解析不了，
    而代理在沙箱外完全可达。文案要说「解析器不可用」，不是「没连内网」。
    """
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 1, "", (
            'ERROR: Get "https://proxy.example.com:443/webapi/ping/local": '
            "dial tcp: lookup proxy.example.com: no such host"
        )
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport.resolver_works", _resolver_dead,
    )
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": ""}, tmp_path)
    assert ei.value.code == "teleport_unreachable"
    assert "公网域名也解析不出来" in ei.value.message
    assert "与内网 / VPN 无关" in ei.value.message
    assert "proxy.example.com" not in ei.value.message
    assert "no such host" not in ei.value.message


async def test_login_resolver_misbehaving_takes_the_control_lookup_path(
    plugin, tmp_path, monkeypatch,
):
    """`server misbehaving` 是解析器的另一种说法，同样要对照后再下结论。"""
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 1, "", "ERROR: lookup proxy.example.com: server misbehaving"
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport.resolver_works", _resolver_dead,
    )
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": ""}, tmp_path)
    assert ei.value.code == "teleport_unreachable"
    assert "公网域名也解析不出来" in ei.value.message
    assert "proxy.example.com" not in ei.value.message


async def test_login_connection_refused_never_asks_the_resolver(
    plugin, tmp_path, monkeypatch,
):
    """地址解析出来了、连接被拒：与 DNS 无关，不该多跑一次对照解析。"""
    asked: list[bool] = []

    async def spy(*_a, **_k):
        asked.append(True)
        return True

    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 1, "", "ERROR: dial tcp 10.0.0.2:443: connect: connection refused"
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport.resolver_works", spy)
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"password": "pw", "otp": ""}, tmp_path)
    assert ei.value.code == "teleport_unreachable"
    assert asked == []
    assert "10.0.0.2" not in ei.value.message


async def test_preflight_reports_unreachable_proxy(plugin, monkeypatch):
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport._probe_proxy",
        lambda proxy: _async_return((
            False,
            "这个域名解析不出来；解析器本身正常（公网域名能解析）",
            "确认这台服务器已连接公司内网 / VPN、内网 DNS 已生效",
        )),
    )
    checks = await plugin.preflight()
    by_key = {c.key: c for c in checks}
    assert by_key["tsh_installed"].ok is True
    assert by_key["proxy_configured"].ok is True
    assert by_key["auth_mode"].ok is True
    assert by_key["proxy_reachable"].ok is False
    assert "内网" in by_key["proxy_reachable"].fix
    assert all("proxy.example" not in (c.detail + c.fix + c.label) for c in checks)


async def _async_return(value):
    return value
