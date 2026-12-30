"""Regression tests for the AI provider routes' error mapping.

Found by API fuzzing (schemathesis): the domain's validation ValueError and
the repository's LookupError used to escape the handlers and surface as 500s.
Bad input must be a 400 and a missing provider a 404 — the same contract the
ask endpoints and delete_provider already honour.
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app.infrastructure.auth.session import DEV_TOKEN
from app.infrastructure.cache.ttl_cache import invalidate_scope
from app.interface.api.v1.dependencies import ai_repo
from app.main import app


class _LookupErrorRepo:
    """Mirrors SQLAIProviderRepository's error contract without a DB."""

    async def list_providers(self):
        return []

    async def get_provider(self, pid):
        return None

    async def add_provider(self, cfg):
        return replace(cfg, id=1)

    async def update_provider(self, cfg):
        raise LookupError(f"ai provider {cfg.id} not found")

    async def remove_provider(self, pid):
        return False

    async def set_default(self, pid):
        raise LookupError(f"ai provider {pid} not found")

    async def analyze(self, cfg, req):
        raise NotImplementedError

    async def stream_analyze(self, cfg, req):
        raise NotImplementedError
        yield  # pragma: no cover


@pytest.fixture(autouse=True)
def _clear_caches():
    invalidate_scope(DEV_TOKEN)
    yield
    invalidate_scope(DEV_TOKEN)


@pytest.fixture
def client():
    app.dependency_overrides[ai_repo] = lambda: _LookupErrorRepo()
    yield TestClient(app)
    app.dependency_overrides.clear()


VALID = {"name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini", "api_key": "k"}


def test_add_provider_without_api_key_is_a_400_not_a_500(client):
    r = client.post("/api/v1/ai/providers", json={**VALID, "api_key": ""})
    assert r.status_code == 400
    assert "api_key" in r.json()["detail"]


def test_add_provider_without_provider_name_is_a_400(client):
    r = client.post("/api/v1/ai/providers", json={**VALID, "provider": ""})
    assert r.status_code == 400


def test_update_of_a_missing_provider_is_a_404_not_a_500(client):
    r = client.put("/api/v1/ai/providers/999", json=VALID)
    assert r.status_code == 404


def test_set_default_of_a_missing_provider_is_a_404_not_a_500(client):
    r = client.post("/api/v1/ai/providers/999/default")
    assert r.status_code == 404


def test_an_int64_overflow_id_is_a_422_not_a_500(client):
    # Found by fuzzing: DELETE with 2**64 + 1 overflowed sqlite's INTEGER
    # and surfaced as a 500.
    r = client.delete("/api/v1/ai/providers/18446744073709551617")
    assert r.status_code == 422


def test_analyze_provider_id_overflow_is_a_422(client):
    r = client.post("/api/v1/ai/analyze/default/web", json={
        "provider_id": 2**63, "log_lines": ["boom"],
    })
    assert r.status_code == 422


def test_analyze_oversized_question_and_log_line_are_422(client):
    r = client.post("/api/v1/ai/analyze/default/web", json={
        "provider_id": 1, "question": "x" * 4001, "log_lines": ["boom"],
    })
    assert r.status_code == 422
    r = client.post("/api/v1/ai/analyze/default/web", json={
        "provider_id": 1, "log_lines": ["x" * 8001],
    })
    assert r.status_code == 422


def test_analyze_history_turn_count_is_still_bounded(client):
    """轮数上限照旧守着传输（DTO 的 `max_length=8`）。

    这里是**唯一**该拒绝多轮历史的地方 —— 而它此前太紧：`answer` 上限 8000
    字符低于模型 `max_tokens`（8192 token）自己能产出的长度，于是读者第一轮
    拿到一份详尽分析、第二轮追问时就必然 422。
    """
    r = client.post("/api/v1/ai/analyze/default/web", json={
        "provider_id": 1, "log_lines": ["boom"],
        "history": [{"question": "q", "answer": "a"}] * 9,
    })
    assert r.status_code == 422


def test_analyze_accepts_a_long_answer_from_the_model(client):
    """模型能产出的最长回答必须能进 history —— 否则追问必然 422。

    `MAX_TOKENS_CEILING = 8192` token：中文约 8192 字符，英文约 32000。DTO 的
    answer 上限按 4 字符/token 留足，截断由 `AIUseCases._prepare_history` 做。
    """
    from app.domain.entities.ai import MAX_TOKENS_CEILING

    answer = "x" * (MAX_TOKENS_CEILING * 4)
    r = client.post("/api/v1/ai/analyze/default/web", json={
        "provider_id": 1, "log_lines": ["boom"],
        "history": [{"question": "q", "answer": answer}],
    })
    # 不是 422 —— 校验层不该拒绝一个合法的追问（其它状态码由 provider 决定）。
    assert r.status_code != 422, (
        f"模型能产出 {len(answer)} 字符的回答，追问不该被校验层拒绝"
    )


def test_analyze_rejects_a_history_answer_beyond_the_transport_ceiling(client):
    """传输上限仍然守着 —— 它只是不再低于模型自己的产出能力。"""
    r = client.post("/api/v1/ai/analyze/default/web", json={
        "provider_id": 1, "log_lines": ["boom"],
        "history": [{"question": "q", "answer": "x" * 32_769}],
    })
    assert r.status_code == 422
