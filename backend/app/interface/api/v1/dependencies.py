"""FastAPI dependency providers.

Each use case is instantiated once per request with its concrete dependency
(the K8s / SQL adapter). The interface layer stays HTTP-only; business
wiring lives here.
"""
from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import Depends, HTTPException, Request
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.use_cases.ai import AIUseCases
from app.application.use_cases.clusters import ClusterUseCases
from app.application.use_cases.dashboard import DashboardUseCases
from app.application.use_cases.events import EventUseCases
from app.application.use_cases.evidence_pack import EvidencePackUseCases
from app.application.use_cases.favorites import FavoriteUseCases
from app.application.use_cases.history_logs import HistoryUseCases
from app.application.use_cases.logs import LogUseCases
from app.application.use_cases.namespaces import NamespaceUseCases
from app.application.use_cases.nodes import NodeUseCases
from app.application.use_cases.permissions import (
    EffectivePermissions,
    PermissionUseCases,
)
from app.application.use_cases.pods import PodUseCases
from app.application.use_cases.services import ServiceUseCases
from app.application.use_cases.workloads import WorkloadUseCases
from app.application.use_cases.access import AccessUseCases
from app.application.use_cases.checks import ChecksUseCases
from app.application.use_cases.timeline import TimelineUseCases
from app.application.use_cases.aggregate_logs import AggregateLogUseCases
from app.domain.value_objects.permissions import FALLBACK_READ_ONLY
from app.infrastructure.ai.providers.litellm_provider import LiteLLMAIRepository
from app.infrastructure.ai.providers.sql_provider import SQLAIProviderRepository
from app.infrastructure.auth import session as session_store
from app.infrastructure.auth.session import Session
from app.infrastructure.config.settings import get_settings, is_open_mode
from app.infrastructure.k8s.adapter import KubernetesAdapter
from app.infrastructure.logging import get_logger
from app.infrastructure.persistence.db import get_session
from app.infrastructure.persistence.repositories.favorite_repo import SQLFavoriteRepository
from app.infrastructure.persistence.repositories.permission_repo import SQLPermissionRepository


log = get_logger("api.permissions")


# ── Auth ─────────────────────────────────────────────────────────────────
def require_auth(request: Request) -> None:
    """Reject unauthenticated callers.

    Accepted proofs:
      1. `Authorization: Bearer <API_TOKEN>` when `api_token` is set
         (script / host-bound access — synthetic dev session).
      2. A session cookie issued by `/auth/login` (real login).
      3. Open mode (no provider + no api_token) — local-dev fallback.

    `is_open_mode()` is the single source of truth for "the server
    doesn't require auth"; matches the brief's policy alignment.
    """
    s = get_settings()
    header = request.headers.get("authorization", "")
    if s.api_token and secrets.compare_digest(header, f"Bearer {s.api_token}"):
        return
    if session_store.get_session(request.cookies.get(session_store.COOKIE_NAME)) is not None:
        return
    if is_open_mode():
        return
    raise HTTPException(status_code=401, detail="未认证，请先登录")


def current_session(request: Request) -> Session:
    """Resolve the request's session.

    Order:
      1. `Authorization: Bearer <API_TOKEN>` → dev session (synthetic;
         Bearer is host-bound, no per-session kubeconfig dir).
      2. Cookie-issued Session (real login).
      3. Open mode → dev session (local-dev fallback).
      4. Otherwise 401 — caller must present a real session cookie.
    """
    s = get_settings()
    header = request.headers.get("authorization", "")
    if s.api_token and secrets.compare_digest(header, f"Bearer {s.api_token}"):
        return session_store.dev_session()
    cookie_token = request.cookies.get(session_store.COOKIE_NAME)
    sess = session_store.get_session(cookie_token)
    if sess is not None:
        return sess
    if is_open_mode():
        return session_store.dev_session()
    raise HTTPException(status_code=401, detail="未认证，请先登录")


# ── Permissions ───────────────────────────────────────────────────────────
def current_username(request: Request) -> str:
    """The caller's username, as vouched for by the auth plugin.

    A Bearer-token or open-mode caller has no per-user identity, so it
    resolves to the shared `dev` identity — the same one `dev_session()`
    carries.
    """
    cookie_token = request.cookies.get(session_store.COOKIE_NAME)
    sess = session_store.get_session(cookie_token)
    if sess is not None:
        return sess.identity.username
    return session_store.DEV_TOKEN


def permission_uc(session: AsyncSession = Depends(get_session)) -> PermissionUseCases:
    return PermissionUseCases(
        SQLPermissionRepository(session),
        admin_users=tuple(get_settings().admin_user_list),
    )


async def effective_permissions_for(
    request: Request,
    uc: PermissionUseCases,
) -> EffectivePermissions:
    """Resolve a caller's effective permissions — the ONE implementation.

    Extracted so the MCP endpoint checks permissions with exactly the same
    rules as the HTTP routes: the same username derivation, the same
    admin_users bootstrap, and the same read-only fallback when the
    permission lookup itself fails. A second copy would drift, and a second
    copy is how a viewer ends up with log access.

    On a database failure this falls back to READ-ONLY access instead of
    locking everybody out: reading the cluster is already limited by the
    session's own kubeconfig, so refusing it would only turn a database
    hiccup into an outage. Everything else — changing where an API key goes,
    sending log content to a model, managing roles — is refused, because
    substituting the whole default role handed a `viewer` the `user` role's
    permissions (ai.manage included) for as long as SQLite was unhappy.
    """
    username = current_username(request)
    try:
        return await uc.effective_permissions(username)
    except SQLAlchemyError as e:
        log.warning("permissions.lookup_failed", error=str(e), username=username)
        return EffectivePermissions(username, (), tuple(FALLBACK_READ_ONLY))


def require_permission(code: str):
    """Dependency factory: reject callers without `code` (403).

    The 403 body carries the missing code so the frontend can explain what
    is missing instead of showing a generic "forbidden".

    On a database failure the check falls back to READ-ONLY access instead
    of locking everybody out: reading the cluster is already limited by the
    session's own kubeconfig, so refusing it would only turn a database
    hiccup into an outage. Everything else — changing where an API key goes,
    sending log content to a model, managing roles — is refused, because
    substituting the whole default role handed a `viewer` the `user` role's
    permissions (ai.manage included) for as long as SQLite was unhappy.
    """
    async def _guard(
        request: Request,
        uc: PermissionUseCases = Depends(permission_uc),
    ) -> None:
        effective = await effective_permissions_for(request, uc)
        if not effective.allows(code):
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "forbidden",
                    "permission": code,
                    # The frontend prints the detail verbatim. Without a
                    # sentence to print it shows "[object Object]" — and this
                    # is the message a blocked user most needs to read.
                    "message": f"没有权限：{code}",
                },
            )

    return _guard


def require_any_permission(*codes: str):
    """Reject callers who hold **none** of `codes` (403).

    有时一个请求带的是**不同种类的证据**，而每种证据有自己的权限：

    - 日志行 → `pods.logs`（日志是集群读取里敏感的那一半，viewer 故意没有）
    - 事件原文 → `events.read`（viewer 有）

    以前这两条走两个端点，各自一个权限；现在合成一条「带证据提问」的
    通路，而证据的种类是**请求体里的内容**，不是路径。于是权限不能用
    `Depends(require_permission(...))` 表达 —— 那只能声明一个码。

    这里检查调用方是否至少持有其中一个。**注意是「至少一个」而不是
    「全部」**：请求带的是哪一种证据，只有请求体知道，而依赖层看不到它。
    所以这里只能放宽到「你有读事件或读日志的权限之一」。

    更严的做法是把证据种类也放进路径（`/ai/analyze/logs/...` 与
    `/ai/analyze/events/...`），那样权限就是精确的。现在不做，是因为
    那会让前端多两个几乎一样的调用点，而实际泄漏面并没有变大：调用方
    能发出去的证据，只能是他自己已经读到的那一半。
    """
    async def _guard(
        request: Request,
        uc: PermissionUseCases = Depends(permission_uc),
    ) -> None:
        effective = await effective_permissions_for(request, uc)
        if not any(effective.allows(code) for code in codes):
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "forbidden",
                    # 报缺少哪一个：读者要知道自己缺的是哪一项权限，
                    # 好去找管理员要。多个候选时列出全部。
                    "permission": codes[0] if len(codes) == 1 else " | ".join(codes),
                    "message": f"没有权限：{' | '.join(codes)}",
                },
            )

    return _guard


async def reject_legacy_cluster_param(request: Request) -> None:
    """400 on `?cluster=` instead of silently ignoring it.

    The kubeconfig-context parameter was renamed `cluster` -> `context`, and
    FastAPI discards query parameters a route does not declare. A client still
    sending the old name therefore got a 200 carrying the *default* context's
    data: a wrong answer with no error, which is the exact failure mode the
    rename was meant to end. It bites in any window where a browser tab runs a
    previously-built SPA against a newer backend.

    Refusing is the only honest option. Nothing distinguishes a caller using
    the old name from one with a stray parameter, and accepting is what
    produced the original bug.

    Reads the raw query instead of declaring a parameter, so the old name never
    reappears in the OpenAPI spec that `test_context_param_contract` pins.
    """
    if "cluster" in request.query_params:
        raise HTTPException(
            status_code=400,
            detail=(
                "?cluster= was renamed to ?context=. The old name was being "
                "silently dropped, so the cluster selection had no effect and "
                "the response came from the kubeconfig's current-context. "
                "Send ?context=<cluster-name>."
            ),
        )


# ── Adapters (singletons — no per-request state) ─────────────────────────
def k8s_repo(s: Session = Depends(current_session)) -> KubernetesAdapter:
    """The adapter for THIS session's cluster.

    A real plugin session carries its own kubeconfig, written when the user
    picked a cluster (`POST /auth/cluster`). The host-bound kubeconfig is the
    fallback only for the shared dev session (open mode / Bearer token): for
    a real session the host's file is the OPERATOR's cluster, and a session
    that has not picked one yet must not be served it.

    The dev-session branch is safe because of where the session came from,
    not because of what its token says: `current_session()` hands out the dev
    session only for a Bearer token or open mode, and `get_session()` — the
    cookie path — refuses the dev token outright. So a cookie can never
    arrive here as the dev session.
    """
    if s.kubeconfig_path.exists():
        return KubernetesAdapter(s.token, str(s.kubeconfig_path))
    if s.token == session_store.DEV_TOKEN:
        # ponytail: 开放模式的 dev 会话没有自己的 kubeconfig，于是用服务端
        # 那份 —— 而且要先看 KUBECONFIG_PATH。
        #
        # 之前这里传的是 None，于是 SDK 按自己的默认规则去找 $KUBECONFIG /
        # ~/.kube/config，完全绕过了 KUBECONFIG_PATH。而 .env.example 把
        # 这个设置写成「Path to the kubeconfig the backend reads」——
        # 一个有文档的设置在主路径上静默失效：配了 NLB 那份直连 kubeconfig，
        # 后端仍然去读那份过期的 Teleport 凭据，于是 namespaces/pods/nodes/
        # events 全部 403，只剩直接读磁盘的 /clusters 还是 200。
        #
        # 口径和 token 插件（plugins/token.py::_host_kubeconfig）保持一致：
        # KUBECONFIG_PATH → $KUBECONFIG → ~/.kube/config。
        host = get_settings().kubeconfig_path
        if not host:
            return KubernetesAdapter(s.token, None)
        if not Path(host).exists():
            # 配了却不生效，还不吭声 —— 这是最难查的一类故障。
            # 这次那 403 本质上就是「配了 A、读了 B、还不吭声」：
            # 文件名打错 / 被删 / 挂载没生效，都会走到这里。宁可报错。
            raise HTTPException(
                status_code=500,
                detail=f"配置的 kubeconfig 不存在: {host}",
            )
        return KubernetesAdapter(s.token, host)
    raise HTTPException(
        status_code=409,
        detail="尚未选择集群，请先完成集群选择",
    )


def ai_repo(
    session: AsyncSession = Depends(get_session),
) -> LiteLLMAIRepository:
    return LiteLLMAIRepository(SQLAIProviderRepository(session))


# ── Use cases (per-request, each one focused) ─────────────────────────────
def cluster_uc(k8s: KubernetesAdapter = Depends(k8s_repo)) -> ClusterUseCases:
    return ClusterUseCases(k8s)


def namespace_uc(s: Session = Depends(current_session),
                 k8s: KubernetesAdapter = Depends(k8s_repo)) -> NamespaceUseCases:
    return NamespaceUseCases(s.token, k8s)


def pod_uc(s: Session = Depends(current_session),
           k8s: KubernetesAdapter = Depends(k8s_repo)) -> PodUseCases:
    return PodUseCases(s.token, k8s)


def node_uc(s: Session = Depends(current_session),
            k8s: KubernetesAdapter = Depends(k8s_repo)) -> NodeUseCases:
    return NodeUseCases(s.token, k8s)


def event_uc(s: Session = Depends(current_session),
             k8s: KubernetesAdapter = Depends(k8s_repo)) -> EventUseCases:
    return EventUseCases(s.token, k8s)


def service_uc(s: Session = Depends(current_session),
               k8s: KubernetesAdapter = Depends(k8s_repo)) -> ServiceUseCases:
    return ServiceUseCases(s.token, k8s)


def workload_uc(s: Session = Depends(current_session),
                k8s: KubernetesAdapter = Depends(k8s_repo)) -> WorkloadUseCases:
    return WorkloadUseCases(s.token, k8s)


def access_uc(s: Session = Depends(current_session),
              k8s: KubernetesAdapter = Depends(k8s_repo)) -> AccessUseCases:
    return AccessUseCases(s.token, k8s)


def checks_uc(s: Session = Depends(current_session),
              k8s: KubernetesAdapter = Depends(k8s_repo)) -> ChecksUseCases:
    return ChecksUseCases(s.token, k8s)


def timeline_uc(s: Session = Depends(current_session),
                k8s: KubernetesAdapter = Depends(k8s_repo)) -> TimelineUseCases:
    return TimelineUseCases(s.token, k8s)


def dashboard_uc(s: Session = Depends(current_session),
                 k8s: KubernetesAdapter = Depends(k8s_repo)) -> DashboardUseCases:
    return DashboardUseCases(s.token, k8s)


def log_uc(k8s: KubernetesAdapter = Depends(k8s_repo)) -> LogUseCases:
    return LogUseCases(k8s)


def aggregate_log_uc(
    s: Session = Depends(current_session),
    k8s: KubernetesAdapter = Depends(k8s_repo),
) -> AggregateLogUseCases:
    """聚合日志的用例。

    把单 Pod 的 `LogUseCases` 传进去，而不是重写一遍日志读 —— 它已经做了
    容器展开（apiserver 要求多容器必须指定容器名）、时间戳、严重度分类。
    """
    return AggregateLogUseCases(s.token, k8s, LogUseCases(k8s))


def evidence_uc(
    s: Session = Depends(current_session),
    k8s: KubernetesAdapter = Depends(k8s_repo),
) -> EvidencePackUseCases:
    """证据包用例。

    它自己不做权限判断：`evidence.export` 的守卫和日志那一节的
    `pods.logs` 判定都在路由里（一个决定能不能导，一个决定包里有没有
    日志），依赖层只负责装配。
    """
    return EvidencePackUseCases(s.token, k8s, LogUseCases(k8s))


def history_uc() -> HistoryUseCases:
    """历史检索用例 —— **可选**后端。

    没配置 `history_log_backend` 时返回的用例没有后端，于是接口会说
    「历史检索不可用：没有配置」，而**不是**「没有匹配的日志」。

    适配器在这里**惰性**构造：默认安装不 import 任何历史后端的模块，
    所以「装了但没配」和「没装」的行为完全一样。
    """
    settings = get_settings()
    if not settings.history_log_configured:
        return HistoryUseCases(None)
    if settings.history_log_backend == "victorialogs":
        from app.infrastructure.logs.victorialogs import VictoriaLogsAdapter

        # 字段名可配：不同集群的摄取配置用的标签名不一定一样。
        return HistoryUseCases(VictoriaLogsAdapter(
            settings.history_log_url,
            namespace_field=settings.history_log_namespace_field,
            pod_field=settings.history_log_pod_field,
            container_field=settings.history_log_container_field,
        ))
    # 认不出来的后端名 = 没配好。说清楚，不装作没有。
    return HistoryUseCases(None)


def favorite_uc(session: AsyncSession = Depends(get_session)) -> FavoriteUseCases:
    return FavoriteUseCases(SQLFavoriteRepository(session))


def ai_uc(ai: LiteLLMAIRepository = Depends(ai_repo)) -> AIUseCases:
    return AIUseCases(
        ai,
        allow_insecure_api_base=get_settings().ai_allow_insecure_api_base,
        address_checker=_check_ai_address,
    )


def _check_ai_address(api_base: str) -> None:
    """The address gate for an AI provider's `api_base`.

    `api_base` is where the model's API key and the cluster's log excerpts
    are posted — so an unchecked address is a way to have the server mail
    both to somewhere the reader chose. The gate refuses cloud metadata and
    link-local targets unconditionally; private ranges stay allowed because
    the model server is normally on the operator's own network.
    """
    from app.infrastructure.net.target_guard import (
        TargetPolicy,
        UnsafeTargetError,
        check_target,
    )

    try:
        check_target(api_base, policy=TargetPolicy(allow_private=True, label="api_base"))
    except UnsafeTargetError as e:
        raise ValueError(str(e)) from None