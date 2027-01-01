"""开放模式的告警必须和真正的鉴权开关说同一件事。

**为什么这件事值得一个文件。** 告警条件曾经是
`not teleport_configured and not api_token` —— 它看 Teleport，**完全不看
`AUTH_PROVIDER`**。而真正的开关 `is_open_mode()` 看的是
`auth_provider or api_token`。

于是有一整类部署落在两者的缝里：`TELEPORT_PROXY` 设了、`AUTH_PROVIDER`
留空。那是**开放模式** —— API 对每个匿名调用方都应答 —— 但告警不响。

这不是「多了一条或少了一条日志」。设了 `TELEPORT_PROXY` 的运维看到的是
「认证配好了」，实际跑的是裸奔的 API：任何人都能列 Pod、读日志、把自己的
地址配成模型端点。告警必须跟着真正的开关走，否则它说的是反话。

这个文件断言的是**告警条件与守卫一致**，不是「某几个变量的组合」——
后者会让人以为改个变量名就够了。
"""
from __future__ import annotations

import pytest

from app.infrastructure.config.settings import get_settings, is_open_mode


def _configure(
    monkeypatch,
    *,
    teleport: str = "",
    provider: str = "",
    token: str = "",
    allow_open: bool = True,
) -> None:
    """配置部署形态。默认显式开开放模式（否则「没配认证」是拒绝而不是开放）。"""
    monkeypatch.setenv("TELEPORT_PROXY", teleport)
    monkeypatch.setenv("AUTH_PROVIDER", provider)
    monkeypatch.setenv("API_TOKEN", token)
    monkeypatch.setenv("ALLOW_OPEN_MODE", "true" if allow_open else "false")
    get_settings.cache_clear()


@pytest.mark.parametrize("teleport,provider,token", [
    # The deployment that used to slip through: Teleport is configured, but
    # the AUTH_PROVIDER that would actually switch authentication on is empty.
    ("proxy.example.com:443", "", ""),
    ("proxy.example.com:443", "", "tok"),
    ("", "", ""),
])
def test_the_warning_follows_the_auth_switch(
    monkeypatch, teleport: str, provider: str, token: str
):
    """Whatever the configuration, the warning and the guard must agree.

    The guard is `is_open_mode()`; the warning is `open_mode_warning_needed()`.
    If they ever diverge, the operator is being told one thing while the
    server does another.
    """
    from app.main import open_mode_warning_needed

    _configure(monkeypatch, teleport=teleport, provider=provider, token=token)
    assert open_mode_warning_needed() == is_open_mode()


def test_a_teleport_only_deployment_is_open_mode_and_must_warn(monkeypatch):
    """The concrete regression: TELEPORT_PROXY set, AUTH_PROVIDER empty.

    Before the fix this combination warned nothing, because the condition
    only looked at Teleport.
    """
    from app.main import open_mode_warning_needed

    _configure(monkeypatch, teleport="proxy.example.com:443", provider="", token="")
    assert is_open_mode() is True
    assert open_mode_warning_needed() is True


def test_a_configured_provider_does_not_warn(monkeypatch):
    _configure(monkeypatch, teleport="", provider="credentials", token="")
    from app.main import open_mode_warning_needed

    assert is_open_mode() is False
    assert open_mode_warning_needed() is False


def test_an_api_token_does_not_warn(monkeypatch):
    _configure(monkeypatch, teleport="", provider="", token="tok")
    from app.main import open_mode_warning_needed

    assert is_open_mode() is False
    assert open_mode_warning_needed() is False


def test_the_warning_is_not_about_teleport_anymore(monkeypatch):
    """Teleport being configured is not evidence that authentication is on.

    This is the assertion that fails against the old condition: it would
    have said "no warning" here, while the API was open.
    """
    from app.main import open_mode_warning_needed

    _configure(monkeypatch, teleport="proxy.example.com:443", provider="", token="")
    settings = get_settings()
    assert settings.teleport_configured is True   # Teleport IS configured
    assert open_mode_warning_needed() is True      # and the API is still open


def test_an_unknown_auth_provider_logs_an_error_but_does_not_crash(monkeypatch):
    """AUTH_PROVIDER 写错：启动时 log.error（登录会 503），但应用必须能起。"""
    import app.main as main_mod

    calls: list[tuple[str, dict]] = []

    class _Log:
        def error(self, event: str, **kw) -> None:
            calls.append((event, kw))

        def __getattr__(self, _name):
            return lambda *a, **k: None

    monkeypatch.setattr(main_mod, "log", _Log())
    _configure(monkeypatch, provider="no-such-plugin", token="")
    main_mod._check_auth_provider()   # 不抛
    assert len(calls) == 1
    event, kw = calls[0]
    assert event == "auth.provider.unknown"
    assert "no-such-plugin" in kw.get("error", "")
    assert "AUTH_PROVIDER" in kw.get("hint", "")


def test_an_empty_auth_provider_is_not_an_error(monkeypatch):
    """开放模式（AUTH_PROVIDER 空）不是错误，启动检查不得报错。"""
    import app.main as main_mod

    logged: list[str] = []

    class _Log:
        def error(self, event: str, **kw) -> None:
            logged.append(event)

        def __getattr__(self, _name):
            return lambda *a, **k: None

    monkeypatch.setattr(main_mod, "log", _Log())
    _configure(monkeypatch, provider="", token="")
    main_mod._check_auth_provider()
    assert logged == []


def test_a_known_auth_provider_passes_the_startup_check(monkeypatch):
    import app.main as main_mod

    logged: list[str] = []

    class _Log:
        def error(self, event: str, **kw) -> None:
            logged.append(event)

        def __getattr__(self, _name):
            return lambda *a, **k: None

    monkeypatch.setattr(main_mod, "log", _Log())
    _configure(monkeypatch, provider="credentials", token="")
    main_mod._check_auth_provider()
    assert logged == []


# ── 没配认证不再是「开放」，而是「拒绝」（fail closed）─────────────────────
#
# 从前 `AUTH_PROVIDER` 和 `API_TOKEN` 都留空就等于开放模式：运维忘了配，
# API 就交给任何匿名调用方。现在要开放必须显式 `ALLOW_OPEN_MODE=true`。

def test_missing_auth_configuration_is_not_open_mode_by_default(monkeypatch):
    """没配认证方式、也没显式开开放模式 → 不是开放模式，请求会被拒绝。"""
    _configure(monkeypatch, provider="", token="", allow_open=False)
    assert is_open_mode() is False


def test_explicit_allow_open_mode_without_auth_is_open(monkeypatch):
    """显式开了、且确实没配认证方式 → 才是开放模式。"""
    _configure(monkeypatch, provider="", token="", allow_open=True)
    assert is_open_mode() is True


def test_explicit_allow_open_mode_does_not_override_a_configured_provider(monkeypatch):
    """开了 ALLOW_OPEN_MODE 但配了认证方式 → 仍然要登录（显式开放不能削掉认证）。"""
    _configure(monkeypatch, provider="credentials", token="", allow_open=True)
    assert is_open_mode() is False


def test_the_warning_matches_the_guard_in_the_fail_closed_state(monkeypatch):
    """fail-closed 时告警与守卫仍然一致：都不说「开放」。"""
    from app.main import open_mode_warning_needed

    _configure(monkeypatch, provider="", token="", allow_open=False)
    assert is_open_mode() is False
    assert open_mode_warning_needed() is False


def test_an_unconfigured_deployment_is_reported_as_unconfigured(monkeypatch):
    """`auth_configured()` False = 没有任何认证方式（与是否开开放模式无关）。"""
    from app.infrastructure.config.settings import auth_configured

    _configure(monkeypatch, provider="", token="", allow_open=False)
    assert auth_configured() is False
    _configure(monkeypatch, provider="teleport", token="", allow_open=False)
    assert auth_configured() is True
