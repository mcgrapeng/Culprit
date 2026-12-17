"""Ingress / PVC / HPA 的路由。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.application.dto.access import HPAListOut, IngressListOut, PVCListOut
from app.application.use_cases.access import (
    DEFAULT_DIR,
    DEFAULT_SORT,
    AccessUseCases,
)
from app.interface.api.v1.dependencies import access_uc, require_permission
from app.interface.api.v1.k8s_errors import k8s_call

router = APIRouter(tags=["access"])

_STATUS_DESC = (
    "all|error|warning|ok，或一条具体 issue"
    "（no_load_balancer / pending / metrics_unavailable 等）"
)


@router.get(
    "/ingresses",
    response_model=IngressListOut,
    dependencies=[Depends(require_permission("ingresses.read"))],
)
async def list_ingresses(
    context: str | None = Query(default=None),
    namespace: str | None = Query(default=None, description="namespace name or '_all'"),
    status: str = Query(default="all", description=_STATUS_DESC),
    search: str | None = Query(default=None),
    sort: str = Query(default=DEFAULT_SORT, description="name|namespace|age"),
    dir: str = Query(default=DEFAULT_DIR, description="asc|desc"),
    uc: AccessUseCases = Depends(access_uc),
):
    """List Ingresses with the backend's verdict.

    Ingress 自身不处理流量 —— 它要被一个 controller 认领并分配地址。所以
    `verdict_issue = no_load_balancer` 是「域名打不开」第一个要看的东西。

    `load_balancer_ips` 为空 **且** `load_balancer_readable = true` 时才是
    「真的没有地址」；读到空与没读到是两件事。
    """
    return await k8s_call(
        uc.list_ingresses(context, namespace, status, search, sort, dir),
        what="查询 Ingress",
    )


@router.get(
    "/pvcs",
    response_model=PVCListOut,
    dependencies=[Depends(require_permission("pvcs.read"))],
)
async def list_pvcs(
    context: str | None = Query(default=None),
    namespace: str | None = Query(default=None, description="namespace name or '_all'"),
    status: str = Query(default="all", description=_STATUS_DESC),
    search: str | None = Query(default=None),
    sort: str = Query(default=DEFAULT_SORT, description="name|namespace|age"),
    dir: str = Query(default=DEFAULT_DIR, description="asc|desc"),
    uc: AccessUseCases = Depends(access_uc),
):
    """List PVCs with the backend's verdict.

    `phase` 是 K8s 的原文（Pending / Bound / Lost）。**空串是没读到**，
    不是 Pending —— 把它当 Pending 会说「这个 PVC 绑不上」，而真相是我们
    没读到它的状态。
    """
    return await k8s_call(
        uc.list_pvcs(context, namespace, status, search, sort, dir),
        what="查询 PVC",
    )


@router.get(
    "/hpas",
    response_model=HPAListOut,
    dependencies=[Depends(require_permission("hpas.read"))],
)
async def list_hpas(
    context: str | None = Query(default=None),
    namespace: str | None = Query(default=None, description="namespace name or '_all'"),
    status: str = Query(default="all", description=_STATUS_DESC),
    search: str | None = Query(default=None),
    sort: str = Query(default=DEFAULT_SORT, description="name|namespace|age"),
    dir: str = Query(default=DEFAULT_DIR, description="asc|desc"),
    uc: AccessUseCases = Depends(access_uc),
):
    """List HPAs with the backend's verdict.

    HPA 不会报错 —— 它只是什么也不做。所以 `metrics_unavailable` 必须能
    在列表上看到（最常见的原因是 metrics-server 没装）。
    """
    return await k8s_call(
        uc.list_hpas(context, namespace, status, search, sort, dir),
        what="查询 HPA",
    )
