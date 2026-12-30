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

from app.application.dto.logs import HistorySearchOut, LogStreamParams
from app.application.ports.historical_logs import (
    HistoricalLogPort,
    HistoryBackendUnavailable,
    HistoryQuery,
)
from app.domain.services.log_classifier import get_classifier
from app.domain.services.log_parser import strip_app_prefix
from app.domain.services.log_query import is_known_level
from app.domain.services.log_window import narrow_window, parse_history_timestamp


class HistoryUseCases:
    """历史日志检索。"""

    def __init__(self, backend: HistoricalLogPort | None = None) -> None:
        self._backend = backend
        self._classifier = get_classifier()

    @property
    def backend_name(self) -> str:
        return self._backend.name if self._backend is not None else ""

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

        `sort` 交给适配器（它才懂后端怎么排）；这里**不**在拿到行之后再按
        级别/关键词二次过滤 —— 后端只给了 `limit` 行，再筛一遍只会把一页筛
        薄，读者会以为「这个范围里只有这些」。级别与关键词条件是适配器翻成
        后端查询的一部分。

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
                    "可用 err / error / warn / warning / info / debug / trace"
                )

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
        try:
            page = await self._backend.search(query_obj)
        except HistoryBackendUnavailable as exc:
            # 读不到就说读不到。**不是**零条。部分响应也走这里 —— 一部分
            # 结果不是「查过了，只有这些」。
            return HistorySearchOut(
                backend=self._backend.name,
                available=False,
                unavailable_reason=str(exc),
                total=0,
                offset=query_obj.offset,
                items=[],
            )

        items = []
        for entry in page.entries:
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
            has_more=page.has_more,
            offset=query_obj.offset,
            narrowed_from=narrowed_from,
            trace_match=page.trace_match,
            items=items,
        )
