"""`GET /api/v1/logs/aggregate` 的端点契约。

端点层验：路由在不在、权限是 pods.logs、参数范围、以及四个 Pod 计数
（读不到 ≠ 没有日志）确实出现在响应里。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.resources import LogEntry, Pod, Workload
from app.main import create_app


def _pod(name, ns="default", labels=None):
    return Pod(
        name=name, namespace=ns, phase="Running", node="n1", pod_ip="10.0.0.1",
        age_seconds=60, created_at=None, labels=labels or {"app": "web"},
    )


def _workload(**kw):
    base = dict(
        kind="Deployment", name="web", namespace="default",
        desired_replicas=2, ready_replicas=2,
        selector_labels={"app": "web"},
    )
    base.update(kw)
    return Workload(**base)


class FakeK8s:
    def __init__(self, *, workloads=(), pods=(), logs=None, fail_logs=()):
        self._workloads = list(workloads)
        self._pods = list(pods)
        self._logs = logs or {}
        self._fail_logs = set(fail_logs)
        #: 每次 read_logs 收到的 since —— 用来证明 since 真的传到了每个 Pod。
        self.since_calls: list[str | None] = []
        #: 每次 read_logs 收到的 until —— 证明 upper bound 也按 Pod 透传。
        self.until_calls: list[str | None] = []

    async def list_workloads(self, cluster, namespace, kind):
        return [w for w in self._workloads if w.kind == kind]

    async def list_pods(self, *a, **kw):
        return self._pods

    async def read_logs(self, ref, container, tail_lines, since, previous=False,
                        until=None):
        self.since_calls.append(since)
        self.until_calls.append(until)
        if ref.name in self._fail_logs:
            raise RuntimeError("forbidden")
        return list(self._logs.get(ref.name, []))

    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_events(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def list_ingresses(self, cluster, namespace): return []
    async def list_pvcs(self, cluster, namespace): return []
    async def list_hpas(self, cluster, namespace): return []
    def stream_logs(self, *a, **kw): return iter([])
    def list_contexts(self, kubeconfig_path): return []


def _client(**kw) -> TestClient:
    from app.interface.api.v1.dependencies import k8s_repo

    app = create_app()
    app.dependency_overrides[k8s_repo] = lambda: FakeK8s(**kw)
    return TestClient(app)


def _client_and_k8s(**kw) -> tuple[TestClient, FakeK8s]:
    """同时拿回 client 与它背后的 FakeK8s —— 断言「读了几次」要用。"""
    from app.interface.api.v1.dependencies import k8s_repo

    k8s = FakeK8s(**kw)
    app = create_app()
    app.dependency_overrides[k8s_repo] = lambda: k8s
    return TestClient(app), k8s


def _entry(content="x", ts="2026-01-01T00:00:01Z", container="app"):
    return LogEntry(timestamp=ts, content=content, container=container,
                    severity="info")


@pytest.fixture
def client() -> TestClient:
    return _client(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={
            "web-1": [_entry("from web-1", "2026-01-01T00:00:02Z")],
            "web-2": [_entry("from web-2", "2026-01-01T00:00:01Z")],
        },
    )


URL = "/api/v1/logs/aggregate?namespace=default&name=web"


def test_the_endpoint_answers(client):
    r = client.get(URL)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2
    assert body["pods_total"] == 2
    assert body["pods_read"] == 2


def test_lines_are_sorted_and_attributed(client):
    body = client.get(URL).json()
    assert [i["content"] for i in body["items"]] == ["from web-2", "from web-1"]
    assert [i["pod"] for i in body["items"]] == ["web-2", "web-1"]
    assert all(i["container"] for i in body["items"])


def test_an_unreadable_pod_is_reported_not_dropped():
    body = _client(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={"web-1": [_entry()]},
        fail_logs=("web-2",),
    ).get(URL).json()
    assert body["unreadable_pods"] == ["web-2"]
    assert body["pods_read"] == 1


def test_an_unreadable_selector_is_flagged():
    body = _client(
        workloads=[_workload(selector_labels={})],
        pods=[_pod("web-1")],
    ).get(URL).json()
    assert body["selector_readable"] is False


def test_a_missing_workload_is_a_404(client):
    r = client.get("/api/v1/logs/aggregate?namespace=default&name=nope")
    assert r.status_code == 404


def test_an_unknown_kind_is_a_400(client):
    r = client.get(URL + "&kind=Job")
    assert r.status_code == 400


def test_a_credential_is_masked_on_the_aggregate_path():
    """聚合是一条新的日志出口 —— 不得绕开服务端脱敏。

    这是约束的硬要求：新增的导出/聚合/MCP 路径不得绕开 `log_redact.py`。
    """
    body = _client(
        workloads=[_workload()],
        pods=[_pod("web-1")],
        logs={"web-1": [_entry("password=hunter2 api_key=sk-secret-1234567890")]},
    ).get(URL).json()
    content = body["items"][0]["content"]
    assert "hunter2" not in content
    assert "sk-secret" not in content
    assert body["redacted_count"] >= 2


def test_the_redacted_count_is_reported_even_when_zero(client):
    """蔽了几处是读者能核对的数 —— 没蔽也要明确给 0，不能是缺字段。"""
    assert client.get(URL).json()["redacted_count"] == 0


def test_tail_lines_is_bounded(client):
    assert client.get(URL + "&tail_lines=1").status_code == 422
    assert client.get(URL + "&tail_lines=99999").status_code == 422


def test_the_route_refuses_the_legacy_cluster_param(client):
    assert client.get(URL + "&cluster=dev").status_code == 400


def test_since_is_passed_to_every_pods_log_read():
    """`since` 按 Pod 透传 —— 同一个时间窗裁在每个副本的日志上。"""
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={"web-1": [_entry()], "web-2": [_entry()]},
    )
    r = c.get(URL + "&since=5m")
    assert r.status_code == 200, r.text
    # 并发读，顺序不定；内容才是契约。
    assert sorted(k8s.since_calls) == ["5m", "5m"]


def test_an_unparseable_since_is_a_400_not_unreadable_pods():
    """坏 since 必须在读任何 Pod 之前被拒。

    否则 `gather_pods` 会把它记成「每个 Pod 都读不到」，端点回 200 + 0 行
    + 全部 Pod 进 unreadable_pods ——「你输入错了」被渲染成「我们读不到
    日志」。
    """
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={"web-1": [_entry()], "web-2": [_entry()]},
    )
    r = c.get(URL + "&since=not-a-time")
    assert r.status_code == 400, r.text
    assert "since" in r.json()["detail"]
    assert k8s.since_calls == []


def test_an_over_long_since_is_rejected_by_the_schema(client):
    assert client.get(URL + "&since=" + "5" * 65).status_code == 422


def test_a_bad_since_on_a_missing_workload_is_a_400_not_a_404():
    """校验顺序：坏 since 在任何读取之前被拒 —— 包括「这个工作负载不存在」。

    如果顺序反过来，读者会拿到 404 去查一个其实存在的名字，而真正的问题
    （参数写错了）被藏起来。
    """
    c, k8s = _client_and_k8s(workloads=[], pods=[])
    r = c.get("/api/v1/logs/aggregate?namespace=default&name=nope&since=not-a-time")
    assert r.status_code == 400, r.text
    assert k8s.since_calls == []


def test_until_is_passed_to_every_pods_log_read():
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={"web-1": [_entry()], "web-2": [_entry()]},
    )
    r = c.get(URL + "&until=2026-01-01T00:00:00Z")
    assert r.status_code == 200, r.text
    # 归一后的 UTC ISO 才是穿到每个 Pod 的值
    assert sorted(k8s.until_calls) == [
        "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"]


def test_an_unparseable_until_is_a_400_not_unreadable_pods():
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={"web-1": [_entry()], "web-2": [_entry()]},
    )
    r = c.get(URL + "&until=not-a-time")
    assert r.status_code == 400, r.text
    assert "until" in r.json()["detail"]
    assert k8s.until_calls == []


def test_an_until_before_since_is_a_400_not_unreadable_pods():
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1")],
        logs={"web-1": [_entry()]},
    )
    r = c.get(URL + "&since=1h&until=2h")
    assert r.status_code == 400, r.text
    assert "until" in r.json()["detail"]
    assert k8s.until_calls == []


def test_an_over_long_until_is_rejected_by_the_schema(client):
    assert client.get(URL + "&until=" + "5" * 65).status_code == 422


def test_a_bad_until_on_a_missing_workload_is_a_400_not_a_404():
    c, k8s = _client_and_k8s(workloads=[], pods=[])
    r = c.get("/api/v1/logs/aggregate?namespace=default&name=nope&until=not-a-time")
    assert r.status_code == 400, r.text
    assert k8s.until_calls == []


def test_a_since_too_large_for_since_seconds_is_a_400_not_unreadable_pods():
    """一个超出 int64 的短格式同样在读任何 Pod 之前被拒。"""
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1")],
        logs={"web-1": [_entry()]},
    )
    r = c.get(URL + "&since=99999999999999999999d")
    assert r.status_code == 400, r.text
    assert k8s.since_calls == []


def _filter_client() -> tuple[TestClient, FakeK8s]:
    return _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1")],
        logs={"web-1": [
            _entry("INFO starting", "2026-01-01T00:00:01Z"),
            _entry("ERROR request failed", "2026-01-01T00:00:02Z"),
            _entry("plain line", "2026-01-01T00:00:03Z"),
        ]},
    )


def test_level_filters_lines_server_side_and_keeps_the_response_contract():
    c, _ = _filter_client()
    body = c.get(URL + "&level=error").json()
    assert [i["content"] for i in body["items"]] == ["request failed"]
    # Response shape unchanged.
    for key in ("total", "truncated", "redacted_count", "selector_readable",
                "pods_total", "pods_read", "unreadable_pods", "skipped_pods",
                "items"):
        assert key in body
    assert body["pods_read"] == 1


def test_query_filters_lines_case_insensitively_server_side():
    c, _ = _filter_client()
    body = c.get(URL + "&query=REQUEST").json()
    assert [i["content"] for i in body["items"]] == ["request failed"]


def test_the_query_parameter_understands_the_query_language():
    """`level:err` 是**级别条件**，不是「找写着 level:err 的行」。

    以前这里是字面子串 → 0 行 → 读者以为「这个工作负载没有 ERROR」。
    那是**一句关于集群的假事实**，而它由一个看起来很正常的筛选框造成。
    """
    c, _ = _filter_client()
    body = c.get(URL + "&query=level:err").json()
    # 样本里有一行 ERROR、两行非 ERROR → 只留那一行。
    assert [i["content"] for i in body["items"]] == ["request failed"]
    # 分母是**符合条件且读到的行数** —— 不是「轴上一共多少行」。
    assert body["total"] == 1


def test_a_query_that_matches_nothing_reports_zero_not_an_error():
    c, _ = _filter_client()
    body = c.get(URL + "&query=no-such-string-anywhere").json()
    assert body["total"] == 0
    assert body["items"] == []
    # 读到了（0 行命中 ≠ 读不到）。
    assert body["pods_read"] == 1


def test_an_unknown_level_is_a_400_before_any_pod_is_read():
    c, k8s = _filter_client()
    r = c.get(URL + "&level=bogus")
    assert r.status_code == 400, r.text
    assert "level" in r.json()["detail"]
    assert k8s.since_calls == []


def test_an_over_long_query_is_rejected_by_the_schema(client):
    assert client.get(URL + "&query=" + "x" * 201).status_code == 422
