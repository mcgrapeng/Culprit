"""Node use cases — cached reads.

判定在**后端**算（`domain/services/node_verdict.py`），随每个节点返回。
前端读字段，不再自己判一遍 —— 与 `pod_verdict.py` 同一个理由：判定必须
只有一份，否则读者在节点页看到的与模型看到的是两件事。
"""
from __future__ import annotations

from app.application.dto import NodeOut
from app.application.ports.outbound import K8sRepositoryPort
from app.domain.services.node_verdict import node_verdict
from app.infrastructure.cache.ttl_cache import ScopedCaches
from app.infrastructure.config.settings import get_settings

_caches: ScopedCaches[list[NodeOut]] = ScopedCaches(max_slots=128)


def _cache_for(scope: str, cluster: str | None):
    # `<scope>|…` prefix is what `invalidate_scope` matches on.
    key = f"{scope}|{cluster or ''}"
    return _caches.get(key, float(get_settings().cache_ttl_nodes))


class NodeUseCases:
    def __init__(self, scope: str, repo: K8sRepositoryPort) -> None:
        self._scope = scope
        self._repo = repo

    async def list_nodes(self, cluster: str | None) -> list[NodeOut]:
        cache = _cache_for(self._scope, cluster)
        async def _load() -> list[NodeOut]:
            nodes = await self._repo.list_nodes(cluster)
            return [self._with_verdict(NodeOut.model_validate(n)) for n in nodes]
        return await cache.get_or_load(_load)

    @staticmethod
    def _with_verdict(node: NodeOut) -> NodeOut:
        """把判定算出来，挂到 DTO 上。

        判定要吃 `domain.entities.resources.Node`（领域实体），而 DTO 是
        传输形状 —— 所以这里把它转回去再转回来。听起来绕，但它避免了
        「判定逻辑写在 DTO 层」—— 那是传输层不该有的业务判断。
        """
        from app.domain.entities.resources import Node

        entity = Node(
            name=node.name,
            status=node.status,
            roles=tuple(node.roles),
            kubelet_version=node.kubelet_version,
            os_image=node.os_image,
            cpu_capacity=node.cpu_capacity,
            memory_capacity=node.memory_capacity,
            cpu_allocatable=node.cpu_allocatable,
            memory_allocatable=node.memory_allocatable,
            pod_count=node.pod_count,
            age_seconds=None,
            allocatable_pods=node.allocatable_pods,
            not_ready_reason=node.not_ready_reason,
            not_ready_message=node.not_ready_message,
            memory_pressure=node.memory_pressure,
            disk_pressure=node.disk_pressure,
            pid_pressure=node.pid_pressure,
            network_unavailable=node.network_unavailable,
            not_ready_pod_count=node.not_ready_pod_count,
        )
        verdict = node_verdict(entity)
        return node.model_copy(update={
            "verdict_tone": verdict.tone.value,
            "verdict_issue": verdict.issue.value if verdict.issue else None,
            "verdict_unknown_dimensions": list(verdict.unknown_dimensions),
            "cpu_headroom_pct": verdict.cpu_headroom_pct,
            "memory_headroom_pct": verdict.memory_headroom_pct,
            "pod_capacity_pct": verdict.pod_capacity_pct,
        })
