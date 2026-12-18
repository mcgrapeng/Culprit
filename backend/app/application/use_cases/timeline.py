"""时间线的用例：把三个带时间戳的来源合成一条轴。

## 三个来源，两种失败

- **event**（`list_events`）与 **workload**（`list_workloads("ReplicaSet")`）
  与 **pod**（`list_pods`）：三个都可以独立失败。
- 失败的来源**不抛**，记进 `unreadable` —— 因为这条轴的用处是「哪些事
  按什么顺序发生」，少一个来源仍然有答案，而整页 502 什么也答不了。
- 但**不能假装它没有**：`unreadable` 是读者能看见的字段（前端会显示一行
  「事件读不到：没有权限」）。

## 缓存

整条时间线的缓存（不是每个来源各缓一次）：`cluster + namespace` 一档，
复用 events 的 TTL（10s）—— 它比 nodes 的 30s 短，因为事件是这三类里变
得最快的，也让「刚发生了什么」在刷新后看得见。
"""
from __future__ import annotations

from app.application.dto.timeline import TimelineFactOut, TimelineOut
from app.application.ports.outbound import K8sRepositoryPort
from app.domain.services.timeline import (
    SOURCE_EVENTS,
    SOURCE_PODS,
    SOURCE_WORKLOADS,
    Timeline,
    collect,
)
from app.domain.value_objects.primitives import LabelSelector
from app.infrastructure.cache.ttl_cache import ScopedCaches
from app.infrastructure.config.settings import get_settings

MAX_SLOTS = 32
_caches: ScopedCaches[TimelineOut] = ScopedCaches(max_slots=MAX_SLOTS)

#: 读事件时不限条数（0 = 全部）。
#:
#: 曾经这里写 200，理由是与 `/events` 接口的默认同挡。那个理由错在：时间
#: 线自己还要按 `limit` 截一次，于是真正的「截断前总数」被砍了两刀——
#: 真实集群上 374 条事件变成了 `total: 215`，而 `truncated` 说的是「还有
#: 更多」。adapter 内部本来就会拿全部再本地排序截断（那个 `limit` 是页大小，
#: 不是「最近 N 条」），所以直接传 0，让 `total` 诚实。
EVENT_LIMIT = 0
#: 轴的长度上限（超过就截，`truncated` 会说出来）。
DEFAULT_LIMIT = 200
MAX_LIMIT = 500


def _cache_key(
    scope: str, cluster: str | None, namespace: str | None, limit: int,
) -> str:
    # `<scope>|…` 是 `invalidate_scope` 匹配的前缀。
    #
    # **limit 必须在键里**：截断后的 items 与 `truncated` 都因 limit 而异。
    # 不带它，一次 limit=200 的请求会让随后的 limit=10 拿到 200 条，而
    # `truncated` 仍然是 False —— 关于响应自身形状的假话。
    return f"{scope}|timeline|{cluster or ''}|{namespace or ''}|{limit}"


class TimelineUseCases:
    def __init__(self, scope: str, repo: K8sRepositoryPort) -> None:
        self._scope = scope
        self._repo = repo

    async def what_changed(
        self, cluster: str | None, namespace: str | None,
        limit: int = DEFAULT_LIMIT,
    ) -> TimelineOut:
        key = _cache_key(self._scope, cluster, namespace, limit)
        cache = _caches.get(key, float(get_settings().cache_ttl_events))

        async def _load() -> TimelineOut:
            return await self._build(cluster, namespace, limit)

        return await cache.get_or_load(_load)

    async def _build(
        self, cluster: str | None, namespace: str | None, limit: int,
    ) -> TimelineOut:
        unreadable: list[str] = []

        events = []
        try:
            events = await self._repo.list_events(
                cluster, namespace, None, EVENT_LIMIT,
            )
        except Exception:
            # 读不到 = 这一类缺席，不是「没有事件」。记下来，继续读别的。
            unreadable.append(SOURCE_EVENTS)

        workloads = []
        try:
            workloads = await self._repo.list_workloads(
                cluster, namespace, "ReplicaSet",
            )
        except Exception:
            unreadable.append(SOURCE_WORKLOADS)

        pods = []
        try:
            pods = await self._repo.list_pods(
                cluster, namespace, LabelSelector(), None, None,
            )
        except Exception:
            # 「容器什么时候起来的」读不到 —— 同样记下来，不当作没有 Pod。
            unreadable.append(SOURCE_PODS)

        timeline: Timeline = collect(
            events=events, workloads=workloads, pods=pods,
            limit=limit, unreadable=tuple(unreadable),
        )
        return TimelineOut(
            total=timeline.total,
            truncated=timeline.truncated,
            undated=timeline.undated,
            unreadable=list(timeline.unreadable),
            items=[TimelineFactOut.model_validate(f) for f in timeline.facts],
        )
