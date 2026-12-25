"""粘贴片段分析端点 —— 证据链路与 Pod 分析一致，只是没有 Pod 头。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.domain.entities.ai import AIAnalysisResult, AIProviderConfig
from app.infrastructure.auth.session import DEV_TOKEN
from app.infrastructure.cache.ttl_cache import invalidate_scope
from app.interface.api.v1.dependencies import ai_repo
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
