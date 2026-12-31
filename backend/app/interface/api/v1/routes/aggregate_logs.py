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
from app.interface.api.v1.dependencies import aggregate_log_uc
from app.interface.api.v1.k8s_errors import k8s_call

router = APIRouter(tags=["logs"])


@router.get(
    "/logs/aggregate",
    response_model=AggregatedLogsOut,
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
    since: str | None = Query(
        default=None, max_length=64,
        description="ISO timestamp or short form like 5m / 1h / 7d — the window each Pod's log is cut to",
    ),
    until: str | None = Query(
        default=None, max_length=64,
        description="ISO timestamp or short form like 5m / 1h / 7d — the upper bound of each Pod's log window",
    ),
    level: str | None = Query(
        default=None, max_length=16,
        description="minimum severity (trace/debug/info/notice/warn/error/critical/fatal/unknown); unknown matches only unclassified lines",
    ),
    query: str | None = Query(
        default=None, max_length=200,
        description="query language filter (level:err, container:app, pod:xxx, trace:…, key=value); case-insensitive bare words match content, container or severity",
    ),
    previous: bool = Query(
        default=False,
        description="read each container's PREVIOUS instance (the crash before the restart) — kubectl logs --previous",
    ),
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

    `since` is per Pod too, and it **stacks with** `tail_lines` in the same
    window: the node cuts the window first and then returns the last
    `tail_lines` lines of it (see the invariant at the top of
    `infrastructure/k8s/adapter.py`). Together they answer "the newest N
    lines of the last hour" without the caller sorting anything.

    An unparseable `since` / `until` (or an unknown short form) is a 400 —
    it is rejected before any Pod's log is read, so it can never show up as
    "unreadable pods". `until` must be later than `since`; the adapter trims
    lines newer than the upper bound per container.

    Optional `level` (minimum severity) and `query` (case-insensitive literal
    substring) filter each Pod's lines server-side before the merged axis is
    cut. Response fields keep their meaning: `total` is the number of matching
    lines before axis truncation, and `pods_read` still counts Pods whose log
    fetch succeeded even if every line was filtered out.

    Four Pod counts are returned together: `pods_total`, `pods_read`,
    `unreadable_pods` (read failed — that is not "no logs"), `skipped_pods`
    (over the cap and therefore never read).

    Permission is `pods.logs`: aggregated logs are still logs.
    """
    try:
        return await k8s_call(
            uc.read_workload_logs(
                context, namespace, kind, name, tail_lines, container,
                since=since, until=until, level=level, query=query,
                previous=previous,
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
