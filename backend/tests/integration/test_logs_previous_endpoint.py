"""The `previous` flag on the history endpoint.

`?previous=true` 让端点去读**上一个实例**的日志 —— 崩溃前那一轮。
端点这一层要回答两个问题：
  1. 这个开关真的传到了读取路径吗（而不是被端点自己吃掉）；
  2. 容器从没重启过时，答案是「没有上一轮」而不是「Pod 不存在」。

第 2 条是这里最容易搞错的地方：apiserver 对「Pod 不存在」和「这个容器
没有上一轮」用的是**不同的**状态码，但都可能被笼统地翻译成同一句
「Pod 或容器不存在」。那会把读者送去查一个根本不存在的问题 —— Pod 好端端
在那儿，它只是没崩过。
"""
from __future__ import annotations

from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from kubernetes.client.exceptions import ApiException

from app.domain.services.no_previous_instance import NoPreviousInstanceError
from app.domain.value_objects.primitives import ResourceRef
from app.main import app
from app.interface.api.v1.dependencies import k8s_repo


class _FakeK8s:
    """Records the `previous` flag and can refuse a previous read."""

    def __init__(self) -> None:
        self.last_previous: bool | None = None
        self.no_previous = False

    async def list_clusters(self):
        return []

    def current_cluster(self):
        return "default"

    async def list_namespaces(self, cluster):
        return []

    async def list_pods(self, cluster, namespace, label_selector, search, status):
        return []

    async def get_pod(self, ref: ResourceRef):
        raise ApiException(status=404, reason="not found")

    async def list_events(self, cluster, namespace, involved_name, limit):
        return []

    async def list_nodes(self, cluster):
        return []

    async def read_logs(self, ref, container, tail_lines, since, previous=False):
        self.last_previous = previous
        if previous and self.no_previous:
            raise NoPreviousInstanceError(container)
        return []

    def stream_logs(self, ref, container, tail_lines, stop_event=None) -> Iterator:
        return iter([])


@pytest.fixture
def fake():
    f = _FakeK8s()
    app.dependency_overrides[k8s_repo] = lambda: f
    yield f
    app.dependency_overrides.clear()


@pytest.fixture
def client():
    return TestClient(app)


def test_the_previous_flag_reaches_the_read_path(fake, client):
    """端点不能自己把 `previous` 吃掉 —— 它必须原样传下去。"""
    r = client.get("/api/v1/pods/default/p1/logs?previous=true")
    assert r.status_code == 200
    assert fake.last_previous is True


def test_the_default_read_is_not_a_previous_read(fake, client):
    r = client.get("/api/v1/pods/default/p1/logs")
    assert r.status_code == 200
    assert fake.last_previous is False


def test_a_container_that_never_restarted_is_not_reported_as_missing(fake, client):
    """「没有上一轮」和「Pod 不存在」是两个答案。

    两者把读者引向完全不同的地方：前者只需接受「它没崩过」，后者要去找
    Pod 为什么不见了。这里断言的是**措辞**：不能出现「不存在」三个字。
    """
    fake.no_previous = True
    r = client.get("/api/v1/pods/default/p1/logs?previous=true")
    assert r.status_code == 404
    detail = r.json()["detail"]
    # `code` 是前端据以本地化的契约 —— 界面上的话要让读者看到自己语言的
    # 版本，而不是后端写死的中文。
    assert detail["code"] == "no_previous_instance"
    # 后端那句中文只在没有对应本地化文案时兜底，所以措辞仍要正确：
    # 不能说「不存在」—— 那会让读者去找一个根本没被删掉的 Pod。
    assert "不存在" not in detail["message"]
    assert "没有上一个实例" in detail["message"]
