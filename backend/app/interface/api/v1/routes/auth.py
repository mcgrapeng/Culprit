"""Auth routes: plugin-backed dynamic-form login + per-session cluster select.

Login is driven by the active `AuthPlugin`:

  1. GET  /auth/status         → active provider's form fields, caller session
  2. POST /auth/login          → plugin.login → create_session + cookie
  3. POST /auth/cluster        → plugin.acquire → write session kubeconfig
  4. GET  /auth/kube-clusters  → plugin.list_clusters (re-listing)
  5. POST /auth/logout         → plugin.logout + revoke_session

There is no RBAC probe endpoint: every user is a developer on the same pages,
so "is this resource denied or genuinely empty" is not a question the UI needs
to answer.
"""
from __future__ import annotations

import ipaddress
import os
import time
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.application.dto import (
    ClusterSelectIn,
    LoginIn,
    LoginOut,
    PreflightCheckOut,
    PreflightIn,
    PreflightOut,
    ProviderFieldOut,
    ProviderInfoOut,
    SessionInfoOut,
    StatusOut,
)
from app.infrastructure.auth import session as session_store
from app.infrastructure.auth.plugins import (
    available_plugins,
    configured_provider_ids,
    plugin_for,
)
from app.infrastructure.auth.session import Session
from app.infrastructure.auth.plugins.base import AuthError, Identity
from app.infrastructure.cache.ttl_cache import invalidate_scope
from app.infrastructure.config.settings import get_settings, is_open_mode
from app.infrastructure.k8s.client.pool import get_pool
from app.infrastructure.logging import get_logger
from app.interface.api.v1.dependencies import require_auth

router = APIRouter(tags=["auth"])
log = get_logger("api.auth")

# ── Login rate limiting (in-memory, per client IP) ────────────────────────
#
# This counts FAILED attempts, not attempts. The limiter exists to slow down
# someone guessing passwords; a login that SUCCEEDED is not a guess, and
# charging it against the budget locked out readers who simply used the
# product a few times in five minutes — the tenth legitimate sign-in got a
# 429, and nothing about the deployment said why.
#
# So: ask before the attempt (is this IP already over its budget?), and
# count only when the attempt actually failed.
_RATE_WINDOW = 300.0  # seconds
_RATE_MAX = 10        # failures per window
_failures: dict[str, list[float]] = {}
_failures_lock = Lock()


def client_ip(request: Request) -> str:
    """The caller's IP as uvicorn resolved it.

    Do not re-parse X-Forwarded-For here. uvicorn already does it, one layer
    down, honouring its own `forwarded_allow_ips` — so by the time a handler
    runs, `request.client.host` IS the client address and the header has been
    consumed. Parsing it a second time is wrong twice over: the peer we would
    compare against the trust list is already the rewritten client, and any
    header that survives is attacker-controlled.

    `TRUSTED_PROXY_IPS` is applied where it has to be — when uvicorn is
    configured, in `app/server.py`. Keeping that in one place is what makes the
    rate limiter's identity trustworthy.
    """
    return request.client.host if request.client else "unknown"


def _prune_failures(ip: str, now: float) -> list[float]:
    """The failures still inside the window for this IP."""
    kept = [t for t in _failures.get(ip, []) if now - t < _RATE_WINDOW]
    if kept:
        _failures[ip] = kept
    else:
        # Drop the key entirely once its window is empty, otherwise every
        # source IP that ever touched this endpoint leaves a permanent entry.
        _failures.pop(ip, None)
    return kept


def _too_many_failures(ip: str) -> bool:
    """Whether this IP is already over its failure budget.

    Called BEFORE the attempt: an IP that has burned its budget stays
    refused, and the attempt it made is not counted again — otherwise a
    client that keeps hammering would keep extending its own lockout.
    """
    now = time.monotonic()
    with _failures_lock:
        return len(_prune_failures(ip, now)) >= _RATE_MAX


def _record_failure(ip: str) -> None:
    """Count one failed attempt against this IP's budget."""
    now = time.monotonic()
    with _failures_lock:
        kept = _prune_failures(ip, now)
        kept.append(now)
        _failures[ip] = kept


def _clear_failures(ip: str) -> None:
    """Forget this IP's failures — the attempt that just succeeded."""
    with _failures_lock:
        _failures.pop(ip, None)


# ── Preflight rate limiting (in-memory, per client IP, counts ATTEMPTS) ───
#
# `/auth/preflight*` 在登录之前就能调，而一次调用可能让服务端解析一段
# YAML、解析一个域名、连一个端口（`probe_tcp`，最长 3s）。登录那个限流器
# 数的是**失败**，前置检查没有「失败」这回事 —— 所以它一条也挡不住这里。
#
# 额度按面板自己的行为定：`PreflightPanel` 是 500ms 的**尾部**防抖（连续
# 敲键盘不发请求，停下来才发一次），所以真人一次交互只有几次调用；60/分钟
# 远高于它，又远低于扫描一个网段需要的量。被限流时面板只是不显示，登录表单
# 照常可用 —— 误伤的面很窄。
_PF_WINDOW = 60.0
_PF_MAX = 60
_pf_calls: dict[str, list[float]] = {}
_pf_lock = Lock()


def _preflight_rate_limited(ip: str) -> bool:
    """Whether this IP is over its preflight budget. Counts every call."""
    now = time.monotonic()
    with _pf_lock:
        kept = [t for t in _pf_calls.get(ip, []) if now - t < _PF_WINDOW]
        if not kept:
            # Same reason as `_prune_failures`: an IP that never comes back
            # must not leave an entry behind for the life of the process.
            _pf_calls.pop(ip, None)
        if len(kept) >= _PF_MAX:
            _pf_calls[ip] = kept
            return True
        kept.append(now)
        _pf_calls[ip] = kept
        return False


def _limit_preflight(request: Request) -> None:
    """Dependency: refuse a preflight call when the caller is over budget."""
    if _preflight_rate_limited(client_ip(request)):
        raise HTTPException(status_code=429, detail="检查过于频繁，请稍后再试")


def _issue_cookie(response: Response, request: Request, token: str, ttl: int) -> None:
    response.set_cookie(
        session_store.COOKIE_NAME,
        token,
        max_age=ttl,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        path="/",
    )


# ── AuthError → HTTP status mapping ───────────────────────────────────────
_STATUS_FOR_CODE = {
    "invalid_credentials": 401,
    "mfa_required": 401,
    "bad_otp": 401,
}


def _http_for_auth_error(e: AuthError) -> HTTPException:
    status = _STATUS_FOR_CODE.get(e.code, 503)
    return HTTPException(status_code=status, detail={"code": e.code, "message": e.message})


def _configured_plugins_or_503():
    """Configured login methods; an entirely invalid config fails closed."""
    configured = configured_provider_ids()
    plugins = available_plugins()
    if configured and not plugins:
        log.error("auth.provider.invalid", providers=",".join(configured))
        raise HTTPException(
            status_code=503,
            detail={
                "code": "unavailable",
                "message": "服务端认证插件配置错误，请联系管理员检查 AUTH_PROVIDER / AUTH_PROVIDERS",
            },
        )
    return plugins


def _plugin_for_session_or_503(sess: Session):
    """Resolve the login method chosen at sign-in; a bad id fails closed."""
    try:
        plugin = plugin_for(sess.provider_id)
    except ValueError as e:
        log.error("auth.provider.invalid", error=str(e))
        raise HTTPException(
            status_code=503,
            detail={
                "code": "unavailable",
                "message": "服务端认证插件配置错误，请联系管理员检查 AUTH_PROVIDER / AUTH_PROVIDERS",
            },
        ) from None
    if plugin is None:
        raise HTTPException(status_code=503, detail="认证服务未配置")
    return plugin


def _revoke_session_resources(sess: Session) -> None:
    """Drop a real session's credentials, pooled clients and cached reads.

    Never touches the shared dev session: it backs every Bearer/open-mode
    caller, and tearing it down would log all of them out at once.
    """
    if sess.token == session_store.DEV_TOKEN:
        return
    session_store.revoke_session(sess.token)
    invalidate_scope(sess.token)
    get_pool().drop_session(sess.token)

def _resolve_session(request: Request):
    """Return the active Session for this request, or None.

    Priority: Bearer API_TOKEN (script access → synthetic dev session) →
    real Cookie session. Open mode has no session here — callers in open
    mode read `dev_session()` via `current_session()` instead.
    """
    s = get_settings()
    header = request.headers.get("authorization", "")
    if session_store.bearer_matches(header, s.api_token):
        return session_store.dev_session()
    cookie_token = request.cookies.get(session_store.COOKIE_NAME)
    return session_store.get_session(cookie_token)


def _provider_info(plugin) -> ProviderInfoOut:
    """Describe one login method for `/auth/status`.

    `form_fields()` is third-party plugin code running on an unauthenticated
    request. A plugin whose form declaration raises is skipped by the caller
    (that one method disappears) rather than turning the whole login page
    into a 500 — the same rule `_construct_or_none` already applies to the
    constructor.
    """
    return ProviderInfoOut(
        id=plugin.id,
        label=plugin.label,
        fields=[
            ProviderFieldOut(
                name=f.name, label=f.label, type=f.type, required=f.required,
                hint=f.hint, advanced=f.advanced,
            )
            for f in plugin.form_fields()
        ],
        uses_username=getattr(plugin, "uses_username", True),
    )


# ── /auth/preflight ──────────────────────────────────────────────────────
#
# 登录页在表单上方展示的前置检查与「一键完成前置准备」。
#
# 三个入口的分工：
#   GET  /auth/preflight          —— 不带表单上下文的静态检查（Teleport 的
#                                    tsh / 代理 / 认证模式 / 网络）
#   POST /auth/preflight/check    —— 带表单上下文的检查（集群凭据把当前填的
#                                    server / kubeconfig 传上来，多查地址可达、
#                                    exec 插件）
#   POST /auth/preflight/prepare  —— 一键完成前置准备：插件把能自动补的项补上
#                                    （写服务端 .env 的受控白名单，见
#                                    config/env_file.py），再返回重新检查的结果
#
# 这三个都在登录之前调用（未认证），所以：不泄露服务端主机名与路径；prepare
# 只补缺、不覆盖运维已经配好的值。**但 prepare 会写服务端 .env**，因此额外
# 限制为仅 loopback 或已认证调用方（见 preflight_prepare 的访问闸）。

#: 请求体里单个参数的大小上限 —— 由 `PreflightIn` 的 DTO 契约管（逐值
#: `max_length`），整体请求体由 `BodyLimitMiddleware` 在**读进内存之前**拒掉
#: （256 KiB）。路由层不再重复检查：能走到这里来的请求体已经不可能超过它。


def _preflight_plugin(provider: str | None):
    """解析出要做前置检查的插件；未知方式 400，没配任何插件 503。"""
    if provider:
        try:
            plugin = plugin_for(provider)
        except ValueError:
            raise HTTPException(status_code=400, detail="未知的登录方式") from None
    else:
        avail = available_plugins()
        plugin = avail[0] if avail else None
    if plugin is None:
        raise HTTPException(status_code=503, detail="认证服务未配置")
    return plugin


def _accepts_params(fn) -> bool:
    """第三方插件可能仍写的是无参 preflight()/prepare() —— 两种都认。"""
    import inspect

    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    return any(
        p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_KEYWORD)
        for p in sig.parameters.values()
    )


async def _run_preflight(plugin, params: dict[str, str]):
    fn = getattr(plugin, "preflight", None)
    if not callable(fn):
        return []
    return await fn(params) if _accepts_params(fn) else await fn()


def _preflight_out(plugin, checks) -> PreflightOut:
    return PreflightOut(
        provider=plugin.id,
        ready=all(c.ok for c in checks),
        checks=[
            PreflightCheckOut(
                key=c.key, ok=c.ok, label=c.label, detail=c.detail, fix=c.fix,
                fixable=getattr(c, "fixable", False),
            )
            for c in checks
        ],
    )


#: 转发代理会加的头。它们在场就说明 TCP 对端是**代理**，不是调用方。
_FORWARDED_HEADERS = (
    "x-forwarded-for",
    "x-forwarded-proto",
    "x-forwarded-host",
    "x-real-ip",
    "forwarded",
)


def _has_forwarded_headers(request: Request) -> bool:
    return any(name in request.headers for name in _FORWARDED_HEADERS)


def _client_is_loopback(request: Request) -> bool:
    """The caller is on this machine — as far as this request can tell.

    `request.client.host` is the TCP peer, unless uvicorn was told which
    proxies to trust (`TRUSTED_PROXY_IPS`), in which case uvicorn resolved the
    real client from `X-Forwarded-For` first (see `client_ip`).

    A loopback peer therefore means one of two things, and **the application
    cannot tell them apart**: a browser or an SSH tunnel on this machine (the
    intended case), or a reverse proxy on this machine forwarding whoever
    reached it (not intended). nginx / Ingress / cloud LBs all set
    `X-Forwarded-*` by default, so a forwarding header is the one observable
    signal that the peer is a proxy — and then "loopback" says nothing about
    the caller. Refuse whenever one is present: the endpoint this gates
    rewrites the server's `.env`.

    `TRUSTED_PROXY_IPS` does not lift that refusal, and the reason is worth
    stating: the documented example is `10.0.0.0/8`, which does not include
    127.0.0.1 — so with a same-host nginx uvicorn never rewrites the client at
    all, and `request.client.host` is the proxy's loopback address either way.
    "Trusted list is set" is not evidence that the caller is local. Operators
    who run such a proxy use the SSH tunnel or an authenticated session
    instead; both are already accepted by `preflight_prepare`.

    The one case no header reveals is a same-host proxy configured to send no
    forwarding headers at all. Nothing in the request distinguishes it from a
    local browser, so it is taken at face value — that is what
    `TRUSTED_PROXY_IPS` exists to make explicit.
    """
    if _has_forwarded_headers(request):
        return False
    host = client_ip(request)
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def _caller_is_authenticated(request: Request) -> bool:
    """A real login session or the static Bearer gate is present.

    Deliberately does NOT treat open mode as authenticated: prepare mutates
    the server's .env, and an unauthenticated remote caller in open mode must
    not be able to flip security switches.
    """
    s = get_settings()
    header = request.headers.get("authorization", "")
    if session_store.bearer_matches(header, s.api_token):
        return True
    token = request.cookies.get(session_store.COOKIE_NAME)
    return session_store.get_session(token) is not None


@router.get(
    "/auth/preflight",
    response_model=PreflightOut,
    dependencies=[Depends(_limit_preflight)],
)
async def preflight(provider: str | None = None) -> PreflightOut:
    """登录前的前置检查（登录页在表单上方展示）。

    只有声明了 `preflight()` 的插件才有检查项（Teleport：tsh / 代理配置 /
    认证模式 / 网络可达；集群凭据：服务端开关 + 可用 exec 插件）；其他方式
    返回空 checks + ready。不泄露主机名与路径：检查项的 detail/fix 是对读者
    有用的话。
    """
    plugin = _preflight_plugin(provider)
    checks = await _run_preflight(plugin, {})
    return _preflight_out(plugin, checks)


@router.post(
    "/auth/preflight/check",
    response_model=PreflightOut,
    dependencies=[Depends(_limit_preflight)],
)
async def preflight_check(payload: PreflightIn, request: Request) -> PreflightOut:
    """带表单上下文的前置检查（不修改服务端状态）。

    集群凭据靠它把「当前填的 API Server 地址 / 粘贴的 kubeconfig」带上来：
    地址能不能到、明文 http 允不允许、kubeconfig 的 exec 插件在不在。

    **访问限制**：这个端点未认证且会对提交的地址发起 TCP 探测 —— 不限的话
    它就是一个内网端口扫描器。与 prepare 同一个闸：只允许本机（loopback，
    即现场通过 localhost 或 SSH 隧道打开登录页）或已带会话 / API_TOKEN 的
    调用者；远程匿名请求 403。
    """
    if not (_client_is_loopback(request) or _caller_is_authenticated(request)):
        proxied = _has_forwarded_headers(request)
        raise HTTPException(
            status_code=403,
            detail={
                "code": "local_only",
                "message": (
                    "请求经过了反向代理，服务端无法确认调用方在本机。前置检查会"
                    "对填写的地址发起探测：请通过 SSH 隧道在服务器上直接打开"
                    "登录页，或先登录后再执行。"
                    if proxied else
                    "前置检查会对填写的地址发起探测，仅接受本机或已登录的请求。"
                ),
            },
        )
    plugin = _preflight_plugin(payload.provider)
    checks = await _run_preflight(plugin, payload.params)
    return _preflight_out(plugin, checks)


@router.post(
    "/auth/preflight/prepare",
    response_model=PreflightOut,
    dependencies=[Depends(_limit_preflight)],
)
async def preflight_prepare(payload: PreflightIn, request: Request) -> PreflightOut:
    """一键完成前置准备：插件把能自动补的项补上，再返回重新检查的结果。

    只补缺、不覆盖：写进 .env 的键受 `config/env_file.py` 的白名单约束
    （代理地址 / 认证方式 / tsh 路径 / 内网与明文 http 开关 / exec 白名单目录），
    凭据类设置永远写不到。没实现 `prepare()` 的插件退化成重新检查。

    **访问限制**：这个端点在登录之前就能被调用，而它会改服务端配置（含
    明文 http / 私网 / exec 白名单这类安全开关）。所以只允许本机（loopback，
    即现场通过 localhost 或 SSH 隧道打开登录页）或已带会话 / API_TOKEN 的
    调用者使用；远程匿名请求一律 403，即使部署处于开放模式也一样。

    「本机」按 `_client_is_loopback` 的口径：请求带着转发头（`X-Forwarded-*`
    / `Forwarded` / `X-Real-IP`）就说明对端是一台反向代理，loopback 不算数
    （见那里的说明）。
    """
    if not (_client_is_loopback(request) or _caller_is_authenticated(request)):
        proxied = _has_forwarded_headers(request)
        raise HTTPException(
            status_code=403,
            detail={
                "code": "local_only",
                "message": (
                    "请求经过了反向代理，服务端无法确认调用方在本机。一键完成"
                    "前置准备会修改服务端配置：请通过 SSH 隧道在服务器上直接"
                    "打开登录页，或先登录后再执行。"
                    if proxied else
                    "一键完成前置准备会修改服务端配置，只允许在本机（loopback）或已登录的会话中使用"
                ),
            },
        )
    plugin = _preflight_plugin(payload.provider)
    params = payload.params
    fn = getattr(plugin, "prepare", None)
    try:
        if callable(fn):
            checks = await fn(params) if _accepts_params(fn) else await fn()
        else:
            checks = await _run_preflight(plugin, params)
    except AuthError as e:
        # 前置准备的入参问题（如代理地址格式）→ 400，前端直接显示 message。
        raise HTTPException(
            status_code=400,
            detail={"code": e.code, "message": e.message},
        ) from None
    log.info(
        "auth.preflight.prepare",
        provider=plugin.id,
        ip=client_ip(request),
        ready=all(c.ok for c in checks),
    )
    return _preflight_out(plugin, checks)


# ── GET /auth/status ──────────────────────────────────────────────────────
@router.get("/auth/status", response_model=StatusOut)
async def status(request: Request) -> StatusOut:
    s = get_settings()
    plugins = _configured_plugins_or_503()
    providers: list[ProviderInfoOut] = []
    for p in plugins:
        try:
            providers.append(_provider_info(p))
        except Exception:  # noqa: BLE001 — 一个坏插件不拖垮整张登录页
            log.exception("auth.plugin.describe_failed", provider=getattr(p, "id", "?"))
    sess = _resolve_session(request)
    # Culprit 是自托管单用户：没有“这个人能做什么”的权限清单可报。
    # 他能从集群读到什么，由集群自己的 RBAC / Teleport 角色决定。
    #
    # **只有显式开放模式才不需要登录**，而且得真的没有可登录方式：
    # 注册了插件就是「要登录」。没配认证方式、又没开 ALLOW_OPEN_MODE 时
    # 服务器拒绝每个请求 —— 那也仍然「要求认证」，只是根本没有可登录的
    # 方式（`auth_unconfigured`）。
    _open = is_open_mode() and not providers
    return StatusOut(
        configured=bool(providers),
        # 单一方式时它仍是 `provider` —— 老前端 / 测试不必知道 `providers`
        # 这个新字段；多种方式时登录页先按 `providers` 选一种。
        provider=providers[0] if len(providers) == 1 else None,
        providers=providers,
        auth_required=not _open,
        open_mode=_open,
        auth_unconfigured=not (providers or s.api_token) and not is_open_mode(),
        client_session=sess is not None,
        session=SessionInfoOut(username=sess.identity.username) if sess is not None else None,
    )


# ── POST /auth/login ──────────────────────────────────────────────────────
@router.post("/auth/login", response_model=LoginOut)
async def post_login(payload: LoginIn, request: Request, response: Response) -> LoginOut:
    s = get_settings()
    ip = client_ip(request)
    if _too_many_failures(ip):
        raise HTTPException(status_code=429, detail="尝试过于频繁，请稍后再试")

    try:
        plugin = plugin_for(payload.provider)
    except ValueError:
        raise HTTPException(status_code=400, detail="未知的登录方式") from None
    if plugin is None:
        raise HTTPException(status_code=503, detail="认证服务未配置")

    # ponytail: issue the session BEFORE plugin.login so we always have a
    # private dir ready for plugin state (tsh TELEPORT_HOME, kubeconfig
    # bootstrap). On login failure we revoke the half-created session.
    sess = session_store.create_session(plugin.id, Identity(username=payload.username.strip()), s.session_ttl_seconds)
    try:
        identity = await plugin.login(payload.username, payload.fields, sess.dir)
    except AuthError as e:
        session_store.revoke_session(sess.token)
        _record_failure(ip)
        log.warning("auth.login.failed", code=e.code, ip=ip)
        raise _http_for_auth_error(e) from None
    except Exception:
        # A plugin bug (RuntimeError/OSError/…) must not leak the
        # half-created session and its credential directory for 12h.
        session_store.revoke_session(sess.token)
        _record_failure(ip)
        log.exception("auth.login.error", ip=ip)
        raise HTTPException(
            status_code=500,
            detail={"code": "internal_error", "message": "登录失败，请稍后重试"},
        ) from None

    # The attempt succeeded, so it was not a guess. The reader gets a clean
    # slate: whatever failures this IP had before this (a fat finger, a
    # mistyped password) are not held against them, and a successful sign-in
    # never costs them a slot in the budget.
    _clear_failures(ip)

    # A browser that logs in again still holds the PREVIOUS session's cookie.
    # Two live sessions for one browser is the state this endpoint has to
    # refuse: the cookie issued below replaces the old cookie in the browser,
    # so the old session becomes unreachable but is NOT gone — it would live
    # until its TTL (12h) with a live kubeconfig on disk.
    #
    # `revoke_session` is what kills it, and that also takes its cached reads
    # with it: the eviction hook drops the session's scope from the TTL cache
    # (see `main._release_session_resources`). Without that, the old user's
    # Pod names would sit in memory until their TTL expired.
    #
    # Revoked AFTER the new login succeeded: a failed attempt must not take
    # the working session down with it.
    previous_token = request.cookies.get(session_store.COOKIE_NAME)
    previous = session_store.get_session(previous_token)
    if previous is not None and previous.token != session_store.DEV_TOKEN:
        session_store.revoke_session(previous.token)
        log.info("auth.login.replaced_session")

    # Successful login: carry any extra fields the plugin computed
    # (e.g. proxy for Teleport) by replacing the bootstrap identity.
    sess.identity = identity  # type: ignore[misc]
    _issue_cookie(response, request, sess.token, s.session_ttl_seconds)
    # An enumeration failure must NOT read as "no clusters". The frontend sends
    # the user straight through on an empty list, and no session kubeconfig was
    # written, so `k8s_repo` falls back to the host's — which means a Teleport
    # user whose `tsh kube ls` hiccupped would be shown the server's admin
    # cluster, with no indication anything went wrong. Report it instead.
    clusters_error: str | None = None
    try:
        kube_clusters = await plugin.list_clusters(identity, sess.dir)
    except AuthError as e:
        log.warning("auth.list_clusters.failed", code=e.code, ip=ip)
        kube_clusters = []
        clusters_error = e.message
    except Exception:
        log.exception("auth.list_clusters.error", ip=ip)
        kube_clusters = []
        clusters_error = "读取集群列表失败，请稍后重试"
    return LoginOut(
        ok=True,
        kube_clusters=kube_clusters,
        message="ok",
        clusters_error=clusters_error,
        username=identity.username,
    )


# ── POST /auth/cluster ───────────────────────────────────────────────────
def _require_cookie_session(request: Request) -> Session:
    """Resolve the real session cookie, or reject.

    `POST /auth/cluster` and `/auth/kube-clusters` operate on the cookie
    session's kubeconfig directory. Accepting a Bearer override here would
    point them at the shared dev session, whose directory belongs to every
    open-mode/Bearer caller at once.
    """
    cookie_token = request.cookies.get(session_store.COOKIE_NAME)
    sess = session_store.get_session(cookie_token)
    if sess is None:
        raise HTTPException(status_code=401, detail="未认证，请先登录")
    return sess


@router.post("/auth/cluster")
async def post_cluster(
    payload: ClusterSelectIn,
    sess: Session = Depends(_require_cookie_session),
) -> dict:
    plugin = _plugin_for_session_or_503(sess)

    try:
        kc = await plugin.acquire(sess.identity, payload.cluster, sess.dir)
    except AuthError as e:
        log.warning("auth.cluster.failed", code=e.code, cluster=payload.cluster)
        # The session has no kubeconfig now, so it cannot reach any cluster.
        # Revoke it instead of leaving it alive for its full TTL: a session
        # that looks logged in but reads nothing is worse than a clean 401
        # that sends the user back through the login.
        _revoke_session_resources(sess)
        raise _http_for_auth_error(e) from None
    except Exception:
        # Non-AuthError plugin failure: same cleanup, no leaked session dir.
        _revoke_session_resources(sess)
        log.exception("auth.cluster.error", cluster=payload.cluster)
        raise HTTPException(
            status_code=500,
            detail={"code": "internal_error", "message": "切换集群失败，请重新登录"},
        ) from None

    # ponytail: write kubeconfig bytes to session.kubeconfig_path, then
    # pool.drop_session + invalidate_scope — otherwise the cached client
    # would still point at the previous (cluster, credentials) pair and
    # the next request would silently read stale data (matches T4 ledger's
    # "重要提醒": acquire must trigger reload of the same session's pool).
    # Scoped, not global: another user switching cluster must not evict
    # everyone's cached reads.
    sess.kubeconfig_path.write_bytes(kc.yaml)
    try:
        os.chmod(sess.kubeconfig_path, 0o600)
    except OSError:
        pass
    get_pool().drop_session(sess.token)
    invalidate_scope(sess.token)
    return {"ok": True, "cluster": payload.cluster, "context": kc.context}


# ── GET /auth/kube-clusters ───────────────────────────────────────────────
@router.get("/auth/kube-clusters", response_model=list[str])
async def get_kube_clusters(
    sess: Session = Depends(_require_cookie_session),
) -> list[str]:
    plugin = _plugin_for_session_or_503(sess)
    try:
        return await plugin.list_clusters(sess.identity, sess.dir)
    except AuthError as e:
        log.warning("auth.kube_clusters.failed", code=e.code)
        raise _http_for_auth_error(e) from None
    except Exception:
        log.exception("auth.kube_clusters.error")
        raise HTTPException(
            status_code=500,
            detail={"code": "internal_error", "message": "读取集群列表失败，请稍后重试"},
        ) from None

# ── POST /auth/logout ─────────────────────────────────────────────────────
@router.post("/auth/logout")
async def post_logout(request: Request, response: Response) -> dict:
    # A browser may carry both the session cookie and an Authorization
    # header; the cookie session is the one being logged out. Resolving
    # Bearer first would leave the real session alive on the server.
    cookie_sess = session_store.get_session(
        request.cookies.get(session_store.COOKIE_NAME)
    )
    sess = cookie_sess or _resolve_session(request)
    # The synthetic "dev" session backs Bearer/open-mode callers and is shared
    # by all of them. Tearing it down would close the ApiClient out from under
    # every other in-flight request, and it holds no real credentials anyway.
    if sess is not None and sess.token != session_store.DEV_TOKEN:
        try:
            plugin = plugin_for(sess.provider_id)
        except ValueError:
            plugin = None
        if plugin is not None:
            # ponytail: best-effort. Plugin logout (e.g. `tsh logout`) can
            # fail without affecting our local session cleanup.
            try:
                await plugin.logout(sess.identity, sess.dir)
            except Exception:
                log.warning("auth.logout.plugin_failed")
        _revoke_session_resources(sess)
    response.delete_cookie(session_store.COOKIE_NAME, path="/")
    return {"ok": True}
