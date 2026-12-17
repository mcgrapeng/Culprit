"""工作负载端点：权限门、查询参数与响应形状。

这三个是 HTTP 层唯一要钉住的东西 —— 判定本身在 `test_workload_verdict.py`
与 `test_workload_use_cases.py` 里已经测过了。这里问的是：路由在不在、
权限门挂没挂、参数名对不对、null 会不会被序列化成 0。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.resources import Workload
from app.main import create_app


def _w(name: str, **kw) -> Workload:
    base = dict(
        kind="Deployment", name=name, namespace="default",
        desired_replicas=3, ready_replicas=3, available_replicas=3,
        updated_replicas=3, images=("nginx:1.25",), age_seconds=600, labels={},
    )
    base.update(kw)
    return Workload(**base)


class FakeK8s:
    def __init__(self, workloads=None) -> None:
        self.workloads = workloads or []

    async def list_workloads(self, cluster, namespace, kind):
        items = [w for w in self.workloads if w.kind == kind]
        if namespace and namespace != "_all":
            items = [w for w in items if w.namespace == namespace]
        return items

    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def list_pods(self, *a, **kw): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_events(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def read_logs(self, *a, **kw): return []
    def stream_logs(self, *a, **kw): return iter([])
    def list_contexts(self, kubeconfig_path): return []


def _client_with(fake) -> TestClient:
    from app.interface.api.v1.dependencies import k8s_repo

    app = create_app()
    app.dependency_overrides[k8s_repo] = lambda: fake
    return TestClient(app)


@pytest.fixture
def client() -> TestClient:
    return _client_with(FakeK8s([
        _w("healthy"),
        _w("broken", ready_replicas=0),
        _w("unknown-replicas", ready_replicas=None),
        _w("sts", kind="StatefulSet"),
    ]))


def test_the_endpoint_answers(client):
    r = client.get("/api/v1/workloads")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3
    assert body["scope_total"] == 3
    assert body["facets"] == {"all": 3, "error": 1, "warning": 1, "ok": 1}


def test_verdict_comes_from_the_backend(client):
    r = client.get("/api/v1/workloads")
    by_name = {i["name"]: i for i in r.json()["items"]}
    assert by_name["healthy"]["verdict_tone"] == "success"
    assert by_name["broken"]["verdict_issue"] == "none_ready"
    assert by_name["unknown-replicas"]["verdict_issue"] == "replicas_unreadable"


def test_null_replicas_stays_null_on_the_wire(client):
    """**`None` 不能在网上变成 0。**

    JSON 里 `null` → Python `None` → 「没读到」；`0` → 「一个就绪的都没有」。
    这两件事在这个产品里是不同的答案。
    """
    r = client.get("/api/v1/workloads")
    item = {i["name"]: i for i in r.json()["items"]}["unknown-replicas"]
    assert item["ready_replicas"] is None
    assert item["ready_replicas"] != 0


def test_kind_selects_which_resource(client):
    r = client.get("/api/v1/workloads?kind=StatefulSet")
    assert [i["name"] for i in r.json()["items"]] == ["sts"]


def test_an_invalid_kind_is_refused_not_silently_empty(client):
    """拼错的 kind 会静默回空 —— 而读者会以为「集群里没有 Deployment」。"""
    r = client.get("/api/v1/workloads?kind=NotAKind")
    assert r.status_code == 422, r.text


def test_status_filter_narrows(client):
    r = client.get("/api/v1/workloads?status=error")
    assert [i["name"] for i in r.json()["items"]] == ["broken"]


def test_every_workload_kind_is_a_valid_query_value(client):
    for kind in ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet"):
        r = client.get(f"/api/v1/workloads?kind={kind}")
        assert r.status_code == 200, f"{kind}: {r.text}"


def test_the_route_declares_context_not_cluster(client):
    """与其它选 kubeconfig 的端点同一条契约：参数名是 `context`。"""
    schema = create_app().openapi()
    params = {p["name"] for p in schema["paths"]["/api/v1/workloads"]["get"]
              .get("parameters", []) if p["in"] == "query"}
    assert "context" in params
    assert "cluster" not in params


def test_the_route_is_guarded_by_workloads_read():
    """权限门必须挂上 —— 与 services.read 同样的那道。"""
    src = (__import__("pathlib").Path(__file__).resolve().parents[2]
           / "app" / "interface" / "api" / "v1" / "routes" / "workloads.py")
    text = src.read_text()
    assert 'require_permission("workloads.read")' in text
