"""资源用量（metrics.k8s.io）的用例。

## 为什么读不到是正常返回，不是异常

metrics-server 常常没装（自建集群的常态）、被 RBAC 裁掉、或用户没有读
权限。那时这个 API 组**整个不存在**（404）或被拒（403）。

那不是「这次请求失败了」—— 它是**「这份集群没有可用的用量数据」**这个
事实。原文的要求是明确的：metrics API 不可用时，UI 必须显示「读不到」
的明确状态，而不是空白页。

所以这里**不抛异常**：读不到时返回一个 `readable=False` 的结果，
`reason` 是一句给页面看的中文。把 404 变成 500 会让整个页面的其余部分
一起消失 —— 那是为了一根图表牺牲整页。

## 缓存 30 秒

用量是**快照**：metrics-server 自己也是每隔一段时间（默认 15 秒）才刷新
一次数据。所以缓存 30 秒不会让读者看到「更旧的用量」，但能把 50 节点网格
页上的请求数从 50 降到 1 —— 那一页的每个卡片都要读自己那个节点。
"""
from __future__ import annotations

from app.application.dto.metrics import (
    ClusterMetricsOut,
    NodeMetricsOut,
    PodMetricsOut,
)
from app.application.ports.outbound import K8sRepositoryPort
from app.infrastructure.cache.ttl_cache import ScopedCaches
from app.infrastructure.config.settings import get_settings

_caches: ScopedCaches[ClusterMetricsOut] = ScopedCaches(max_slots=32)
_pod_caches: ScopedCaches[PodMetricsOut] = ScopedCaches(max_slots=64)


def _cluster_cache_for(scope: str, cluster: str | None, namespace: str | None):
    # `<scope>|…` prefix is what `invalidate_scope` matches on.
    key = f"{scope}|{cluster or ''}|{namespace or ''}"
    return _caches.get(key, float(get_settings().cache_ttl_nodes))


def _pod_cache_for(scope: str, cluster: str | None, namespace: str | None, name: str):
    key = f"{scope}|{cluster or ''}|{namespace or ''}|{name}"
    return _pod_caches.get(key, float(get_settings().cache_ttl_nodes))


class MetricsUseCases:
    def __init__(self, scope: str, repo: K8sRepositoryPort) -> None:
        self._scope = scope
        self._repo = repo

    async def read_cluster(
        self, cluster: str | None, namespace: str | None,
    ) -> ClusterMetricsOut:
        """集群级用量快照。读不到时 `readable=False`。"""
        cache = _cluster_cache_for(self._scope, cluster, namespace)

        async def _load() -> ClusterMetricsOut:
            snap = await self._repo.read_cluster_metrics(cluster, namespace)
            return ClusterMetricsOut.model_validate(snap)

        return await cache.get_or_load(_load)

    async def read_node(
        self, cluster: str | None, name: str,
    ) -> NodeMetricsOut:
        """一个节点的用量。读不到时 `readable=False`。"""
        m = await self._repo.read_node_metrics(cluster, name)
        return NodeMetricsOut.model_validate(m)

    async def read_pod(
        self, cluster: str | None, namespace: str | None, name: str,
    ) -> PodMetricsOut:
        """一个 Pod 的容器用量。读不到时 `readable=False`。"""
        cache = _pod_cache_for(self._scope, cluster, namespace, name)

        async def _load() -> PodMetricsOut:
            m = await self._repo.read_pod_metrics(cluster, namespace, name)
            return PodMetricsOut.model_validate(m)

        return await cache.get_or_load(_load)
