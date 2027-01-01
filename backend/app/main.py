"""FastAPI application factory."""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.infrastructure.auth import session as session_store
from app.infrastructure.cache.ttl_cache import invalidate_scope
from app.infrastructure.config.settings import REMOVED_HOST_IDENTITY, auth_configured, get_settings, is_open_mode
from app.infrastructure.crypto.secret_box import SecretBoxError
from app.infrastructure.k8s.client.pool import (
    CredentialUnavailableError,
    UnknownContextError,
    get_pool,
)
from app.infrastructure.logging import configure_logging, get_logger
from app.infrastructure.persistence.db import init_db
from app.infrastructure.web.body_limit import BodyLimitMiddleware
from app.infrastructure.web.origin_check import OriginCheckMiddleware
from app.infrastructure.web.security_headers import SecurityHeadersMiddleware
from app.interface.api.v1.router import v1_router

configure_logging()
log = get_logger("main")
# The host session identity (TELEPORT_KUBE_CLUSTER) is cleared when the
# settings module loads — it has to happen before the first Settings is
# constructed. TELEPORT_CLUSTER stays: it is a real deployment setting read
# from the environment, and the Teleport plugin clears it for child tsh
# processes so a host shell export cannot affect them.
_removed_host_identity = REMOVED_HOST_IDENTITY
_settings = get_settings()

# ponytail: 告警条件就是 `is_open_mode()`，不是「Teleport 没配」。
#
# 之前这里写的是 `not teleport_configured and not api_token` —— 于是
# `TELEPORT_PROXY` 设了、`AUTH_PROVIDER` 留空的时候**不告警**，而那正是
# API 真正无鉴权的部署：is_open_mode() 看的是 `auth_provider or api_token`，
# 两者一个都没有 = 开放模式。
#
# 这个错位的后果不是「多了一条日志」：设了 TELEPORT_PROXY 的运维看到的是
# 「认证配好了」，实际跑的是裸奔的 API —— 任何人都能列 Pod、读日志、连自己
# 指定的模型端点。告警必须跟着真正的开关走。
#
# 顺带一句：开放模式的身份是一个共享的 dev 会话；能读到什么由服务端
# kubeconfig 背后的集群决定（Culprit 自己没有权限层）。
def open_mode_warning_needed() -> bool:
    """Whether the "the API is unauthenticated" warning must be emitted.

    **The single source of truth is `is_open_mode()`** — the same function
    the auth guard reads. A warning that disagrees with the guard is worse
    than no warning: it tells the operator the opposite of the truth.

    The condition used to be `not teleport_configured and not api_token`,
    which looked at Teleport and ignored `AUTH_PROVIDER` entirely. So a
    deployment with `TELEPORT_PROXY` set and `AUTH_PROVIDER` empty — which
    is exactly the open-mode deployment — said nothing, while the API
    answered every anonymous caller.
    """
    return is_open_mode()


if is_open_mode():
    log.warning(
        "auth.open_mode",
        hint="API is unauthenticated (ALLOW_OPEN_MODE=true and no AUTH_PROVIDER / "
             "API_TOKEN): every caller can read the cluster",
    )
elif not auth_configured():
    # **没配认证不再是「开放」，而是「拒绝」。** 从前忘了配 AUTH_PROVIDER
    # 就等于把 API 交给任何匿名调用方 —— 最容易犯的错。现在缺配置时每个
    # 请求都会被 401，这行日志说清该设什么。
    log.error(
        "auth.not_configured",
        hint="no AUTH_PROVIDER and no API_TOKEN configured: every request is "
             "refused (401). Set one of them, or ALLOW_OPEN_MODE=true to run "
             "unauthenticated (local development only)",
    )


def _check_auth_provider() -> None:
    """Verify `AUTH_PROVIDER` names a plugin that exists, at startup.

    A typo in `AUTH_PROVIDER` used to fail silently: `is_open_mode()` sees a
    non-empty provider (so it does not warn "unauthenticated") while every
    `/auth/login` answers 503 because `active_plugin()` raises. The operator
    got no startup signal at all. This logs the error and keeps going — a
    misconfigured provider must not stop the console from booting, and a bare
    empty provider (open mode) is a valid configuration with nothing to check.
    """
    from app.infrastructure.auth.plugins import configured_provider_ids, create_plugin

    for pid in configured_provider_ids():
        try:
            create_plugin(pid)
        except Exception as e:  # noqa: BLE001 — a bad provider must not stop startup
            log.error(
                "auth.provider.unknown",
                provider=pid,
                error=str(e),
                hint="AUTH_PROVIDER / AUTH_PROVIDERS 里有不存在的认证插件 id，"
                     "那一种方式不会出现在登录页；请改成已注册的插件 id，或留空使用开放模式",
            )


# How often expired login sessions are reaped. Each one holds a private
# directory with a real kubeconfig on disk, so an un-swept process leaks
# credentials until someone restarts it.
SESSION_SWEEP_SECONDS = 300.0


def _release_session_resources(session_dir: Path) -> None:
    """Release everything a dead session was holding.

    A session owns three things: a private directory with a real kubeconfig,
    a K8s client pool entry (an `ApiClient` holding live credentials for that
    kubeconfig), and a set of cached reads keyed `<session-token>|…`.

    The session's own death path (`_drop_locked` → `_finalize`) deletes the
    directory and runs the plugin hooks — but the pool entry and the cached
    reads are keyed by the session token, and nothing there knows a session
    died. So every
    session that expired by TTL, or was pushed out by `MAX_SESSIONS`, left an
    open `ApiClient` behind (a connection pool plus a bearer token for a
    kubeconfig that no longer exists) and its cached answers in memory until
    the TTL expired on its own.

    That matters for the deployment this console is built for: a laptop
    running it for weeks, where sessions come and go all day. The released
    ApiClient is closed by `drop_session`, so the credentials do not outlive
    the session.

    The shared dev session (open mode / Bearer token) is exempt: it backs
    every anonymous caller, and dropping its pool entry would close the
    client out from under all of them at once. It is never revoked anyway —
    `dev_session()` lives for ten years — but relying on that would make a
    future revocation of the dev session silently log everybody out.

    `session_dir.name` IS the token: `create_session` mints the directory as
    `SESSIONS_ROOT/<token>`.
    """
    token = session_dir.name
    if token == session_store.DEV_TOKEN:
        return
    try:
        get_pool().drop_session(token)
    except Exception as e:  # noqa: BLE001 — 清理钩子不许把删除本身炸掉
        log.warning("auth.session.resources.drop_failed", error=str(e))
    try:
        invalidate_scope(token)
    except Exception as e:  # noqa: BLE001 — 同上
        log.warning("auth.session.scope.invalidate_failed", error=str(e))


# Registered here, not in `session.py`: the pool and the TTL cache both know
# nothing about sessions, and `session.py` is the layer below them. The
# composition root is where the two sides meet — the same reason the SSH
# tunnel plugin registers its own hook (it owns the resource) but the
# application-wide resources are wired here.
session_store.on_evict(_release_session_resources)


async def _session_reaper() -> None:
    while True:
        await asyncio.sleep(SESSION_SWEEP_SECONDS)
        try:
            n = session_store.sweep_expired()
            if n:
                log.info("auth.sessions.swept", expired=n)
        except Exception as e:  # noqa: BLE001 — a reaper must never die
            log.warning("auth.sweep.failed", error=str(e))


@asynccontextmanager
async def lifespan(_: FastAPI):
    log.info("app.starting", name=_settings.app_name)
    if _removed_host_identity:
        log.warning(
            "auth.host_identity_cleared",
            vars=",".join(_removed_host_identity),
            hint="inherited Teleport identity vars are ignored; each session "
                 "logs in on its own",
        )
    _check_auth_provider()
    # Sessions are memory-only, so every directory left over from a previous run
    # (or a crash) is an orphan holding a live kubeconfig. Reap before serving.
    reaped = session_store.purge_orphans()
    if reaped:
        log.info("auth.sessions.orphans_purged", count=reaped)
    try:
        get_pool()
        # pool.list_contexts now requires the kubeconfig path (T5+ per-session);
        # lifespan has no Session, so resolve from env or fall through to defaults.
        log.info("k8s.pool.ready", contexts=len(get_pool().list_contexts(os.environ.get("KUBECONFIG"))))
    except Exception as e:
        log.warning("k8s.pool.deferred", error=str(e))

    await init_db()
    log.info("db.ready")
    reaper = asyncio.create_task(_session_reaper())
    # Warm litellm once, here — not on the first AI request.
    #
    # litellm installs a logging filter that imports more of itself from a
    # background thread. Imported inside a request, that thread can find a
    # half-initialised `litellm` in sys.modules and raise KeyError: 'litellm',
    # and the request thread can then deadlock on the import lock: the whole
    # console stops answering /healthz, not just the AI call. Warming it during
    # startup moves that window to a moment when nothing else is importing, and
    # it happens after the settings object exists, so litellm's pydantic v1
    # surface cannot interfere with it (the reason the provider imports it
    # lazily in the first place).
    #
    # Guarded on purpose: an unusable litellm must not stop the console from
    # booting. An operator who cannot reach their model still needs their logs.
    #
    # LITELLM_LOCAL_MODEL_COST_MAP: without it litellm fetches its price table
    # from raw.githubusercontent.com on import. When that fetch fails it spawns
    # a background retry thread that re-enters litellm's own import while the
    # package is half-initialised; the logging filter it installed then raises
    # KeyError: 'litellm' on the next log call and takes the whole process down
    # at startup. The local backup table it falls back to anyway is what we
    # want — this console talks to a self-hosted model, so per-token prices
    # from a public table are noise.
    from app.infrastructure.ai.providers.litellm_provider import import_litellm

    try:
        import_litellm()
        log.info("ai.litellm.warm")
    except Exception as e:  # noqa: BLE001 — an import failure is one outcome
        log.warning("ai.litellm.unavailable", error=str(e)[:200])
    try:
        yield
    finally:
        reaper.cancel()
        # Every session dies with the process, so all remaining dirs are orphans.
        session_store.purge_orphans()
        log.info("app.shutdown")


def create_app() -> FastAPI:
    app = FastAPI(
        title=_settings.app_name,
        version="3.4.0",
        description="Clean Architecture K8s viewer + AI log analysis (via LiteLLM).",
        lifespan=lifespan,
    )
    # CORS：只答显式配置的来源。以前 cors_origins 为空时默认放行任意
    # 端口的 localhost —— 端口不影响 SameSite 的"站点"判定，所以
    # http://localhost:9999 上的页面能带着会话 cookie 读走整个控制台。
    # 同源根本不需要 CORS：前端走 vite 代理，浏览器只看到一个源。

    # Behind a reverse proxy, TRUSTED_PROXY_IPS is applied where uvicorn is
    # configured (app/server.py), not here. Logging it here too means the
    # warning still appears when someone launched the plain `uvicorn` form
    # and silently lost the setting.
    if not _settings.trusted_proxy_list:
        log.warning(
            "proxy.headers.untrusted",
            hint="behind a reverse proxy? set TRUSTED_PROXY_IPS and start via "
                 "`python -m app.server`, or the login rate limiter will bucket "
                 "every user together. Until it is set, uvicorn reports the "
                 "scheme as http, so the session cookie is issued without its "
                 "Secure flag even behind TLS",
        )

    app.add_middleware(GZipMiddleware, minimum_size=1024)
    # 请求体上限放在安全头**里面**（先 add 的更靠内）：这样它自己拒掉的 413
    # 也带着安全头出去。它必须在路由之前 —— 路由拿到 receive 时已经太晚了。
    app.add_middleware(BodyLimitMiddleware)
    # 来源闸（CSRF）紧挨在路由前面：v1 上有一批无请求体的状态变更
    # （登出、切换模型），浏览器把它们当简单请求发，不走预检。它要在
    # CORS **里面**（先 add 的更靠内）：CORS 拒掉的请求根本不需要走到这里，
    # 而这里拒掉的 403 仍要经过 CORS 的响应头处理。
    app.add_middleware(OriginCheckMiddleware)
    # Security headers go on FIRST, so they are the outermost layer: they
    # must reach the static file mount and the SSE stream too, not just the
    # API routes.
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_settings.cors_list,
        allow_origin_regex=_settings.cors_origin_regex or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    if not _settings.cors_list and not _settings.cors_origin_regex:
        log.warning(
            "cors.none_configured",
            hint="the API answers same-origin requests only; set CORS_ORIGINS "
                 "if the frontend is served from another origin",
        )
    app.include_router(v1_router)
    # 只读 MCP 端点。挂在 `/mcp`（规范约定的路径，客户端默认就找它），
    # 不进 `/api/v1` —— 接入时要填的就是这一行 URL。它必须在
    # `mount_frontend` 之前注册：SPA 的 `/{full_path:path}` 回退是最后
    # 一道。这个端点自己带鉴权与权限检查，与 v1 路由同源。
    from app.interface.api.mcp.router import router as mcp_router

    app.include_router(mcp_router)

    @app.exception_handler(UnknownContextError)
    async def _unknown_context(_: Request, e: UnknownContextError) -> JSONResponse:
        # The browser asked for a cluster this session's kubeconfig does not
        # contain. 409 (not 400/500): the request is well-formed, the client's
        # idea of "current cluster" is simply out of date, so the UI re-syncs.
        log.warning("k8s.context.unknown", error=str(e))
        return JSONResponse(
            status_code=409,
            content={"detail": "unknown cluster for the current session; reselect"},
        )

    @app.exception_handler(CredentialUnavailableError)
    async def _no_credentials(_: Request, e: CredentialUnavailableError) -> JSONResponse:
        # The session's credential plugin (tsh) could not produce credentials.
        # 503: the session is not usable right now, and re-login is the fix —
        # not a retry of the same request.
        log.warning("k8s.credentials.unavailable", error=str(e))
        return JSONResponse(
            status_code=503,
            content={
                "detail": "会话凭证不可用，请重新登录（Teleport 凭证或会话已过期）",
            },
        )

    @app.exception_handler(SecretBoxError)
    async def _secret_box(_: Request, e: SecretBoxError) -> JSONResponse:
        # The master key that sealed stored AI keys is missing or different
        # (SECRET_KEY vs data/.secret_key). Without this every provider read
        # was a bare 500; the operator needs to know which key is wrong, not
        # "Internal Server Error".
        log.error("ai.secret_box.unreadable", error=str(e))
        return JSONResponse(
            status_code=503,
            content={
                "detail": "已保存的模型凭据无法解密：主密钥（SECRET_KEY 或 data/.secret_key）与写入时不一致",
            },
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, e: Exception) -> JSONResponse:
        # 没有被前面任何一层接住的异常：FastAPI 默认返回纯文本
        # "Internal Server Error"，前端读不出 detail，日志里也没有堆栈 ——
        # 读者只看到 "Request failed with status code 500"。这里记一条带
        # 堆栈的结构化日志，回一个与其余错误同形状的 JSON。
        log.exception("http.unhandled_error", path=str(_.url.path))
        return JSONResponse(
            status_code=500,
            content={"detail": "服务端内部错误，请查看服务端日志"},
        )

    @app.get("/healthz", tags=["health"])
    def healthz():
        return {"status": "ok"}

    # 构建产物存在时单进程托管：一个端口、一个源，开发形态不变（dist 不在
    # 时这里什么都不挂）。
    from app.infrastructure.web.spa import mount_frontend
    mount_frontend(app)

    return app


app = create_app()
