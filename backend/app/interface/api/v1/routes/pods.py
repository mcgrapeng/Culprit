"""Pod routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from kubernetes.client.exceptions import ApiException

from app.application.dto import DashboardOut, PodListOut, PodOut
from app.application.use_cases.dashboard import DashboardUseCases
from app.application.use_cases.pods import MAX_LIMIT, PodUseCases
from app.domain.value_objects.primitives import ResourceRef
from app.infrastructure.k8s.client.pool import (
    CredentialUnavailableError,
    UnknownContextError,
)
from app.infrastructure.logging import get_logger
from app.interface.api.v1.dependencies import (
    dashboard_uc,
    pod_uc,
)
from app.interface.api.v1.k8s_errors import k8s_call

router = APIRouter(tags=["pods"])
log = get_logger("api.pods")


@router.get(
    "/pods",
    response_model=PodListOut,
)
async def list_pods(
    context: str | None = Query(default=None),
    namespace: str | None = Query(default=None, description="namespace name or '_all'"),
    status: str = Query(default="all"),
    search: str | None = Query(default=None),
    label_selector: str | None = Query(default=None),
    attention: bool = Query(default=False, description="只留要人看一眼的"),
    sort: str = Query(default="name", description="name|namespace|phase|containers|restarts|node|age"),
    dir: str = Query(default="asc", description="asc|desc"),
    limit: int | None = Query(default=None, ge=1, le=MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    uc: PodUseCases = Depends(pod_uc),
):
    # limit / offset 让这一页只带走一页的量：以前一次拉全集群（310 个 Pod、
    # gzip 21KB），翻页与筛选都是前端对着全量切片 —— 代码自称「分页器是假的」。
    # 不给 limit 就是全量（旧的调用方式照旧有效）。
    return await k8s_call(
        uc.list_pods(
            context, namespace, status, search, label_selector,
            attention=attention, sort=sort, dir=dir, limit=limit, offset=offset,
        ),
        what="查询 Pod",
    )


@router.get(
    "/pods/stats",
    response_model=DashboardOut,
)
async def stats(
    context: str | None = Query(default=None),
    namespace: str | None = Query(default=None, description="namespace name or '_all'"),
    uc: DashboardUseCases = Depends(dashboard_uc),
):
    # ponytail: namespace 进快照。仪表盘之前永远是全集群口径，而侧边栏
    # 徽标是按命名空间算的 —— 同一个屏幕上两个「告警」数打架。顶栏选了
    # 什么命名空间，这一页就说那个命名空间的事。
    return await k8s_call(
        uc.build(context, namespace),
        what="查询集群概览",
    )


@router.get(
    "/pods/{namespace}/{name}",
    response_model=PodOut,
)
async def get_pod(
    namespace: str,
    name: str,
    context: str | None = Query(default=None),
    uc: PodUseCases = Depends(pod_uc),
):
    try:
        return await uc.get_pod(
            ResourceRef(cluster=context or "", namespace=namespace, kind="Pod", name=name)
        )
    except ApiException as e:
        # Only a genuine not-found is a 404 — auth/ratelimit/timeout must
        # not masquerade as "pod doesn't exist".
        if e.status == 404:
            raise HTTPException(status_code=404, detail="Pod 不存在或已被删除") from e
        if e.status in (401, 403):
            # 401 is reserved for "the Culprit session is gone" (the browser
            # logs out on it); an apiserver rejecting its token is a 403.
            raise HTTPException(status_code=403, detail="无权访问该 Pod") from e
        log.warning("api.pods.get.failed", status=e.status, detail=e.reason)
        raise HTTPException(status_code=502, detail="K8s API 请求失败") from e
    except (UnknownContextError, CredentialUnavailableError):
        # Session-level failures have global handlers (409 re-sync / 503
        # re-login). Swallowing them into a generic 502 leaves the browser
        # stuck on a stale cluster or dead credentials.
        raise
    except Exception:
        log.exception("api.pods.get.error", pod=f"{namespace}/{name}")
        raise HTTPException(status_code=502, detail="查询 Pod 失败") from None