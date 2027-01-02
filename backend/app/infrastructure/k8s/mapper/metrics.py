"""`metrics.k8s.io` 的响应 → 领域实体。

metrics.k8s.io 是 **CustomObjects**（一个 CRD-like 的 API 组），所以
kubernetes SDK 给回来的不是 typed 对象，而是一堆 dict。这份模块把那些
dict 变成 `app.domain.entities.metrics` 里的实体。

**读不到的字段一律 None。** metrics-server 没装时整个 API 组不存在
（404），那是「读不到」；某个容器的 usage 缺字段，也是「读不到」。两者
都不能变成 0。
"""
from __future__ import annotations

from app.domain.entities.metrics import (
    ClusterMetricsSummary,
    ContainerMetrics,
    NodeMetrics,
    PodMetrics,
    ResourceUsage,
)
from app.domain.services.quantity import parse_cpu_cores, parse_memory_bytes


def _quantity(obj: dict, path: str) -> str | None:
    """从 `obj` 取 `path` 上的数量字符串（`"123n"` / `"128Mi"`）。"""
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
        if cur is None:
            return None
    return cur if isinstance(cur, str) else None


def _usage_with_pct(
    obj: dict,
    cpu_limit: float | None = None,
    memory_limit: int | None = None,
) -> ResourceUsage:
    """`{"cpu": "123n", "memory": "1Mi"}` + 限额 → `ResourceUsage`（含百分比）。

    **百分比在这里算**：没有限额就没有百分比 —— 那不是「0%」，是「不限」。
    分母读不到 → 百分比是 None。
    """
    cpu_cores = parse_cpu_cores(_quantity(obj, "cpu"))
    memory_bytes = parse_memory_bytes(_quantity(obj, "memory"))
    return ResourceUsage(
        cpu_cores=cpu_cores,
        memory_bytes=memory_bytes,
        cpu_limit_cores=cpu_limit,
        memory_limit_bytes=memory_limit,
        cpu_usage_pct=(
            round(cpu_cores / cpu_limit * 100, 1)
            if cpu_cores is not None and cpu_limit else None
        ),
        memory_usage_pct=(
            round(memory_bytes / memory_limit * 100, 1)
            if memory_bytes is not None and memory_limit else None
        ),
    )


def map_pod_metrics(item: dict) -> PodMetrics:
    """一条 `PodMetrics`（metrics.k8s.io 的 `PodMetrics` 对象）→ 实体。

    `item` 的形状：

    ```json
    {
      "metadata": {"name": "web-1", "namespace": "prod"},
      "spec": {"nodeName": "node-a"},
      "timestamp": "2026-01-01T00:00:00Z",
      "window": "30s",
      "containers": [
        {"name": "app", "usage": {"cpu": "123n", "memory": "1Mi"}}
      ]
    }
    ```

    **限额从 Pod 对象读，不从这里读** —— metrics.k8s.io 不给限额。所以
    调用方要把 Pod 自己的 `spec.containers[].resources.limits` 传进来
    （`limits_by_container`）。
    """
    meta = item.get("metadata") or {}
    spec = item.get("spec") or {}
    limits_by_container: dict[str, tuple[float | None, int | None]] = item.get(
        "_limits_by_container"
    ) or {}
    containers: list[ContainerMetrics] = []
    for c in item.get("containers") or []:
        name = c.get("name") or ""
        cpu_limit, mem_limit = limits_by_container.get(name, (None, None))
        containers.append(
            ContainerMetrics(
                name=name,
                usage=_usage_with_pct(
                    c.get("usage") or {}, cpu_limit, mem_limit,
                ),
            )
        )
    return PodMetrics(
        name=meta.get("name") or "",
        namespace=meta.get("namespace") or "",
        node_name=spec.get("nodeName"),
        containers=tuple(containers),
        readable=True,
        reason=None,
    )


def map_node_metrics(item: dict) -> NodeMetrics:
    """一条 `NodeMetrics` → 实体。

    形状：

    ```json
    {
      "metadata": {"name": "node-a"},
      "timestamp": "2026-01-01T00:00:00Z",
      "window": "30s",
      "usage": {"cpu": "123456789n", "memory": "1Gi"}
    }
    ```

    **可分配量从 Node 对象读，不从这里读** —— metrics.k8s.io 不给。
    调用方要把节点的 `status.allocatable` 传进来（`allocatable`）。
    """
    meta = item.get("metadata") or {}
    cpu_alloc, mem_alloc = item.get("_allocatable") or (None, None)
    return NodeMetrics(
        node_name=meta.get("name") or "",
        usage=_usage_with_pct(
            item.get("usage") or {}, cpu_alloc, mem_alloc,
        ),
        readable=True,
        reason=None,
    )


def summarize_cluster(
    node_metrics: list[NodeMetrics],
    *,
    nodes_total: int | None = None,
) -> ClusterMetricsSummary:
    """把节点级用量汇总成集群概览。

    **只汇总读到了用量的节点**（`readable` 且用量不为 None）。读不到的
    节点不按 0 计入 —— 那会把「这个节点没读到」说成「这个节点不占用
    CPU」。

    `nodes_reporting` 与 `nodes_total` 分开给：读者要能看出「3 个节点里
    只读到 1 个」，而不是一个笼统的总数。
    """
    usable = [m for m in node_metrics if m.usage.cpu_cores is not None
              or m.usage.memory_bytes is not None]
    if not usable:
        return ClusterMetricsSummary(
            nodes_reporting=0,
            nodes_total=nodes_total,
            readable=False,
            reason="没有节点上报用量",
        )
    cpu_sum = sum(m.usage.cpu_cores or 0.0 for m in usable)
    mem_sum = sum(m.usage.memory_bytes or 0 for m in usable)
    # 分母只加**同一个节点**的可分配量 —— 读到用量的节点的 allocatable
    # 读不到时，分母就整体不可信。
    cpu_alloc = sum(m.usage.cpu_limit_cores or 0.0 for m in usable)
    mem_alloc = sum(m.usage.memory_limit_bytes or 0 for m in usable)
    return ClusterMetricsSummary(
        nodes_reporting=len(usable),
        nodes_total=nodes_total,
        cpu_usage_cores=round(cpu_sum, 6),
        memory_usage_bytes=mem_sum,
        cpu_allocatable_cores=cpu_alloc if cpu_alloc else None,
        memory_allocatable_bytes=mem_alloc if mem_alloc else None,
        readable=True,
        reason=None,
    )
