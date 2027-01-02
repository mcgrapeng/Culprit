"""Logs routes: history (JSON) + SSE stream (batch-encoded)."""
from __future__ import annotations

import asyncio
import json
import threading
from typing import Annotated, AsyncIterator, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from kubernetes.client.exceptions import ApiException
from sse_starlette.sse import EventSourceResponse

from app.application.dto import HistoryHitsOut, HistorySearchOut, LogHistoryOut
from app.application.use_cases.history_logs import HistoryUseCases, NamespaceNotVisible
from app.application.use_cases.logs import LogUseCases
from app.domain.services.no_previous_instance import NoPreviousInstanceError
from app.domain.services.since import (
    normalize_until,
    since_cutoff,
    until_to_datetime,
)
from app.domain.value_objects.primitives import ResourceRef
from starlette.background import BackgroundTask

from app.infrastructure.auth import session as session_store
from app.infrastructure.auth.session import Session
from app.infrastructure.logging import get_logger
from app.interface.api.v1.dependencies import (
    current_session,
    history_uc,
    log_uc,
)

router = APIRouter(tags=["logs"])
log = get_logger("api.logs")

# Each follow-stream pins one default-executor thread for its lifetime (the
# kubernetes watch is blocking). Without a cap, a handful of idle browser
# tabs exhausts the shared pool and freezes ALL other K8s I/O in the
# process. Per-session, not per-process: a single shared budget means the 9th
# tab across the whole team gets a 429, whoever opened it.
MAX_STREAMS_PER_SESSION = 4
# The synthetic dev session is not one user. It backs Bearer and open-mode
# callers, so every host-bound request in the process shares it. Charging them
# the per-session budget would halve the previous process-wide cap of 8 for
# exactly the deployments with no per-session identity to separate them, so
# they keep the old allowance.
MAX_STREAMS_SHARED_SESSION = 8
_session_slots: dict[str, int] = {}
_session_slots_lock = threading.Lock()


def _cap_for(token: str) -> int:
    return (
        MAX_STREAMS_SHARED_SESSION
        if token == session_store.DEV_TOKEN
        else MAX_STREAMS_PER_SESSION
    )


def _acquire_slot(session_token: str) -> bool:
    with _session_slots_lock:
        n = _session_slots.get(session_token, 0)
        if n >= _cap_for(session_token):
            return False
        _session_slots[session_token] = n + 1
        return True


def _release_slot(session_token: str) -> None:
    with _session_slots_lock:
        n = _session_slots.get(session_token, 0) - 1
        if n > 0:
            _session_slots[session_token] = n
        else:
            _session_slots.pop(session_token, None)


class _SlotLease:
    """One acquired stream slot, released exactly once.

    Two paths run the release: the generator's `finally`, and the response's
    background task, which covers a client that vanished before the generator
    ever yielded — in which case the slot used to leak for the rest of the
    session's TTL, and four flaky reconnects would leave the panel permanently
    429. Whichever runs first wins; a double release would hand out a slot
    nobody paid for, so the guard lives here rather than at the call sites.
    """

    def __init__(self, token: str) -> None:
        self._token = token
        self._released = False

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        _release_slot(self._token)

# Queue holds JSON-ready batches: ≤ QUEUE_MAX_BATCHES × BATCH_MAX lines of
# memory per stream (≈1MB), then the producer thread applies backpressure.
QUEUE_MAX_BATCHES = 100
BATCH_MAX = 100
#: How long the producer waits for room to put the end sentinel on a full
#: queue before dropping the oldest batch to make room. Bounded so a vanished
#: consumer can never strand the producer task forever.
SENTINEL_PUT_TIMEOUT = 0.5


@router.get(
    "/pods/{namespace}/{name}/logs",
    response_model=LogHistoryOut,
)
async def read_history(
    namespace: str,
    name: str,
    context: Optional[str] = Query(default=None),
    container: Optional[str] = Query(default=None),
    tail_lines: int = Query(default=500, ge=10, le=5000),
    # `Annotated`, not `= Query(default=None)`: a `Query` instance is truthy and
    # has no `.strip()`, so calling this function directly left `until` holding
    # a `Query` object and `until.strip()` raised AttributeError. Annotated
    # keeps the declaration in the annotation and leaves the runtime default a
    # real `None`. (The stream route below has the same shape, for the same
    # reason.)
    since: Annotated[Optional[str], Query(
        description="ISO timestamp or short form like 5m / 1h / 7d",
    )] = None,
    until: Annotated[Optional[str], Query(
        max_length=64,
        description="ISO timestamp or short form like 5m / 1h / 7d — the upper "
                    "bound of the window; lines newer than it are trimmed",
    )] = None,
    previous: bool = Query(
        default=False,
        description="读上一个实例（崩溃前）的日志 —— kubectl logs --previous",
    ),
    uc: LogUseCases = Depends(log_uc),
) -> LogHistoryOut:
    """历史日志。

    `previous=true` 读的是**上一个实例**的输出（崩溃前那一轮）——
    `kubectl logs --previous` 的那份。OOMKilled 的根因证据在那里面：
    当前实例的日志是重启后的新输出，崩溃现场已经被换掉了。

    `until` 是时间窗的**上界**，与 `GET /logs/aggregate` 同一个口径（ISO
    时间戳或 `5m` / `1h` 短格式）。kubelet 只认 `sinceSeconds`，所以上界由
    适配器按每行的时间戳裁 —— 解析不了、或上界早于 `since`，都是 400，而且
    发生在读任何容器之前。**没有时间戳的行不会被 `until` 丢掉**：我们不知道
    它的时间，就不能假装它晚于上界。

    权限不变（`pods.logs`）：崩溃前的日志同样是日志。
    """
    until_norm: Optional[str] = None
    if until and until.strip():
        # 在**任何**集群调用之前校验 —— 与聚合路同一条纪律。坏输入一旦进了
        # 读取路径，就会被记成「读不到日志」，把「你输入错了」说成集群事实。
        try:
            until_dt = until_to_datetime(until)
            if since and since.strip() and until_dt <= since_cutoff(since):
                raise ValueError("until 必须晚于 since")
            until_norm = normalize_until(until)
        except ValueError as e:
            raise HTTPException(
                status_code=400,
                detail=(
                    "until 无法解析，或时间窗的结束早于起点："
                    "示例 5m / 2h / 24h / 2026-01-01T00:00:00Z"
                ),
            ) from e

    try:
        items = await uc.read_history(
            ResourceRef(cluster=context or "", namespace=namespace, kind="Pod", name=name),
            container, tail_lines, since, previous, until=until_norm,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except NoPreviousInstanceError as e:
        # 404 而不是 400：请求的资源（这个容器）确实没有可读的那份日志，
        # 但和「Pod 被删了」要分开说 —— 前者只需要换一个动作（换个实例看，
        # 或者接受「它没崩过」），后者要去找 Pod 为什么不见了。
        #
        # `code` 让前端能本地化这句话：界面上要出现的是读者自己的语言，
        # 而不是后端写死的中文。
        raise HTTPException(
            status_code=404,
            detail={
                "code": "no_previous_instance",
                "message": "这个容器没有上一个实例的日志 —— 它从未重启过，"
                           "所以没有崩溃前的现场可看",
            },
        ) from e
    except ApiException as e:
        # ponytail: apiserver 的 404/400 是「Pod 或容器不在了」，不是
        # 服务器故障。之前这里只有 ValueError 一个出口，ApiException 直接
        # 变成 500 —— 前端显示的是 axios 的原始英文
        # "Request failed with status code 500"，读者既不知道是 Pod 没了
        # 还是 Culprit 坏了，也拿不到任何可以据此行动的信息。
        if e.status in (400, 404):
            raise HTTPException(
                status_code=404, detail="Pod 或容器不存在（可能已经被删除）",
            ) from e
        if e.status in (401, 403):
            raise HTTPException(
                status_code=403, detail="没有读取该 Pod 日志的权限",
            ) from e
        raise HTTPException(
            status_code=502, detail="读取容器日志失败，apiserver 没有正常响应",
        ) from e
    return LogHistoryOut(total=len(items), items=items)


@router.get(
    "/logs/history",
    response_model=HistorySearchOut,
)
async def search_history(
    namespace: str = Query(..., min_length=1, max_length=253),
    pod: Optional[str] = Query(default=None, max_length=253),
    container: Optional[str] = Query(default=None, max_length=253),
    since: Annotated[Optional[str], Query(
        description="ISO timestamp or short form like 5m / 1h / 7d",
    )] = None,
    until: Annotated[Optional[str], Query(
        description="ISO timestamp",
    )] = None,
    keyword: Optional[str] = Query(default=None, max_length=200),
    query: Optional[str] = Query(
        default=None, max_length=500,
        description='log query syntax: level:err container:app -healthz "phrase"',
    ),
    level: Optional[str] = Query(
        default=None, max_length=32,
        description="severity floor: err / warn / info / debug (same words as level: in the query)",
    ),
    regex: bool = Query(
        default=False,
        description="treat bare words and phrases in `query` as regular expressions (RE2)",
    ),
    case_sensitive: bool = Query(
        default=False,
        description="match bare words and phrases case-sensitively (default: insensitive)",
    ),
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0, le=500_000),
    sort: str = Query(
        default="asc",
        description="asc (oldest first, default) or desc (newest first)",
    ),
    uc: HistoryUseCases = Depends(history_uc),
) -> HistorySearchOut:
    """跨 Pod 的历史日志检索。

    **这是可选能力的可选面。** 没配置历史日志后端时，这个接口仍然
    存在、仍然返回 200，但 `available` 是 False 且带一句人话说明为什么 ——
    而不是 `total=0`。零条与「没查」是两件事。

    跨 Pod 检索是这里的核心：apiserver 只知道一个 Pod 的当前实例（加上
    `--previous` 的上一轮），而历史后端知道整个命名空间里所有 Pod 留下
    的所有行 —— 包括早就不在容器里的那些。每一行都带 `pod` 归属：搜到一行
    错误，读者必须知道是哪个副本打的。

    `pod` / `container` 是**精确等值**（不是前缀、不是正则）：读者要的是
    「这个副本」，猜错一个字符就是另一个副本的日志。

    `query` 与实时日志面板同一门查询语法；`offset` 用于分页；读者要的
    时间窗比上限宽时 `narrowed_from` 会带上原始起点，不静默收窄。

    `level` 是**级别下限**（`err` / `warn` / `info` / `debug`），与实时面板
    的级别芯片同一个词表 —— 读者点一下芯片，不必记得级别词怎么拼。
    它与 `query` 里的 `level:` 是**同一件事**（翻译走同一条路径），两者
    同时给出时是 AND。

    `sort=desc` 把最新的一行放在最前面 —— 值班时最想看的是「最近那段」，
    正序把它放在最后一页。默认 `asc`（与 apiserver 那条路同约定）。

    `total` 是**本页**行数，**不是总数**：后端（LogsQL）不给总数，我们也不
    编一个。「后面还有没有」看 `has_more`。

    权限不变（`pods.logs`）：历史日志同样是日志。
    """
    try:
        return await uc.search(
            namespace=namespace,
            pod=pod,
            container=container,
            since=since,
            until=until,
            keyword=keyword,
            query=query,
            level=level,
            regex=regex,
            case_sensitive=case_sensitive,
            limit=limit,
            offset=offset,
            sort=sort,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except NamespaceNotVisible as e:
        # 历史后端不经过 apiserver —— 这道闸是 Culprit 自己补的权限事实。
        # 403（不是 404）：读者需要知道这是「你没有这个权限」，而不是
        # 「这个命名空间没有日志」。
        raise HTTPException(status_code=403, detail=str(e)) from e


@router.get(
    "/logs/history/hits",
    response_model=HistoryHitsOut,
)
async def history_hits(
    namespace: str = Query(..., min_length=1, max_length=253),
    pod: Optional[str] = Query(default=None, max_length=253),
    container: Optional[str] = Query(default=None, max_length=253),
    since: Annotated[Optional[str], Query(
        description="ISO timestamp or short form like 5m / 1h / 7d",
    )] = None,
    until: Annotated[Optional[str], Query(
        description="ISO timestamp",
    )] = None,
    keyword: Optional[str] = Query(default=None, max_length=200),
    query: Optional[str] = Query(
        default=None, max_length=500,
        description='log query syntax: level:err container:app -healthz "phrase"',
    ),
    level: Optional[str] = Query(
        default=None, max_length=32,
        description="severity floor: err / warn / info / debug (same words as level: in the query)",
    ),
    regex: bool = Query(default=False),
    case_sensitive: bool = Query(default=False),
    buckets: int = Query(default=40, ge=1, le=80),
    uc: HistoryUseCases = Depends(history_uc),
) -> HistoryHitsOut:
    """整个范围的日志量分布 —— 「尖峰在哪一段」。

    ## 为什么它不能在一页上算

    历史检索一页最多 500 行，而范围可能是几百万行。在那一页上算直方图
    得到的是「这一页怎么分布」，读者问的却是「这个范围怎么分布」——
    真正的尖峰可能正好落在翻不到的那一页上。这个端点让后端把整个范围
    对齐到等宽时间桶里数（VictoriaLogs 的 `/select/logsql/hits`）。

    **条件与 `/logs/history` 完全同一套**（同一个 `namespace` / `pod` /
    `container` / 时间窗 / 查询语法 / 级别 / 正则 / 大小写开关，同一条
    权限闸）—— 否则图和列表说的就不是同一批行。

    `available=false` 与 `HistorySearchOut` 同一个意思：链路不通，不是
    「这段时间没有日志」。界面据此说「读不到」，不画一张空图。

    权限不变（`pods.logs`）：分布是日志的另一种读法。
    """
    try:
        return await uc.hits(
            namespace=namespace,
            pod=pod,
            container=container,
            since=since,
            until=until,
            keyword=keyword,
            query=query,
            level=level,
            regex=regex,
            case_sensitive=case_sensitive,
            buckets=buckets,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except NamespaceNotVisible as e:
        # 403（不是 404）：与 `/logs/history` 同一条 —— 读者要看到的是
        # 「你没有这个权限」，不是「这个命名空间没有日志」。
        raise HTTPException(status_code=403, detail=str(e)) from e


@router.get(
    "/pods/{namespace}/{name}/logs/stream",
)
async def stream(
    request: Request,
    namespace: str,
    name: str,
    context: Optional[str] = Query(default=None),
    container: Optional[str] = Query(default=None),
    tail_lines: int = Query(default=200, ge=10, le=5000),
    keepalive_seconds: int = Query(default=15, ge=5, le=60),
    # `Annotated`, not `= Query(default=None)`: a `Query` instance is truthy and
    # has no `.strip()`, so calling this function directly — which the SSE
    # termination tests do, to drive the producer without a client — left
    # `until` holding a `Query` object and `until.strip()` raised AttributeError.
    # Annotated keeps the declaration in the annotation and leaves the runtime
    # default a real `None`.
    since: Annotated[Optional[str], Query()] = None,
    until: Annotated[Optional[str], Query()] = None,
    uc: LogUseCases = Depends(log_uc),
    s: Session = Depends(current_session),
) -> EventSourceResponse:
    """SSE log stream — single executor hop + 1 encode per flush.

    Wire format: `{"event": "log", "data": "<json-array-of-entries>"}` —
    frontend splits arrays into lines.

    `tail_lines` is the cap on **one poll's** response (per container). It is
    deliberately **not** a "send me the last N lines" backfill — the panel's
    initial lines come from `GET /pods/{ns}/{name}/logs`, which honours the
    same number for real. A follow poll re-reads a rolling window, so asking
    it for `tail_lines` is asking for a bound on one response; the panel keeps
    at most that many lines anyway. It is passed through rather than ignored:
    a parameter the server accepts and drops is a lie about what the client
    asked for.
    """
    if not _acquire_slot(s.token):
        raise HTTPException(status_code=429, detail="并发日志流已达上限，请稍后再试")

    # 时间窗上界：与单 Pod 历史路径同一道校验 —— 坏 `until` 是 400，发生在
    # 开流之前；之后每一行按时间戳裁掉晚于上界的行（没有时间戳的行保留）。
    until_norm: Optional[str] = None
    if until and until.strip():
        try:
            until_dt = until_to_datetime(until)
            if since and since.strip() and until_dt <= since_cutoff(since):
                raise ValueError("until 必须晚于 since")
            until_norm = normalize_until(until)
        except ValueError as e:
            raise HTTPException(
                status_code=400,
                detail=(
                    "until 无法解析，或时间窗的结束早于起点："
                    "示例 5m / 2h / 24h / 2026-01-01T00:00:00Z"
                ),
            ) from e

    ref = ResourceRef(cluster=context or "", namespace=namespace, kind="Pod", name=name)
    stop_event = threading.Event()
    queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_MAX_BATCHES)
    loop = asyncio.get_event_loop()

    lease = _SlotLease(s.token)
    # Set by the producer when the cluster refused the log read (401/403).
    # The SSE response has already started, so the refusal cannot be an HTTP
    # status any more — it travels as a dedicated `denied` event instead of
    # being reported as a generic disconnect.
    stream_error: dict | None = None

    async def producer() -> None:
        nonlocal stream_error
        try:
            await asyncio.to_thread(
                _drain, loop, uc, ref, container, tail_lines, queue, stop_event,
                since, until_norm,
            )
        except ApiException as exc:
            if exc.status in (401, 403):
                log.warning(
                    "sse.stream.denied",
                    pod=f"{namespace}/{name}",
                    status=exc.status,
                )
                stream_error = {
                    "event": "denied",
                    "data": json.dumps(
                        {"code": "forbidden", "message": "集群拒绝了读取该 Pod 日志的请求"},
                        ensure_ascii=False,
                    ),
                }
            else:
                log.exception("sse.stream.producer_error", error=str(exc))
        except Exception as exc:  # noqa: BLE001
            log.exception("sse.stream.producer_error", error=str(exc))
        finally:
            await _signal_stream_end(queue)

    async def event_gen() -> AsyncIterator[dict]:
        task = asyncio.create_task(producer())
        last_ping = asyncio.get_event_loop().time()
        try:
            while True:
                # Short get timeout so the keepalive + disconnect check fires
                # even when the upstream is silent.
                try:
                    batch = await asyncio.wait_for(queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        log.info("sse.client.disconnected", pod=f"{namespace}/{name}")
                        break
                    now = asyncio.get_event_loop().time()
                    if now - last_ping >= keepalive_seconds:
                        yield {"event": "ping", "data": ""}
                        last_ping = now
                    continue

                if batch is None:  # stream ended
                    break

                yield {
                    "event": "log",
                    "data": json.dumps(batch, ensure_ascii=False),
                }
                # Burst drain to keep latency low under load.
                drained_end = False
                while not queue.empty():
                    try:
                        next_batch = queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                    if next_batch is None:
                        # The sentinel means "producer finished", exactly as it
                        # does above — so it has to end the OUTER loop too.
                        # Breaking only the inner one fell back to queue.get()
                        # on a queue nothing will ever fill again: the stream
                        # sat there emitting keepalive pings, holding its
                        # session slot and its executor thread, and never sent
                        # `end`. Reachable whenever the producer finishes while
                        # the consumer is still draining, i.e. any burst.
                        drained_end = True
                        break
                    yield {
                        "event": "log",
                        "data": json.dumps(next_batch, ensure_ascii=False),
                    }
                if drained_end:
                    break
            if stream_error is not None:
                yield stream_error
            yield {"event": "end", "data": "[DONE]"}
        finally:
            # Client gone / stream over: stop the blocking watch drain and
            # give the executor thread back. (The thread only lingers if it
            # is parked inside a watch read on a silent pod — it exits on the
            # next line or the watch socket timeout.)
            stop_event.set()
            task.cancel()
            lease.release()

    try:
        return EventSourceResponse(event_gen(), background=BackgroundTask(lease.release))
    except Exception:
        # The response never started, so the generator's finally will not run.
        lease.release()
        raise


def _drain(
    loop: asyncio.AbstractEventLoop,
    uc: LogUseCases,
    ref: ResourceRef,
    container: Optional[str],
    tail_lines: int,
    queue: asyncio.Queue,
    stop_event: threading.Event,
    since: Optional[str] = None,
    until: Optional[str] = None,
) -> None:
    """Sync helper: drive the blocking sync generator in a worker thread.

    Hand batches to the asyncio queue via call_soon_threadsafe /
    run_coroutine_threadsafe — asyncio.Queue is NOT thread-safe when shared
    across threads. Full queue suspends the put (backpressure), so memory
    stays bounded and no lines are silently dropped.
    """
    batch: list[dict] = []
    for entry in uc.stream(
        ref, container, tail_lines, stop_event=stop_event,
        since=since, until=until,
    ):
        if stop_event.is_set():
            return
        if entry is None:
            # Poll boundary: send what this poll produced instead of holding it
            # until BATCH_MAX or end-of-stream. The stream is long-lived now, so
            # there may never be an end-of-stream to flush against — a pod
            # logging a line a second would otherwise show pings and no lines.
            if batch:
                if not _put(loop, queue, batch, stop_event):
                    return
                batch = []
            continue
        batch.append({
            "timestamp": entry.timestamp, "content": entry.content,
            "container": entry.container, "severity": entry.severity,
        })
        if len(batch) >= BATCH_MAX:
            if not _put(loop, queue, batch, stop_event):
                return
            batch = []
    if batch and not stop_event.is_set():
        _put(loop, queue, batch, stop_event)


def _put(
    loop: asyncio.AbstractEventLoop,
    queue: asyncio.Queue,
    batch: list[dict],
    stop_event: threading.Event,
) -> bool:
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


async def _signal_stream_end(queue: asyncio.Queue) -> None:
    """Put the end sentinel without ever blocking forever.

    The producer task's `finally` runs after the task was cancelled once (the
    cancellation may have been consumed by the `asyncio.to_thread` await), so
    an unbounded `await queue.put(None)` on a full queue whose consumer is gone
    strands the producer task for the life of the process. Try immediately, wait
    a bounded moment for an active consumer to make room, then drop the oldest
    batch so a remaining consumer can still see the sentinel.
    """
    try:
        queue.put_nowait(None)
        return
    except asyncio.QueueFull:
        pass
    try:
        await asyncio.wait_for(queue.put(None), timeout=SENTINEL_PUT_TIMEOUT)
        return
    except (asyncio.TimeoutError, asyncio.CancelledError):
        pass
    try:
        queue.get_nowait()
    except asyncio.QueueEmpty:
        pass
    try:
        queue.put_nowait(None)
    except asyncio.QueueFull:
        pass
