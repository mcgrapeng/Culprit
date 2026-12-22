"""插件注册表。新增跳板机 = 新建 adapter + 在 REGISTRY 注册一行。"""
from __future__ import annotations

from threading import Lock

from app.infrastructure.auth.plugins.base import AuthPlugin
from app.infrastructure.auth.plugins.credentials import CredentialsPlugin
from app.infrastructure.auth.plugins.ssh_tunnel import SshTunnelPlugin
from app.infrastructure.auth.plugins.teleport import TeleportPlugin
from app.infrastructure.auth.plugins.token import TokenPlugin

REGISTRY: dict[str, type] = {
    "token": TokenPlugin,
    "teleport": TeleportPlugin,
    "credentials": CredentialsPlugin,
    "ssh_tunnel": SshTunnelPlugin,
}


def _discover_entry_points() -> dict[str, type]:
    """第三方插件：`pip install culprit-my-plugin`，不改主仓库一行。

    entry point 组 `culprit.auth`：包里声明 `id = class`。内置插件优先于同名
    第三方 —— 内置的是产品契约，第三方不能悄悄顶掉它。发现失败只记 warning，
    不让「某个包坏了」拖住整个登录。

    返回缓存结果的一份拷贝：真正的发现 + 加载在 `_load_entry_point_plugins`
    （进程级缓存），因为每次 `create_plugin` 未命中都会走这里 —— 重扫
    entry points 并重跑 load 对每个未知 id 都是一次无谓的副作用。测试里
    monkeypatch 这个外层函数仍然生效（它替换的是外层，不经过缓存）。
    """
    return dict(_load_entry_point_plugins())


#: 发现结果的进程级缓存。只有在发现**成功**时才写入：发现层抛异常本来就
#: 是环境问题（包元数据坏了），把它的空结果永久固化会让第三方插件在这个
#: 进程里永远消失 —— 即使那个包已经被修好。
_ENTRY_POINT_CACHE: dict[str, type] | None = None


def _reset_entry_point_cache() -> None:
    """清掉发现缓存（测试用；正常运行下发现结果不变）。"""
    global _ENTRY_POINT_CACHE
    _ENTRY_POINT_CACHE = None


def _load_entry_point_plugins() -> tuple[tuple[str, type], ...]:
    global _ENTRY_POINT_CACHE
    if _ENTRY_POINT_CACHE is not None:
        return tuple(_ENTRY_POINT_CACHE.items())

    from importlib.metadata import entry_points

    from app.infrastructure.logging import get_logger
    log = get_logger("auth.plugins")
    found: dict[str, type] = {}
    try:
        eps = entry_points(group="culprit.auth")
    except Exception:  # noqa: BLE001 — 发现层不能拖垮登录
        # 不缓存：下一次 create_plugin 会重试，修好的包不用重启进程。
        log.warning("auth.plugins.discovery_failed")
        return ()
    for ep in eps:
        try:
            found[ep.name] = ep.load()
        except Exception:  # noqa: BLE001
            log.warning("auth.plugin.load_failed", name=ep.name)
    if eps and not found:
        # 环境里声明了插件但一个都没加载成功：不能把这个空结果固化进缓存，
        # 否则用户修好包之后还要重启 Culprit 进程才能恢复。
        return ()
    _ENTRY_POINT_CACHE = found
    return tuple(found.items())

#: Process-wide plugin instances, keyed by provider id. A stateful plugin
#: (one that keeps a JumpServer session, an OAuth device flow or a cached
#: token on ``self``) must see the SAME instance across ``login`` →
#: ``list_clusters``/``acquire`` → ``logout``, which are separate requests.
#: A plugin that serves multiple users must key its own state by
#: ``session_dir`` / ``identity`` — the instance is shared per provider per
#: process, not per user.
_PLUGIN_CACHE: dict[str, AuthPlugin] = {}
_PLUGIN_LOCK = Lock()


def create_plugin(provider_id: str) -> AuthPlugin:
    """Instantiate a fresh plugin (tests / explicit construction)."""
    cls = REGISTRY.get(provider_id) or _discover_entry_points().get(provider_id)
    if cls is None:
        raise ValueError(f"unknown auth provider: {provider_id!r}")
    return cls()


def get_plugin(provider_id: str) -> AuthPlugin:
    """Return the process-wide instance of a plugin.

    Cached per provider id so state set in ``login`` survives into the
    following requests; construct with ``create_plugin`` for a throwaway
    instance.
    """
    with _PLUGIN_LOCK:
        inst = _PLUGIN_CACHE.get(provider_id)
        if inst is None:
            inst = create_plugin(provider_id)
            _PLUGIN_CACHE[provider_id] = inst
        return inst


def _reset_plugin_cache() -> None:
    """Drop cached plugin instances (tests / configuration reload)."""
    with _PLUGIN_LOCK:
        _PLUGIN_CACHE.clear()


def active_plugin() -> AuthPlugin | None:
    from app.infrastructure.config.settings import get_settings
    pid = (get_settings().auth_provider or "").strip()
    return get_plugin(pid) if pid else None
