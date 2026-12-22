"""Analyze routes map provider failures to safe, actionable HTTP errors."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.ai import AIProviderConfig
from app.infrastructure.ai.providers.litellm_provider import LLMProviderError, LLMTimeoutError
from app.infrastructure.auth.session import DEV_TOKEN
from app.infrastructure.cache.ttl_cache import invalidate_scope
from app.interface.api.v1.dependencies import ai_repo
from app.main import app

_CFG = AIProviderConfig(
    id=1, name="local", provider="ollama", model="qwen2.5", api_key="", enabled=True,
)
_PAYLOAD = {"provider_id": 1, "question": "why", "log_lines": ["ERROR boom"]}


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
        result = await self._analyze(cfg, req)
        yield result.answer


def _client(analyze_impl) -> TestClient:
    app.dependency_overrides[ai_repo] = lambda: _Repo(analyze_impl)
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clear_caches():
    invalidate_scope(DEV_TOKEN)
    yield
    app.dependency_overrides.clear()
    invalidate_scope(DEV_TOKEN)


def _error(code: str, message: str):
    async def fail(cfg, req):
        raise LLMProviderError(code, message)

    return fail


def test_auth_error_is_502_with_actionable_detail():
    r = _client(_error("auth", "模型鉴权失败：请检查 API Key 与模型地址")).post(
        "/api/v1/ai/analyze/ns/pod", json=_PAYLOAD,
    )
    assert r.status_code == 502
    assert "API Key" in r.json()["detail"]


def test_context_length_is_400():
    r = _client(_error("context_length", "输入超出模型上下文上限，请减小日志片段")).post(
        "/api/v1/ai/analyze/ns/pod", json=_PAYLOAD,
    )
    assert r.status_code == 400
    assert "上下文" in r.json()["detail"]


def test_timeout_is_504():
    async def slow(cfg, req):
        raise LLMTimeoutError("slow")

    r = _client(slow).post("/api/v1/ai/analyze/ns/pod", json=_PAYLOAD)
    assert r.status_code == 504


def test_unclassified_provider_failure_is_safe_502():
    async def boom(cfg, req):
        raise RuntimeError("upstream echoed sk-super-secret and log lines")

    r = _client(boom).post("/api/v1/ai/analyze/ns/pod", json=_PAYLOAD)
    assert r.status_code == 502
    assert "sk-super-secret" not in r.text


def test_stream_error_frame_uses_the_same_mapping():
    r = _client(_error("rate_limit", "模型限流或额度不足，请稍后重试或检查账户额度")).post(
        "/api/v1/ai/analyze/ns/pod/stream", json=_PAYLOAD,
    )
    assert r.status_code == 200
    assert "模型限流" in r.text
    assert "event: error" in r.text
