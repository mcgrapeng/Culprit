"""聚合日志的用例：一个工作负载的多个 Pod → 一条轴。

## 为什么要找一个工作负载而不是直接给 Pod 列表

前端从 Pod 详情页读日志时，它知道一个 Pod 名；但「为什么这个服务在报错」
的入口在工作负载页 —— 那里知道的是 Deployment 名。所以这个接口以
`(kind, name)` 为入口，自己解析出 Pod 集合：

    workload.selector_labels  ──匹配──►  Pod 的 labels

**不能用 Pod 的 owner 链**：Deployment 的 Pod 属主是 ReplicaSet（
`web-7d9f8c-abc`），不是 Deployment（`web`）。而 selector 是那次选择唯一
正确的判据 —— 它也是 apiserver 自己用的那个。

## 读不到的两档

- **工作负载本身读不到**（404 / 403）→ 让它往上抛，由 `k8s_call` 映射。
  这时候连「这个工作负载有哪些 Pod」都不知道，回一个空轴就是在编。
- **某些 Pod 的日志读不到** → 进 `unreadable_pods`，其它 Pod 的行照常给。

## 遮蔽

`gather_pods` 在每行进轴之前过 `log_redact.redact_lines`，蔽了几处写进
`redacted_count`。与 AI 证据、证据包同一条纪律：新增的日志出口不得绕开
那一份实现。

## 权限

沿用 `pods.logs` —— 聚合日志就是日志，不因为「跨了几个 Pod」而多一道门，
也不该少一道。

## 不做缓存

日志不该被缓存：读者打开这一页通常是因为刚刚发生了一件事，而他刷新
期待看到新的几行。缓存 TTL 在这里的收益（省一次 apiserver 读）与代价
（刚发生的崩溃看不到）不成比例。
"""
from __future__ import annotations

from app.application.dto.aggregate_logs import AggregatedLineOut, AggregatedLogsOut
from app.application.use_cases.logs import LogUseCases, apply_filter
from app.application.ports.outbound import K8sRepositoryPort
from app.domain.services.aggregate_logs import (
    MAX_CONCURRENT_PODS,
    MAX_LINES,
    MAX_PODS,
    gather_pods,
    pods_for,
)
from app.domain.services.log_redact import redact_lines
from app.domain.services.log_match import (
    LogQueryMatcher,
    MatchableLine,
    json_field_names,
)
from app.domain.services.since import (
    normalize_until,
    since_cutoff,
    since_to_seconds,
    until_to_datetime,
)
from app.domain.value_objects.enums import WORKLOAD_KINDS, LogSeverity
from app.domain.value_objects.primitives import LabelSelector, LogFilter, ResourceRef

from dataclasses import dataclass

#: 可聚合的 kind。清单在 domain 里，与 Workloads 页、AI 提示头共用同一份。
KINDS = WORKLOAD_KINDS

#: 每个 Pod 读多少行。与 `/pods/{ns}/{name}/logs` 同一个区间（10..5000），
#: 默认 500 —— 它是「一个 Pod 最多能贡献多少行」。
DEFAULT_TAIL = 500
MIN_TAIL = 10
MAX_TAIL = 5000


class AggregateLogUseCases:
    def __init__(self, scope: str, repo: K8sRepositoryPort, logs: LogUseCases):
        self._scope = scope
        self._repo = repo
        # 复用单 Pod 的读 —— 它已经做了容器展开（apiserver 要求多容器必须
        # 指定容器名，`read_logs` 自己展开它）、时间戳、严重度分类。重写
        # 那件事必然漏掉其中一条。
        self._logs = logs

    async def read_workload_logs(
        self, cluster: str | None, namespace: str, kind: str,
        name: str, tail_lines: int = DEFAULT_TAIL,
        container: str | None = None,
        since: str | None = None,
        until: str | None = None,
        level: str | None = None,
        query: str | None = None,
        previous: bool = False,
        regex: bool = False,
        case_sensitive: bool = False,
    ) -> AggregatedLogsOut:
        if kind not in KINDS:
            raise ValueError(f"unknown workload kind: {kind}")

        # 可选的服务端过滤：同样在**任何 Pod 读之前**校验/构造。否则坏 level
        # 会被 `gather_pods` 记成「全部 Pod 读不到」，把输入错误说成集群事实。
        severities: frozenset[str] = frozenset()
        if level and level.strip():
            try:
                severity = LogSeverity(level.strip().lower())
            except ValueError as e:
                allowed = " / ".join(s.value for s in LogSeverity)
                raise ValueError(
                    f"level 无法识别：{level!r}；可选值：{allowed}"
                ) from e
            severities = frozenset({severity.value})
        # `query` 是**查询语法**，不是字面子串 —— 与日志面板、历史检索同一门
        # 语言（`domain/services/log_query.py` 的模块文档就是这么定的）。
        #
        # **不再**把它当字面子串塞进 `LogFilter`（那是以前的做法）：
        # `level:err` 会被当成「找内容里写着 "level:err" 的行」→ 0 行 →
        # 读者以为「这个工作负载没有 ERROR」。那是**一句关于集群的假事实**，
        # 而它由一个看起来很正常的筛选框造成。
        #
        # 现在字面过滤由查询语法的那条路接管（裸词仍是子串，见
        # `LogQueryMatcher`），`level` 参数仍走 `severities` —— 两者都
        # 还在，只是**不再各筛一遍**。
        log_filter = LogFilter(severities=severities)

        # 解析在**任何 Pod 读之前**：坏语法要变成 400（输入错误），而不是
        # 变成「全部 Pod 读不到」（`gather_pods` 把每个 Pod 的异常都记成
        # 读不到，所以一路传到 adapter 才抛的错会被渲染成集群事实）。
        matcher: LogQueryMatcher | None = None
        keyword = query.strip() if query and query.strip() else ""
        if keyword:
            try:
                matcher = LogQueryMatcher.parse(
                    keyword, regex=regex, case_sensitive=case_sensitive)
            except ValueError as e:
                raise ValueError(f"query 无法解析：{e}") from e

        # 先校验 since，**在任何 Pod 读之前**。`gather_pods` 把每个 Pod 的异常
        # 都记成「读不到」，所以坏 since 如果一路传到 adapter 去抛，端点会
        # 回 200 + 0 行 + 全部 Pod 进 unreadable_pods —— 把「输入错了」说成
        # 「我们读不到日志」。
        # 空串与「没给」同义（同 adapter 的 `if since:`），不拿它当错误 ——
        # 两条路对 `?since=` 的答案得一致。
        if since and since.strip():
            try:
                since_to_seconds(since)
            except ValueError as e:
                raise ValueError(
                    "since 无法解析，或用了一个不存在的窗口："
                    "示例 5m / 2h / 24h / 2026-01-01T00:00:00Z"
                ) from e

        until_norm: str | None = None
        if until and until.strip():
            try:
                until_dt = until_to_datetime(until)
            except ValueError as e:
                raise ValueError(
                    "until 无法解析，或用了一个不存在的窗口："
                    "示例 5m / 2h / 24h / 2026-01-01T00:00:00Z"
                ) from e
            if since and since.strip() and until_dt <= since_cutoff(since):
                raise ValueError("until 必须晚于 since —— 时间窗的结束早于起点")
            until_norm = normalize_until(until)

        # 找到这个工作负载（拿它的 selector）。读不到就往上抛。
        workloads = await self._repo.list_workloads(cluster, namespace, kind)
        target = next(
            (w for w in workloads if w.name == name and w.namespace == namespace),
            None,
        )
        if target is None:
            raise LookupError(f"{kind} {namespace}/{name} not found")

        # selector 读不到（空 dict）→ 不能匹配任何 Pod，也不能说「它没有 Pod」。
        # 用一个显式的标志说出来：`selector_readable=False` 让前端区分
        # 「这个工作负载确实没选出 Pod」与「我们没读到它的 selector」。
        if not target.selector_labels:
            return AggregatedLogsOut(
                total=0, truncated=False,
                pods_total=0, pods_read=0,
                selector_readable=False,
                items=[],
            )

        # 把 selector 下推给 apiserver：只拉这个工作负载的 Pod，而不是先拉整个
        # 命名空间再在内存里筛（200 副本 × 每次刷新 = 一次几百行的列表）。
        # 本地 `pods_for` 仍按同一份 selector 复核：假仓库/不支持下推的后端
        # 仍会返回全部 Pod，且标签匹配口径只应有一份实现。
        pods = await self._repo.list_pods(
            cluster, namespace, LabelSelector(pairs=dict(target.selector_labels)),
            None, None,
        )
        mine = pods_for(target.selector_labels, pods)

        # `trace:` 条件需要**跨 Pod 上下文**：一行 JSON 里常有多个 UUID
        # （`httpRequestId` 每请求唯一、`applicationSessionId` 跨行共享），
        # 要知道哪一行属于同一条 trace 就得看到全部行。逐 Pod 筛时频次只在
        # 一个副本里数 —— 跨 Pod 的同一条 trace 会被判成不同的 trace。
        #
        # 所以这条条件改走 `gather_pods` 的 `cross_pod_filter`（收齐后、合并
        # 截断前），其余条件照旧逐 Pod 筛。
        trace_across_pods = matcher is not None and matcher.has_trace_term()
        # `key=value` 的字段判定要看**整批**行有哪些 JSON 字段名 —— 逐 Pod
        # 筛时看不到别的 Pod 的字段。所以有 JSON 条件时也收齐再筛（与 trace
        # 同一理由、同一条 `cross_pod_filter`）。
        #
        # 不传字段名集合的话 `_json_keys` 恒为 None：`a=b` 在纯文本行上按
        # 「字段读不出来」保留，而前端 `useLogFilters` 的 `jsonKeyIsField`
        # 判它不是字段名、回落成子串、不匹配就丢掉 —— 同一个查询两边行数不同。
        json_across_pods = matcher is not None and matcher.has_json_term()

        async def _read_one(pod):
            ref = ResourceRef(
                cluster=cluster or "", namespace=pod.namespace,
                kind="Pod", name=pod.name,
            )
            entries = await self._logs.read_history(
                ref, container, tail_lines, since=since, until=until_norm,
                previous=previous,
            )
            if log_filter.is_active():
                entries = [e for e in entries if apply_filter(e, log_filter)]
            if matcher is not None and not trace_across_pods and not json_across_pods:
                # 查询语法的筛选在**每个 Pod 读完之后、合并之前**做。
                #
                # **为什么不能放到合并之后**：`gather_pods` 在合并的最后一步
                # 把轴截到 `MAX_LINES`（保留最新的 N 行）。先合并再筛，那
                # 截断就已经发生了 —— 一段两小时前的 ERROR（明明在被读到的
                # 行里）会被悄悄丢掉，读者看到「按这个条件没有」。
                #
                # **归属在这里已经齐了**：`pod.name` 是这一批行的归属，
                # `entry.container` 是容器 —— `pod:` / `container:` 条件要
                # 看的正是这两个，而它们在这一步就都知道（合并那一步只是
                # 把它们从 Pod 身上搬到行身上）。
                entries = [
                    e for e in entries
                    if matcher.matches(MatchableLine(
                        content=e.content, container=e.container,
                        pod=pod.name, severity=e.severity,
                        timestamp=e.timestamp,
                    ))
                ]
            return entries

        def _cross_pod_lines(lines):
            """把离开逐 Pod 时机的条件应用到整批行（trace / JSON 字段名）。"""
            if not trace_across_pods and not json_across_pods:
                return lines
            m = matcher
            if trace_across_pods:
                m = m.with_trace_ids_from([l.content for l in lines])
            if json_across_pods:
                m = m.with_json_keys(json_field_names([l.content for l in lines]))
            return [
                l for l in lines
                if m.matches(MatchableLine(
                    content=l.content, container=l.container, pod=l.pod,
                    severity=l.severity, timestamp=l.timestamp,
                ))
            ]

        result = await gather_pods(
            mine, read_one=_read_one,
            max_pods=MAX_PODS, concurrency=MAX_CONCURRENT_PODS,
            max_lines=MAX_LINES,
            cross_pod_filter=_cross_pod_lines,
        )

        return AggregatedLogsOut(
            # `total` 是**符合条件且读到的行数** —— 不是「轴上一共多少行」。
            #
            # 以前没有服务端筛选，前端在整条轴上筛，所以 `total` 是轴的条数。
            # 有了服务端筛选之后还报轴的条数，读者会看到「命中 3 / 共 5000 行」
            # —— 而那 5000 行里 4997 行**根本没被筛过**（它们不符合条件）。
            # 分母必须跟着筛走：它该说的是「符合你条件的、我们读到的行」。
            #
            # 「读到了多少」由 `truncated` 与 Pod 计数那几项交代。
            total=result.total,
            truncated=result.truncated,
            redacted_count=result.redacted_count,
            pods_total=result.pods_total,
            pods_read=result.pods_read,
            unreadable_pods=list(result.unreadable_pods),
            skipped_pods=list(result.skipped_pods),
            no_previous_instance_pods=list(result.no_previous_instance_pods),
            items=[AggregatedLineOut.model_validate(l) for l in result.lines],
        )

    # ── 实时跟读（`GET /logs/aggregate/stream`）────────────────────────
    #
    # 与快照共用**同一套**目标解析与参数校验：只换「读完再返回」为「持续跟」。
    # 三件事必须与快照一致，否则同一条轴的两个视图会互相矛盾：
    #   1. Pod 集合（selector 口径）；2. 过滤（level / query / container）；
    #   3. 遮蔽（`redact_lines`，按 Pod 分组）。

    async def plan_stream(
        self, cluster: str | None, namespace: str, kind: str, name: str,
        *, container: str | None = None, since: str | None = None,
        until: str | None = None, level: str | None = None,
        query: str | None = None,
        regex: bool = False, case_sensitive: bool = False,
    ) -> "AggregateStreamPlan":
        """解析跟读的目标与过滤条件（在**任何 Pod 读取之前**）。

        校验顺序与 `read_workload_logs` 逐字相同 —— 坏输入是 `ValueError`
        （端点回 400），不存在的工作负载是 `LookupError`（404）。
        """
        if kind not in KINDS:
            raise ValueError(f"unknown workload kind: {kind}")

        severities: frozenset[str] = frozenset()
        if level and level.strip():
            try:
                severity = LogSeverity(level.strip().lower())
            except ValueError as e:
                allowed = " / ".join(s.value for s in LogSeverity)
                raise ValueError(f"level 无法识别：{level!r}；可选值：{allowed}") from e
            severities = frozenset({severity.value})

        matcher: LogQueryMatcher | None = None
        keyword = query.strip() if query and query.strip() else ""
        if keyword:
            try:
                matcher = LogQueryMatcher.parse(
                    keyword, regex=regex, case_sensitive=case_sensitive)
            except ValueError as e:
                raise ValueError(f"query 无法解析：{e}") from e

        until_norm: str | None = None
        if since and since.strip():
            try:
                since_to_seconds(since)
            except ValueError as e:
                raise ValueError(
                    "since 无法解析，或用了一个不存在的窗口："
                    "示例 5m / 2h / 24h / 2026-01-01T00:00:00Z"
                ) from e
        if until and until.strip():
            try:
                until_dt = until_to_datetime(until)
            except ValueError as e:
                raise ValueError(
                    "until 无法解析，或用了一个不存在的窗口："
                    "示例 5m / 2h / 24h / 2026-01-01T00:00:00Z"
                ) from e
            if since and since.strip() and until_dt <= since_cutoff(since):
                raise ValueError("until 必须晚于 since —— 时间窗的结束早于起点")
            until_norm = normalize_until(until)

        workloads = await self._repo.list_workloads(cluster, namespace, kind)
        target = next(
            (w for w in workloads if w.name == name and w.namespace == namespace),
            None,
        )
        if target is None:
            raise LookupError(f"{kind} {namespace}/{name} not found")

        if not target.selector_labels:
            return AggregateStreamPlan(
                cluster=cluster or "", namespace=namespace, kind=kind,
                pods=(), pods_total=0, selector_readable=False,
                container=container, since=since, until=until_norm,
                log_filter=LogFilter(severities=severities), matcher=matcher,
            )

        pods = await self._repo.list_pods(
            cluster, namespace, LabelSelector(pairs=dict(target.selector_labels)),
            None, None,
        )
        mine = pods_for(target.selector_labels, pods)
        if len(mine) > MAX_PODS:
            skipped = tuple(p.name for p in mine[MAX_PODS:])
            mine = mine[:MAX_PODS]
        else:
            skipped = ()
        return AggregateStreamPlan(
            cluster=cluster or "", namespace=namespace, kind=kind,
            pods=tuple(mine), pods_total=len(pods_for(target.selector_labels, pods)),
            selector_readable=True,
            container=container, since=since, until=until_norm,
            log_filter=LogFilter(severities=severities), matcher=matcher,
            skipped_pods=skipped,
        )

    def stream_pod(
        self, plan: "AggregateStreamPlan", pod, stop_event,
        *, previous: bool = False,
    ):
        """跟读一个 Pod 的日志，逐条产出**已归属、已过滤、已遮蔽**的 dict。

        阻塞生成器（调用方放进线程）。每条的形状与 `AggregatedLineOut` 一致。
        """
        ref = ResourceRef(
            cluster=plan.cluster, namespace=pod.namespace,
            kind="Pod", name=pod.name,
        )
        # 与快照同一条纪律：每 Pod 的遮蔽在一份连续文本上做（私钥块跨行）。
        # 流是一次一行来的，所以用一个**滚动窗口**：多行待蔽，够一个私钥块
        # 的量就一起过 `redact_lines`。窗口大小 32 行 —— 私钥块通常是几十行。
        window: list[dict] = []
        for entry in self._logs.stream(
            ref, plan.container, DEFAULT_TAIL, stop_event=stop_event,
            since=plan.since, until=plan.until,
        ):
            if entry is None:
                # 这一轮 poll 结束：把手里剩下的行蔽掉推出去。
                for out in self._redact_window(window):
                    yield out
                window = []
                continue
            if plan.log_filter.is_active():
                # `LogFilter.severities` 是集合语义，而这里要的是同一条
                # 阈值规则 —— 复用快照那份 `apply_filter`。
                from app.application.use_cases.logs import apply_filter

                if not apply_filter(entry, plan.log_filter):
                    continue
            if plan.matcher is not None:
                if not plan.matcher.matches(MatchableLine(
                    content=entry.content, container=entry.container,
                    pod=pod.name, severity=entry.severity,
                    timestamp=entry.timestamp,
                )):
                    continue
            window.append({
                "timestamp": entry.timestamp, "content": entry.content,
                "pod": pod.name, "container": entry.container,
                "severity": entry.severity,
            })
            if len(window) >= _REDACT_WINDOW:
                for out in self._redact_window(window):
                    yield out
                window = []
        for out in self._redact_window(window):
            yield out

    @staticmethod
    def _redact_window(window: list[dict]):
        """把一批行的 content 过一次遮蔽，按行还原。

        行数不变（`redact_lines` 的契约），所以逐条对得回去。
        """
        if not window:
            return
        masked, _count = redact_lines([w["content"] for w in window])
        for w, text in zip(window, masked):
            yield {**w, "content": text}



#: 跟读时一次过遮蔽的行数窗口。私钥块跨行，逐行蔽会漏掉 BEGIN 之后的那些；
#: 窗口要够大，让「一个块」落在同一批里。32 行覆盖常见 PEM 块。
_REDACT_WINDOW = 32


@dataclass(frozen=True, slots=True)
class AggregateStreamPlan:
    """一次跟读的目标与条件（在开流之前就定下来）。"""

    cluster: str
    namespace: str
    kind: str
    #: 真要去跟的 Pod（≤ MAX_PODS）。
    pods: tuple
    #: selector 匹配到的**全部** Pod 数（含被跳过的）。
    pods_total: int
    selector_readable: bool
    container: str | None
    since: str | None
    #: 归一化后的上界（`until` 的 ISO 形式；None = 读到最新）。
    until: str | None
    log_filter: LogFilter
    matcher: LogQueryMatcher | None
    #: 超过 MAX_PODS 被跳过的 Pod 名（**没读**，不是读不到）。
    skipped_pods: tuple = ()
    #: 开流时就已知读不到的（读 Pod 列表时失败的？目前为空 —— 读不到
    #: 整个列表是 403，不是「这些 Pod 读不到」）。
    unreadable_pods: tuple = ()
