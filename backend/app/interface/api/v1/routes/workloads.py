"""Workload routes（Deployment / StatefulSet / DaemonSet / ReplicaSet）."""
from __future__ import annotations

from enum import Enum

from fastapi import APIRouter, Depends, Query

from app.application.dto.workloads import WorkloadListOut
from app.application.use_cases.workloads import (
    DEFAULT_DIR,
    DEFAULT_SORT,
    KINDS,
    WorkloadUseCases,
)
from app.interface.api.v1.dependencies import require_permission, workload_uc
from app.interface.api.v1.k8s_errors import k8s_call

router = APIRouter(tags=["workloads"])


class WorkloadKind(str, Enum):
    """查询参数只有这四个值。

    用 Enum 而不是自由文本：拼错的 kind 会静默回一个空列表，而读者会以为
    「集群里没有 Deployment」—— 关于集群的假话。Enum 让那个请求 422。
    """

    deployment = "Deployment"
    statefulset = "StatefulSet"
    daemonset = "DaemonSet"
    replicaset = "ReplicaSet"


@router.get(
    "/workloads",
    response_model=WorkloadListOut,
    dependencies=[Depends(require_permission("workloads.read"))],
)
async def list_workloads(
    context: str | None = Query(default=None),
    namespace: str | None = Query(default=None, description="namespace name or '_all'"),
    kind: WorkloadKind = Query(
        default=WorkloadKind.deployment,
        description="Deployment|StatefulSet|DaemonSet|ReplicaSet",
    ),
    status: str = Query(
        default="all",
        description="all|error|warning|ok，或一条具体 issue（none_ready 等）",
    ),
    search: str | None = Query(default=None),
    sort: str = Query(
        default=DEFAULT_SORT,
        description="name|namespace|kind|ready|age",
    ),
    dir: str = Query(default=DEFAULT_DIR, description="asc|desc"),
    uc: WorkloadUseCases = Depends(workload_uc),
):
    """List workloads of one kind with the backend's verdict.

    四个 kind 共用一个端点与一份判定（`domain/services/workload_verdict.py`）
    —— 它们在「能不能用」上是同一个形状：期望几个副本、几个就绪。

    `desired_replicas` / `ready_replicas` 为 null 表示**读不到**（或这个
    资源还没被 controller 回填 status），不是 0。
    """
    return await k8s_call(
        uc.list_workloads(context, namespace, kind.value, status, search, sort, dir),
        what=f"查询 {kind.value}",
    )
