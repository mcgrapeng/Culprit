"""`GET /api/v1/pods/{namespace}/{name}/evidence` 的端点契约。

这一层要验的：导出的是单文件 HTML（无外链）、有时间戳与数据流向、
导出前仍然遮蔽、两份权限码各自生效、读不到的一节不渲染成「没有」。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.checks import ClusterSnapshot
from app.domain.entities.resources import Container, K8sEvent, LogEntry, Pod
from app.main import create_app

URL = "/api/v1/pods/default/web-1/evidence"


def _perms(*codes: str):
    from app.application.use_cases.permissions import EffectivePermissions

    return EffectivePermissions(
        username="dev", roles=("user",), permissions=tuple(codes))


def _pod(**kw) -> Pod:
    base = dict(
        name="web-1", namespace="default", phase="Running", node="n1",
        pod_ip="10.0.0.1", age_seconds=60, created_at=None,
        containers=[Container(
            name="app", image="nginx:1.25", ready=True, state="running",
            restart_count=0, started_at="2026-01-01T00:30:00Z")],
    )
    base.update(kw)
    return Pod(**base)


def _entry(content: str) -> LogEntry:
    return LogEntry(timestamp="2026-01-01T01:00:00Z", content=content,
                    container="app")


class FakeK8s:
    def __init__(self, *, pod=None, events=(), logs=(), fail=()):
        self._pod = pod
        self._events = list(events)
        self._logs = list(logs)
        self._fail = set(fail)

    async def get_pod(self, ref):
        if self._pod is None:
            raise KeyError(ref.name)
        return self._pod

    async def list_events(self, cluster, namespace, involved, limit):
        if "events" in self._fail:
            raise RuntimeError("forbidden")
        return self._events

    async def read_logs(self, ref, container, tail_lines, since, previous=False):
        if "logs" in self._fail:
            raise RuntimeError("forbidden")
        return self._logs

    async def read_check_snapshot(self, cluster, namespace):
        if "checks" in self._fail:
            raise RuntimeError("forbidden")
        return ClusterSnapshot()

    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def list_pods(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def list_workloads(self, cluster, namespace, kind): return []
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


@pytest.fixture
def client() -> TestClient:
    return _client(pod=_pod(), logs=[_entry("hello world")])


def test_the_export_answers_html(client):
    r = client.post(URL)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/html")
    assert r.text.lstrip().startswith("<!DOCTYPE html>")


def test_it_is_a_download_named_after_the_pod(client):
    r = client.post(URL)
    cd = r.headers["content-disposition"]
    assert "attachment" in cd
    assert "default-web-1" in cd


def test_the_export_carries_a_timestamp(client):
    """没有时间的报告第二天就分不清是几点的事。"""
    body = client.post(URL).text
    assert "导出时间" in body
    assert "20" in body  # ISO-8601 的年份


def test_the_export_discloses_the_data_flow(client):
    """读者要能一眼看出「这份东西里有没有发给过模型」。"""
    body = client.post(URL).text
    assert "数据流向" in body
    assert "集群读取" in body
    assert "未使用" in body  # 没给 ai_answer 时


def test_ai_answer_marks_the_flow_as_used(client):
    body = client.post(URL, json={
        "ai_answer": "模型说的", "ai_model": "foo", "ai_endpoint": "bar",
    }).text
    assert "模型说的" in body
    assert "foo" in body


def test_the_export_has_no_external_resource_references(client):
    """零外链 —— 一份断网打不开的报告等于没有报告。"""
    body = client.post(URL).text
    for marker in ("http://", "https://", "<script", "<link", "@import"):
        assert marker not in body, marker


def test_the_export_has_no_script_tag(client):
    assert "<script" not in client.post(URL).text


def test_log_lines_are_redacted_server_side(client):
    """导出前仍然过服务端脱敏 —— 口令不出现在 HTML 里。"""
    c = _client(
        pod=_pod(),
        logs=[_entry('password=hunter2 api_key=sk-secret-1234567890')],
    )
    body = c.post(URL).text
    assert "hunter2" not in body
    assert "sk-secret" not in body
    assert "已遮蔽" in body


def test_a_log_line_is_escaped_not_rendered_as_html():
    """日志行可以是任何东西 —— 它来自集群里的某个应用。

    一个 `<script>` 出现在报告里就是一份能执行代码的附件。
    """
    c = _client(pod=_pod(), logs=[_entry("<script>alert(1)</script>")])
    body = c.post(URL).text
    assert "<script" not in body
    assert "&lt;script&gt;" in body


def test_the_ai_answer_is_also_redacted(client):
    """模型答案可能逐字引用了带口令的日志行。"""
    body = client.post(URL, json={
        "ai_answer": "日志里写着 password=hunter2，建议重启",
    }).text
    assert "hunter2" not in body


def test_a_pod_with_no_logs_says_so(client):
    c = _client(pod=_pod(), logs=[])
    assert "没有可读的日志行" in c.post(URL).text


def test_an_unreadable_section_says_missing_not_empty():
    """「读不到」不是「没有」——事件读失败时那一节要明说。"""
    c = _client(pod=_pod(), fail=("events",))
    body = c.post(URL).text
    assert "未包含" in body
    assert "没有事件" not in body


def test_the_export_never_mutates_the_cluster(client):
    """POST 只带一段可选文本 —— 它不改集群。

    动词是 POST 只因为那段 AI 结论不该出现在 URL 里（进 access log）。
    """
    r = client.post(URL)
    assert r.status_code == 200


def test_a_get_with_query_answer_is_not_accepted(client):
    """AI 结论只能走请求体 —— 放进 query 会先写进访问日志。"""
    assert client.get(URL).status_code in (404, 405)


def test_the_export_needs_evidence_export_permission(client, monkeypatch):
    """没有 evidence.export 的被拒。"""
    from app.interface.api.v1 import dependencies as deps

    async def only_pods_read(_request, _uc):
        return _perms("pods.read")

    monkeypatch.setattr(deps, "effective_permissions_for",
                        only_pods_read)
    r = client.post(URL)
    assert r.status_code == 403, r.text


def test_without_pods_logs_the_log_section_is_absent_but_declared(client, monkeypatch):
    """持 evidence.export 但不持 pods.logs：日志那一节写明没权限，不说「没日志」。"""
    from app.interface.api.v1 import dependencies as deps

    async def export_only(_request, _uc):
        return _perms("evidence.export", "pods.read", "events.read")

    # 路由模块自己 import 了 effective_permissions_for，所以要同时打它。
    from app.interface.api.v1.routes import evidence as ev

    monkeypatch.setattr(deps, "effective_permissions_for", export_only)
    monkeypatch.setattr(ev, "effective_permissions_for", export_only)
    c = _client(pod=_pod(), logs=[_entry("should-not-appear")])
    body = c.post(URL).text
    assert "should-not-appear" not in body
    assert "没有 pods.logs 权限" in body


def test_the_log_section_is_present_with_pods_logs(client, monkeypatch):
    from app.interface.api.v1 import dependencies as deps

    async def all_read(_request, _uc):
        return _perms("evidence.export", "pods.logs", "pods.read")

    from app.interface.api.v1.routes import evidence as ev

    monkeypatch.setattr(deps, "effective_permissions_for", all_read)
    monkeypatch.setattr(ev, "effective_permissions_for", all_read)
    assert "hello world" in client.post(URL).text
