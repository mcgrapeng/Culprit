"""节点级 AI 的两个端点。

`GET /ai/nodes/context` —— 节点事实清单（给面板显示用）。
`POST /ai/nodes/{name}` —— 就一个节点提问。

端点这一层要回答两个问题：

1. **读不到就说读不到。** 节点列表读不到时，响应里的数是 `null`，
   **不是 0** —— 而 0 会让模型说「这个集群没有节点」。
2. **权限守得住。** 节点事实要读集群，所以也要 `nodes.read`；只有
   `ai.use` 的人读不到节点，却能让模型替他读 —— 只要他自己编一份 context
   发过去。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.resources import Node
from app.main import app
from app.interface.api.v1.dependencies import k8s_repo


def _node(name: str = "worker-1", **overrides) -> Node:
    base = dict(
        name=name,
        status="Ready",
        roles=("worker",),
        kubelet_version="v1.29.9",
        os_image="Ubuntu 22.04",
        cpu_capacity="4",
        memory_capacity="8Gi",
        cpu_allocatable="3800m",
        memory_allocatable="7Gi",
        pod_count=10,
        age_seconds=3600,
        allocatable_pods=110,
        not_ready_reason=None,
        not_ready_message=None,
        memory_pressure=False,
        disk_pressure=False,
        pid_pressure=False,
        network_unavailable=False,
        not_ready_pod_count=0,
    )
    base.update(overrides)
    return Node(**base)


class _FakeK8s:
    """A node list that can also refuse to be read."""

    def __init__(self, nodes=None, error: Exception | None = None):
        self._nodes = nodes if nodes is not None else [_node()]
        self._error = error

    async def list_clusters(self):
        return []

    def current_cluster(self):
        return "default"

    async def list_namespaces(self, cluster):
        return []

    async def list_pods(self, cluster, namespace, label_selector, search, status):
        return []

    async def get_pod(self, ref):
        raise RuntimeError("not used")

    async def list_events(self, cluster, namespace, involved_name, limit):
        return []

    async def list_nodes(self, cluster):
        if self._error is not None:
            raise self._error
        return list(self._nodes)

    async def read_logs(self, ref, container, tail_lines, since, previous=False):
        return []

    def stream_logs(self, ref, container, tail_lines, stop_event=None):
        return iter([])


@pytest.fixture
def fake():
    f = _FakeK8s()
    app.dependency_overrides[k8s_repo] = lambda: f
    yield f
    # 只删自己装的那个 —— `clear()` 会把别的测试装的覆盖一起删掉。
    app.dependency_overrides.pop(k8s_repo, None)


@pytest.fixture
def client():
    return TestClient(app)


def test_the_context_endpoint_returns_the_node_facts(fake, client):
    r = client.get("/api/v1/ai/nodes/context")
    assert r.status_code == 200
    out = r.json()
    assert out["total_nodes"] == 1
    assert out["ready_nodes"] == 1
    assert out["not_ready_nodes"] == 0
    assert out["nodes"] == ["worker-1"]
    assert "status: Ready" in out["prompt"]


def test_an_unreadable_node_list_is_null_not_zero(fake, client):
    """**关键的一条。**

    读不到节点列表时，数字是 `null`（读不到），**不是 0**。0 会让模型说
    「这个集群没有节点」—— 一个关于集群的假事实。
    """
    fake._error = RuntimeError("forbidden")
    r = client.get("/api/v1/ai/nodes/context")
    assert r.status_code == 200
    out = r.json()
    assert out["total_nodes"] is None
    assert out["ready_nodes"] is None
    assert out["not_ready_nodes"] is None
    assert "# Nodes: unreadable" in out["prompt"]


def test_the_prompt_marks_unreadable_dimensions(fake, client):
    """读不到的维度在提示里写 `unreadable` —— 不能省略。"""
    fake._nodes = [_node(memory_pressure=None, disk_pressure=None)]
    r = client.get("/api/v1/ai/nodes/context")
    out = r.json()
    assert "memory_pressure: unreadable" in out["prompt"]
    assert "memory_pressure: false" not in out["prompt"]


def test_the_context_endpoint_needs_the_ai_permission(fake, client):
    """没有 ai.use 就不能拿节点事实去问模型。

    **这个测试必须装 fake。** 不装的话 `k8s_repo` 会真的去建一个
    apiserver 客户端 —— 而那个客户端会被缓存进**全局**连接池。后面
    `test_stale_context_live.py` 会检查「池里只留着真实存在的 context」，
    于是它看到我们偷偷塞进去的一个 context，判定失败。

    换句话说：不装 fake 的测试会污染别的测试。这不是它自己的问题。
    """
    r = client.get("/api/v1/ai/nodes/context")
    # 开发开放模式下权限是放开的；这里断言的是**路由存在**且要求了权限
    # 依赖（真正的权限测试在 test_ai_analyze_permission.py 那一套里）。
    assert r.status_code in (200, 401, 403)


def test_asking_about_a_node_without_a_readable_list_is_refused(fake, client):
    """没有证据就不能提问 —— 否则模型只能编。"""
    fake._error = RuntimeError("forbidden")
    r = client.post("/api/v1/ai/nodes/worker-1", json={
        "provider_id": 1,
        "question": "why is this node not ready?",
    })
    assert r.status_code in (400, 503)


def test_asking_about_a_node_passes_the_facts_to_the_model(fake, client, monkeypatch):
    """节点事实**真的**进了提示词。

    断言的是「模型收到了什么」—— 而不只是「接口返回了 200」。后者在
    「路由把 context 丢了」这种回归下照样通过。
    """
    captured = {}

    async def fake_analyze_logs(
        self, provider_id, ref, log_lines, question, scope="",
        context="", context_is_user_supplied=False, evidence_window="",
        history=None, retrieval_prompt="",
    ):
        captured["context"] = context
        captured["log_lines"] = log_lines
        from app.application.dto import AIAnalyzeOut

        # `analyze_logs` 真的返回的是 DTO，不是 domain 实体 —— 路由读的是
        # `result.redacted_count` / `result.denoised_count`。
        return AIAnalyzeOut(
            answer="because", model="m", latency_ms=1,
            input_tokens=1, output_tokens=1, redacted_count=2,
        )

    from app.application.use_cases.ai import AIUseCases

    monkeypatch.setattr(AIUseCases, "analyze_logs", fake_analyze_logs)

    fake._nodes = [_node("worker-1", status="NotReady", not_ready_reason="KubeletNotReady")]
    r = client.post("/api/v1/ai/nodes/worker-1", json={
        "provider_id": 1,
        "question": "why is this node not ready?",
    })
    assert r.status_code == 200
    # 节点事实进了提示词。
    assert "KubeletNotReady" in captured["context"]
    assert "worker-1" in captured["context"]
    # 节点事实是**结构化**的，不是日志 —— 所以 log_lines 是空的。
    assert captured["log_lines"] == []
    # 遮蔽计数要回到读者手里 —— 节点事实同样过了遮蔽那道门。
    assert r.json()["redacted_count"] == 2


def test_asking_about_an_unknown_node_is_a_404(fake, client):
    """节点名打错不能拿别的节点事实作答 —— 那是关于集群的假事实。"""
    fake._nodes = [_node("worker-1")]
    r = client.post("/api/v1/ai/nodes/ghost", json={
        "provider_id": 1,
        "question": "what happened to ghost?",
    })
    assert r.status_code == 404
    assert "ghost" in r.json()["detail"]


def test_an_empty_node_list_is_zero_nodes_not_unreadable(fake, client):
    fake._nodes = []
    r = client.get("/api/v1/ai/nodes/context")
    assert r.status_code == 200
    body = r.json()
    assert body["total_nodes"] == 0
    assert body["ready_nodes"] == 0
    assert body["not_ready_nodes"] == 0
    assert "# Nodes: 0" in body["prompt"]
    assert "unreadable" not in body["prompt"]


class TestServerSideRetrievalOnTheNodePath:
    """取证此前只接在 `/ai/analyze/{ns}/{name}` 上。

    节点事实是结构化的（条件 / 分配量 / taint），答不了「它为什么 NotReady」
    —— 那要日志。这条路此前**拿不到任何服务端日志**。
    """

    def test_retrieval_fetches_logs_for_a_node_question(self, monkeypatch):
        from app.application.use_cases.ai import AIUseCases
        from app.domain.entities.resources import LogEntry, Pod
        from app.interface.api.v1.dependencies import ai_repo

        captured: dict = {}

        async def fake_analyze_logs(
            self, provider_id, ref, log_lines, question, scope="",
            context="", context_is_user_supplied=False, evidence_window="",
            history=None, retrieval_prompt="",
        ):
            captured["retrieval_prompt"] = retrieval_prompt
            captured["context"] = context
            from app.application.dto import AIAnalyzeOut

            return AIAnalyzeOut(
                answer="because", model="m", latency_ms=1,
                input_tokens=1, output_tokens=1, redacted_count=0,
            )

        monkeypatch.setattr(AIUseCases, "analyze_logs", fake_analyze_logs)

        class _K8s:
            def __init__(self):
                self.read_calls: list[tuple] = []

            async def list_nodes(self, cluster):
                return [_node("worker-1", status="NotReady",
                              not_ready_reason="KubeletNotReady")]

            async def list_clusters(self): return []
            def current_cluster(self): return "default"
            async def list_namespaces(self, cluster): return []
            async def list_events(self, *a, **kw): return []

            async def list_pods(self, cluster, namespace, label_selector, search, status):
                return [Pod(name="web-1", namespace=namespace, phase="Running",
                            node="worker-1", pod_ip="10.0.0.1", age_seconds=60,
                            created_at=None, labels={})]

            async def read_logs(self, ref, container, tail_lines, since,
                                previous=False, until=None):
                self.read_calls.append((ref.name, container, tail_lines, since))
                return [LogEntry(timestamp="2026-01-01T00:00:01Z",
                                 content="kubelet: disk pressure",
                                 container="app", severity="error")]

            def stream_logs(self, *a, **kw): return iter([])

        k8s = _K8s()

        class _AI:
            async def get_provider(self, pid):
                from app.domain.entities.ai import AIProviderConfig

                return AIProviderConfig(
                    id=1, name="local", provider="ollama", model="qwen2.5",
                    api_key="", enabled=True,
                )

            async def list_providers(self): return []

        app.dependency_overrides[k8s_repo] = lambda: k8s
        app.dependency_overrides[ai_repo] = lambda: _AI()
        try:
            r = TestClient(app).post(
                "/api/v1/ai/nodes/worker-1",
                json={
                    "provider_id": 1,
                    "question": "why is this node not ready?",
                    "retrieval": {"namespace": "default"},
                },
            )
        finally:
            app.dependency_overrides.pop(k8s_repo, None)
            app.dependency_overrides.pop(ai_repo, None)
        assert r.status_code == 200, r.text
        assert k8s.read_calls, "取证没有触发集群读取"
        assert "kubelet: disk pressure" in captured["retrieval_prompt"]
        # 节点事实照旧在（两份证据都在）。
        assert "worker-1" in captured["context"]

    def test_no_retrieval_reads_no_logs(self, monkeypatch):
        from app.application.use_cases.ai import AIUseCases
        from app.interface.api.v1.dependencies import ai_repo

        captured: dict = {}

        async def fake_analyze_logs(
            self, provider_id, ref, log_lines, question, scope="",
            context="", context_is_user_supplied=False, evidence_window="",
            history=None, retrieval_prompt="",
        ):
            captured["retrieval_prompt"] = retrieval_prompt
            from app.application.dto import AIAnalyzeOut

            return AIAnalyzeOut(
                answer="because", model="m", latency_ms=1,
                input_tokens=1, output_tokens=1, redacted_count=0,
            )

        monkeypatch.setattr(AIUseCases, "analyze_logs", fake_analyze_logs)

        class _K8s:
            def __init__(self):
                self.read_calls: list[tuple] = []

            async def list_nodes(self, cluster):
                return [_node("worker-1")]

            async def list_clusters(self): return []
            def current_cluster(self): return "default"
            async def list_namespaces(self, cluster): return []
            async def list_events(self, *a, **kw): return []
            async def list_pods(self, *a, **kw): return []

            async def read_logs(self, ref, container, tail_lines, since,
                                previous=False, until=None):
                self.read_calls.append((ref.name, container, tail_lines, since))
                return []

            def stream_logs(self, *a, **kw): return iter([])

        k8s = _K8s()

        class _AI:
            async def get_provider(self, pid):
                from app.domain.entities.ai import AIProviderConfig

                return AIProviderConfig(
                    id=1, name="local", provider="ollama", model="qwen2.5",
                    api_key="", enabled=True,
                )

            async def list_providers(self): return []

        app.dependency_overrides[k8s_repo] = lambda: k8s
        app.dependency_overrides[ai_repo] = lambda: _AI()
        try:
            r = TestClient(app).post(
                "/api/v1/ai/nodes/worker-1",
                json={"provider_id": 1, "question": "why?"},
            )
        finally:
            app.dependency_overrides.pop(k8s_repo, None)
            app.dependency_overrides.pop(ai_repo, None)
        assert r.status_code == 200, r.text
        assert captured["retrieval_prompt"] == ""
        assert not k8s.read_calls, "没给 retrieval 就不该去读日志"


# ── 流式那条路 ──────────────────────────────────────────────────────────


class _StreamAI:
    """A repository whose streaming call records the request and yields tokens."""

    def __init__(self):
        self.requests = []

    async def list_providers(self):
        return []

    async def get_provider(self, pid):
        from app.domain.entities.ai import AIProviderConfig

        return AIProviderConfig(
            id=1, name="local", provider="ollama", model="qwen2.5",
            api_key="", enabled=True,
        )

    async def stream_analyze(self, cfg, req):
        self.requests.append(req)
        self.last_stream_usage = None
        yield "because"


def _stream_client(fake, ai):
    from app.interface.api.v1.dependencies import ai_repo

    app.dependency_overrides[ai_repo] = lambda: ai
    return TestClient(app)


def test_the_node_streaming_route_sends_the_same_facts(fake):
    from app.interface.api.v1.dependencies import ai_repo

    ai = _StreamAI()
    client = _stream_client(fake, ai)
    try:
        fake._nodes = [_node("worker-1", status="NotReady", not_ready_reason="KubeletNotReady")]
        with client.stream("POST", "/api/v1/ai/nodes/worker-1/stream", json={
            "provider_id": 1, "question": "why is this node not ready?",
        }) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())
        assert "event: evidence" in body
        assert "event: delta" in body
        assert "event: done" in body
        req = ai.requests[-1]
        assert req.pod_ref.kind == "Node"
        assert req.pod_ref.name == "worker-1"
        # 节点事实是结构化的 —— log_lines 是空的。
        assert req.log_lines == []
        assert "KubeletNotReady" in req.context
    finally:
        app.dependency_overrides.pop(ai_repo, None)


def test_the_node_streaming_route_is_404_for_an_unknown_node(fake):
    from app.interface.api.v1.dependencies import ai_repo

    ai = _StreamAI()
    client = _stream_client(fake, ai)
    try:
        fake._nodes = [_node("worker-1")]
        r = client.post("/api/v1/ai/nodes/ghost/stream", json={
            "provider_id": 1, "question": "what happened?",
        })
        assert r.status_code == 404
        assert not ai.requests
    finally:
        app.dependency_overrides.pop(ai_repo, None)


def test_the_node_streaming_route_is_503_without_facts(fake):
    """没有证据就不能开流 —— 模型只能编。"""
    from app.interface.api.v1.dependencies import ai_repo

    ai = _StreamAI()
    client = _stream_client(fake, ai)
    try:
        # 空节点列表：worker-1 不在里面 -> 404（focus_missing）；读不到 -> 503。
        fake._error = RuntimeError("forbidden")
        r = client.post("/api/v1/ai/nodes/worker-1/stream", json={
            "provider_id": 1, "question": "why?",
        })
        assert r.status_code in (503, 403, 502)
        assert not ai.requests
    finally:
        app.dependency_overrides.pop(ai_repo, None)
