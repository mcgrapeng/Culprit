"""聚合日志的路由：一个工作负载的多个 Pod，一条时间轴。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.application.dto.aggregate_logs import AggregatedLogsOut
from app.application.use_cases.aggregate_logs import (
    DEFAULT_TAIL,
    KINDS,
    MAX_TAIL,
    MIN_TAIL,
    AggregateLogUseCases,
)
from app.interface.api.v1.dependencies import aggregate_log_uc, require_permission
from app.interface.api.v1.k8s_errors import k8s_call

router = APIRouter(tags=["logs"])


@router.get(
    "/logs/aggregate",
    response_model=AggregatedLogsOut,
    dependencies=[Depends(require_permission("pods.logs"))],
)
async def aggregate_logs(
    namespace: str = Query(..., min_length=1, max_length=253),
    name: str = Query(..., min_length=1, max_length=253),
    kind: str = Query(default="Deployment", description="|".join(KINDS)),
    context: str | None = Query(default=None),
    container: str | None = Query(
        default=None,
        description="only this container name (across all matched Pods)",
    ),
    tail_lines: int = Query(default=DEFAULT_TAIL, ge=MIN_TAIL, le=MAX_TAIL),
    uc: AggregateLogUseCases = Depends(aggregate_log_uc),
):
    """One workload's logs, merged into a single time-ordered axis.

    Each line carries `pod` and `container`, because that attribution is the
    whole point: "why is this service failing" is usually answered by a line
    from a *different* replica than the one you were reading.

    `tail_lines` is per Pod — the same convention as
    `kubectl logs --all-containers --tail=N`. Truncating the merged axis
    instead would let a chatty replica evict a quiet one, and the quiet
    container's lines would silently disappear.

    Four Pod counts are returned together: `pods_total`, `pods_read`,
    `unreadable_pods` (read failed — that is not "no logs"), `skipped_pods`
    (over the cap and therefore never read).

    Permission is `pods.logs`: aggregated logs are still logs.
    """
    try:
        return await k8s_call(
            uc.read_workload_logs(
                context, namespace, kind, name, tail_lines, container,
            ),
            what="读取聚合日志",
        )
    except LookupError as e:
        raise HTTPException(
            status_code=404,
            detail=f"{kind} {namespace}/{name} 不存在",
        ) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
