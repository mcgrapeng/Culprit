"""The saved-provider connectivity test: tiny probe, safe error mapping."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.ai import AIAnalysisResult, AIProviderConfig
from app.infrastructure.ai.providers.litellm_provider import LLMTimeoutError
from app.infrastructure.auth.session import DEV_TOKEN
from app.infrastructure.cache.ttl_cache import invalidate_scope
from app.interface.api.v1.dependencies import ai_repo
from app.main import app

_CFG = AIProviderConfig(
    id=1, name="local", provider="ollama", model="qwen2.5", api_key="",
)


class _Repo:
    def __init__(self, analyze_impl):
        self._analyze = analyze_impl

    async def list_providers(self):
        return [_CFG]

    async def get_provider(self, pid):
        return _CFG if pid == 1 else None

    async def analyze(self, cfg, req):
        return await self._analyze(cfg, req)

    async def stream_analyze(self, cfg, req):
        if False:  # pragma: no cover - empty async iterator
            yield ""


def _client(analyze_impl) -> TestClient:
    app.dependency_overrides[ai_repo] = lambda: _Repo(analyze_impl)
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clear_caches():
    invalidate_scope(DEV_TOKEN)
    yield
    app.dependency_overrides.clear()
    invalidate_scope(DEV_TOKEN)


def test_probe_returns_model_latency_and_answer():
    async def ok(cfg, req):
        assert req.question.startswith("Connectivity check")
        return AIAnalysisResult(answer="OK", model="qwen2.5", latency_ms=17)

    r = _client(ok).post("/api/v1/ai/providers/1/test")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["model"] == "qwen2.5"
    assert body["latency_ms"] == 17
    assert body["answer"] == "OK"


def test_unknown_provider_is_404_not_500():
    async def unused(cfg, req):  # pragma: no cover - never called
        return AIAnalysisResult(answer="", model="")

    r = _client(unused).post("/api/v1/ai/providers/999/test")
    assert r.status_code == 404


def test_provider_timeout_is_504():
    async def slow(cfg, req):
        raise LLMTimeoutError("slow")

    r = _client(slow).post("/api/v1/ai/providers/1/test")
    assert r.status_code == 504


def test_provider_failure_is_a_safe_502_without_leaking_secrets():
    async def bad(cfg, req):
        raise RuntimeError("upstream rejected key sk-super-secret and echoed logs")

    r = _client(bad).post("/api/v1/ai/providers/1/test")
    assert r.status_code == 502
    assert "sk-super-secret" not in r.text
    assert "API Key" in r.json()["detail"]
