"""写 AI 模型配置也要有预算。

**这些路由不发外网请求** —— 写一个 provider 只动数据库。所以这条限流挡的
不是「花钱」，是另外两件事：

- **行数无上限**：每个 POST 落一行，脚本可以一直写，库就一直涨。
- **把当前模型反复切走**：保存一个 enabled 的 provider 会停用其它的
  （单选规则），于是 AI 面板上正在用的模型被反复换掉。

模型调用那条路（`/ai/analyze`）早就有预算了；provider 的写路由
一直没有，于是它们成了绕过那条预算的路 —— 不是花钱的路，但是「让面板一直
在换模型」的路。
"""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.interface.api.v1.dependencies import ai_repo
from app.interface.api.v1.routes import ai as ai_routes
from app.main import app


class _FakeProviderRepo:
    """A provider store that accepts everything.

    The limiter runs before the handler, so the calls still count even
    when the handler would fail — which is the point: the budget is spent
    by the ATTEMPT, not by the success.
    """

    def __init__(self):
        self.rows = {}
        self._next = 1

    async def list_providers(self):
        return list(self.rows.values())

    async def get_provider(self, pid):
        return self.rows.get(pid)

    async def add_provider(self, cfg):
        from dataclasses import replace
        cfg = replace(cfg, id=self._next)
        self._next += 1
        self.rows[cfg.id] = cfg
        return cfg

    async def update_provider(self, cfg):
        self.rows[cfg.id] = cfg
        return cfg

    async def remove_provider(self, pid):
        return self.rows.pop(pid, None) is not None

    async def set_default(self, pid):
        return self.rows[pid]

    async def enable_provider(self, pid):
        return self.rows[pid]

    async def disable_provider(self, pid):
        return self.rows[pid]

    async def analyze(self, cfg, req):
        raise NotImplementedError

    async def stream_analyze(self, cfg, req):
        raise NotImplementedError
        yield  # pragma: no cover


@pytest.fixture
def client():
    app.dependency_overrides[ai_repo] = lambda: _FakeProviderRepo()
    yield TestClient(app)
    app.dependency_overrides.clear()


PROVIDER = {
    "name": "local",
    "provider": "ollama",
    "model": "qwen3",
    "api_base": "http://127.0.0.1:11434",
}


def test_the_provider_writes_stop_after_the_limit(client):
    for _ in range(ai_routes._PROVIDER_MAX_PER_MINUTE):
        r = client.post("/api/v1/ai/providers", json=PROVIDER)
        assert r.status_code != 429, r.text

    r = client.post("/api/v1/ai/providers", json=PROVIDER)
    assert r.status_code == 429, r.text


def test_the_delete_route_is_limited_too(client):
    """删除也在预算里 —— 否则它是绕过写限流的一条路。"""
    for _ in range(ai_routes._PROVIDER_MAX_PER_MINUTE):
        client.post("/api/v1/ai/providers", json=PROVIDER)

    r = client.delete("/api/v1/ai/providers/1")
    assert r.status_code == 429, r.text


def test_the_limit_does_not_touch_the_read_route(client):
    """读 provider 列表不受写预算影响 —— 面板要能读。"""
    for _ in range(ai_routes._PROVIDER_MAX_PER_MINUTE):
        client.post("/api/v1/ai/providers", json=PROVIDER)

    r = client.get("/api/v1/ai/providers")
    assert r.status_code == 200, r.text


def test_the_provider_budget_is_separate_from_the_model_call_budget(client):
    """两条预算是分开的。

    用光了模型调用的额度，不该让面板连配置都改不了。
    """
    for _ in range(ai_routes._AI_MAX_PER_MINUTE):
        ai_routes._ai_rate_limited("shared")
    assert ai_routes._ai_rate_limited("shared") is True
    assert ai_routes._provider_rate_limited("shared") is False


def test_the_provider_budget_is_keyed_on_the_session():
    """同模型调用那条路一样：按 session token，不按 username。

    username 是登录的人自己填的（token 插件接受任何名字），按它算预算的话，
    重新登录一次就能拿到一份新的。
    """
    ai_routes._provider_calls.clear()
    for _ in range(ai_routes._PROVIDER_MAX_PER_MINUTE):
        assert ai_routes._provider_rate_limited("session-a") is False
    assert ai_routes._provider_rate_limited("session-a") is True
    # 另一个 session 有自己的预算。
    assert ai_routes._provider_rate_limited("session-b") is False


def test_an_idle_provider_bucket_is_dropped():
    """否则每个写过 provider 的 session 都在进程里留一条记录。"""
    ai_routes._provider_calls.clear()
    ai_routes._provider_calls["session-x"] = [time.monotonic() - 3600]

    ai_routes._provider_rate_limited("session-x")

    kept = ai_routes._provider_calls["session-x"]
    assert len(kept) == 1
    assert kept[0] > time.monotonic() - 60


def test_stale_buckets_are_swept_when_many_sessions_accumulate():
    """One-shot session tokens must not fill the in-process bucket dict."""
    ai_routes._provider_calls.clear()
    now = time.monotonic()
    for i in range(100):
        ai_routes._provider_calls[f"stale-{i}"] = [now - 3600]
    ai_routes._provider_calls["live"] = [now]

    assert ai_routes._provider_rate_limited("fresh") is False

    assert not any(k.startswith("stale-") for k in ai_routes._provider_calls)
    assert "live" in ai_routes._provider_calls
    assert "fresh" in ai_routes._provider_calls
