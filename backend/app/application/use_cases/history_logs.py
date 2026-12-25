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
from app.domain.services.log_window import narrow_window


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
        limit: int = 500,
        offset: int = 0,
    ) -> HistorySearchOut:
        """检索历史日志。

        没有配置后端时，返回一个**说清楚为什么空**的结果，而不是一个
        看起来像「查过了，没有」的结果。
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

        query_obj = HistoryQuery(
            namespace=namespace,
            pod=pod or None,
            container=container or None,
            since=since or None,
            until=until or None,
            keyword=keyword or None,
            query=query or None,
            limit=limit,
            offset=max(0, offset),
        )
        narrowed_from = narrow_window(
            query_obj.since, query_obj.until,
        )["narrowed_from"]
        try:
            entries = await self._backend.search(query_obj)
        except HistoryBackendUnavailable as exc:
            # 读不到就说读不到。**不是**零条。
            return HistorySearchOut(
                backend=self._backend.name,
                available=False,
                unavailable_reason=str(exc),
                total=0,
                offset=query_obj.offset,
                items=[],
            )

        items = []
        for entry in entries:
            severity = self._classifier.classify(entry.content)
            items.append(
                LogStreamParams(
                    timestamp=entry.timestamp,
                    content=strip_app_prefix(entry.content),
                    container=entry.container,
                    severity=severity.value,
                )
            )
        return HistorySearchOut(
            backend=self._backend.name,
            available=True,
            unavailable_reason="",
            total=len(items),
            offset=query_obj.offset,
            narrowed_from=narrowed_from,
            items=items,
        )
