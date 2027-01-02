"""FastAPI dependency providers.

Each use case is instantiated once per request with its concrete dependency
(the K8s / SQL adapter). The interface layer stays HTTP-only; business
wiring lives here.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.use_cases.ai import AIUseCases
from app.application.use_cases.ai_retrieval import AIRetrievalUseCases
from app.application.use_cases.clusters import ClusterUseCases
from app.application.use_cases.dashboard import DashboardUseCases
from app.application.use_cases.events import EventUseCases
from app.application.use_cases.evidence_pack import EvidencePackUseCases
from app.application.use_cases.favorites import FavoriteUseCases
from app.application.use_cases.history_logs import HistoryUseCases
from app.application.use_cases.logs import LogUseCases
from app.application.use_cases.metrics import MetricsUseCases
from app.application.use_cases.namespaces import NamespaceUseCases
from app.application.use_cases.nodes import NodeUseCases
from app.application.use_cases.pods import PodUseCases
from app.application.use_cases.services import ServiceUseCases
from app.application.use_cases.workloads import WorkloadUseCases
from app.application.use_cases.access import AccessUseCases
from app.application.use_cases.checks import ChecksUseCases
from app.application.use_cases.timeline import TimelineUseCases
from app.application.use_cases.aggregate_logs import AggregateLogUseCases
from app.infrastructure.ai.providers.litellm_provider import LiteLLMAIRepository
from app.infrastructure.ai.providers.sql_provider import SQLAIProviderRepository
from app.infrastructure.auth import session as session_store
from app.infrastructure.auth.session import Session
from app.infrastructure.config.settings import get_settings, is_open_mode
from app.infrastructure.k8s.adapter import KubernetesAdapter
from app.infrastructure.persistence.db import get_session
from app.infrastructure.persistence.repositories.favorite_repo import SQLFavoriteRepository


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
    if session_store.bearer_matches(header, s.api_token):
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
    if session_store.bearer_matches(header, s.api_token):
        return session_store.dev_session()
    cookie_token = request.cookies.get(session_store.COOKIE_NAME)
    sess = session_store.get_session(cookie_token)
    if sess is not None:
        return sess
    if is_open_mode():
        return session_store.dev_session()
    raise HTTPException(status_code=401, detail="未认证，请先登录")


# ── Identity ─────────────────────────────────────────────────────────────
def current_username(request: Request) -> str:
    """The caller's username, as vouched for by the auth plugin.

    A Bearer-token or open-mode caller has no per-user identity, so it
    resolves to the shared `dev` identity — the same one `dev_session()`
    carries.

    This is identity, not authorization: Culprit is self-hosted and
    single-user, so what the caller may read from the cluster is decided by
    the cluster itself (kubeconfig / Teleport role), never by a Culprit
    role table. The username is only used to attribute local data
    (favorites).
    """
    cookie_token = request.cookies.get(session_store.COOKIE_NAME)
    sess = session_store.get_session(cookie_token)
    if sess is not None:
        return sess.identity.username
    return session_store.DEV_TOKEN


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
        # 口径和开放模式一致：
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


def metrics_uc(s: Session = Depends(current_session),
               k8s: KubernetesAdapter = Depends(k8s_repo)) -> MetricsUseCases:
    return MetricsUseCases(s.token, k8s)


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
    """证据包用例。依赖层只负责装配，不做权限判断。"""
    return EvidencePackUseCases(s.token, k8s, LogUseCases(k8s))


def _namespace_visible(resolve_k8s):
    """`async (namespace) -> bool` —— 这份会话的集群凭证看不看得见它。

    历史后端走普通 HTTP，不经过 apiserver，所以集群 RBAC 对它不生效。
    这道闸用的就是同一份会话 kubeconfig 的 `list_namespace` 结果。

    `resolve_k8s` 是**延迟**取的：没配历史后端时根本不该去解析 kubeconfig
    （一个还没选集群的会话会在依赖解析阶段撞 409，而它本来只该看到
    「历史检索没有配置」这一句）。

    **算不出就是看不见**（见 `NamespaceNotVisible`）：列命名空间被拒绝、
    连不上、凭证过期，一律拒绝读 —— 拒绝读比漏读安全。
    """
    async def check(namespace: str) -> bool:
        from kubernetes.client.exceptions import ApiException

        from app.application.use_cases.history_logs import NamespaceNotVisible

        try:
            k8s = resolve_k8s()
            # 走 `NamespaceUseCases` 的会话级缓存：读者打开历史面板时已经
            # 列过命名空间，这里不必每次检索都再打一次 apiserver。
            scope = getattr(k8s, "_session_token", "") or ""
            names = await NamespaceUseCases(scope, k8s).list_namespaces(None)
        except ApiException as e:
            if e.status == 403:
                raise NamespaceNotVisible(
                    namespace, "集群拒绝了查询命名空间（当前凭证没有这个权限）",
                ) from e
            raise
        except Exception as e:  # noqa: BLE001 — 取不到集群凭证也只能拒绝
            raise NamespaceNotVisible(
                namespace, "无法确认这份会话的可见范围",
            ) from e
        return any(n.name == namespace for n in names)

    return check


def history_uc(
    s: Session = Depends(current_session),
) -> HistoryUseCases:
    """历史检索用例 —— **可选**后端。

    没配置 `history_log_backend` 时返回的用例没有后端，于是接口会说
    「历史检索不可用：没有配置」，而**不是**「没有匹配的日志」。

    适配器在这里**惰性**构造：默认安装不 import 任何历史后端的模块，
    所以「装了但没配」和「没装」的行为完全一样。

    `namespace_visible` 是**权限闸**：历史后端不经过 apiserver，集群 RBAC
    对它不生效 —— 不拦的话，一个只能读 `team-a` 的会话能把 `team-b` 的
    日志全查出来（见 `NamespaceNotVisible`）。
    """
    settings = get_settings()
    if not settings.history_log_configured:
        return HistoryUseCases(None)
    visible = _namespace_visible(lambda: k8s_repo(s))
    if settings.history_log_backend == "victorialogs":
        from app.infrastructure.logs.victorialogs import VictoriaLogsAdapter

        # 字段名可配：不同集群的摄取配置用的标签名不一定一样。
        return HistoryUseCases(
            VictoriaLogsAdapter(
                settings.history_log_url,
                namespace_field=settings.history_log_namespace_field,
                pod_field=settings.history_log_pod_field,
                container_field=settings.history_log_container_field,
                trace_field=settings.history_log_trace_field,
            ),
            namespace_visible=visible,
        )
    # 认不出来的后端名 = 没配好。说清楚，不装作没有。
    return HistoryUseCases(None, namespace_visible=visible)


def favorite_uc(session: AsyncSession = Depends(get_session)) -> FavoriteUseCases:
    return FavoriteUseCases(SQLFavoriteRepository(session))


def ai_uc(ai: LiteLLMAIRepository = Depends(ai_repo)) -> AIUseCases:
    from app.infrastructure.ai.model_catalog import detect_context_window

    return AIUseCases(
        ai,
        allow_insecure_api_base=get_settings().ai_allow_insecure_api_base,
        allow_keyless=get_settings().ai_allow_keyless_provider,
        address_checker=_check_ai_address,
        detect_window=detect_context_window,
    )


def ai_retrieval_uc(
    k8s: KubernetesAdapter = Depends(k8s_repo),
) -> AIRetrievalUseCases:
    """取证用例 —— **后端自己去集群取**日志证据。

    复用单 Pod 的 `LogUseCases`（它已经做了容器展开、时间戳、严重度分类），
    与 `aggregate_log_uc` / `evidence_uc` 同一形状。
    """
    return AIRetrievalUseCases(k8s, LogUseCases(k8s))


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