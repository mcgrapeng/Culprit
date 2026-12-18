"""`GET /api/v1/timeline` 的端点契约。

端点这一层要验的是：路由在不在、权限门是哪一道、三源合并是否正确、
截断与 `unreadable` 是否真的出现在响应里。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.resources import (
    Container,
    K8sEvent,
    Pod,
    Workload,
)
from app.main import create_app


def _event(**kw) -> K8sEvent:
    base = dict(
        name="e1", namespace="default", type="Warning", reason="BackOff",
        message="restarting", involved_kind="Pod", involved_name="web-1",
        count=3, first_seen="2026-01-01T00:00:00Z",
        last_seen="2026-01-01T01:00:00Z",
    )
    base.update(kw)
    return K8sEvent(**base)


def _rs(**kw) -> Workload:
    base = dict(
        kind="ReplicaSet", name="web-abc", namespace="default",
        desired_replicas=1, ready_replicas=1,
        created_at="2026-01-01T02:00:00Z",
        revision=2, owner_kind="Deployment", owner_name="web",
        images=("nginx:1.25",),
    )
    base.update(kw)
    return Workload(**base)


def _pod(**kw) -> Pod:
    base = dict(
        name="web-1", namespace="default", phase="Running", node="n1",
        pod_ip="10.0.0.1", age_seconds=60, created_at=None,
        containers=[Container(
            name="app", image="nginx:1.25", ready=True, state="running",
            restart_count=2, started_at="2026-01-01T00:30:00Z")],
    )
    base.update(kw)
    return Pod(**base)


class FakeK8s:
    def __init__(self, *, events=(), workloads=(), pods=(), fail=()):
        self._events = list(events)
        self._workloads = list(workloads)
        self._pods = list(pods)
        self._fail = set(fail)

    async def list_events(self, cluster, namespace, involved, limit):
        if "events" in self._fail:
            raise RuntimeError("forbidden")
        return self._events

    async def list_workloads(self, cluster, namespace, kind):
        if "workloads" in self._fail:
            raise RuntimeError("forbidden")
        return [w for w in self._workloads if w.kind == kind]

    async def list_pods(self, *a, **kw):
        if "pods" in self._fail:
            raise RuntimeError("forbidden")
        return self._pods

    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def list_ingresses(self, cluster, namespace): return []
    async def list_pvcs(self, cluster, namespace): return []
    async def list_hpas(self, cluster, namespace): return []
    async def read_logs(self, *a, **kw): return []
    def stream_logs(self, *a, **kw): return iter([])
    def list_contexts(self, kubeconfig_path): return []


def _client(**kw) -> TestClient:
    from app.interface.api.v1.dependencies import k8s_repo

    app = create_app()
    app.dependency_overrides[k8s_repo] = lambda: FakeK8s(**kw)
    return TestClient(app)


@pytest.fixture
def client() -> TestClient:
    return _client(events=[_event()], workloads=[_rs()], pods=[_pod()])


def test_the_endpoint_answers(client):
    r = client.get("/api/v1/timeline")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] >= 3
    assert len(body["items"]) == body["total"]


def test_the_three_sources_are_all_present(client):
    body = client.get("/api/v1/timeline").json()
    kinds = {i["kind"] for i in body["items"]}
    assert kinds == {"event", "rollout", "container_start"}


def test_items_are_sorted_newest_first(client):
    body = client.get("/api/v1/timeline").json()
    ats = [i["at"] for i in body["items"]]
    assert ats == sorted(ats, reverse=True)


def test_a_rollout_carries_its_revision(client):
    body = client.get("/api/v1/timeline").json()
    rollout = next(i for i in body["items"] if i["kind"] == "rollout")
    assert rollout["revision"] == 2
    assert rollout["subject_name"] == "web"


def test_an_event_carries_severity_and_count(client):
    body = client.get("/api/v1/timeline").json()
    event = next(i for i in body["items"] if i["kind"] == "event")
    assert event["severity"] == "Warning"
    assert event["count"] == 3


def test_the_limit_truncates_and_says_so():
    """截断不是悄悄发生的 —— `truncated` 与 `total` 一起给。"""
    events = [
        _event(name=f"e{i}", last_seen=f"2026-01-01T{i:02d}:00:00Z")
        for i in range(1, 10)
    ]
    body = _client(events=events).get("/api/v1/timeline?limit=3").json()
    assert len(body["items"]) == 3
    assert body["total"] == 9
    assert body["truncated"] is True


def test_not_truncated_when_everything_fits(client):
    body = client.get("/api/v1/timeline").json()
    assert body["truncated"] is False


def test_an_unreadable_source_is_reported():
    body = _client(events=[_event()], fail=("workloads",)).get(
        "/api/v1/timeline").json()
    assert "workloads" in body["unreadable"]


def test_all_sources_readable_means_an_empty_unreadable_list(client):
    body = client.get("/api/v1/timeline").json()
    assert body["unreadable"] == []


def test_undated_counts_are_reported():
    body = _client(events=[_event(last_seen=None, first_seen=None)]).get(
        "/api/v1/timeline").json()
    assert body["undated"] == 1
    assert body["items"] == []


def test_the_limit_is_bounded():
    """limit 有上下界 —— 一个 0 或负的 limit 不能变成「读全部」。"""
    client = _client(events=[_event()])
    assert client.get("/api/v1/timeline?limit=0").status_code == 422
    assert client.get("/api/v1/timeline?limit=-5").status_code == 422


def test_the_endpoint_requires_timeline_read_permission():
    """没有 timeline.read 的调用者被 403 挡下（不是空轴）。"""
    from app.application.use_cases.permissions import PermissionUseCases
    from app.domain.entities.permissions import AppUser, Role
    from app.interface.api.v1.dependencies import k8s_repo, permission_uc
    from tests.fakes import FakePermissionRepo

    repo = FakePermissionRepo()
    repo.seed_builtin_roles()
    # 一个只有 pods.read 的角色 —— 没有 timeline.read。
    repo.users["dev"] = AppUser(id=1, username="dev", roles=("only-pods",))
    repo.roles["only-pods"] = Role(
        id=99, name="only-pods", description="", permissions=("pods.read",),
        builtin=False)

    app = create_app()
    app.dependency_overrides[k8s_repo] = lambda: FakeK8s(events=[_event()])
    app.dependency_overrides[permission_uc] = lambda: PermissionUseCases(
        repo, cache_ttl=0)
    r = TestClient(app).get("/api/v1/timeline")
    assert r.status_code == 403


def test_the_route_refuses_the_legacy_cluster_param():
    """`?cluster=` 是旧参数名 —— 必须 400，不能静默换上下文。"""
    r = _client(events=[_event()]).get("/api/v1/timeline?cluster=dev")
    assert r.status_code == 400


def test_timeline_read_is_in_the_permission_catalog():
    from app.domain.value_objects.permissions import PERMISSION_CODES

    assert "timeline.read" in PERMISSION_CODES
