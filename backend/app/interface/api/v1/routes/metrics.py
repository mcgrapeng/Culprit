"""资源用量（metrics.k8s.io）路由。

三个端点对应三个页面：

- `GET /metrics/cluster` —— Overview 的集群级用量。
- `GET /metrics/nodes/{name}` —— 节点页某个节点的用量。
- `GET /metrics/pods/{namespace}/{name}` —— Pod 详情页的容器用量。

## 为什么这些端点几乎不会返回错误

metrics API 读不到（metrics-server 没装 / 被裁 / 权限不足）是**常态**，
不是故障。所以响应体里带 `readable` 与 `reason`，HTTP 状态码仍然是 200。

把 404 变成 500 的代价太大：那会让调用方以为「这个页面坏了」，而真相是
「这份集群没有用量数据」。页面据此显示「读不到」并说明为什么。

只有一种情况会报错：**凭据被拒**（401）—— 那要交给前端现有的登出流程
（见 `k8s_errors.k8s_http_error`）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.application.dto.metrics import (
    ClusterMetricsOut,
    NodeMetricsOut,
    PodMetricsOut,
)
from app.application.use_cases.metrics import MetricsUseCases
from app.interface.api.v1.dependencies import metrics_uc
from app.interface.api.v1.k8s_errors import k8s_call

router = APIRouter(tags=["metrics"])


@router.get("/metrics/cluster", response_model=ClusterMetricsOut)
async def read_cluster_metrics(
    context: str | None = Query(default=None),
    namespace: str | None = Query(default=None),
    uc: MetricsUseCases = Depends(metrics_uc),
):
    """集群级资源用量。读不到时 `readable=false` + `reason`。"""
    return await k8s_call(
        uc.read_cluster(context, namespace),
        what="查询资源用量",
    )


@router.get("/metrics/nodes/{name}", response_model=NodeMetricsOut)
async def read_node_metrics(
    name: str,
    context: str | None = Query(default=None),
    uc: MetricsUseCases = Depends(metrics_uc),
):
    """一个节点的资源用量。读不到时 `readable=false` + `reason`。"""
    return await k8s_call(
        uc.read_node(context, name),
        what="查询节点资源用量",
    )


@router.get(
    "/metrics/pods/{namespace}/{name}",
    response_model=PodMetricsOut,
)
async def read_pod_metrics(
    namespace: str,
    name: str,
    context: str | None = Query(default=None),
    uc: MetricsUseCases = Depends(metrics_uc),
):
    """一个 Pod 的容器资源用量。读不到时 `readable=false` + `reason`。"""
    return await k8s_call(
        uc.read_pod(context, namespace, name),
        what="查询容器资源用量",
    )
