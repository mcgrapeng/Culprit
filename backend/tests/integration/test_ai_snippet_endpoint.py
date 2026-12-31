"""粘贴片段分析端点 —— 证据链路与 Pod 分析一致，只是没有 Pod 头。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.domain.entities.ai import AIAnalysisResult, AIProviderConfig
from app.infrastructure.auth.session import DEV_TOKEN
from app.infrastructure.cache.ttl_cache import invalidate_scope
from app.interface.api.v1.dependencies import ai_repo, k8s_repo
from app.main import app

_CFG = AIProviderConfig(
    id=1, name="local", provider="ollama", model="qwen2.5", api_key="", enabled=True,
)


class _Repo:
    def __init__(self):
        self.calls = []

    async def list_providers(self):
        return [_CFG]

    async def get_provider(self, pid):
        return _CFG if pid == 1 else None

    async def analyze(self, cfg, req):
        self.calls.append(req)
        return AIAnalysisResult(answer="root cause", model=cfg.model, latency_ms=5)

    async def stream_analyze(self, cfg, req):
        self.calls.append(req)
        yield "root "
        yield "cause"


def _client(repo):
    app.dependency_overrides[ai_repo] = lambda: repo
    return TestClient(app)


def test_a_pasted_snippet_is_analysed_with_the_snippet_header():
    repo = _Repo()
    client = _client(repo)
    try:
        r = client.post("/api/v1/ai/analyze-snippet", json={
            "provider_id": 1,
            "question": "why?",
            "log_lines": ["ERROR boom", "token=secret123"],
        })
    finally:
        app.dependency_overrides.clear()
        invalidate_scope(DEV_TOKEN)
    assert r.status_code == 200, r.text
    assert r.json()["answer"] == "root cause"
    req = repo.calls[-1]
    assert req.pod_ref.kind == "Snippet"
    assert req.pod_ref.namespace == ""
    # 遮蔽在服务端做 —— 粘贴的内容同样过一道。
    assert "secret123" not in req.log_lines[0]


def test_an_empty_snippet_is_rejected():
    client = _client(_Repo())
    try:
        r = client.post("/api/v1/ai/analyze-snippet", json={"provider_id": 1})
    finally:
        app.dependency_overrides.clear()
        invalidate_scope(DEV_TOKEN)
    assert r.status_code == 400


def test_the_streaming_snippet_route_sends_evidence_then_delta_then_done():
    repo = _Repo()
    client = _client(repo)
    try:
        r = client.post("/api/v1/ai/analyze-snippet/stream", json={
            "provider_id": 1,
            "question": "why?",
            "log_lines": ["ERROR boom"],
        })
    finally:
        app.dependency_overrides.clear()
        invalidate_scope(DEV_TOKEN)
    assert r.status_code == 200, r.text
    body = r.text
    assert "event: evidence" in body
    assert "event: delta" in body
    assert "event: done" in body


class _FakeK8s:
    """取证用的最小 k8s 替身：列 Pod + 读日志。"""

    def __init__(self, logs=()):
        self._logs = list(logs)
        self.read_calls: list[tuple] = []

    async def list_pods(self, cluster, namespace, label_selector, search, status):
        from app.domain.entities.resources import Pod

        return [Pod(name="web-1", namespace=namespace, phase="Running",
                    node="n1", pod_ip="10.0.0.1", age_seconds=60,
                    created_at=None, labels={})]

    async def read_logs(self, ref, container, tail_lines, since, previous=False,
                        until=None):
        from app.domain.entities.resources import LogEntry

        self.read_calls.append((ref.name, container, tail_lines, since))
        return [LogEntry(timestamp="2026-01-01T00:00:01Z", content=c,
                         container="app", severity="error") for c in self._logs]


def _client_with_k8s(repo, k8s):
    app.dependency_overrides[ai_repo] = lambda: repo
    app.dependency_overrides[k8s_repo] = lambda: k8s
    return TestClient(app)


def test_a_snippet_can_be_analysed_against_live_cluster_logs():
    """粘贴的片段来自工单 / 聊天记录 —— 读者常想拿集群里**现在的**日志对照。

    这条路此前拿不到任何服务端日志（取证只接在 `/ai/analyze/{ns}/{name}` 上）。
    """
    repo = _Repo()
    k8s = _FakeK8s(logs=["the cluster says this"])
    client = _client_with_k8s(repo, k8s)
    try:
        r = client.post("/api/v1/ai/analyze-snippet", json={
            "provider_id": 1,
            "question": "does the cluster agree?",
            "log_lines": ["pasted from a ticket"],
            "retrieval": {"namespace": "prod"},
        })
    finally:
        app.dependency_overrides.clear()
        invalidate_scope(DEV_TOKEN)
    assert r.status_code == 200, r.text
    assert k8s.read_calls, "取证没有触发集群读取"
    prompt = repo.calls[0].retrieval_prompt
    assert "the cluster says this" in prompt
    # 粘贴的那份照旧在（两份证据都在）。
    assert "pasted from a ticket" in "".join(repo.calls[0].log_lines)


def test_a_snippet_without_retrieval_reads_no_logs():
    repo = _Repo()
    k8s = _FakeK8s(logs=["must not be read"])
    client = _client_with_k8s(repo, k8s)
    try:
        r = client.post("/api/v1/ai/analyze-snippet", json={
            "provider_id": 1, "log_lines": ["pasted"],
        })
    finally:
        app.dependency_overrides.clear()
        invalidate_scope(DEV_TOKEN)
    assert r.status_code == 200, r.text
    assert repo.calls[0].retrieval_prompt == ""
    assert not k8s.read_calls, "没给 retrieval 就不该去读日志"


def test_a_bad_retrieval_input_on_a_snippet_is_a_400_before_any_read():
    repo = _Repo()
    k8s = _FakeK8s(logs=["x"])
    client = _client_with_k8s(repo, k8s)
    try:
        r = client.post("/api/v1/ai/analyze-snippet", json={
            "provider_id": 1,
            "log_lines": ["pasted"],
            "retrieval": {"namespace": "prod", "since": "not-a-window"},
        })
    finally:
        app.dependency_overrides.clear()
        invalidate_scope(DEV_TOKEN)
    assert r.status_code == 400, r.text
    assert not k8s.read_calls, "坏输入不该触发集群读取"


def test_the_streaming_snippet_route_fetches_too():
    repo = _Repo()
    k8s = _FakeK8s(logs=["streamed cluster evidence"])
    client = _client_with_k8s(repo, k8s)
    try:
        r = client.post("/api/v1/ai/analyze-snippet/stream", json={
            "provider_id": 1,
            "log_lines": ["pasted"],
            "retrieval": {"namespace": "prod"},
        })
    finally:
        app.dependency_overrides.clear()
        invalidate_scope(DEV_TOKEN)
    assert r.status_code == 200, r.text
    assert "streamed cluster evidence" in repo.calls[0].retrieval_prompt
    assert "event: delta" in r.text
