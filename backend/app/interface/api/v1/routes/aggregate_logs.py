"""聚合日志的路由：一个工作负载的多个 Pod，一条时间轴。"""
from __future__ import annotations

import asyncio
import contextlib
import json
import threading
from typing import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sse_starlette.sse import EventSourceResponse

from app.application.dto.aggregate_logs import AggregatedLogsOut
from app.application.use_cases.aggregate_logs import (
    DEFAULT_TAIL,
    KINDS,
    MAX_TAIL,
    MIN_TAIL,
    AggregateLogUseCases,
)
from app.domain.services.log_redact import redact_lines
from app.infrastructure.auth.session import Session
from app.interface.api.v1.dependencies import aggregate_log_uc, current_session
from app.interface.api.v1.k8s_errors import k8s_call
from app.interface.api.v1.routes.logs import (
    BATCH_MAX,
    QUEUE_MAX_BATCHES,
    _acquire_slot,
    _signal_stream_end,
    _SlotLease,
)
from app.infrastructure.logging import get_logger

log = get_logger("api.aggregate_logs")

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
    regex: bool = Query(
        default=False,
        description="treat bare words and phrases in `query` as regular expressions",
    ),
    case_sensitive: bool = Query(
        default=False,
        description="match bare words and phrases in `query` case-sensitively (default: insensitive)",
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
                previous=previous, regex=regex, case_sensitive=case_sensitive,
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


# ── 实时流（follow） ─────────────────────────────────────────────────────
#
# 聚合页以前每次刷新都是重读一遍每个 Pod 的 tail（一次请求、一次快照）。
# 读者盯着刚发生的崩溃看时，屏幕上那份是「打开那一刻」的 —— 得反复点刷新，
# 而且刷新会让整条轴重排、滚动位置跳走。
#
# 这条流是同一个轴的增量：后端给每个匹配到的 Pod 各开一路 `stream_logs`
# （既有的轮询式跟读，带去重与退避），把新行带 pod 归属后推给前端；前端
# 把新行并进已有轴并按时间重排。
#
# **不重写读日志那一段**：容器展开、时间戳、严重度分类、遮蔽、查询语法都在
# 既有实现里。这里只做「多路合并 + 归属 + 批次有界 + 断开收尾」。
#
# 与快照的口径**逐字一致**：容器、since/until、level、query 都用同一份校验
# 与同一份匹配器（`LogQueryMatcher`），遮蔽走 `redact_lines`。瞬断时异常是
# 400/404，发生在任何 Pod 读取之前。

#: 一次推给前端的行数上限（一个批次）。一个话多的 Pod 不能把一帧撑成几兆。
STREAM_BATCH_MAX = BATCH_MAX
#: 队列里最多压多少批；满了生产者短暂等待（背压），内存有界。
STREAM_QUEUE_MAX_BATCHES = QUEUE_MAX_BATCHES
#: 队列满时等多久就放弃这次 put（消费者没了，生产者不能永远挂住）。
STREAM_PUT_TIMEOUT = 0.5


@router.get("/logs/aggregate/stream")
async def stream_aggregate_logs(
    request: Request,
    namespace: str = Query(..., min_length=1, max_length=253),
    name: str = Query(..., min_length=1, max_length=253),
    kind: str = Query(default="Deployment", description="|".join(KINDS)),
    context: str | None = Query(default=None),
    container: str | None = Query(default=None),
    since: str | None = Query(default=None, max_length=64),
    until: str | None = Query(default=None, max_length=64),
    level: str | None = Query(default=None, max_length=16),
    query: str | None = Query(default=None, max_length=200),
    previous: bool = Query(default=False),
    regex: bool = Query(default=False),
    case_sensitive: bool = Query(default=False),
    keepalive_seconds: int = Query(default=15, ge=5, le=60),
    uc: AggregateLogUseCases = Depends(aggregate_log_uc),
    s: Session = Depends(current_session),
) -> EventSourceResponse:
    """工作负载聚合日志的实时跟读。

    与 `GET /logs/aggregate` 同一个轴、同一套归属与过滤，区别是**持续推送**
    新增的行。每帧：

        {"event": "log", "data": "<json-array-of-{timestamp,content,pod,container,severity}>"}
        {"event": "end", "data": "..."}      # 所有被跟的 Pod 都走了
        {"event": "denied", "data": "..."}   # 集群拒绝了读取
        {"event": "ping", "data": ""}        # 保活

    参数校验与权限口径与快照**逐字一致**（读不到集群 → 403/502 发生在开流
    之前，坏 since / level → 400 也发生在任何 Pod 读取之前）。
    """
    if not _acquire_slot(s.token):
        raise HTTPException(status_code=429, detail="并发日志流已达上限，请稍后再试")

    # 解析目标与校验参数都在**开流之前**（好输入错误返回 HTTP 状态码）。
    try:
        plan = await k8s_call(
            uc.plan_stream(
                context, namespace, kind, name,
                container=container, since=since, until=until,
                level=level, query=query,
                regex=regex, case_sensitive=case_sensitive,
            ),
            what="读取聚合日志",
        )
    except LookupError as e:
        raise HTTPException(status_code=404, detail=f"{kind} {namespace}/{name} 不存在") from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    stop_event = threading.Event()
    queue: asyncio.Queue = asyncio.Queue(maxsize=STREAM_QUEUE_MAX_BATCHES)
    loop = asyncio.get_event_loop()
    lease = _SlotLease(s.token)
    stream_error: dict | None = None

    async def producer() -> None:
        nonlocal stream_error
        try:
            await asyncio.to_thread(
                _drain_stream, loop, uc, plan, queue, stop_event, previous,
            )
        except Exception as exc:  # noqa: BLE001
            # 401/403 在开流前就该被拦下（`plan_stream` 读了 workloads/pods），
            # 但 Pod 日志那条读还可能被拒。SSE 已经开头了，只能带内报。
            status = getattr(exc, "status", None)
            if status in (401, 403):
                log.warning("sse.aggregate.denied",
                            workload=f"{kind} {namespace}/{name}", status=status)
                stream_error = {
                    "event": "denied",
                    "data": json.dumps(
                        {"code": "forbidden",
                         "message": "集群拒绝了读取该工作负载日志的请求"},
                        ensure_ascii=False,
                    ),
                }
            else:
                log.exception("sse.aggregate.producer_error", error=str(exc))
        finally:
            await _signal_stream_end(queue)

    async def event_gen() -> AsyncIterator[dict]:
        task = asyncio.create_task(producer())
        last_ping = asyncio.get_event_loop().time()
        try:
            while True:
                try:
                    batch = await asyncio.wait_for(queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        log.info("sse.aggregate.client_disconnected",
                                 workload=f"{kind} {namespace}/{name}")
                        break
                    now = asyncio.get_event_loop().time()
                    if now - last_ping >= keepalive_seconds:
                        yield {"event": "ping", "data": ""}
                        last_ping = now
                    continue

                if batch is None:  # stream ended
                    break
                yield {"event": "log", "data": json.dumps(batch, ensure_ascii=False)}

            if stream_error is not None:
                yield stream_error
            else:
                yield {"event": "end", "data": json.dumps(
                    {"pods_total": plan.pods_total,
                     "pods_streamed": len(plan.pods),
                     "unreadable_pods": list(plan.unreadable_pods),
                     "skipped_pods": list(plan.skipped_pods),
                     "selector_readable": plan.selector_readable},
                    ensure_ascii=False,
                )}
        finally:
            lease.release()
            stop_event.set()
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass

    return EventSourceResponse(event_gen())


def _drain_stream(loop, uc, plan, queue, stop_event, previous: bool) -> None:
    """Sync driver: follow every Pod in `plan`, batching lines across them.

    为什么一个线程串行推进每一路：`stream_logs` 是阻塞生成器（每次 poll 之间
    sleep）。一路一路 `next()` 会互相阻塞 —— 一个安静 Pod 的 8s 退避会拖住
    整个轴。所以给每一路一个自己的线程，全都往一个 `queue.Queue` 里塞；
    本线程从那里取行、合批、再转进 asyncio 队列。
    """
    import queue as _queue

    raw: _queue.Queue = _queue.Queue()
    threads: list[threading.Thread] = []

    def follow(pod) -> None:
        try:
            for entry in uc.stream_pod(plan, pod, stop_event, previous=previous):
                if stop_event.is_set():
                    return
                raw.put(entry)
        finally:
            raw.put(_DONE)

    for pod in plan.pods:
        t = threading.Thread(target=follow, args=(pod,), daemon=True)
        t.start()
        threads.append(t)

    remaining = len(threads)
    batch: list[dict] = []

    def flush() -> None:
        nonlocal batch
        if not batch:
            return
        if not _put(loop, queue, batch, stop_event):
            return
        batch = []

    while remaining > 0 and not stop_event.is_set():
        try:
            item = raw.get(timeout=0.5)
        except _queue.Empty:
            flush()
            continue
        if item is _DONE:
            remaining -= 1
            flush()
            continue
        batch.append(item)
        if len(batch) >= STREAM_BATCH_MAX:
            flush()
    flush()
    for t in threads:
        t.join(timeout=0.2)


_DONE = object()


def _put(loop, queue: asyncio.Queue, batch: list[dict], stop_event: threading.Event) -> bool:
    """Thread-safe queue.put with stop-aware backpressure. False = stopped."""
    try:
        fut = asyncio.run_coroutine_threadsafe(queue.put(batch), loop)
    except RuntimeError:  # loop closed during shutdown
        return False
    while not fut.done():
        if stop_event.wait(0.25):
            fut.cancel()
            return False
    return True
