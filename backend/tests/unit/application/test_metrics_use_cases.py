"""资源用量（metrics.k8s.io）—— 读到的、读不到的、读了一半的。

## 这份测试在守什么

用量数据的**每一层**都有「读不到」的可能，而每一层读不到的表现形式
不一样，混起来就会说假话：

- metrics API 整个读不到（metrics-server 没装）→ 整个面板说「读不到」；
- API 读到了，但**某个节点**没上报 → 只有那个节点说「读不到」；
- API 与节点都读到了，但**限额**读不到 → 百分比是 None，不是 0。

三种都要能分开。一处混了，页面就会对着一个「读不到」的集群说
「所有 Pod 的 CPU 都是 0」。
"""
from __future__ import annotations

import pytest

from app.application.use_cases.metrics import MetricsUseCases
from app.domain.entities.metrics import (
    ClusterMetricsSnapshot,
    ContainerMetrics,
    NodeMetrics,
    PodMetrics,
    ResourceUsage,
)


class _Repo:
    """一个假的 metrics 仓库 —— 每个方法各自给一份答案。"""

    def __init__(
        self,
        cluster: ClusterMetricsSnapshot | None = None,
        node: NodeMetrics | None = None,
        pod: PodMetrics | None = None,
    ) -> None:
        self._cluster = cluster
        self._node = node
        self._pod = pod

    async def read_cluster_metrics(self, cluster, namespace):
        return self._cluster

    async def read_node_metrics(self, cluster, name):
        return self._node

    async def read_pod_metrics(self, cluster, namespace, name):
        return self._pod


# ── 集群级 ────────────────────────────────────────────────────
async def test_an_unavailable_metrics_api_is_reported_not_raised():
    """整个 API 读不到 → `readable=False` + 一句原因，不是异常。"""
    snap = ClusterMetricsSnapshot(
        readable=False, reason="集群未安装 metrics-server", nodes=(),
    )
    out = await MetricsUseCases("t-unavail", _Repo(cluster=snap)).read_cluster(None, None)
    assert out.readable is False
    assert out.reason == "集群未安装 metrics-server"
    assert out.summary is None


async def test_a_readable_cluster_keeps_its_nodes():
    node = NodeMetrics(
        node_name="node-a",
        usage=ResourceUsage(cpu_cores=1.5, memory_bytes=2 * 1024**3,
                            cpu_limit_cores=4.0, memory_limit_bytes=8 * 1024**3),
    )
    snap = ClusterMetricsSnapshot(readable=True, nodes=(node,))
    out = await MetricsUseCases("t-read", _Repo(cluster=snap)).read_cluster(None, None)
    assert out.readable is True
    assert [n.node_name for n in out.nodes] == ["node-a"]
    assert out.nodes[0].usage.cpu_cores == 1.5


# ── 节点级 ────────────────────────────────────────────────────
async def test_a_node_that_does_not_report_is_unreadable_not_zero():
    """节点没上报用量 → `readable=False`，用量是 None 不是 0。"""
    node = NodeMetrics(node_name="node-b", usage=ResourceUsage(), readable=False,
                       reason="该节点没有上报资源用量")
    out = await MetricsUseCases("t-noreport", _Repo(node=node)).read_node(None, "node-b")
    assert out.readable is False
    assert out.reason == "该节点没有上报资源用量"
    assert out.usage.cpu_cores is None
    assert out.usage.cpu_usage_pct is None


async def test_a_node_usage_pct_needs_a_limit():
    """没有限额就没有百分比 —— 不是 0%。"""
    node = NodeMetrics(
        node_name="node-c",
        usage=ResourceUsage(cpu_cores=2.0, memory_bytes=1024),
    )
    out = await MetricsUseCases("t-nolimit", _Repo(node=node)).read_node(None, "node-c")
    assert out.usage.cpu_usage_pct is None
    assert out.usage.memory_usage_pct is None


async def test_a_node_usage_pct_is_computed_against_allocatable():
    node = NodeMetrics(
        node_name="node-d",
        usage=ResourceUsage(cpu_cores=1.0, memory_bytes=512,
                            cpu_limit_cores=4.0, memory_limit_bytes=1024),
    )
    out = await MetricsUseCases("t-pct", _Repo(node=node)).read_node(None, "node-d")
    assert out.usage.cpu_usage_pct == 25.0
    assert out.usage.memory_usage_pct == 50.0


# ── Pod 级 ────────────────────────────────────────────────────
async def test_a_pod_keeps_per_container_usage():
    pod = PodMetrics(
        name="web-1", namespace="prod", node_name="node-a",
        containers=(
            ContainerMetrics(name="app", usage=ResourceUsage(
                cpu_cores=0.5, memory_bytes=1024,
                cpu_limit_cores=1.0, memory_limit_bytes=2048)),
        ),
    )
    out = await MetricsUseCases("t-pod", _Repo(pod=pod)).read_pod(None, "prod", "web-1")
    assert out.readable is True
    assert out.containers[0].name == "app"
    assert out.containers[0].usage.cpu_usage_pct == 50.0


async def test_an_unreadable_pod_says_why():
    pod = PodMetrics(
        name="web-2", namespace="prod", readable=False,
        reason="当前凭证没有读取 metrics.k8s.io 的权限",
    )
    out = await MetricsUseCases("t-podno", _Repo(pod=pod)).read_pod(None, "prod", "web-2")
    assert out.readable is False
    assert "权限" in (out.reason or "")
    assert out.containers == []
