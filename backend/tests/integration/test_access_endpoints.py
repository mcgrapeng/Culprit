"""Ingress / PVC / HPA 端点：路由在不在、权限门、参数名、null 的序列化。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.resources import (
    HorizontalPodAutoscaler,
    Ingress,
    PersistentVolumeClaim,
)
from app.main import create_app


def _ing(name: str, **kw) -> Ingress:
    base = dict(
        name=name, namespace="default", class_name="nginx",
        load_balancer_ips=("1.2.3.4",), hosts=(f"{name}.example.com",),
        tls_count=1, backend_services=("web",),
        load_balancer_readable=True, age_seconds=600,
    )
    base.update(kw)
    return Ingress(**base)


def _pvc(name: str, **kw) -> PersistentVolumeClaim:
    base = dict(
        name=name, namespace="default", phase="Bound",
        capacity="10Gi", access_modes=("ReadWriteOnce",),
        storage_class_name="standard", volume_name=f"pv-{name}", age_seconds=600,
    )
    base.update(kw)
    return PersistentVolumeClaim(**base)


def _hpa(name: str, **kw) -> HorizontalPodAutoscaler:
    base = dict(
        name=name, namespace="default", target_kind="Deployment", target_name=name,
        min_replicas=1, max_replicas=10, current_replicas=3, desired_replicas=3,
        metrics_unavailable=False, age_seconds=600,
    )
    base.update(kw)
    return HorizontalPodAutoscaler(**base)


class FakeK8s:
    def __init__(self) -> None:
        self.ings = [_ing("ok"), _ing("no-lb", load_balancer_ips=())]
        self.pvcs_ = [_pvc("bound"), _pvc("pending", phase="Pending")]
        self.hpas = [_hpa("ok"), _hpa("unknown", current_replicas=None)]

    async def list_ingresses(self, cluster, namespace):
        return self.ings

    async def list_pvcs(self, cluster, namespace):
        return self.pvcs_

    async def list_hpas(self, cluster, namespace):
        return self.hpas

    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def list_pods(self, *a, **kw): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_events(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def list_workloads(self, cluster, namespace, kind): return []
    async def read_logs(self, *a, **kw): return []
    def stream_logs(self, *a, **kw): return iter([])
    def list_contexts(self, kubeconfig_path): return []


@pytest.fixture
def client() -> TestClient:
    from app.interface.api.v1.dependencies import k8s_repo

    app = create_app()
    app.dependency_overrides[k8s_repo] = lambda: FakeK8s()
    return TestClient(app)


def test_ingress_endpoint_answers(client):
    r = client.get("/api/v1/ingresses")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2
    by = {i["name"]: i for i in body["items"]}
    assert by["ok"]["verdict_tone"] == "success"
    assert by["no-lb"]["verdict_issue"] == "no_load_balancer"


def test_pvc_endpoint_answers(client):
    r = client.get("/api/v1/pvcs")
    assert r.status_code == 200, r.text
    body = r.json()
    by = {i["name"]: i for i in body["items"]}
    assert by["bound"]["verdict_tone"] == "success"
    assert by["pending"]["verdict_issue"] == "pending"


def test_hpa_endpoint_answers(client):
    r = client.get("/api/v1/hpas")
    assert r.status_code == 200, r.text
    body = r.json()
    by = {i["name"]: i for i in body["items"]}
    assert by["ok"]["verdict_tone"] == "success"


def test_null_replicas_stays_null_on_the_wire(client):
    """**`None` 不能在网上变成 0。**"""
    r = client.get("/api/v1/hpas")
    item = {i["name"]: i for i in r.json()["items"]}["unknown"]
    assert item["current_replicas"] is None
    assert item["current_replicas"] != 0


def test_all_three_declare_context_not_cluster(client):
    schema = create_app().openapi()
    for path in ("/api/v1/ingresses", "/api/v1/pvcs", "/api/v1/hpas"):
        params = {p["name"] for p in schema["paths"][path]["get"]
                  .get("parameters", []) if p["in"] == "query"}
        assert "context" in params, path
        assert "cluster" not in params, path


def test_each_route_is_guarded_by_its_own_permission():
    """三个权限码，三道门 —— 不能三个端点共用一个码。"""
    from pathlib import Path

    src = (Path(__file__).resolve().parents[2]
           / "app" / "interface" / "api" / "v1" / "routes" / "access.py").read_text()
    for code in ("ingresses.read", "pvcs.read", "hpas.read"):
        assert f'require_permission("{code}")' in src, code
