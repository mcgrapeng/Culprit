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


def _configure(monkeypatch, *, teleport: str = "", provider: str = "", token: str = "") -> None:
    monkeypatch.setenv("TELEPORT_PROXY", teleport)
    monkeypatch.setenv("AUTH_PROVIDER", provider)
    monkeypatch.setenv("API_TOKEN", token)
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
