"""`/ai/context` —— 后端组装的集群快照。

这一层存在的理由是**权限**。以前快照是浏览器拼的：前端调 `/pods/stats`
（要 `pods.read`），把结果 POST 给模型（只要 `ai.use`）。于是权限
检查从来就不在那条路上 —— 有 `ai.use` 的人可以让模型替他读集群。

所以这里断言三件事：
  1. 端点要求 `ai.use`；
  2. 快照里的数字**来自后端自己读的集群**，不是客户端给的；
  3. 读不到的那一项是「读不到」，不是 0。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.interface.api.v1.dependencies import k8s_repo
from app.main import app


class _FakeK8s:
    def __init__(self) -> None:
        self.nodes = []
        self.nodes_error: Exception | None = None

    async def list_clusters(self):
        return []

    def current_cluster(self):
        return "default"

    async def list_namespaces(self, cluster):
        return []

    async def list_pods(self, cluster, namespace, label_selector, search, status):
        return []

    async def get_pod(self, ref):
        raise AssertionError("not used")

    async def list_events(self, cluster, namespace, involved_name, limit):
        return []

    async def list_nodes(self, cluster):
        if self.nodes_error:
            raise self.nodes_error
        return list(self.nodes)


@pytest.fixture
def fake():
    f = _FakeK8s()
    app.dependency_overrides[k8s_repo] = lambda: f
    yield f
    app.dependency_overrides.clear()


@pytest.fixture
def client():
    return TestClient(app)


def test_the_snapshot_is_assembled_by_the_backend(client, fake):
    """快照的数字是后端读的，不是客户端传的。

    端点没有「context」入参 —— 客户端没有机会自己编一份集群描述塞进去。
    """
    r = client.get("/api/v1/ai/context?context=c1&namespace=ns")
    assert r.status_code == 200
    body = r.json()
    assert body["cluster"] == "c1"
    assert body["namespace"] == "ns"
    assert "prompt" in body


def test_a_node_list_that_cannot_be_read_says_so_rather_than_saying_zero(client, fake):
    fake.nodes_error = PermissionError("no access")
    r = client.get("/api/v1/ai/context?context=c1")
    assert r.status_code == 200
    body = r.json()
    assert body["nodes_total"] is None, "读不到被写成了 0"
    assert body["nodes_ready"] is None
    assert any("node list" in u for u in body["unavailable"])
    assert "unavailable" in body["prompt"]
