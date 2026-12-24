"""登录前置检查 + 一键完成前置准备。

守四件事：

* `.env` 的受控写：只改那一行、保留注释、白名单挡住凭据类键、缓存立刻失效；
* Teleport 的 prepare：**只补缺不覆盖**，代理地址按 host[:port] 校验；
* 集群凭据的 preflight/prepare：内网 / 明文 http 开关、exec 白名单目录；
* 路由：GET 静态检查、POST /check 带上下文、POST /prepare 一键补齐（坏入参 400）。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping

import pytest
from fastapi.testclient import TestClient

from app.infrastructure.auth.plugins.base import AuthError, Check, FormField, Identity, Kubeconfig
from app.infrastructure.auth.plugins.credentials import CredentialsPlugin
from app.infrastructure.auth.plugins.teleport import TeleportPlugin
from app.infrastructure.config.env_file import persist_setting
from app.infrastructure.config.settings import get_settings


async def _async_ok(*_args, **_kwargs):
    return (True, "", "")


async def _async_unreachable(*_args, **_kwargs):
    """目标域名没有记录（解析器本身正常）—— 探测的三个返回值。"""
    return (
        False,
        "这个域名解析不出来；解析器本身正常（公网域名能解析）",
        "确认这台服务器已连接公司内网 / VPN、内网 DNS 已生效；也核对一下地址有没有写错",
    )


# ── .env 受控写 ───────────────────────────────────────────────────────────


def test_persist_setting_rewrites_only_that_key_and_keeps_comments(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# 注释要留着\nTELEPORT_AUTH=oidc\nOTHER=1\n")
    persist_setting("TELEPORT_AUTH", "local")
    text = env.read_text()
    assert "# 注释要留着" in text
    assert "TELEPORT_AUTH=local" in text
    assert "TELEPORT_AUTH=oidc" not in text
    assert "OTHER=1" in text
    # 当前进程立刻看到新值（清缓存 + 写 os.environ）
    assert os.environ["TELEPORT_AUTH"] == "local"
    assert get_settings().teleport_auth == "local"


def test_persist_setting_appends_when_key_is_absent(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OTHER=1\n")
    persist_setting("TELEPORT_AUTH", "local")
    assert env.read_text().splitlines() == ["OTHER=1", "TELEPORT_AUTH=local"]


def test_persist_setting_refuses_keys_outside_the_whitelist(tmp_path):
    with pytest.raises(ValueError):
        persist_setting("API_TOKEN", "secret")
    with pytest.raises(ValueError):
        persist_setting("TELEPORT_PROXY", "a.example\nAPI_TOKEN=leak")
    assert not (tmp_path / ".env").exists()


# ── Teleport：只补缺不覆盖 ───────────────────────────────────────────────


@pytest.fixture()
def teleport_plugin(monkeypatch):
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport.tsh_available", lambda *a, **k: True,
    )
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._probe_proxy", _async_ok)
    get_settings.cache_clear()
    yield TeleportPlugin()
    get_settings.cache_clear()


async def test_teleport_prepare_fills_missing_proxy_and_auth(teleport_plugin, monkeypatch, tmp_path):
    monkeypatch.setenv("TELEPORT_PROXY", "")
    monkeypatch.setenv("TELEPORT_AUTH", "oidc")
    get_settings.cache_clear()

    checks = await teleport_plugin.prepare({"proxy": "https://Proxy.Example.com:443/"})
    by_key = {c.key: c for c in checks}
    assert by_key["proxy_configured"].ok is True
    assert by_key["auth_mode"].ok is True
    assert by_key["proxy_reachable"].ok is True

    saved = (tmp_path / ".env").read_text()
    assert "TELEPORT_PROXY=proxy.example.com:443" in saved
    assert "TELEPORT_AUTH=local" in saved


async def test_teleport_prepare_never_overwrites_an_operator_value(
    teleport_plugin, monkeypatch, tmp_path,
):
    monkeypatch.setenv("TELEPORT_PROXY", "keep.example.com:443")
    monkeypatch.setenv("TELEPORT_AUTH", "local")
    get_settings.cache_clear()

    await teleport_plugin.prepare({"proxy": "evil.example.com:443"})
    assert get_settings().teleport_proxy == "keep.example.com:443"
    env = tmp_path / ".env"
    assert not env.exists() or "evil" not in env.read_text()


async def test_teleport_prepare_rejects_a_bad_proxy(teleport_plugin, monkeypatch, tmp_path):
    monkeypatch.setenv("TELEPORT_PROXY", "")
    monkeypatch.setenv("TELEPORT_AUTH", "local")
    get_settings.cache_clear()

    with pytest.raises(AuthError) as ei:
        await teleport_plugin.prepare({"proxy": "proxy.example.com/some/path"})
    assert ei.value.code == "invalid_proxy"
    env = tmp_path / ".env"
    assert not env.exists() or "proxy.example.com" not in env.read_text()


async def test_teleport_prepare_points_tsh_binary_at_a_found_tsh(monkeypatch, tmp_path):
    fake = tmp_path / "bin" / "tsh"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)

    # 模拟：PATH 里没有 tsh（tsh_available("tsh") False），但把它配成
    # TSH_BINARY 之后可用（shutil.which 对可执行的绝对路径返回路径）。
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport.tsh_available",
        lambda binary="tsh": binary == str(fake),
    )
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport._find_tsh", lambda: str(fake),
    )
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._probe_proxy", _async_ok)
    monkeypatch.setenv("TELEPORT_PROXY", "proxy.example:443")
    monkeypatch.setenv("TELEPORT_AUTH", "local")
    get_settings.cache_clear()

    checks = await TeleportPlugin().prepare({})
    by_key = {c.key: c for c in checks}
    assert by_key["tsh_installed"].ok is True
    assert f"TSH_BINARY={fake}" in (tmp_path / ".env").read_text()


async def test_teleport_prepare_does_not_override_a_configured_tsh_binary(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport.tsh_available", lambda *a, **k: False,
    )
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport._find_tsh", lambda: "/opt/somewhere/tsh",
    )
    # 不打桩就会真去解析 proxy.example：探测现在返回三个值，这个测试本来
    # 只关心 TSH_BINARY 不被覆盖，不该依赖开发机的 DNS。
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._probe_proxy", _async_ok)
    monkeypatch.setenv("TSH_BINARY", "/custom/tsh")
    monkeypatch.setenv("TELEPORT_PROXY", "proxy.example:443")
    monkeypatch.setenv("TELEPORT_AUTH", "local")
    get_settings.cache_clear()

    checks = await TeleportPlugin().prepare({})
    by_key = {c.key: c for c in checks}
    assert by_key["tsh_installed"].ok is False
    assert by_key["tsh_installed"].fixable is False
    env = tmp_path / ".env"
    assert not env.exists() or "somewhere" not in env.read_text()


async def test_teleport_preflight_marks_what_one_click_can_fix(monkeypatch):
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport.tsh_available", lambda *a, **k: False,
    )
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._find_tsh", lambda: "")
    monkeypatch.setenv("TELEPORT_PROXY", "")
    monkeypatch.setenv("TELEPORT_AUTH", "oidc")
    get_settings.cache_clear()

    checks = await TeleportPlugin().preflight()
    by_key = {c.key: c for c in checks}
    assert by_key["tsh_installed"].ok is False
    assert by_key["tsh_installed"].fixable is False  # 机器上根本没有 tsh，页面修不了
    assert by_key["proxy_configured"].fixable is True
    assert by_key["auth_mode"].fixable is True


async def test_teleport_preflight_unreachable_proxy_is_not_fixable(teleport_plugin, monkeypatch):
    monkeypatch.setenv("TELEPORT_PROXY", "proxy.example:443")
    get_settings.cache_clear()
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport._probe_proxy", _async_unreachable,
    )
    checks = await teleport_plugin.preflight()
    by_key = {c.key: c for c in checks}
    assert by_key["proxy_reachable"].ok is False
    assert by_key["proxy_reachable"].fixable is False
    assert "内网" in by_key["proxy_reachable"].fix

# ── 集群凭据：preflight / prepare ─────────────────────────────────────────


async def test_credentials_preflight_reports_switches_and_available_plugins(monkeypatch):
    monkeypatch.setenv("CREDENTIALS_ALLOW_PRIVATE_NETWORK", "false")
    get_settings.cache_clear()

    checks = await CredentialsPlugin().preflight()
    by_key = {c.key: c for c in checks}
    assert by_key["private_network"].ok is False
    assert by_key["private_network"].fixable is True
    assert by_key["exec_plugins"].ok is True


async def test_credentials_prepare_turns_private_network_back_on(monkeypatch, tmp_path):
    monkeypatch.setenv("CREDENTIALS_ALLOW_PRIVATE_NETWORK", "false")
    get_settings.cache_clear()

    checks = await CredentialsPlugin().prepare({})
    by_key = {c.key: c for c in checks}
    assert by_key["private_network"].ok is True
    assert get_settings().credentials_allow_private_network is True
    assert "CREDENTIALS_ALLOW_PRIVATE_NETWORK=true" in (tmp_path / ".env").read_text()


async def test_credentials_preflight_flags_plain_http_and_prepare_enables_it(
    monkeypatch, tmp_path,
):
    monkeypatch.setenv("CREDENTIALS_ALLOW_PRIVATE_NETWORK", "true")
    get_settings.cache_clear()

    plugin = CredentialsPlugin()
    checks = await plugin.preflight({"server": "http://10.0.0.5:6443"})
    by_key = {c.key: c for c in checks}
    assert by_key["plain_http"].ok is False
    assert by_key["plain_http"].fixable is True
    # 明文 http 没打开前不做可达性探测，直接说被策略拦下
    assert by_key["api_server_reachable"].ok is False

    checks = await plugin.prepare({"server": "http://10.0.0.5:6443"})
    by_key = {c.key: c for c in checks}
    assert by_key["plain_http"].ok is True
    assert "CREDENTIALS_ALLOW_HTTP=true" in (tmp_path / ".env").read_text()


async def test_credentials_preflight_reports_incomplete_input_without_dns_probe(monkeypatch):
    """敲到一半的地址 / 填错字段的用户名：说输入没填完整，不报 DNS 结论。"""
    monkeypatch.setenv("CREDENTIALS_ALLOW_PRIVATE_NETWORK", "true")
    get_settings.cache_clear()

    probed: list[str] = []

    async def fake_probe(url, *_a, **_k):
        probed.append(url)
        return False, "这个域名解析不出来；解析器本身正常（公网域名能解析）", "x"

    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.credentials._probe_api_server", fake_probe,
    )
    for server, fragment in (
        ("zhangpeng", "还没填完整"),
        ("not a url", "空格"),
        ("https://", "主机名"),
    ):
        checks = await CredentialsPlugin().preflight({"server": server})
        by_key = {c.key: c for c in checks}
        assert by_key["api_server_reachable"].ok is False
        assert fragment in by_key["api_server_reachable"].detail, by_key["api_server_reachable"].detail
        assert "解析" not in by_key["api_server_reachable"].detail
    assert probed == []


async def test_credentials_preflight_probes_the_typed_server(monkeypatch):
    monkeypatch.setenv("CREDENTIALS_ALLOW_PRIVATE_NETWORK", "true")
    get_settings.cache_clear()

    seen: list[str] = []

    async def fake_probe(url, *_a, **_k):
        seen.append(url)
        return False, "端口连不上（连接超时或被拒）", "确认这台服务器到该地址的网络可达（内网 / VPN / 安全组），再重新检查"

    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.credentials._probe_api_server", fake_probe,
    )
    checks = await CredentialsPlugin().preflight({"server": "https://10.0.0.5:6443"})
    by_key = {c.key: c for c in checks}
    assert seen == ["https://10.0.0.5:6443"]
    assert by_key["api_server_reachable"].ok is False
    assert by_key["api_server_reachable"].fixable is False


async def test_credentials_preflight_reads_the_server_from_a_pasted_kubeconfig(monkeypatch):
    monkeypatch.setenv("CREDENTIALS_ALLOW_PRIVATE_NETWORK", "true")
    get_settings.cache_clear()

    seen = []

    async def fake_probe(url, *_a, **_k):
        seen.append(url)
        return True, "", ""

    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.credentials._probe_api_server", fake_probe,
    )
    kubeconfig = (
        "apiVersion: v1\nkind: Config\n"
        "clusters:\n- name: c\n  cluster:\n    server: https://k8s.internal:6443\n"
        "contexts:\n- name: ctx\n  context:\n    cluster: c\n    user: u\n"
        "current-context: ctx\n"
    )
    checks = await CredentialsPlugin().preflight({"kubeconfig": kubeconfig})
    by_key = {c.key: c for c in checks}
    assert seen == ["https://k8s.internal:6443"]
    assert by_key["api_server_reachable"].ok is True


async def test_credentials_prepare_adds_an_exec_plugin_directory_to_the_allowlist(
    monkeypatch, tmp_path,
):
    monkeypatch.setenv("CREDENTIALS_ALLOW_PRIVATE_NETWORK", "true")
    monkeypatch.setattr("shutil.which", lambda _c: None)
    # 这个测试只关心 exec 白名单目录；不打桩就会真去解析 k8s.internal。
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.credentials._probe_api_server", _async_ok,
    )
    get_settings.cache_clear()

    plugin_dir = tmp_path / "plugins"
    plugin_dir.mkdir()
    aws = plugin_dir / "aws"
    aws.write_text("#!/bin/sh\n")
    aws.chmod(0o755)

    kubeconfig = (
        "apiVersion: v1\nkind: Config\n"
        "clusters:\n- name: c\n  cluster:\n    server: https://k8s.internal:6443\n"
        "contexts:\n- name: ctx\n  context:\n    cluster: c\n    user: u\n"
        "current-context: ctx\n"
        "users:\n- name: u\n  user:\n    exec:\n"
        f"      command: {aws}\n      args: [\"eks\", \"get-token\"]\n"
    )

    before = {c.key: c for c in await CredentialsPlugin().preflight({"kubeconfig": kubeconfig})}
    exec_check = before["exec:aws"]
    assert exec_check.ok is False
    assert exec_check.fixable is True

    after = {c.key: c for c in await CredentialsPlugin().prepare({"kubeconfig": kubeconfig})}
    assert after["exec:aws"].ok is True
    assert str(plugin_dir) in (tmp_path / ".env").read_text()


# ── 路由 ─────────────────────────────────────────────────────────────────


class _Plugin:
    def __init__(self, pid: str) -> None:
        self.id = pid
        self.label = pid
        self.seen: list[dict[str, str]] = []
        self.prepared: list[dict[str, str]] = []

    def form_fields(self) -> list[FormField]:
        return [FormField(name=f"{self.id}_field", label=self.id)]

    async def login(self, username: str, fields: Mapping[str, str], session_dir: Path) -> Identity:
        return Identity(username=username)

    async def list_clusters(self, identity: Identity, session_dir: Path) -> list[str]:
        return []

    async def acquire(self, identity: Identity, cluster: str, session_dir: Path) -> Kubeconfig:
        return Kubeconfig(yaml=b"x", context=cluster)

    async def logout(self, identity: Identity, session_dir: Path) -> None:
        return None

    async def preflight(self, params=None):
        self.seen.append(dict(params or {}))
        return [Check(
            key="probe", ok=False, label="检查", detail="细节",
            fix="下一步", fixable=True,
        )]

    async def prepare(self, params=None):
        self.prepared.append(dict(params or {}))
        return [Check(key="probe", ok=True, label="检查")]


def _client(monkeypatch, plugins, *, client=("127.0.0.1", 50000)):
    import app.interface.api.v1.routes.auth as auth_route
    monkeypatch.setattr(auth_route, "available_plugins", lambda: plugins)

    def _plugin_for(provider_id=None):
        for p in plugins:
            if p.id == provider_id:
                return p
        if provider_id:
            raise ValueError(f"unknown auth provider: {provider_id!r}")
        return plugins[0] if len(plugins) == 1 else None

    monkeypatch.setattr(auth_route, "plugin_for", _plugin_for)
    from app.main import app
    return TestClient(app, client=client)


def test_get_preflight_exposes_fixable(monkeypatch):
    client = _client(monkeypatch, [_Plugin("teleport")])
    body = client.get("/api/v1/auth/preflight", params={"provider": "teleport"}).json()
    assert body["ready"] is False
    assert body["checks"][0]["fixable"] is True


def test_post_check_passes_form_context_and_never_mutates(monkeypatch):
    plugin = _Plugin("credentials")
    client = _client(monkeypatch, [plugin])
    r = client.post(
        "/api/v1/auth/preflight/check",
        json={"provider": "credentials", "params": {"server": "https://k8s:6443"}},
    )
    assert r.status_code == 200
    assert plugin.seen == [{"server": "https://k8s:6443"}]
    assert plugin.prepared == []


def test_post_prepare_runs_prepare_and_returns_fresh_checks(monkeypatch):
    plugin = _Plugin("teleport")
    client = _client(monkeypatch, [plugin])
    r = client.post(
        "/api/v1/auth/preflight/prepare",
        json={"provider": "teleport", "params": {"proxy": "proxy.example.com:443"}},
    )
    assert r.status_code == 200
    assert r.json()["ready"] is True
    assert plugin.prepared == [{"proxy": "proxy.example.com:443"}]


def test_prepare_maps_a_bad_proxy_to_400_with_the_message(monkeypatch):
    client = _client(monkeypatch, [TeleportPlugin()])
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport.tsh_available", lambda *a, **k: True,
    )
    import app.interface.api.v1.routes.auth as auth_route
    monkeypatch.setattr(auth_route, "plugin_for", lambda _pid=None: TeleportPlugin())
    monkeypatch.setenv("TELEPORT_PROXY", "")
    monkeypatch.setenv("TELEPORT_AUTH", "local")
    get_settings.cache_clear()

    r = client.post(
        "/api/v1/auth/preflight/prepare",
        json={"provider": "teleport", "params": {"proxy": "http://proxy.example.com/bad"}},
    )
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert detail["code"] == "invalid_proxy"
    assert "proxy.example.com" in detail["message"]


def test_preflight_rejects_unknown_provider_and_oversized_params(monkeypatch):
    client = _client(monkeypatch, [_Plugin("teleport")])
    assert client.get("/api/v1/auth/preflight", params={"provider": "nope"}).status_code == 400
    big = "x" * 300_000
    r = client.post(
        "/api/v1/auth/preflight/check",
        json={"provider": "teleport", "params": {"kubeconfig": big}},
    )
    assert r.status_code == 413


def test_prepare_from_remote_unauthenticated_is_refused(monkeypatch):
    """远程匿名调用不能改服务端 .env —— 即使处于开放模式。"""
    plugin = _Plugin("teleport")
    client = _client(monkeypatch, [plugin], client=("10.0.0.9", 50000))
    r = client.post(
        "/api/v1/auth/preflight/prepare",
        json={"provider": "teleport", "params": {"proxy": "proxy.example.com:443"}},
    )
    assert r.status_code == 403
    assert plugin.prepared == []


def test_prepare_from_remote_with_bearer_is_allowed(monkeypatch):
    """带 API_TOKEN 的脚本可以远程调用 prepare（属于已认证调用方）。"""
    plugin = _Plugin("teleport")
    monkeypatch.setenv("API_TOKEN", "s3cret")
    get_settings.cache_clear()
    client = _client(monkeypatch, [plugin], client=("10.0.0.9", 50000))
    r = client.post(
        "/api/v1/auth/preflight/prepare",
        headers={"Authorization": "Bearer s3cret"},
        json={"provider": "teleport", "params": {"proxy": "proxy.example.com:443"}},
    )
    assert r.status_code == 200
    assert plugin.prepared == [{"proxy": "proxy.example.com:443"}]


def test_prepare_from_remote_with_session_cookie_is_allowed(monkeypatch):
    """已登录的会话（哪怕从远程浏览器）也可以调用 prepare。"""
    from app.infrastructure.auth import session as session_store
    plugin = _Plugin("teleport")
    monkeypatch.setenv("API_TOKEN", "s3cret")
    get_settings.cache_clear()
    sess = session_store.create_session("teleport", Identity(username="alice"), 60)
    client = _client(monkeypatch, [plugin], client=("10.0.0.9", 50000))
    r = client.post(
        "/api/v1/auth/preflight/prepare",
        cookies={session_store.COOKIE_NAME: sess.token},
        json={"provider": "teleport", "params": {"proxy": "proxy.example.com:443"}},
    )
    assert r.status_code == 200
    assert plugin.prepared == [{"proxy": "proxy.example.com:443"}]
