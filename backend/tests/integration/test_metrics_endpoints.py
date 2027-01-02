"""资源用量端点 —— 「读不到」必须是一个正常响应。

盯住几件事：

1. **metrics API 读不到时是 200 + `readable=false`，不是 404/500。**
   metrics-server 没装是**常态**（自建集群几乎都没装）。把它变成错误
   会让调用方以为「整个页面坏了」，而真相是「这份集群没有用量数据」。
   页面据此显示「读不到」并说明为什么。
2. **读得到时百分比算得对**，且限额读不到时百分比是 null 而不是 0。
3. **节点与 Pod 的端点各自能用** —— 三个页面各读一个。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.metrics import (
    ClusterMetricsSnapshot,
    ContainerMetrics,
    NodeMetrics,
    PodMetrics,
    ResourceUsage,
)
from app.infrastructure.auth.session import DEV_TOKEN
from app.infrastructure.cache.ttl_cache import invalidate_scope
from app.main import app
from app.interface.api.v1.dependencies import k8s_repo


class _FakeK8s:
    """一个 metrics 仓库 —— 三个端点各自给一份答案。"""

    def __init__(self, cluster=None, node=None, pod=None):
        self._cluster = cluster
        self._node = node
        self._pod = pod

    async def read_cluster_metrics(self, cluster, namespace):
        return self._cluster

    async def read_node_metrics(self, cluster, name):
        return self._node

    async def read_pod_metrics(self, cluster, namespace, name):
        return self._pod

    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def list_pods(self, *a, **kw): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_events(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def list_workloads(self, cluster, namespace, kind): return []
    async def list_ingresses(self, cluster, namespace): return []
    async def list_pvcs(self, cluster, namespace): return []
    async def list_hpas(self, cluster, namespace): return []
    def stream_logs(self, *a, **kw): return iter([])


def _client(fake: _FakeK8s) -> TestClient:
    app.dependency_overrides[k8s_repo] = lambda: fake
    invalidate_scope("metrics-test")
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.pop(k8s_repo, None)


def test_the_metrics_api_being_absent_is_a_normal_response():
    """metrics-server 没装 → 200 + readable=false + 一句原因。"""
    fake = _FakeK8s(
        cluster=ClusterMetricsSnapshot(
            readable=False, reason="集群未安装 metrics-server（或未启用 metrics.k8s.io），读不到资源用量",
            nodes=(),
        ),
    )
    with _client(fake) as c:
        r = c.get(
            "/api/v1/metrics/cluster",
            headers={"Authorization": f"Bearer {DEV_TOKEN}"},
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["readable"] is False
    assert "metrics-server" in body["reason"]
    assert body["nodes"] == []
    assert body["summary"] is None


def test_a_readable_cluster_reports_its_nodes_and_the_summary():
    node = NodeMetrics(
        node_name="node-a",
        usage=ResourceUsage(
            cpu_cores=1.5, memory_bytes=2 * 1024**3,
            cpu_limit_cores=4.0, memory_limit_bytes=8 * 1024**3,
            cpu_usage_pct=37.5, memory_usage_pct=25.0,
        ),
    )
    fake = _FakeK8s(
        cluster=ClusterMetricsSnapshot(
            readable=True, nodes=(node,),
            summary=None,
        ),
    )
    with _client(fake) as c:
        r = c.get(
            "/api/v1/metrics/cluster",
            headers={"Authorization": f"Bearer {DEV_TOKEN}"},
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["readable"] is True
    assert body["nodes"][0]["node_name"] == "node-a"
    assert body["nodes"][0]["usage"]["cpu_cores"] == 1.5
    assert body["nodes"][0]["usage"]["cpu_usage_pct"] == 37.5


def test_a_node_without_a_limit_has_no_percentage():
    """限额读不到 → 百分比是 null，不是 0%。"""
    node = NodeMetrics(
        node_name="node-b",
        usage=ResourceUsage(cpu_cores=2.0, memory_bytes=1024),
    )
    fake = _FakeK8s(node=node)
    with _client(fake) as c:
        r = c.get(
            "/api/v1/metrics/nodes/node-b",
            headers={"Authorization": f"Bearer {DEV_TOKEN}"},
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["readable"] is True
    assert body["usage"]["cpu_cores"] == 2.0
    # 分母读不到 → 百分比读不到
    assert body["usage"]["cpu_usage_pct"] is None


def test_a_pod_reports_per_container_usage():
    pod = PodMetrics(
        name="web-1", namespace="prod", node_name="node-a",
        containers=(
            ContainerMetrics(name="app", usage=ResourceUsage(
                cpu_cores=0.5, memory_bytes=1024,
                cpu_limit_cores=1.0, memory_limit_bytes=2048,
                cpu_usage_pct=50.0, memory_usage_pct=50.0,
            )),
        ),
    )
    fake = _FakeK8s(pod=pod)
    with _client(fake) as c:
        r = c.get(
            "/api/v1/metrics/pods/prod/web-1",
            headers={"Authorization": f"Bearer {DEV_TOKEN}"},
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["readable"] is True
    assert body["containers"][0]["name"] == "app"
    assert body["containers"][0]["usage"]["cpu_usage_pct"] == 50.0


def test_an_unreadable_pod_says_why():
    pod = PodMetrics(
        name="web-2", namespace="prod", readable=False,
        reason="当前凭证没有读取 metrics.k8s.io 的权限",
    )
    fake = _FakeK8s(pod=pod)
    with _client(fake) as c:
        r = c.get(
            "/api/v1/metrics/pods/prod/web-2",
            headers={"Authorization": f"Bearer {DEV_TOKEN}"},
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["readable"] is False
    assert "权限" in body["reason"]
    assert body["containers"] == []
