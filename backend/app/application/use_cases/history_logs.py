"""历史检索用例 —— 跨 Pod 的全文检索。

与 `LogUseCases`（读当前实例 + `--previous`）是**两条**路，不是一条路
的两个模式：

- `LogUseCases` 走 apiserver，永远可用，只知道**一个 Pod**。
- `HistoryUseCases` 走**可选的**历史后端，配置了才有，跨 Pod、跨时间。

两条路都不做写入。历史后端那条路甚至不需要 kubeconfig。

## 「不可用」与「零条」的分野

这是本用例唯一需要小心的事：

- **零条**：后端说「查过了，没有匹配的」。这是关于集群的事实。
- **不可用**：后端连不上、超时、返回了看不懂的东西。这是关于**我们与
  后端之间那条链路**的事实。

把后者说成前者，读者会拿「没查到」当「不存在」—— 于是一个配错了的
历史后端，会让整个集群看起来「从来没有出过事」。
"""
from __future__ import annotations

from app.application.dto.logs import (
    HistoryBucketOut,
    HistoryHitsOut,
    HistorySearchOut,
    LogStreamParams,
)
from app.application.ports.historical_logs import (
    MAX_HISTORY_LINES,
    HistoricalLogPort,
    HistoryBackendUnavailable,
    HistoryHits,
    HistoryQuery,
)
from app.domain.services.log_classifier import get_classifier
from app.domain.services.log_parser import strip_app_prefix
from app.domain.services.log_query import (
    LogTerm,
    TermField,
    is_known_level,
    parse_log_query,
)
from app.domain.services.log_window import narrow_window, parse_history_timestamp

#: 带级别条件时向后端**超取**的倍数。
#:
#: 级别在 VictoriaLogs 侧是近似（多字段 OR + 正文级别词 + OTel 数值区间），
#: 不是 Culprit 分类器给的级别；精确判定只能在读回来之后做。超取是为了
#: 「筛完之后一页还能凑满 limit 行」，否则读者会看到一页只有三五行。
#: 单次请求的上限仍然是 `MAX_HISTORY_LINES`（适配器那边也会收一刀）。
_LEVEL_OVERFETCH = 4

#: 带级别条件时最多向后端往返几次（每次一块）。
#:
#: 精筛要的是「从 0 往后数」—— 没有这个上限，一个翻了很深（或筛掉的比留下的
#: 多得多）的请求会把后端扫到天荒地老。撞上限时**如实报**
#: `level_scan_capped` 并停止翻页，而不是留一个走不出去的「下一页」。
_LEVEL_SCAN_MAX_CHUNKS = 10


def _level_terms_of(query: str | None, level: str | None) -> tuple[LogTerm, ...]:
    """这条检索里的**级别条件**（`query` 里的 `level:`/`severity:` 与 `level` 参数）。

    `level` 参数与手写的 `level:err` 是同一条翻译路径（适配器那边也这么保证）
    —— 这里同样过 `parse_log_query(f"level:{level}")`，不另写一套。
    排除项（`-level:err`）也带上：它们同样要被精确地再判一次。
    """
    terms: list[LogTerm] = []
    if query:
        terms.extend(
            t for t in parse_log_query(query).terms if t.field is TermField.LEVEL
        )
    if level and level.strip():
        terms.extend(
            t for t in parse_log_query(f"level:{level.strip()}").terms
            if t.field is TermField.LEVEL
        )
    return tuple(terms)


def _level_satisfied(term: LogTerm, severity) -> bool:
    """一个级别条件在这一行上成立吗（排除项取反）。"""
    hit = term.is_at_least(severity)
    return (not hit) if term.exclude else hit


class NamespaceNotVisible(PermissionError):
    """调用方看不到这个命名空间 —— 历史检索**不是**权限的旁路。

    历史后端（VictoriaLogs / Loki）走的是普通 HTTP，不经过 apiserver，
    所以集群的 RBAC 对它**不生效**：一个只能读 `team-a` 的 Teleport 角色，
    能在这个端点上把 `team-b` 的日志全查出来。这是 Culprit 自己必须补的
    一道闸 —— 判据只有一条：**这份会话的 kubeconfig 看不看得见这个
    命名空间**。

    「算不出」同样落到这里：列不出命名空间（403、连不上、凭证过期）时不能
    当作「看得见」。拒绝读比漏读安全 —— 而且读者该被告知的是权限事实，
    不是后端故障。
    """

    def __init__(self, namespace: str, reason: str = "") -> None:
        self.namespace = namespace
        self.reason = reason
        detail = f"没有读取命名空间 {namespace} 的权限"
        if reason:
            detail += f"：{reason}"
        super().__init__(detail)


class HistoryUseCases:
    """历史日志检索。"""

    def __init__(
        self,
        backend: HistoricalLogPort | None = None,
        *,
        namespace_visible=None,
    ) -> None:
        self._backend = backend
        #: `async (namespace) -> bool` —— 这份会话的集群凭证看不看得见它。
        #: 注入而不是直接调 k8s：用例层不 import 基础设施（六边形边界）。
        #: 不注入 = 不设闸（纯单测与「没有历史后端的默认安装」走这条）。
        self._namespace_visible = namespace_visible
        self._classifier = get_classifier()

    @property
    def backend_name(self) -> str:
        return self._backend.name if self._backend is not None else ""

    async def _guard(
        self, namespace: str, since: str | None, until: str | None,
        level: str | None,
    ) -> None:
        """权限闸 + 输入校验 —— `search` 与 `hits` **共用这两道**。

        只收它真的会用的三个输入（时间窗与级别）：`pod` / `container` /
        `query` / `regex` 之类不在校验范围内 —— 认不出的值由适配器按
        LogsQL 自己的规矩处理（与 `search` 一直以来的行为一致）。挂一堆
        用不上的参数进来，下一个人会以为它校验了那些。

        为什么必须是共用而不是各写一份：这两条是「读之前必须先过」的东西
        （见各段的注释）。各写一份的结果是其中一条漏掉 —— 而漏掉的会是
        后来新增的那条路，也就是分页之外的分布统计那条。
        """
        # **权限闸在触碰后端之前。** 历史后端不经过 apiserver，集群 RBAC
        # 对它不生效 —— 不在这里拦，一个只能读 team-a 的会话就能把 team-b
        # 的日志全查出来。「算不出可见范围」= 拒绝（见 `NamespaceNotVisible`）。
        if self._namespace_visible is not None:
            try:
                visible = await self._namespace_visible(namespace)
            except NamespaceNotVisible:
                raise
            except Exception as e:  # noqa: BLE001 — 算不出就必须拒绝
                raise NamespaceNotVisible(
                    namespace, f"无法确认可见范围（{type(e).__name__}）",
                ) from e
            if not visible:
                raise NamespaceNotVisible(namespace)

        # 非法时间窗（认不出的 since / until、或 until 早于 since）是**输入
        # 错误**，不是「后端不可用」。以前它会一路传到 VictoriaLogs 拿回
        # 400，再被翻成「历史检索不可用」—— 读者按提示去修后端连接，而真正
        # 要改的是自己填的时间。单 Pod 与聚合两条路都在任何读取之前就 400。
        if since and since.strip():
            if parse_history_timestamp(since) is None:
                raise ValueError(
                    "since 无法解析，或用了一个不存在的窗口："
                    "示例 5m / 2h / 24h / 2026-01-01T00:00:00Z"
                )
        if until and until.strip():
            until_dt = parse_history_timestamp(until)
            if until_dt is None:
                raise ValueError(
                    "until 无法解析，或用了一个不存在的窗口："
                    "示例 5m / 2h / 24h / 2026-01-01T00:00:00Z"
                )
            if since and since.strip():
                since_dt = parse_history_timestamp(since)
                if since_dt is not None and until_dt <= since_dt:
                    raise ValueError("until 必须晚于 since —— 时间窗的结束早于起点")

        if level and level.strip():
            # 认不出的级别词是**输入错误**，不是「后端不可用」—— 与 since /
            # until 同一个理由：读者按提示去修后端连接，而真正要改的是自己
            # 填的级别。
            if not is_known_level(level.strip()):
                raise ValueError(
                    f"level 无法识别：{level!r} —— "
                    "可用 err / error / warn / warning / info / debug / trace / unknown"
                )

    async def hits(
        self,
        namespace: str,
        pod: str | None = None,
        container: str | None = None,
        since: str | None = None,
        until: str | None = None,
        keyword: str | None = None,
        query: str | None = None,
        level: str | None = None,
        regex: bool = False,
        case_sensitive: bool = False,
        buckets: int = 40,
    ) -> HistoryHitsOut:
        """整个范围的日志量分布 —— 不是一页的。

        ## 为什么它与 `search` 分成两个方法

        `search` 回答「有哪些行」，`hits` 回答「这段时间有多密」。两者的
        时间窗、查询条件、权限闸是**同一套**（都走 `_guard`），但分页对
        `hits` 没有意义：分布是整个范围的，翻页翻不出整张图。

        ## 不可用时怎么报

        与 `search` 逐字相同：`available=False` + 一句人话原因。界面据此
        显示「读不到」而不是一张空的直方图 —— 空图会被读成「这段时间没有
        日志」。
        """
        if self._backend is None:
            return HistoryHitsOut(
                backend="",
                available=False,
                unavailable_reason=(
                    "没有配置历史日志后端 —— 分布统计也走历史后端。"
                    "配置 history_log_backend 与 history_log_url 后可查。"
                ),
            )

        await self._guard(namespace, since, until, level)

        query_obj = HistoryQuery(
            namespace=namespace,
            pod=pod or None,
            container=container or None,
            since=since or None,
            until=until or None,
            keyword=keyword or None,
            query=query or None,
            level=(level or "").strip() or None,
            regex=bool(regex),
            case_sensitive=bool(case_sensitive),
        )
        try:
            hits: HistoryHits = await self._backend.hits(query_obj, buckets=buckets)
        except HistoryBackendUnavailable as exc:
            return HistoryHitsOut(
                backend=self._backend.name,
                available=False,
                unavailable_reason=str(exc),
            )

        narrowed_from = narrow_window(query_obj.since, query_obj.until)["narrowed_from"]
        return HistoryHitsOut(
            backend=self._backend.name,
            available=True,
            unavailable_reason="",
            narrowed_from=narrowed_from,
            step_ms=hits.step_ms,
            total=hits.total,
            window_floor=hits.window_floor,
            buckets=[
                HistoryBucketOut(
                    start=b.start, end=b.end, count=b.count, errors=b.errors,
                )
                for b in hits.buckets
            ],
        )

    async def search(
        self,
        namespace: str,
        pod: str | None = None,
        container: str | None = None,
        since: str | None = None,
        until: str | None = None,
        keyword: str | None = None,
        query: str | None = None,
        level: str | None = None,
        regex: bool = False,
        case_sensitive: bool = False,
        limit: int = 500,
        offset: int = 0,
        sort: str = "asc",
    ) -> HistorySearchOut:
        """检索历史日志。

        没有配置后端时，返回一个**说清楚为什么空**的结果，而不是一个
        看起来像「查过了，没有」的结果。

        关键词/容器/trace 条件是适配器翻成后端查询的一部分；**级别条件
        不完全是** —— 级别是 Culprit 的分类器算出来的，VictoriaLogs 侧
        只能做近似（多字段 OR + 正文级别词 + OTel 数值区间）。所以带
        级别条件时走「粗筛 → 超取 → 后端后置精筛 → 裁页」，并把「读了
        多少行、筛掉多少行」如实报回去（`level_read` / `level_dropped`）。

        不带级别条件时行为与以前**逐字相同**：`offset` 原样交给后端，
        不超取（见下面的分支）。

        `total` 是**本页**行数。总数我们不知道（LogsQL 不给），所以不编：
        「后面还有没有」看 `has_more`，那是适配器多要一行换来的事实。
        """
        if self._backend is None:
            return HistorySearchOut(
                backend="",
                available=False,
                unavailable_reason=(
                    "没有配置历史日志后端 —— 只能读当前实例的日志和上一个实例"
                    "（--previous）。配置 history_log_backend 与 history_log_url "
                    "后可以跨 Pod 检索历史。"
                ),
                total=0,
                items=[],
            )

        await self._guard(namespace, since, until, level)

        query_obj = HistoryQuery(
            namespace=namespace,
            pod=pod or None,
            container=container or None,
            since=since or None,
            until=until or None,
            keyword=keyword or None,
            query=query or None,
            # 空白 = 没有级别条件 —— 不是「一个空串的级别条件」。
            level=(level or "").strip() or None,
            regex=bool(regex),
            case_sensitive=bool(case_sensitive),
            limit=limit,
            offset=max(0, offset),
            sort=sort or "asc",
        )
        narrowed_from = narrow_window(
            query_obj.since, query_obj.until,
        )["narrowed_from"]

        # 这一页在**返回的行集**里跳过了多少行。
        #
        # 注意它与「交给后端的 offset」不是同一件事：带级别条件时后端那边
        # 从 0 读（精筛会改变行的位置，把 offset 直接交出去会让第二页重复
        # 或漏行），而这一页在**精筛后**的行集里确实跳过了 `offset` 行 ——
        # DTO 的 `offset` 说的是后者，报 0 是在说谎。
        page_offset = max(0, offset)

        # 级别条件的**精确**判定只能在读回来之后做：级别是 Culprit 的分类器
        # 算出来的，LogsQL 侧只能做近似。所以带级别条件时走「粗筛 → 超取 →
        # 后置精筛 → 裁页」，并把读了多少、筛掉多少如实报回去。
        level_terms = _level_terms_of(query, level)
        level_exact = bool(level_terms)

        def _unavailable(exc: Exception) -> HistorySearchOut:
            # 读不到就说读不到。**不是**零条。部分响应也走这里 —— 一部分
            # 结果不是「查过了，只有这些」。
            return HistorySearchOut(
                backend=self._backend.name,
                available=False,
                unavailable_reason=str(exc),
                total=0,
                offset=page_offset,
                items=[],
            )

        level_read = 0
        level_dropped = 0
        trace_match = ""
        exhausted = False
        capped = False

        if not level_exact:
            # 没有级别条件：什么都不用精筛，一页就是后端那一页。行为与
            # 以前逐字相同（`offset` 原样交给后端）。
            try:
                page = await self._backend.search(query_obj)
            except HistoryBackendUnavailable as exc:
                return _unavailable(exc)
            entries = list(page.entries)
            has_more = page.has_more
            trace_match = page.trace_match
        else:
            # 级别条件的**精确**判定只能在读回来之后做：级别是 Culprit 的
            # 分类器算出来的，LogsQL 侧只能做近似。
            #
            # ## 为什么要**分块**扫，而不是一次从 0 读满上限
            #
            # 精筛会改变每一行的位置，所以 `offset` 指的是「精筛后的第几
            # 行」，不能直接交给后端。于是这条路的做法一直是「从 0 读到够
            # 判页为止」—— 而那个「够」被 `MAX_HISTORY_LINES`（适配器的硬
            # 上限，一次最多要 5000 行）截住了。
            #
            # 截住的后果是一个**自相矛盾的回答**：读者要第 6000 行起的一页，
            # 我们只读了 5000 行 → 精筛后的集合里根本没有第 6000 行 → 这一
            # 页是空的；而 `page.has_more` 是 True（后端那边确实还有）→
            # `has_more=True` 配一页空行。界面据此显示「后面还有」，读者点
            # 「下一页」，同一件事再来一遍 —— 永远翻不到底，也永远回不到头。
            #
            # 分块扫把「够」变成**可以累积**的：一页凑不满就再往后要一块
            # （每块的窗口是紧接上一块之后的原始行），直到凑满或后端说没有
            # 了。往返次数有上限（`_LEVEL_SCAN_MAX_CHUNKS`），撞上限时如实报
            # `level_scan_capped` 并停止翻页 —— 不留下那个走不出去的循环。
            want = page_offset + limit
            kept: list = []
            raw_offset = 0
            chunks = 0
            while len(kept) < want:
                if chunks >= _LEVEL_SCAN_MAX_CHUNKS:
                    capped = True
                    break
                chunks += 1
                need = max(want - len(kept), 1)
                fetch_limit = min(need * _LEVEL_OVERFETCH, MAX_HISTORY_LINES)
                chunk_query = HistoryQuery(
                    namespace=query_obj.namespace,
                    pod=query_obj.pod,
                    container=query_obj.container,
                    since=query_obj.since,
                    until=query_obj.until,
                    keyword=query_obj.keyword,
                    query=query_obj.query,
                    level=query_obj.level,
                    regex=query_obj.regex,
                    case_sensitive=query_obj.case_sensitive,
                    limit=fetch_limit,
                    offset=raw_offset,
                    sort=query_obj.sort,
                )
                try:
                    chunk = await self._backend.search(chunk_query)
                except HistoryBackendUnavailable as exc:
                    return _unavailable(exc)
                trace_match = chunk.trace_match
                got = list(chunk.entries)
                level_read += len(got)
                for entry in got:
                    severity = self._classifier.classify(entry.content)
                    if all(_level_satisfied(t, severity) for t in level_terms):
                        kept.append(entry)
                    else:
                        level_dropped += 1
                # 没有更多了，或者这一块什么都没给（**防止原地打转**：后端
                # 说还有、却给不出行时，再问一次只会拿到同一个空）。
                if not chunk.has_more or not got:
                    exhausted = True
                    break
                raw_offset += len(got)

            sliced = kept[page_offset:page_offset + limit]
            entries = sliced
            # 撞了扫描上限就不说「后面还有」—— 我们翻不到那么深，说了只会
            # 让读者点进一个永远空的下一页。扫描上限本身由
            # `level_scan_capped` 报出去（界面据此说明停在哪）。
            has_more = (not capped) and (len(kept) > want or not exhausted)

        items = []
        for entry in entries:
            severity = self._classifier.classify(entry.content)
            items.append(
                LogStreamParams(
                    timestamp=entry.timestamp,
                    content=strip_app_prefix(entry.content),
                    container=entry.container,
                    severity=severity.value,
                    pod=entry.pod,
                )
            )
        return HistorySearchOut(
            backend=self._backend.name,
            available=True,
            unavailable_reason="",
            total=len(items),
            has_more=has_more,
            offset=page_offset,
            narrowed_from=narrowed_from,
            trace_match=trace_match,
            level_exact=level_exact,
            level_scan_capped=capped,
            level_read=level_read,
            level_dropped=level_dropped,
            items=items,
        )
