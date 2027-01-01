"""Integration tests for FastAPI HTTP layer.

Override DI with fake repositories — no K8s SDK, no DB, no network.
"""
import re
from dataclasses import replace
from datetime import datetime, timezone
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app.application.dto import LogStreamParams
from app.application.use_cases.favorites import FavoriteUseCases
from app.domain.entities.ai import AIAnalysisResult, AIProviderConfig, Favorite
from app.domain.entities.resources import (
    Container, K8sEvent, LogEntry, Namespace, Node, Pod,
)
from app.domain.value_objects.primitives import LabelSelector, ResourceRef
from app.infrastructure.auth.session import DEV_TOKEN
from app.infrastructure.cache.ttl_cache import invalidate_scope
from app.interface.api.v1.dependencies import ai_repo, favorite_uc, k8s_repo
from app.main import app


# ── In-memory adapters ──────────────────────────────────────────────────────
class FakeK8s:
    def __init__(self) -> None:
        self.pods = [
            Pod(name="p1", namespace="default", phase="Running", node="n1",
                pod_ip="10.0.0.1", age_seconds=60, created_at=None,
                containers=[Container(name="app", image="x", ready=True, state="running", restart_count=0)]),
        ]
        self.namespaces = [Namespace(name="default", status="Active", labels={}, age_seconds=3600)]
        self.nodes = [Node(name="n1", status="Ready", roles=("worker",), kubelet_version="v1.30",
                            os_image="Ubuntu", cpu_capacity="4", memory_capacity="8Gi",
                            cpu_allocatable="3", memory_allocatable="7Gi",
                            pod_count=1, age_seconds=86400)]
        self.events = [
            K8sEvent(name="e1", namespace="default", type="Warning", reason="BackOff",
                     message="oops", involved_kind="Pod", involved_name="p1",
                     count=2, first_seen="2024-01-01T00:00:00Z",
                     # Recent: the dashboard's alert counter is windowed
                     # (5 minutes) so its number matches the label beside
                     # it. A pinned date would fall outside the window.
                     last_seen=datetime.now(timezone.utc).isoformat()),
        ]
        self.log_lines = ["INFO x", "ERROR y", "DEBUG z"]
        # What the last `read_logs` was asked for — the endpoint test
        # asserts the `previous` flag actually reaches the read path.
        self.last_previous = False

    async def list_clusters(self):
        return []

    def current_cluster(self):
        return "default"

    async def list_namespaces(self, cluster):
        return self.namespaces

    async def list_pods(self, cluster, namespace, label_selector: LabelSelector, search, status):
        return self.pods

    async def get_pod(self, ref: ResourceRef):
        return next(p for p in self.pods if p.name == ref.name)

    async def list_events(self, cluster, namespace, involved_name, limit):
        return self.events

    async def list_nodes(self, cluster):
        return self.nodes

    async def read_logs(self, ref, container, tail_lines, since, previous=False):
        self.last_previous = previous
        if since:
            # honour the adapter contract: garbage `since` raises ValueError
            from app.infrastructure.k8s.adapter import _since_to_seconds
            _since_to_seconds(since)
        return [LogEntry(timestamp="", content=l, container=container or "") for l in self.log_lines[:tail_lines]]

    def stream_logs(self, ref, container, tail_lines, stop_event=None) -> Iterator[LogEntry]:
        return iter([LogEntry(timestamp="", content=l, container=container or "") for l in self.log_lines])


class FakeAIProviderRepo:
    def __init__(self) -> None:
        self._id = 0
        self._store: dict[int, AIProviderConfig] = {}

    async def list_providers(self): return list(self._store.values())
    async def get_provider(self, pid): return self._store.get(pid)
    async def add_provider(self, cfg):
        self._id += 1
        saved = replace(cfg, id=self._id)
        self._store[self._id] = saved
        return saved
    async def update_provider(self, cfg):
        self._store[cfg.id] = cfg
        return cfg
    async def remove_provider(self, pid):
        return self._store.pop(pid, None) is not None
    async def set_default(self, pid):
        self._store[pid] = replace(self._store[pid], is_default=True)
        return self._store[pid]
    async def enable_provider(self, pid):
        for row in self._store.values():
            self._store[row.id] = replace(row, enabled=False)
        self._store[pid] = replace(self._store[pid], enabled=True)
        return self._store[pid]
    async def disable_provider(self, pid):
        self._store[pid] = replace(self._store[pid], enabled=False)
        return self._store[pid]

    # The last request the fake provider received. Tests assert on it:
    # a provider that answers "diagnostic for p1" regardless of the request
    # cannot tell whether the evidence actually reached the prompt.
    last_request = None

    async def analyze(self, cfg, req):
        FakeAIProviderRepo.last_request = req
        return AIAnalysisResult(
            answer=f"diagnostic for {req.pod_ref.name}",
            model=cfg.model, latency_ms=12, input_tokens=5, output_tokens=3,
        )

    async def stream_analyze(self, cfg, req):
        FakeAIProviderRepo.last_request = req
        # Mirrors a provider's token-by-token delivery.
        for piece in ("diagnostic ", "for ", req.pod_ref.name or "the cluster"):
            yield piece


class FakeFavRepo:
    def __init__(self) -> None:
        self._id = 0
        self._store: dict[int, Favorite] = {}

    async def list(self, owner: str):
        return sorted(
            (f for f in self._store.values() if f.owner == owner),
            key=lambda f: f.id or 0, reverse=True,
        )

    async def add(self, fav):
        self._id += 1
        saved = replace(fav, id=self._id)
        self._store[self._id] = saved
        return saved

    async def remove(self, fav_id: int, owner: str):
        row = self._store.get(fav_id)
        if row is None or row.owner != owner:
            return False
        del self._store[fav_id]
        return True


# ── Fixtures ────────────────────────────────────────────────────────────────
@pytest.fixture(autouse=True)
def _clear_caches():
    # These tests all authenticate as the shared dev session, so one scope
    # covers every cache they can populate.
    invalidate_scope(DEV_TOKEN)
    yield
    invalidate_scope(DEV_TOKEN)


@pytest.fixture
def client():
    fake_k8s = FakeK8s()
    fake_fav = FakeFavRepo()
    fake_ai = FakeAIProviderRepo()

    app.dependency_overrides[k8s_repo] = lambda: fake_k8s  # k8s_repo now takes a Session via Depends, but the override replaces it wholesale — a zero-arg lambda keeps FastAPI from trying to bind the Session as a query param.
    app.dependency_overrides[ai_repo] = lambda: fake_ai
    app.dependency_overrides[favorite_uc] = lambda: FavoriteUseCases(fake_fav)

    yield TestClient(app)
    app.dependency_overrides.clear()


# ── Tests ──────────────────────────────────────────────────────────────────
def test_health(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_list_pods(client):
    r = client.get("/api/v1/pods")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1
    assert body["items"][0]["name"] == "p1"


def test_pod_detail(client):
    r = client.get("/api/v1/pods/default/p1")
    assert r.status_code == 200
    assert r.json()["phase"] == "Running"


def test_pod_detail_maps_entity_fields(client):
    """regression: restart_count / age / owner used to silently serialize as
    0 / None / None (DTO field names didn't match the entity)."""
    r = client.get("/api/v1/pods/default/p1")
    body = r.json()
    assert body["restart_count"] == 0
    assert body["age"] == "1m"


def test_dashboard(client):
    r = client.get("/api/v1/pods/stats")
    assert r.status_code == 200
    body = r.json()
    assert body["total_pods"] == 1
    assert body["warning_events"] == 1


def test_list_events(client):
    r = client.get("/api/v1/events")
    assert r.status_code == 200
    assert r.json()[0]["type"] == "Warning"


def test_history_logs_classified(client):
    r = client.get("/api/v1/pods/default/p1/logs?tail_lines=10")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3
    assert [i["severity"] for i in body["items"]] == ["info", "error", "debug"]


def test_history_logs_rejects_bad_since(client):
    r = client.get("/api/v1/pods/default/p1/logs?since=not-a-time")
    assert r.status_code == 400


def test_favorite_lifecycle(client):
    r = client.post("/api/v1/favorites", json={"resource_type": "pod", "name": "p1", "namespace": "default"})
    assert r.status_code == 201
    fid = r.json()["id"]
    assert fid == 1

    r2 = client.get("/api/v1/favorites")
    assert r2.status_code == 200
    assert len(r2.json()) == 1

    r3 = client.delete(f"/api/v1/favorites/{fid}")
    assert r3.status_code == 204
    assert client.get("/api/v1/favorites").json() == []


def test_favorite_invalid_resource_type(client):
    r = client.post("/api/v1/favorites", json={"resource_type": "bogus", "name": "x"})
    assert r.status_code == 422


def test_favorite_missing_namespace_for_pod(client):
    r = client.post("/api/v1/favorites", json={"resource_type": "pod", "name": "p1"})
    assert r.status_code == 400


def test_ai_provider_create_and_analyze(client):
    r = client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    assert r.status_code == 201
    body = r.json()
    assert body["api_key_masked"].startswith("***") or body["api_key_masked"].startswith("sk-a")
    assert "sk-abc" not in body["api_key_masked"]  # secret never echoed

    r2 = client.post(
        "/api/v1/ai/analyze/default/p1",
        json={"provider_id": 1, "log_lines": ["ERROR oops"], "question": "why?"},
    )
    assert r2.status_code == 200
    out = r2.json()
    assert "diagnostic" in out["answer"]
    assert out["model"] == "gpt-4o-mini"


def test_ai_analyze_answers_from_a_context_block(client):
    """带着证据提问：context 通路。

    集群级提问已下线，但「带证据提问」这条通路还在 —— 事件原文就走它。
    """
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })

    r2 = client.post("/api/v1/ai/analyze/default/p1", json={
        "provider_id": 1,
        "question": "these events say what?",
        "context": "# Events: 1\n- Warning OOMKilled: the container was killed",
        "context_is_user_supplied": True,
    })
    assert r2.status_code == 200
    out = r2.json()
    assert "diagnostic" in out["answer"]
    assert out["model"] == "gpt-4o-mini"

    # **证据真的到了模型那里。**
    #
    # 以前这条断言只查返回体，而 fake provider 无论收到什么都回一句
    # "diagnostic for p1" —— 于是「路由把 context 丢了」这种回归完全查
    # 不出来：答案照样 200，照样有内容，只是模型什么都没看见。
    req = FakeAIProviderRepo.last_request
    assert req is not None
    assert req.context == "# Events: 1\n- Warning OOMKilled: the container was killed"
    # 自带的证据必须被标成「读者带来的数据」，而不是核实过的集群状态。
    assert req.context_is_user_supplied is True


def test_ai_analyze_stream_emits_the_answer_as_it_arrives(client):
    """The streaming route delivers the text in pieces, not in one blob.

    A 500-line analysis regularly runs past the provider's hard timeout;
    streamed, the reader keeps what the model already wrote.
    """
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })

    with client.stream("POST", "/api/v1/ai/analyze/default/p1/stream", json={
        "provider_id": 1,
        "question": "these events say what?",
        "context": "# Events: 1\n- Warning OOMKilled: the container was killed",
        "context_is_user_supplied": True,
    }) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers.get("content-type", "")
        body = "".join(resp.iter_text())
    assert "event: delta" in body
    assert "event: done" in body

    # The streaming route must carry the evidence to the model too.
    #
    # The non-streaming route has the same assertion; without it, a
    # regression that drops `context` on the streaming path (the path the
    # panel actually uses) passes the whole suite.
    req = FakeAIProviderRepo.last_request
    assert req is not None
    assert req.context == "# Events: 1\n- Warning OOMKilled: the container was killed"
    assert req.context_is_user_supplied is True


def test_ai_analyze_stream_rejects_a_disabled_provider_before_the_response(client):
    """A bad provider is a 400, not a stream that dies halfway through."""
    r = client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
        "enabled": False,
    })
    assert r.status_code == 201

    r2 = client.post("/api/v1/ai/analyze/default/p1/stream", json={
        "provider_id": 1,
        "question": "these events say what?",
        "context": "# Events: 1\n- Warning OOMKilled: the container was killed",
    })
    assert r2.status_code == 400


def test_ai_analyze_rejects_a_request_with_no_evidence(client):
    """没有证据就不能问 —— 那样模型只能凭问题里的字编答案。

    两份证据都空时，provider 会按「没有 context」的分支走，于是模型
    收到一个空日志片段，问题里的字就是它仅有的依据 —— 那正是关于集群的
    假事实。所以路由要在发出请求前拒掉。
    """
    r = client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    assert r.status_code == 201

    r2 = client.post("/api/v1/ai/analyze/default/p1", json={
        "provider_id": 1, "question": "which pod is restarting?",
        "log_lines": [], "context": "",
    })
    assert r2.status_code in (400, 422)


def test_the_cluster_ask_endpoints_are_gone(client):
    """集群级提问已下线，两个端点都不该再存在。"""
    for path in ("/api/v1/ai/ask", "/api/v1/ai/ask/stream"):
        r = client.post(path, json={
            "provider_id": 1, "question": "q", "context": "c",
        })
        assert r.status_code in (404, 405), path


def test_ai_single_active_enforced(client):
    """启用是单选，配置不是。

    第二个启用的模型**能存下**，并接管启用 —— 以前的 409 把「配好一个新
    模型」变成一道坎，而配模型的人显然是想用它。
    """
    r1 = client.post("/api/v1/ai/providers", json={
        "name": "A", "provider": "openai", "model": "m", "api_key": "k", "enabled": True,
    })
    assert r1.status_code == 201
    r2 = client.post("/api/v1/ai/providers", json={
        "name": "B", "provider": "openai", "model": "m", "api_key": "k", "enabled": True,
    })
    assert r2.status_code == 201

    listed = client.get("/api/v1/ai/providers").json()
    assert {p["name"] for p in listed} == {"A", "B"}
    # 只有一个在用 —— B 接管了。
    enabled = [p["name"] for p in listed if p["enabled"]]
    assert enabled == ["B"]


def test_favorites_are_scoped_to_their_owner(client):
    """A favorite belongs to the user who made it: another user must not
    see it, and must not be able to delete it by guessing its id."""
    from app.infrastructure.auth import session as session_store
    from app.infrastructure.auth.plugins.base import Identity

    r = client.post(
        "/api/v1/favorites",
        json={"resource_type": "pod", "name": "p1", "namespace": "default"},
    )
    assert r.status_code == 201
    fav_id = r.json()["id"]

    other = TestClient(app)
    token = session_store.create_session("token", Identity(username="bob"), 60).token
    other.cookies.set("culprit_session", token)

    assert other.get("/api/v1/favorites").json() == []
    assert other.delete(f"/api/v1/favorites/{fav_id}").status_code == 404
    # The owner's list still has it.
    assert len(client.get("/api/v1/favorites").json()) == 1


def test_ai_analyze_stream_announces_what_it_redacted(client):
    """流开始前先发 `evidence` 帧：遮蔽了几处、哪几行变了。

    读者问的从来不是「你有没有遮蔽」，而是「你遮蔽了什么」—— 那个数要能
    当场核对。
    """
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    with client.stream("POST", "/api/v1/ai/analyze/default/p1/stream", json={
        "provider_id": 1,
        "question": "why?",
        "log_lines": ["INFO starting", "password=hunter2 connecting", "done"],
    }) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())

    assert "event: evidence" in body
    # 证据帧在答案之前 —— 角标的坐标系要先就位。
    assert body.index("event: evidence") < body.index("event: delta")

    import json as _json
    m = re.search(r"event: evidence\s*\ndata:\s*(.*)", body)
    assert m, body[:500]
    payload = _json.loads(m.group(1))
    assert payload["redacted_count"] == 1
    # 索引 1 是**客户端发来的那份列表**里的下标（0-based）—— 第 2 行。
    assert payload["masked_lines"] == {"1": "password=*** connecting"}

    # 模型真的没收到明文。
    req = FakeAIProviderRepo.last_request
    assert req is not None
    assert "hunter2" not in "\n".join(req.log_lines)


def test_ai_analyze_stream_sends_no_masked_lines_when_the_log_is_clean(client):
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    with client.stream("POST", "/api/v1/ai/analyze/default/p1/stream", json={
        "provider_id": 1,
        "question": "why?",
        "log_lines": ["INFO starting", "ERROR OOMKilled container web"],
    }) as resp:
        body = "".join(resp.iter_text())

    import json as _json
    m = re.search(r"event: evidence\s*\ndata:\s*(.*)", body)
    assert m, body[:500]
    payload = _json.loads(m.group(1))
    assert payload["redacted_count"] == 0
    assert payload["masked_lines"] == {}


def test_ai_analyze_reports_the_redaction_count_in_the_response(client):
    """非流式那条路也要报数（`/ai/analyze` 仍然是对外的 API）。"""
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    r = client.post("/api/v1/ai/analyze/default/p1", json={
        "provider_id": 1,
        "question": "why?",
        "log_lines": ["password=hunter2", "token=abcdef123456"],
    })
    assert r.status_code == 200, r.text
    assert r.json()["redacted_count"] == 2


# ── target_kind：单 Pod 还是工作负载（多个 Pod 的行）────────────────────
#
# 聚合日志的行来自一个工作负载的**多个** Pod。路由以前永远造一个
# `ResourceRef(kind="Pod")`，于是发给模型的 prompt 头写成 `# Pod: ns/name`
# —— 模型会把几个副本的输出当成一个 Pod 说的。请求里多一个 target_kind：
# 空 = Pod（与以前一样），四个工作负载类型 = 多 Pod。


def test_ai_analyze_accepts_a_workload_target_kind(client):
    """target_kind="Deployment" → 请求里的 kind 就是 Deployment，不是 Pod。"""
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    r = client.post("/api/v1/ai/analyze/default/web", json={
        "provider_id": 1,
        "question": "why?",
        "log_lines": ["[web-0/app] boom", "[web-1/app] boom"],
        "target_kind": "Deployment",
    })
    assert r.status_code == 200, r.text
    req = FakeAIProviderRepo.last_request
    assert req is not None
    assert req.pod_ref.kind == "Deployment"
    assert req.pod_ref.name == "web"


def test_ai_analyze_stream_accepts_a_workload_target_kind(client):
    """流式那条路同样要把 kind 带进去 —— 它不是非流式的副本。"""
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    with client.stream("POST", "/api/v1/ai/analyze/default/web/stream", json={
        "provider_id": 1,
        "question": "why?",
        "log_lines": ["[web-0/app] boom"],
        "target_kind": "StatefulSet",
    }) as resp:
        assert resp.status_code == 200
        resp.read()
    req = FakeAIProviderRepo.last_request
    assert req is not None
    assert req.pod_ref.kind == "StatefulSet"


def test_ai_analyze_rejects_an_unknown_target_kind(client):
    """认不出的 kind 是 400 —— 不能让 prompt 头说一句不存在的对象。"""
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    r = client.post("/api/v1/ai/analyze/default/web", json={
        "provider_id": 1,
        "question": "why?",
        "log_lines": ["boom"],
        "target_kind": "Bogus",
    })
    assert r.status_code == 400, r.text
    assert "Deployment" in r.json()["detail"]
    # 流式那条路同一个校验。
    r2 = client.post("/api/v1/ai/analyze/default/web/stream", json={
        "provider_id": 1,
        "question": "why?",
        "log_lines": ["boom"],
        "target_kind": "Bogus",
    })
    assert r2.status_code == 400, r2.text


def test_ai_analyze_without_target_kind_is_still_a_pod(client):
    """不传 target_kind = 以前的请求：kind 就是 Pod。"""
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    r = client.post("/api/v1/ai/analyze/default/p1", json={
        "provider_id": 1, "question": "why?", "log_lines": ["boom"],
    })
    assert r.status_code == 200, r.text
    req = FakeAIProviderRepo.last_request
    assert req is not None
    assert req.pod_ref.kind == "Pod"
    assert req.pod_ref.name == "p1"


# ── 上下文降噪 ──────────────────────────────────────────────────────────────


def test_ai_analyze_folds_adjacent_repeats_before_sending_to_the_model(client):
    """500 行同样的 `connection refused` 折成一行 + (x500)。"""
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    r = client.post("/api/v1/ai/analyze/default/p1", json={
        "provider_id": 1, "question": "why?",
        "log_lines": ["dial tcp 10.0.0.1:80: connection refused"] * 500,
    })
    assert r.status_code == 200, r.text
    assert r.json()["denoised_count"] == 499
    req = FakeAIProviderRepo.last_request
    assert req is not None
    assert len(req.log_lines) == 1
    assert "(x500)" in req.log_lines[0]


def test_ai_analyze_does_not_fold_distinct_lines(client):
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    r = client.post("/api/v1/ai/analyze/default/p1", json={
        "provider_id": 1, "question": "why?",
        "log_lines": ["INFO starting", "ERROR OOMKilled", "done"],
    })
    assert r.status_code == 200, r.text
    assert r.json()["denoised_count"] == 0
    req = FakeAIProviderRepo.last_request
    assert req is not None
    assert len(req.log_lines) == 3


def test_the_evidence_frame_carries_the_collapsed_records(client):
    """流开始前告诉读者：折了几行、折在哪 —— 坐标才能对上。"""
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    with client.stream("POST", "/api/v1/ai/analyze/default/p1/stream", json={
        "provider_id": 1, "question": "why?",
        "log_lines": ["boom", "boom", "ok", "boom", "boom", "boom"],
    }) as resp:
        body = "".join(resp.iter_text())

    import json as _json
    m = re.search(r"event: evidence\s*\ndata:\s*(.*)", body)
    assert m, body[:500]
    payload = _json.loads(m.group(1))
    # 第一段 2 行折在 index 0，第二段 3 行折在 index 3。
    assert payload["denoised_count"] == 3
    assert sorted(payload["collapsed"]) == [[0, 2], [3, 3]]


def test_denoise_still_redacts_and_still_reports_the_count(client):
    """降噪之后再遮蔽 —— 两条纪律都不回退。"""
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    with client.stream("POST", "/api/v1/ai/analyze/default/p1/stream", json={
        "provider_id": 1, "question": "why?",
        "log_lines": ["password=hunter2"] * 3,
    }) as resp:
        body = "".join(resp.iter_text())

    import json as _json
    m = re.search(r"event: evidence\s*\ndata:\s*(.*)", body)
    assert m, body[:500]
    payload = _json.loads(m.group(1))
    # 遮蔽了 3 处（每行一处）—— 降噪没有让计数回退。
    assert payload["redacted_count"] == 3
    # 折成一行，标记里能看到 3 次。
    assert "(x3)" in payload["masked_lines"]["0"] or "***" in payload["masked_lines"]["0"]
    req = FakeAIProviderRepo.last_request
    assert req is not None
    joined = "\n".join(req.log_lines)
    assert "hunter2" not in joined


def test_the_wire_reports_both_numbers_together(client):
    """`redacted_count` 与 `denoised_count` 一起回来 —— 读者两个都能核对。"""
    client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "is_default": True,
    })
    r = client.post("/api/v1/ai/analyze/default/p1", json={
        "provider_id": 1, "question": "why?",
        "log_lines": ["token=abc123"] * 4,
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["redacted_count"] == 4
    assert body["denoised_count"] == 3


# ── 每个模型的上下文窗口 ────────────────────────────────────────────────────
#
# 窗口决定「一次能发多少证据」。此前它是写死的字符预算，既不知道模型能装
# 128k 还是 8k，也不知道读者填的覆盖。这里是接口侧的契约：手动覆盖生效、
# 探测有来源、非法值被拒。


def test_an_unset_window_is_detected_and_labelled_auto(client):
    r = client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc",
    })
    assert r.status_code == 201, r.text
    body = r.json()
    # 没有填 → 从模型目录探测到 128k，来源说清楚是「自动」。
    assert body["context_window"] == 0
    assert body["context_window_effective"] == 128_000
    assert body["context_window_source"] == "auto"


def test_a_manual_window_wins_and_says_so(client):
    r = client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "context_window": 32_768,
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["context_window"] == 32_768
    assert body["context_window_effective"] == 32_768
    assert body["context_window_source"] == "manual"


def test_a_model_missing_from_the_catalog_falls_back_and_says_so(client):
    r = client.post("/api/v1/ai/providers", json={
        "name": "Local", "provider": "ollama", "model": "my-local-7b",
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["context_window_source"] == "fallback"
    assert body["context_window_effective"] == 8_192


def test_an_absurd_window_is_rejected_as_a_400(client):
    r = client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "context_window": 999_999_999,
    })
    assert r.status_code == 400, r.text
    assert "context_window" in r.json()["detail"]


def test_a_window_below_the_floor_is_rejected(client):
    r = client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "context_window": 64,
    })
    assert r.status_code == 400, r.text


def test_editing_keeps_the_window_when_the_form_round_trips_it(client):
    created = client.post("/api/v1/ai/providers", json={
        "name": "OpenAI", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "sk-abc", "context_window": 16_384,
    }).json()
    r = client.put(f"/api/v1/ai/providers/{created['id']}", json={
        "name": "OpenAI renamed", "provider": "openai", "model": "gpt-4o-mini",
        "api_key": "", "context_window": 16_384,
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["context_window"] == 16_384
    assert body["context_window_source"] == "manual"
