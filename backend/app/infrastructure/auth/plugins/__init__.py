"""插件注册表：内置的两种接入方式，外加 `culprit.auth` entry point 第三方插件。

内置只有两条路：`teleport`（tsh）与 `credentials`（集群原生凭据：kubeconfig /
API Server + Token / 账号密码）。JumpServer 走仓库自带的插件包
`plugins/culprit-auth-jumpserver`，不占注册表 —— 它是第三方插件，不是产品内置。
"""
from __future__ import annotations

from threading import Lock

from app.infrastructure.auth.plugins.base import AuthPlugin
from app.infrastructure.auth.plugins.credentials import CredentialsPlugin
from app.infrastructure.auth.plugins.teleport import TeleportPlugin

REGISTRY: dict[str, type] = {
    "teleport": TeleportPlugin,
    "credentials": CredentialsPlugin,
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
    return {**dict(_load_file_plugin()), **dict(_load_entry_point_plugins())}


#: 发现结果的进程级缓存。只有在发现**成功**时才写入：发现层抛异常本来就
#: 是环境问题（包元数据坏了），把它的空结果永久固化会让第三方插件在这个
#: 进程里永远消失 —— 即使那个包已经被修好。
_ENTRY_POINT_CACHE: dict[str, type] | None = None


def _reset_entry_point_cache() -> None:
    """清掉发现缓存（测试用；正常运行下发现结果不变）。"""
    global _ENTRY_POINT_CACHE
    _ENTRY_POINT_CACHE = None


#: 单文件插件的加载结果，按 (路径, mtime_ns, 字节数) 缓存。
#:
#: **为什么缓存。** `_plugin_class` 每次未命中都会走到这里，而 `/auth/login` 是
#: 未认证可达的 —— 不缓存等于每个登录请求都把那个文件重新 `exec_module` 一遍
#: （插件顶层的副作用也会跟着重跑）。
#:
#: **为什么按 mtime 而不是一次定死。** 这个文件是运维现场写的：改完想让它生效
#: 不必重启进程。而按路径定死会把「加载失败」固化成「这个进程里永远没有它」。
#: (路径, mtime_ns, 字节数) 变了才重跑，没变就零成本。
_FILE_PLUGIN_CACHE: tuple[tuple[str, int, int], tuple[tuple[str, type], ...]] | None = None


def _reset_file_plugin_cache() -> None:
    """清掉单文件插件的缓存（测试用）。"""
    global _FILE_PLUGIN_CACHE
    _FILE_PLUGIN_CACHE = None


def _load_file_plugin() -> tuple[tuple[str, type], ...]:
    """`AUTH_PLUGIN_FILE`：一个 `.py` 文件就是一个插件 —— 不用打包、不用 pip。

    README 写着「要接自己的认证方式，**写一个实现 `AuthPlugin` 的文件**，或声明
    `culprit.auth` 入口点的 pip 包」，而此前只有 entry point 那一条路：
    `backend/examples/auth_plugin_example.py` 没有任何配置能激活它。

    **失败不拖垮登录页**：路径不存在、语法错、import 抛异常 —— 都只记 warning。
    一个配错的文件不该让其它登录方式一起消失（与 entry point 那条路同一条纪律）。
    """
    global _FILE_PLUGIN_CACHE
    import importlib.util
    import sys
    from pathlib import Path

    from app.infrastructure.config.settings import get_settings
    from app.infrastructure.logging import get_logger
    log = get_logger("auth.plugins")

    raw = (get_settings().auth_plugin_file or "").strip()
    if not raw:
        return ()
    path = Path(raw).expanduser()
    if not path.is_file():
        # 不回显路径：它是运维的服务端配置，而这段话会回到未认证的登录页。
        log.warning("auth.plugin.file_missing")
        return ()
    try:
        st = path.stat()
        key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        log.warning("auth.plugin.file_missing")
        return ()
    if _FILE_PLUGIN_CACHE is not None and _FILE_PLUGIN_CACHE[0] == key:
        return _FILE_PLUGIN_CACHE[1]
    module_name = f"culprit_auth_plugin_{path.stem}"
    try:
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            log.warning("auth.plugin.file_unloadable")
            return ()
        module = importlib.util.module_from_spec(spec)
        # 先登记再执行：插件里 `from app.…` 的 import 需要模块已在 sys.modules，
        # 而 dataclass / 枚举这类定义会在执行期查自己的模块。
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:  # noqa: BLE001 — 插件里的任何错都不能拖垮登录
            sys.modules.pop(module_name, None)
            log.warning("auth.plugin.file_import_failed")
            return ()
    except Exception:  # noqa: BLE001
        log.warning("auth.plugin.file_load_failed")
        return ()

    found: dict[str, type] = {}
    for obj in vars(module).values():
        if not isinstance(obj, type):
            continue
        pid = getattr(obj, "id", None)
        # 只认**在这个文件里定义**的类：`from … import` 进来的基类、别的插件的
        # 类都不是这个文件的东西。
        if not isinstance(pid, str) or not pid or obj.__module__ != module_name:
            continue
        if not hasattr(obj, "form_fields") or not hasattr(obj, "login"):
            continue
        found[pid] = obj
    if not found:
        # 不缓存：文件里可能只是少写了一个方法，修好之后不必重启进程。
        log.warning("auth.plugin.file_has_no_plugin")
        return ()
    result = tuple(found.items())
    _FILE_PLUGIN_CACHE = (key, result)
    return result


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


def _plugin_class(provider_id: str) -> type | None:
    """Resolve a provider id to its class: built-ins first, then entry points.

    An entry point's **name** and its class's `id` are two separate strings
    and a third-party package can make them differ (`corp = pkg:CorpPlugin`
    where `CorpPlugin.id == "corp_sso"`). `/auth/status` advertises the class
    id, and login submits that id — so resolving must accept either: the
    entry point name key, or a class whose `id` matches.
    """
    cls = REGISTRY.get(provider_id)
    if cls is not None:
        return cls
    discovered = _discover_entry_points()
    cls = discovered.get(provider_id)
    if cls is not None:
        return cls
    return next(
        (c for c in discovered.values() if getattr(c, "id", None) == provider_id),
        None,
    )


def _is_configured(provider_id: str) -> bool:
    """Whether `provider_id` names one of the configured login methods.

    Both spellings count: the configured entry point name, and that plugin's
    class id (which is what `/auth/status` hands the login page).
    """
    configured = configured_provider_ids()
    if provider_id in configured:
        return True
    for pid in configured:
        cls = _plugin_class(pid)
        if cls is not None and getattr(cls, "id", None) == provider_id:
            return True
    return False


def create_plugin(provider_id: str) -> AuthPlugin:
    """Instantiate a fresh plugin (tests / explicit construction)."""
    cls = _plugin_class(provider_id)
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


def configured_provider_ids() -> list[str]:
    """登录页要提供的登录方式 id，按配置顺序。

    `AUTH_PROVIDERS`（逗号分隔）优先；没设就退回单个 `AUTH_PROVIDER` —— 老配置
    一种方式照样工作。
    """
    from app.infrastructure.config.settings import get_settings
    s = get_settings()
    raw = (s.auth_providers or "").strip()
    ids = [p.strip() for p in raw.split(",") if p.strip()] if raw else []
    if ids:
        return ids
    one = (s.auth_provider or "").strip()
    return [one] if one else []


def _construct_or_none(provider_id: str) -> AuthPlugin | None:
    """`get_plugin`, with a broken plugin reported instead of raised.

    A third-party plugin's constructor can fail for reasons that have nothing
    to do with the caller: a missing dependency, a config value it cannot
    parse, an import that only works in the operator's own environment. That
    is a property of **that one login method**, not of the request — and
    `available_plugins` runs while the login page is being rendered, before
    anyone has authenticated.

    Letting it escape turned one broken plugin into a 500 for the whole login
    page: every other configured method disappeared with it, and the operator
    saw "登录服务出错" with nothing pointing at the plugin that broke. Skipping
    it keeps the rest of the methods usable and names the culprit in the log.
    """
    from app.infrastructure.logging import get_logger

    try:
        return get_plugin(provider_id)
    except Exception:  # noqa: BLE001 — 一个坏插件不该拖垮整张登录页
        get_logger("auth.plugins").exception("auth.plugin.construct_failed", provider=provider_id)
        return None


def available_plugins() -> list[AuthPlugin]:
    """配置了的那几种登录方式；认不出的 id 跳过并记一条 warning。

    认不出的跳过而不是抛：一个没装好的插件不该让整张登录页变成 500
    （启动时会由 `main._check_auth_provider` 单独报一次）。构造失败的插件
    同样跳过（见 `_construct_or_none`）。
    """
    out: list[AuthPlugin] = []
    for pid in configured_provider_ids():
        plugin = _construct_or_none(pid)
        if plugin is not None:
            out.append(plugin)
    return out


def plugin_for(provider_id: str | None) -> AuthPlugin | None:
    """按 id 取插件；没给 id 时只有「配置了唯一一种」才认。

    登录页第一步选的是方式，第二步的表单提交要带上这个 id —— 不带时退回
    单一方式（老前端 / 测试仍可用），多种方式并存时返回 None 让调用方报错。
    """
    pid = (provider_id or "").strip()
    if not pid:
        avail = available_plugins()
        return avail[0] if len(avail) == 1 else None
    if not _is_configured(pid):
        # A built-in plugin is registered even when the operator did not
        # enable it. Resolving any known id here let an unauthenticated caller
        # pick a login method the deployment explicitly did not offer (e.g.
        # `credentials` on a Teleport-only install). Unknown and unconfigured
        # ids both fail the same way.
        raise ValueError(f"auth provider not configured: {pid!r}")
    return _construct_or_none(pid)
