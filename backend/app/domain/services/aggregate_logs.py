"""聚合日志 —— 一个工作负载的多个 Pod 合成一条时间轴。

## 为什么多余这一个东西

`/pods/{ns}/{name}/logs` 已经能读**一个** Pod 的**全部**容器（apiserver
的多容器支持，一行带 container）。但现场的「为什么这个服务在报错」通常
不落在一个 Pod 上：一个有 4 个副本的 Deployment，被重启的那个 Pod 的日志
里只有它自己那一小段，而真正的原因在**另一个**副本的日志里（同一个
Connection refused 在三个副本上轮流出现）。

所以这一层把「一个工作负载的日志」做成一条轴：每行都带 pod 归属。

## 两件不能偷懒的事

1. **归属要能看出是谁的**。每行必须带 `pod` 与 `container`。不做这件事的
   版本会把五个 Pod 的行拼成一堆没有主人的句子 —— 读者无法判断「是哪个
   副本在报错」，而那正是打开聚合日志要回答的事。
2. **每 Pod 的 tail 是独立的**。`tail_lines` 按 Pod 裁还是按轴裁，结果
   完全不同：按轴裁一刀的话，一个安静的 Pod 会被一个话多的 Pod 挤出时间
   窗，切到它时一行都看不到 —— 而它其实有日志。与 `kubectl logs
   --all-containers --tail=N` 一个口径。

## 「读不到」不能变成「没有日志」

聚合会读 N 个 Pod 的日志，其中一些可能读不到（权限、Pod 已被删、容器
还没起来）。那一部分必须进 `unreadable_pods` —— 否则读者看到一条只有
两个副本的轴，会以为整个工作负载只在这两个副本上说话。

一个 Pod 读不到不影响其它 Pod 的行：轴的用处是「尽可能看到全部」。

## 脱敏必须在这一层做

聚合是一条新增的日志出口，而「把疑似凭据送出去」的规则只有一份
（`log_redact.py`）。这里不遮蔽就是绕开它 —— 读者的屏幕上会直接出现
明文口令，而单 Pod 那条路有 AI 分析会把行发给模型（那一层另蔽）。

所以每行在进轴之前过 `redact_lines`（按 Pod 分组蔽，私钥块是跨行的 ——
必须在一份连续的文本上蔽，逐行蔽会漏掉 BEGIN 之后的第一行）。行数不变
（这是同一份日志，不是少了几行），蔽了几处写进 `redacted_count`。

**与 `prepare_evidence` 的那次遮蔽是同一函数**：一份实现，两处使用。

## 并发

多个 Pod 并行读（`asyncio.gather`），但有一个上限（`MAX_CONCURRENT_PODS`）。
一个 200 副本的 Deployment 不是一次读 200 路日志的理由 —— 那会同时占用
apiserver 的 200 个长连接，而其它人正在等同一个 apiserver。超过上限的
部分排队（`asyncio.Semaphore`）。上限与 `MAX_STREAMS_PER_SESSION` 无关：
那是长连接（SSE）的；这是一次性的读。
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from app.domain.services.log_redact import redact_lines
from app.domain.services.no_previous_instance import NoPreviousInstanceError

#: 同时读多少个 Pod 的日志。超过就排队。
MAX_CONCURRENT_PODS = 8
#: 一次聚合最多读多少个 Pod。超过就把多出来的进 `skipped_pods`。
#:
#: 200 个 Pod 的日志是一条逐行合并的轴 —— 上限不是性能考虑，而是「这条轴
#: 还有没有可读性」。真要多看，用过滤。截到多少说清楚。
MAX_PODS = 40
#: 这条轴本身的长度上限（截断前的 total 会给出来）。
MAX_LINES = 5000
#: 每个 Pod 的读取超时（秒）。一个卡住的 Pod 不能让整条轴等到 SDK
#: 自己的超时（15s）甚至更久 —— 超时的 Pod 按「读不到」进
#: `unreadable_pods`，其它 Pod 的行照常上轴。
DEFAULT_POD_TIMEOUT = 10.0


@dataclass(frozen=True, slots=True)
class AggregatedLine:
    """一条带归属的日志行。`pod` 是它来自哪个 Pod —— 这是聚合的全部意义。"""

    timestamp: str
    content: str
    pod: str
    container: str
    severity: str = "unknown"


@dataclass(frozen=True, slots=True)
class AggregatedLogs:
    """一条聚合日志轴。

    `pods_total` / `pods_read` / `unreadable_pods` / `skipped_pods` 四个
    数字一起说清「我们看了几个 Pod 的日志」：

    - `pods_total`：这个工作负载一共有多少个 Pod（selector 匹配到的）；
    - `pods_read`：真读到日志的有多少个；
    - `unreadable_pods`：读失败的那些，名字给出来（读不到 ≠ 没有日志）；
    - `skipped_pods`：超过 `MAX_PODS` 被跳过的那些 —— 它们是**没读**，
      不是「读不到」也不是「读了没日志」。
    """

    lines: tuple[AggregatedLine, ...] = ()
    total: int = 0
    pods_total: int = 0
    pods_read: int = 0
    unreadable_pods: tuple[str, ...] = ()
    #: **没有上一轮**的 Pod（`previous=True` 时容器从未重启过）。
    #:
    #: 与 `unreadable_pods` 是两件事：那些是**读失败**（权限 / 超时 / 网络），
    #: 这些是**读到了**，答案是「它从未重启过，没有上一轮可读」—— 一个关于
    #: 这个 Pod 的事实，而且通常是好消息。
    #:
    #: 此前它落进 `unreadable_pods`，prompt 于是告诉模型「这些 Pod 的日志读
    #: 不到」，模型据此答「日志读取失败」，读者去查一个不存在的权限问题。
    no_previous_instance_pods: tuple[str, ...] = ()
    skipped_pods: tuple[str, ...] = ()
    #: 服务端遮蔽了几处疑似凭据。与 AI 证据那条路的 `redacted_count`
    #: 同一个数：读者要能核对「蔽了几处」，而不是被告知「已蔽」。
    redacted_count: int = 0

    @property
    def truncated(self) -> bool:
        return len(self.lines) < self.total


def matches_selector(selector: dict[str, str], labels: dict[str, str]) -> bool:
    """这个 Pod 是不是被这个 selector 选中。

    与 `checks/helpers.py::selector_matches` 同一个语义，但不复用它 —— 那个
    的文档说「空 selector 返回 True」，而在这里**空 selector 必须返回
    False**：一个读不到 selector 的工作负载不能因此「选中全部 Pod」，
    那会把整个命名空间的日志都说成是它的（关于归属的假话）。
    """
    if not selector:
        return False
    return all(labels.get(k) == v for k, v in selector.items())


def pods_for(workload_selector: dict[str, str], pods) -> list:
    """这个工作负载的 Pod 们，按名字排序。

    排序不是为了「好看的顺序」：聚合的结果要可重复，两次请求给出同一份
    轴。名字排序在同一个 Deployment 的 Pod 上也是稳定的人工可读的顺序
    （后缀 hash 不同，但前缀一样）。
    """
    if not workload_selector:
        return []
    out = [p for p in pods if matches_selector(workload_selector, p.labels)]
    out.sort(key=lambda p: p.name)
    return out


def merge(lines, *, limit: int = MAX_LINES) -> AggregatedLogs:
    """把来自多个 Pod 的行合成一条按时间排序的轴。

    `lines` 是 `AggregatedLine` 的可迭代。`total` 记**截断前**的条数。

    截断保留**最新**的 `limit` 行（升序轴的尾部），返回时仍按时间升序。
    为什么是尾部：读者打开这一页是因为刚刚发生了一件事，他要看的是最近
    那几行。`tail_lines` 是按 Pod 裁的（见模块文档第 2 条），所以按轴这一
    刀必须裁在旧的一端 —— 保留头部等于把刚发生的行丢掉、把一个话多的 Pod
    的旧日志当成整条轴的最新内容，而页面写着「只显示最近 N 行」。

    同时间戳用 `(timestamp, pod, container)` 定序，先定序再裁，所以保留
    哪几行与 `lines` 的输入顺序无关。
    """
    ordered = sorted(lines, key=lambda l: (l.timestamp, l.pod, l.container))
    total = len(ordered)
    if limit and limit > 0 and len(ordered) > limit:
        ordered = ordered[-limit:]
    return AggregatedLogs(lines=tuple(ordered), total=total)


async def gather_pods(
    pods,
    *,
    read_one,
    max_pods: int = MAX_PODS,
    concurrency: int = MAX_CONCURRENT_PODS,
    max_lines: int = MAX_LINES,
    per_pod_timeout: float | None = DEFAULT_POD_TIMEOUT,
    cross_pod_filter=None,
) -> AggregatedLogs:
    """并发读多个 Pod 的日志，合成一条轴。

    `read_one(pod) -> list[LogEntry]` 由调用方给（它知道怎么构造 ref）。
    一个 Pod 读失败（抛异常）**不让整批失败** —— 它进 `unreadable_pods`，
    其它 Pod 的行仍然在轴上。读超时同理：超过 `per_pod_timeout` 秒的 Pod
    进 `unreadable_pods`，而不是把整批拖到 SDK 超时。

    并发用 `asyncio.Semaphore` 而不是一次 gather 起 N 个 task：一个 200 副本
    的 Deployment 会同时占 200 个 apiserver 连接（见模块文档）。

    `cross_pod_filter(lines) -> lines` **在合并与截断之前**对全部行跑一次 ——
    给需要**跨 Pod 上下文**的筛选用的（trace id 就是：`httpRequestId` 每请求
    唯一、`applicationSessionId` 跨行共享，要知道哪一行属于同一条 trace 就得
    看到全部行）。

    不能把那种筛选下放到 `read_one`（逐 Pod）：那时只看得到一个 Pod 的行，
    频次是错的、跨 Pod 的同一 trace 会被判成不同的 trace。
    """
    targets = list(pods)
    pods_total = len(targets)
    if max_pods and max_pods > 0 and len(targets) > max_pods:
        skipped = tuple(p.name for p in targets[max_pods:])
        targets = targets[:max_pods]
    else:
        skipped = ()

    sem = asyncio.Semaphore(max(1, concurrency))

    async def _one(pod):
        async with sem:
            try:
                if per_pod_timeout and per_pod_timeout > 0:
                    entries = await asyncio.wait_for(
                        read_one(pod), timeout=per_pod_timeout,
                    )
                else:
                    entries = await read_one(pod)
            except NoPreviousInstanceError:
                # **没有上一轮** —— 读成功了，答案是「它从未重启过」。
                # 不能混进 `unreadable_pods`：那会让 prompt 说「日志读不到」，
                # 读者去查一个不存在的权限/网络问题。
                return pod.name, [], 0, True
            except Exception:
                # 读失败/超时是事实 —— 但不该让整批失败。
                return pod.name, None, 0, False
            # 遮蔽在一份连续的文本上做（按 Pod 分组）：私钥块是跨行的，
            # 逐行蔽会漏掉 BEGIN 之后那些行。脱敏是纯 CPU 工作，放到
            # 线程里，别把事件循环钉住（其它 Pod/请求/SSE 还在等）。
            masked, count = await asyncio.to_thread(
                redact_lines, [e.content for e in entries],
            )
            out = [
                AggregatedLine(
                    timestamp=e.timestamp, content=content,
                    pod=pod.name, container=e.container, severity=e.severity,
                )
                for e, content in zip(entries, masked)
            ]
            return pod.name, out, count, False

    results = await asyncio.gather(*(_one(p) for p in targets))

    all_lines: list[AggregatedLine] = []
    unreadable: list[str] = []
    no_previous: list[str] = []
    pods_read = 0
    redacted_total = 0
    for name, entries, count, lacks_previous in results:
        if entries is None:
            unreadable.append(name)
            continue
        pods_read += 1
        redacted_total += count
        all_lines.extend(entries)
        if lacks_previous:
            no_previous.append(name)

    if cross_pod_filter is not None:
        # **先筛后截**：合并的最后一步会把轴截到 `max_lines`（保留最新）。
        # 先截再筛，一段更早的命中行会被悄悄丢掉 —— 读者看到「按这个条件
        # 没有」，而它明明在扫描范围里。
        all_lines = list(cross_pod_filter(all_lines))

    merged = merge(all_lines, limit=max_lines)
    return AggregatedLogs(
        lines=merged.lines,
        total=merged.total,
        pods_total=pods_total,
        pods_read=pods_read,
        unreadable_pods=tuple(unreadable),
        no_previous_instance_pods=tuple(no_previous),
        skipped_pods=skipped,
        redacted_count=redacted_total,
    )
