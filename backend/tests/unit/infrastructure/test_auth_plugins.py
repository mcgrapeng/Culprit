"""AuthPlugin 契约与注册表。"""
from __future__ import annotations

import pytest

from app.infrastructure.auth.plugins import active_plugin, create_plugin
from app.infrastructure.auth.plugins.base import AuthError, FormField, Identity


def test_create_plugin_by_id():
    p = create_plugin("credentials")
    assert p.id == "credentials"
    assert isinstance(p.form_fields()[0], FormField)


def test_create_plugin_unknown_id_raises():
    with pytest.raises(ValueError):
        create_plugin("nope")


def test_active_plugin_follows_settings(monkeypatch):
    from app.infrastructure.config.settings import get_settings
    monkeypatch.setenv("AUTH_PROVIDER", "credentials")
    monkeypatch.setenv("API_TOKEN", "s3cret")
    get_settings.cache_clear()
    try:
        assert active_plugin() is not None
        assert active_plugin().id == "credentials"
    finally:
        get_settings.cache_clear()


def test_active_plugin_none_in_open_mode():
    assert active_plugin() is None


def test_auth_error_fields():
    e = AuthError("mfa_required", "需要一次性码")
    assert e.code == "mfa_required" and e.message == "需要一次性码"
    assert isinstance(e, Exception)


def test_every_field_carries_a_hint():
    """每个字段都要说清「填什么、从哪来」。

    **为什么这是插件的责任，不是前端的。**

    登录页上，读者面对的是一组字段 —— 可能是 1 个（共享令牌），也可能是 10
    个（SSH 跳板机）。他要回答的是「这一框填什么、这东西从哪来」。

    答案在**字段的 hint** 里。而「这一框是什么意思、这东西从哪来」正是插件
    最清楚的事 —— 它知道自己要什么凭据。

    写在前端会坏在两个地方：

      1. **漏改。** 每加一种登录方式就要改一次前端文案，而漏改的那一种会
         给读者一句错的话 ——「用你的 Teleport 账号登录」出现在一个用共享
         令牌的部署上，那是关于部署的**假事实**。
      2. **字段变了，文字没变。** 插件增删一个字段，前端的说明就与表单对不
         上了。

    所以 hint 住在插件里，前端只负责把它显示出来。
    """
    from app.infrastructure.auth.plugins import REGISTRY

    for plugin_id, plugin_cls in REGISTRY.items():
        fields = plugin_cls().form_fields()
        assert fields, f"{plugin_id} 没有声明任何字段"
        for f in fields:
            assert f.hint.strip(), (
                f"{plugin_id} 的字段「{f.name}」没有 hint —— "
                f"读者会对着这个框猜它要什么"
            )

    assert Identity(username="alice").extra == {}


def test_entry_point_plugin_is_discovered(monkeypatch):
    """第三方插件：pip 包声明 culprit.auth entry point，不改主仓库。"""
    import types

    class Demo:
        id = "corp_sso"
        label = "企业 SSO"

    ep = types.SimpleNamespace(name="corp_sso", load=lambda: Demo)
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins._discover_entry_points",
        lambda: {ep.name: ep.load()},
    )
    assert create_plugin("corp_sso").id == "corp_sso"


def test_an_entry_point_whose_name_differs_from_the_class_id_still_resolves(monkeypatch):
    """entry point 名与类 `id` 可以不同：/auth/status 给出类 id，登录提交它。

    以前只用 entry point 名当键，于是 `/auth/status` 展示的 id 提交回来
    被 `plugin_for` 判成「未配置」→ 400，登录页永远进不去。
    """
    import types

    from app.infrastructure.auth.plugins import plugin_for

    class Demo:
        id = "corp_sso"
        label = "企业 SSO"

    ep = types.SimpleNamespace(name="corp_entry", load=lambda: Demo)
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins._discover_entry_points",
        lambda: {ep.name: ep.load()},
    )
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.configured_provider_ids",
        lambda: ["corp_entry"],
    )
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins._construct_or_none",
        lambda pid: Demo() if pid in ("corp_entry", "corp_sso") else None,
    )
    assert create_plugin("corp_sso").id == "corp_sso"
    assert create_plugin("corp_entry").id == "corp_sso"
    assert plugin_for("corp_sso") is not None


def test_entry_point_discovery_runs_only_once(monkeypatch):
    """entry point 扫描只做一次，不因未知 provider 的 create_plugin 重复扫。"""
    import importlib.metadata as md

    from app.infrastructure.auth import plugins as pmod

    calls = 0

    def fake_entry_points(*args, **kwargs):
        nonlocal calls
        calls += 1
        return []

    monkeypatch.setattr(md, "entry_points", fake_entry_points)
    pmod._reset_entry_point_cache()
    try:
        with pytest.raises(ValueError):
            create_plugin("nope")
        with pytest.raises(ValueError):
            create_plugin("also-nope")
        assert calls == 1
        # 返回的是拷贝：改它不会污染缓存。
        d = pmod._discover_entry_points()
        d["injected"] = object  # type: ignore[assignment]
        assert "injected" not in pmod._discover_entry_points()
        assert calls == 1
    finally:
        pmod._reset_entry_point_cache()


def test_entry_point_discovery_failure_is_only_a_warning(monkeypatch):
    """发现层抛异常时只记 warning，而且**不缓存**那个空结果。

    缓存住空结果的话，一个坏掉的元数据环境会让第三方插件在这个进程里
    永远消失 —— 即使那个包已经修好了。
    """
    import importlib.metadata as md

    from app.infrastructure.auth import plugins as pmod

    calls = 0

    def broken_entry_points(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise RuntimeError("broken metadata")

    monkeypatch.setattr(md, "entry_points", broken_entry_points)
    pmod._reset_entry_point_cache()
    try:
        with pytest.raises(ValueError):
            create_plugin("nope")
        with pytest.raises(ValueError):
            create_plugin("also-nope")
        # 没缓存，所以每次未命中都真的重试了。
        assert calls == 2
    finally:
        pmod._reset_entry_point_cache()


def test_entry_point_load_failure_is_only_a_warning(monkeypatch):
    """某个包坏了不能拖垓登录：load 失败只记 warning，继续现其他插件。"""
    import importlib.metadata as md

    from app.infrastructure.auth import plugins as pmod

    class Good:
        id = "good"
        label = "good"

    def boom():
        raise RuntimeError("broken plugin")

    eps = [
        type("EP", (), {"name": "broken", "load": staticmethod(boom)})(),
        type("EP", (), {"name": "good", "load": staticmethod(lambda: Good)})(),
    ]
    monkeypatch.setattr(md, "entry_points", lambda *a, **k: eps)
    pmod._reset_entry_point_cache()
    try:
        assert create_plugin("good").id == "good"
        with pytest.raises(ValueError):
            create_plugin("broken")
    finally:
        pmod._reset_entry_point_cache()


def test_all_entry_point_loads_failing_are_not_cached(monkeypatch):
    """全部第三方包 load 失败 = 发现未成功，不缓存空结果，修好后可热恢复。"""
    import importlib.metadata as md

    from app.infrastructure.auth import plugins as pmod

    state = {"ok": False}

    class Recovered:
        id = "recovered"
        label = "recovered"

    def load():
        if not state["ok"]:
            raise RuntimeError("still broken")
        return Recovered

    eps = [type("EP", (), {"name": "recovered", "load": staticmethod(load)})()]
    monkeypatch.setattr(md, "entry_points", lambda *a, **k: eps)
    pmod._reset_entry_point_cache()
    try:
        with pytest.raises(ValueError):
            create_plugin("recovered")
        state["ok"] = True
        assert create_plugin("recovered").id == "recovered"
    finally:
        pmod._reset_entry_point_cache()


def test_builtin_wins_over_same_named_third_party(monkeypatch):
    """内置是产品契约：同名第三方不能悄悄顶掉它。"""
    import types

    class Impostor:
        id = "credentials"

    monkeypatch.setattr(
        "app.infrastructure.auth.plugins._discover_entry_points",
        lambda: {"credentials": Impostor},
    )
    assert create_plugin("credentials").label == "集群凭证"


def test_active_plugin_reuses_one_stateful_instance_per_provider(monkeypatch):
    """login → list_clusters → acquire → logout are separate requests.

    A stateful plugin (JumpServer session cookie, OAuth device flow, …) keeps
    state on ``self``; if ``active_plugin()`` built a fresh instance each
    time, that state would vanish between requests.
    """
    from app.infrastructure.auth import plugins as pmod
    from app.infrastructure.config.settings import get_settings

    class Stateful:
        id = "stateful_test"
        label = "stateful"

        def __init__(self) -> None:
            self.logins: list[str] = []

        def form_fields(self):
            return []

        async def login(self, username, fields, session_dir):
            self.logins.append(username)
            return Identity(username=username)

        async def list_clusters(self, identity, session_dir):
            return []

        async def acquire(self, identity, cluster, session_dir):
            raise AuthError("unavailable", "unused")

        async def logout(self, identity, session_dir):
            self.logins.clear()

    monkeypatch.setitem(pmod.REGISTRY, "stateful_test", Stateful)
    monkeypatch.setenv("AUTH_PROVIDER", "stateful_test")
    get_settings.cache_clear()
    pmod._reset_plugin_cache()
    try:
        first = active_plugin()
        assert first is not None
        assert active_plugin() is first
        # State written through one request survives into the next.
        import asyncio
        asyncio.run(first.login("alice", {}, None))
        assert active_plugin().logins == ["alice"]
        # A different provider gets its own instance.
        monkeypatch.setenv("AUTH_PROVIDER", "teleport")
        get_settings.cache_clear()
        other = active_plugin()
        assert other is not first and other.id == "teleport"
    finally:
        pmod._reset_plugin_cache()
        get_settings.cache_clear()

# ── AUTH_PROVIDERS：多种登录方式 ──────────────────────────────────────

def _settings_with(monkeypatch, **env):
    from app.infrastructure.config.settings import get_settings
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()


def test_configured_provider_ids_reads_the_list_and_falls_back_to_the_single(monkeypatch):
    from app.infrastructure.auth.plugins import configured_provider_ids
    try:
        _settings_with(monkeypatch, AUTH_PROVIDERS="credentials, teleport", AUTH_PROVIDER="")
        assert configured_provider_ids() == ["credentials", "teleport"]
        _settings_with(monkeypatch, AUTH_PROVIDERS="", AUTH_PROVIDER="teleport")
        assert configured_provider_ids() == ["teleport"]
        _settings_with(monkeypatch, AUTH_PROVIDERS="", AUTH_PROVIDER="")
        assert configured_provider_ids() == []
    finally:
        get_settings_clear()


def get_settings_clear():
    from app.infrastructure.config.settings import get_settings
    get_settings.cache_clear()


def test_available_plugins_keeps_order_and_skips_unknown_ids(monkeypatch):
    from app.infrastructure.auth.plugins import available_plugins
    try:
        _settings_with(monkeypatch, AUTH_PROVIDERS="credentials, nope, teleport", AUTH_PROVIDER="")
        assert [p.id for p in available_plugins()] == ["credentials", "teleport"]
    finally:
        get_settings_clear()


def test_plugin_for_needs_an_explicit_id_when_several_are_offered(monkeypatch):
    from app.infrastructure.auth.plugins import plugin_for
    try:
        _settings_with(monkeypatch, AUTH_PROVIDERS="credentials,teleport", AUTH_PROVIDER="")
        assert plugin_for(None) is None
        assert plugin_for("") is None
        assert plugin_for("teleport").id == "teleport"
        _settings_with(monkeypatch, AUTH_PROVIDERS="", AUTH_PROVIDER="teleport")
        assert plugin_for(None).id == "teleport"
    finally:
        get_settings_clear()
    with pytest.raises(ValueError):
        plugin_for("nope")
