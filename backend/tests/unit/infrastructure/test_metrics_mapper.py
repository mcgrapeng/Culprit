"""metrics.k8s.io 的响应 → 领域实体。

钉的是三件事：单位换算（纳核 / 毫核 / Mi）、限额挂回容器、以及
「读不到」不被折成 0。
"""
from __future__ import annotations

import pytest

from app.infrastructure.k8s.mapper.metrics import (
    map_node_metrics,
    map_pod_metrics,
    summarize_cluster,
)


def test_a_pod_metric_maps_its_containers():
    item = {
        "metadata": {"name": "web-1", "namespace": "prod"},
        "spec": {"nodeName": "node-a"},
        "containers": [
            {"name": "app", "usage": {"cpu": "500000000n", "memory": "128Mi"}},
            {"name": "sidecar", "usage": {"cpu": "10000000n", "memory": "16Mi"}},
        ],
    }
    out = map_pod_metrics(item)
    assert out.name == "web-1"
    assert out.namespace == "prod"
    assert out.node_name == "node-a"
    assert [c.name for c in out.containers] == ["app", "sidecar"]
    # 500000000n = 0.5 核
    assert out.containers[0].usage.cpu_cores == pytest.approx(0.5)
    assert out.containers[0].usage.memory_bytes == 128 * 1024**2


def test_pod_limits_are_attached_to_the_right_container():
    item = {
        "metadata": {"name": "web-1", "namespace": "prod"},
        "containers": [
            {"name": "app", "usage": {"cpu": "500000000n", "memory": "128Mi"}},
            {"name": "sidecar", "usage": {"cpu": "10000000n", "memory": "16Mi"}},
        ],
        "_limits_by_container": {"app": (2.0, 512 * 1024**2)},
    }
    out = map_pod_metrics(item)
    app = next(c for c in out.containers if c.name == "app")
    sidecar = next(c for c in out.containers if c.name == "sidecar")
    assert app.usage.cpu_limit_cores == 2.0
    assert app.usage.memory_limit_bytes == 512 * 1024**2
    # sidecar 没有限额 —— 那是「不限」，不是「限额是 0」
    assert sidecar.usage.cpu_limit_cores is None
    assert sidecar.usage.cpu_usage_pct is None
    assert app.usage.cpu_usage_pct == pytest.approx(25.0)


def test_a_missing_usage_field_stays_none_not_zero():
    item = {
        "metadata": {"name": "web-2", "namespace": "prod"},
        "containers": [{"name": "app", "usage": {"cpu": "100000000n"}}],
    }
    out = map_pod_metrics(item)
    assert out.containers[0].usage.cpu_cores == pytest.approx(0.1)
    # 内存没上报 —— 那是「没读到」，不是「用了 0 字节」
    assert out.containers[0].usage.memory_bytes is None


def test_a_node_metric_takes_its_allocatable_as_the_denominator():
    item = {
        "metadata": {"name": "node-a"},
        "usage": {"cpu": "2000000000n", "memory": "4Gi"},
        "_allocatable": (4.0, 8 * 1024**3),
    }
    out = map_node_metrics(item)
    assert out.node_name == "node-a"
    assert out.usage.cpu_cores == pytest.approx(2.0)
    assert out.usage.cpu_usage_pct == pytest.approx(50.0)
    assert out.usage.memory_usage_pct == pytest.approx(50.0)


def test_a_node_without_allocatable_has_no_percentage():
    item = {
        "metadata": {"name": "node-b"},
        "usage": {"cpu": "2000000000n", "memory": "4Gi"},
        "_allocatable": (None, None),
    }
    out = map_node_metrics(item)
    assert out.usage.cpu_cores == pytest.approx(2.0)
    # 分母读不到 → 百分比读不到，不是 0%
    assert out.usage.cpu_usage_pct is None


def test_the_cluster_summary_only_counts_nodes_that_reported():
    from app.domain.entities.metrics import NodeMetrics, ResourceUsage

    reporting = NodeMetrics(
        node_name="node-a",
        usage=ResourceUsage(cpu_cores=1.0, memory_bytes=1024,
                            cpu_limit_cores=4.0, memory_limit_bytes=4096),
    )
    silent = NodeMetrics(node_name="node-b", usage=ResourceUsage(), readable=False)
    out = summarize_cluster([reporting, silent], nodes_total=2)
    assert out.readable is True
    assert out.nodes_reporting == 1
    assert out.nodes_total == 2
    # 只加了读到的那一个节点的用量
    assert out.cpu_usage_cores == pytest.approx(1.0)
    assert out.cpu_allocatable_cores == pytest.approx(4.0)


def test_a_cluster_where_nothing_reported_is_unreadable_not_zero():
    from app.domain.entities.metrics import NodeMetrics, ResourceUsage

    silent = NodeMetrics(node_name="node-b", usage=ResourceUsage(), readable=False)
    out = summarize_cluster([silent], nodes_total=1)
    assert out.readable is False
    assert out.cpu_usage_cores is None
    assert out.cpu_usage_pct is None
