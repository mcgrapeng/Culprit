"""时间线的路由。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.application.dto.timeline import TimelineOut
from app.application.use_cases.timeline import DEFAULT_LIMIT, MAX_LIMIT, TimelineUseCases
from app.interface.api.v1.dependencies import require_permission, timeline_uc
from app.interface.api.v1.k8s_errors import k8s_call

router = APIRouter(tags=["timeline"])


@router.get(
    "/timeline",
    response_model=TimelineOut,
    dependencies=[Depends(require_permission("timeline.read"))],
)
async def what_changed(
    context: str | None = Query(default=None),
    namespace: str | None = Query(default=None, description="namespace name or '_all'"),
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    uc: TimelineUseCases = Depends(timeline_uc),
):
    """What changed, on one axis sorted by real timestamps.

    Three sources that actually carry a time: Kubernetes Events (`last_seen`),
    Deployment rollouts (a ReplicaSet's creation time plus its
    `deployment.kubernetes.io/revision`) and container start times. There is
    no "replica count changed" fact — Kubernetes keeps no history of that, so
    inventing one would be a false statement about the cluster.

    A source that could not be read lands in `unreadable` rather than
    vanishing: "we could not read the events" and "there were no events" are
    different answers to "what changed". `truncated` and `undated` say the
    same thing about the axis itself.
    """
    return await k8s_call(
        uc.what_changed(context, namespace, limit),
        what="查询变更时间线",
    )
