"""`GET /api/v1/checks` 的端点契约。

检查器是一组纯函数规则 —— 端点这一层要验的是：路由在不在、权限门是
哪一道、参数名对不对、分面/筛选是不是真的按规则来的、以及「一条发现都
没有」与「什么都没查到」在响应里分得开。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.checks import (
    ClusterSnapshot,
    ContainerFacts,
    WorkloadFacts,
)
from app.domain.entities.resources import Namespace, Pod
from app.main import create_app


def _snapshot() -> ClusterSnapshot:
    return ClusterSnapshot(
        workloads=(
            WorkloadFacts(
                kind="Deployment", name="web", namespace="default",
                desired_replicas=3, ready_replicas=3,
                selector_labels={"app": "web"},
                pod_labels={"app": "web"},
                containers=(ContainerFacts(
                    name="app", image="nginx:latest",
                    has_readiness_probe=True, has_liveness_probe=True,
                    cpu_request="100m", memory_request="128Mi",
                    cpu_limit="1", memory_limit="1Gi",
                    read_only_root_fs=True,
                ),),
                automount_sa_token=False,
                service_account_name="web",
            ),
        ),
        pods=(
            Pod(name="web-1", namespace="default", phase="Running", node="n1",
                pod_ip="10.0.0.1", age_seconds=60, created_at=None,
                labels={"app": "web"}),
        ),
        namespaces=(Namespace("default", "Active", {}, 60),),
    )


class FakeK8s:
    def __init__(self, snap: ClusterSnapshot) -> None:
        self._snap = snap

    async def read_check_snapshot(self, cluster, namespace):
        return self._snap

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
    async def read_logs(self, *a, **kw): return []
    def stream_logs(self, *a, **kw): return iter([])
    def list_contexts(self, kubeconfig_path): return []


def _client(snap: ClusterSnapshot) -> TestClient:
    from app.interface.api.v1.dependencies import k8s_repo

    app = create_app()
    app.dependency_overrides[k8s_repo] = lambda: FakeK8s(snap)
    return TestClient(app)


@pytest.fixture
def client() -> TestClient:
    return _client(_snapshot())


def test_the_endpoint_answers(client):
    r = client.get("/api/v1/checks")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] >= 1
    assert body["rules_total"] >= 30
    assert len(body["rules"]) == body["rules_total"]


def test_the_full_rule_catalogue_is_returned_even_when_a_rule_never_fires(client):
    """一个永远不报的规则，和「没有这个规则」在界面上要看得出差别。"""
    body = client.get("/api/v1/checks").json()
    fired = {i["rule_id"] for i in body["items"]}
    all_ids = {r["id"] for r in body["rules"]}
    assert len(all_ids - fired) > 0, "this fixture should not fire every rule"
    assert all_ids - fired <= all_ids


def test_a_latest_tag_is_reported(client):
    body = client.get("/api/v1/checks").json()
    assert any(i["rule_id"] == "workload.image_latest_tag" for i in body["items"])


def test_a_finding_carries_the_rule_metadata(client):
    body = client.get("/api/v1/checks").json()
    f = next(i for i in body["items"])
    assert f["severity"] in ("error", "warning", "info")
    assert f["title"]
    assert f["category"]
    assert f["rule_id"]


def test_severity_filter_narrows_the_list(client):
    body = client.get("/api/v1/checks?status=warning").json()
    assert body["items"], "the fixture has warnings"
    assert {i["severity"] for i in body["items"]} == {"warning"}
    assert body["total"] == body["facets"]["warning"]


def test_filtering_by_rule_id_works(client):
    body = client.get(
        "/api/v1/checks?status=workload.image_latest_tag").json()
    assert body["items"]
    assert {i["rule_id"] for i in body["items"]} == {"workload.image_latest_tag"}


def test_a_misspelled_filter_returns_nothing_not_everything(client):
    body = client.get("/api/v1/checks?status=bogus").json()
    assert body["total"] == 0
    assert body["items"] == []
    # 分面仍然是整批的计数 —— 筛选不该改变「总共多少条发现」。
    assert body["facets"]["all"] > 0


def test_search_matches_the_message_and_the_resource_name(client):
    body = client.get("/api/v1/checks?search=web").json()
    assert any(i["name"] == "web" for i in body["items"])


def test_scope_total_distinguishes_zero_findings_from_zero_objects():
    """「查了没事」与「什么都没查」必须在响应里分得开。"""
    from app.infrastructure.cache.ttl_cache import invalidate_scope

    # 两个 TestClient 共用 dev 会话 —— 缓存是按 (scope, cluster, namespace)
    # 存的，所以同一会话里的第二次请求会拿到上一份快照。这恰恰是设计的
    # 意思（同一会话内不重复读 apiserver）；测试要换快照就先冲掉它。
    clean = _client(ClusterSnapshot())
    invalidate_scope("dev")
    body = clean.get("/api/v1/checks").json()
    assert body["total"] == 0
    assert body["scope_total"] == 0
    assert body["rules_total"] >= 30

    invalidate_scope("dev")
    busy = _client(_snapshot())
    body2 = busy.get("/api/v1/checks").json()
    assert body2["scope_total"] > 0


def test_the_route_declares_context_not_cluster():
    schema = create_app().openapi()
    params = {p["name"] for p in schema["paths"]["/api/v1/checks"]["get"]
              .get("parameters", []) if p["in"] == "query"}
    assert "context" in params
    assert "cluster" not in params


def test_the_route_is_guarded_by_checks_read():
    src = (Path(__file__).resolve().parents[2]
           / "app" / "interface" / "api" / "v1" / "routes" / "checks.py").read_text()
    assert 'require_permission("checks.read")' in src


def test_checks_read_is_in_the_catalogue_and_in_viewer():
    from app.domain.value_objects.permissions import (
        PERMISSION_CODES,
        ROLE_VIEWER,
        builtin_permissions,
    )

    assert "checks.read" in PERMISSION_CODES
    assert "checks.read" in builtin_permissions(ROLE_VIEWER)


def test_sorting_by_severity_puts_errors_first(client):
    body = client.get("/api/v1/checks?sort=severity&dir=asc").json()
    order = {"error": 0, "warning": 1, "info": 2}
    ranks = [order[i["severity"]] for i in body["items"]]
    assert ranks == sorted(ranks)
