"""历史检索端点 —— 默认行为不变，配了才多一条路。

这个端点是**可选能力**的门面。它必须做到两件事：

1. **默认零配置时，行为与「从来没有这个功能」完全一致** —— 读当前实例
   的日志 + `--previous` 那条路完全不受影响。
2. **「不可用」与「零条」在响应里分得开** —— `available` 是能力，
   `total` 是结果。两者混在一起，一个配错的后端就会让集群看起来
   「从来没出过事」。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.application.ports.historical_logs import (
    HistoryBackendUnavailable,
    HistoryPage,
)
from app.application.use_cases.history_logs import NamespaceNotVisible
from app.main import app
from app.interface.api.v1.dependencies import history_uc


class _FakeBackend:
    name = "fake"

    def __init__(self, entries=None, error: Exception | None = None):
        self._entries = entries or []
        self._error = error
        self.has_more = False
        self.trace_match = ""
        self.queries = []
        self.hits_result = None
        self.hits_calls: list = []

    async def available(self) -> bool:
        return self._error is None

    async def search(self, query):
        self.queries.append(query)
        if self._error is not None:
            raise self._error
        return HistoryPage(
            entries=tuple(self._entries),
            has_more=self.has_more,
            trace_match=self.trace_match,
        )

    async def hits(self, query, *, buckets: int = 40):
        self.hits_calls.append((query, buckets))
        if self._error is not None:
            raise self._error
        from app.application.ports.historical_logs import HistoryHits
        return self.hits_result or HistoryHits()


@pytest.fixture
def backend():
    return _FakeBackend()


@pytest.fixture
def client(backend):
    """The endpoint with a fake backend wired in."""
    app.dependency_overrides[history_uc] = lambda: _HistoryUseCase(backend)
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def unconfigured_client():
    """The endpoint with **no** backend — the default installation."""
    yield TestClient(app)
    app.dependency_overrides.clear()


class _HistoryUseCase:
    """A stand-in for the real use case that carries the fake backend."""

    def __init__(self, backend):
        self._backend = backend

    async def search(self, **kwargs):
        from app.application.use_cases.history_logs import HistoryUseCases

        return await HistoryUseCases(self._backend).search(**kwargs)

    async def hits(self, **kwargs):
        from app.application.use_cases.history_logs import HistoryUseCases

        return await HistoryUseCases(self._backend).hits(**kwargs)


def test_without_configuration_the_endpoint_says_it_is_unavailable(unconfigured_client):
    """没配后端时：可用性为 False，且**说清楚为什么**。

    不是 `total=0` —— 那会让读者以为「这个命名空间从来没出过事」。
    """
    r = unconfigured_client.get("/api/v1/logs/history?namespace=prod")
    assert r.status_code == 200
    out = r.json()
    assert out["available"] is False
    assert out["total"] == 0
    assert out["items"] == []
    assert "没有配置" in out["unavailable_reason"]


def test_a_configured_backend_returns_the_rows(client, backend):
    from app.domain.entities.resources import LogEntry

    backend._entries = [
        LogEntry(
            timestamp="2026-12-12T10:00:00.000Z",
            content="2026-12-12 10:00:00 ERROR boom",
            container="app",
        ),
    ]
    r = client.get("/api/v1/logs/history?namespace=prod")
    assert r.status_code == 200
    out = r.json()
    assert out["available"] is True
    assert out["total"] == 1
    assert out["backend"] == "fake"
    assert out["items"][0]["severity"] == "error"


def test_an_unreachable_backend_is_unavailable_not_zero(client, backend):
    """后端挂了 → `available: false`，**不是** `total: 0`。"""
    backend._error = HistoryBackendUnavailable("connection refused")
    r = client.get("/api/v1/logs/history?namespace=prod")
    assert r.status_code == 200
    out = r.json()
    assert out["available"] is False
    assert out["total"] == 0
    assert "connection refused" in out["unavailable_reason"]
    # 后端名仍然要给 —— 读者要知道是哪条路不通。
    assert out["backend"] == "fake"


def test_the_filters_reach_the_backend(client, backend):
    r = client.get(
        "/api/v1/logs/history",
        params={
            "namespace": "prod", "pod": "web-0", "container": "app",
            # since 比 until 早（短格式是从现在往前推，所以 2h 比 1h 早）。
            "since": "2h", "until": "1h", "keyword": "boom", "limit": 42,
        },
    )
    assert r.status_code == 200
    q = backend.queries[0]
    assert q.namespace == "prod"
    assert q.pod == "web-0"
    assert q.container == "app"
    assert q.since == "2h"
    assert q.until == "1h"
    assert q.keyword == "boom"
    assert q.limit == 42


def test_a_bad_time_window_is_400_before_the_backend_is_touched(client, backend):
    """坏时间窗是 400（输入错误），不是 200 + available:false（后端不可用）。

    读者按「后端不可用」去修连接，而真正要改的是自己填的时间。
    """
    for params in (
        {"namespace": "prod", "since": "not-a-time"},
        {"namespace": "prod", "until": "not-a-time"},
        {"namespace": "prod", "since": "1h", "until": "2h"},
    ):
        r = client.get("/api/v1/logs/history", params=params)
        assert r.status_code == 400, (params, r.text)
    assert backend.queries == []


def test_the_namespace_is_required(client):
    """没有命名空间 = 检索整个集群 —— 那不是一个人该随手做的事。"""
    r = client.get("/api/v1/logs/history")
    assert r.status_code == 422


def test_the_limit_is_bounded(client, backend):
    """上限在端点上也拦一道 —— 适配器自己还会再收一刀。"""
    r = client.get("/api/v1/logs/history?namespace=prod&limit=99999")
    assert r.status_code == 422


def test_query_syntax_and_offset_reach_the_backend(client, backend):
    """不带级别条件时，`offset` 原样交给后端（逐字不变）。

    带级别条件时不——级别要后端精筛，所以 `offset` 指的是「精筛后的
    第几行」，不能直接交给后端（那样第二页会重复/漏行）。那一条在
    级别节里行。
    """
    r = client.get(
        "/api/v1/logs/history",
        params={"namespace": "prod", "query": "container:app -healthz", "offset": 100},
    )
    assert r.status_code == 200
    q = backend.queries[0]
    assert q.query == "container:app -healthz"
    assert q.offset == 100


def test_an_offset_beyond_the_bound_is_rejected(client):
    r = client.get("/api/v1/logs/history?namespace=prod&offset=-1")
    assert r.status_code == 422


def test_sort_reaches_the_backend(client, backend):
    """`sort=desc` 把「最近那段」放在第一页 —— 值班时最想看的。

    端点不能把它吃掉：方向是适配器的事，但必须先传到用例。
    """
    r = client.get("/api/v1/logs/history", params={"namespace": "prod", "sort": "desc"})
    assert r.status_code == 200
    assert backend.queries[0].sort == "desc"


def test_the_default_sort_is_ascending(client, backend):
    r = client.get("/api/v1/logs/history", params={"namespace": "prod"})
    assert r.status_code == 200
    assert backend.queries[0].sort == "asc"


def test_the_response_carries_has_more_and_trace_match(client, backend):
    """`total` 是本页行数；「后面还有没有」与「trace 走哪条路」要真的出现在响应里。"""
    backend.has_more = True
    backend.trace_match = "field"
    r = client.get("/api/v1/logs/history", params={"namespace": "prod"})
    assert r.status_code == 200
    out = r.json()
    assert out["total"] == 0
    assert out["has_more"] is True
    assert out["trace_match"] == "field"


def test_each_row_in_the_response_carries_its_pod(client, backend):
    """跨 Pod 检索：归属必须出现在**响应 JSON** 里，不只是领域对象上。"""
    from app.domain.entities.resources import LogEntry

    backend._entries = [
        LogEntry(
            timestamp="2026-12-12T10:00:00.000Z", content="boom",
            container="app", pod="web-2",
        ),
    ]
    r = client.get("/api/v1/logs/history?namespace=prod")
    assert r.status_code == 200
    assert r.json()["items"][0]["pod"] == "web-2"


def test_the_level_parameter_reaches_the_backend(client, backend):
    """级别下限是一个**后端条件** —— 不是前端显示。

    前端把它显示成一枚芯片，但筛的是后端，所以它必须走到查询里。
    """
    resp = client.get("/api/v1/logs/history?namespace=prod&level=err")
    assert resp.status_code == 200
    assert backend.queries[0].level == "err"


def test_an_unknown_level_word_is_400_before_the_backend_is_touched(client, backend):
    """认不出的级别词是**输入错误** —— 不是「后端不可用」。

    读者按提示去修后端连接，而真正要改的是自己填的级别。
    """
    resp = client.get("/api/v1/logs/history?namespace=prod&level=nope")
    assert resp.status_code == 400
    assert "level" in resp.json()["detail"]
    # **没有**走到后端。
    assert backend.queries == []


def test_the_regex_and_case_sensitive_flags_reach_the_backend(client, backend):
    """两枚开关走到后端 —— 它们决定查询怎么翻译。"""
    resp = client.get(
        "/api/v1/logs/history?namespace=prod&regex=true&case_sensitive=true"
    )
    assert resp.status_code == 200
    assert backend.queries[0].regex is True
    assert backend.queries[0].case_sensitive is True


# ── 权限闸：历史后端不经过 apiserver，集群 RBAC 对它不生效 ───────────────
#
# 一个只能读 team-a 的 Teleport 角色，能在这个端点上把 team-b 的日志全查
# 出来 —— 因为它走的是普通 HTTP，不经过 apiserver。这道闸是 Culprit 自己
# 补的：判据是「这份会话的 kubeconfig 看不看得见那个命名空间」。

async def _run_gate(namespace: str, gate, backend):
    from app.application.use_cases.history_logs import HistoryUseCases

    uc = HistoryUseCases(backend, namespace_visible=gate)
    return await uc.search(namespace=namespace)


async def test_an_invisible_namespace_is_refused_before_the_backend_is_touched(backend):
    async def gate(ns):
        return ns == "team-a"

    with pytest.raises(NamespaceNotVisible):
        await _run_gate("team-b", gate, backend)
    assert backend.queries == [], "看不见的命名空间不该触碰历史后端"


async def test_a_visible_namespace_is_allowed_through(backend):
    async def gate(ns):
        return ns == "team-a"

    out = await _run_gate("team-a", gate, backend)
    assert out.available is True
    assert len(backend.queries) == 1


async def test_a_gate_that_cannot_compute_refuses_rather_than_allows(backend):
    """算不出可见范围（列命名空间失败）→ 拒绝，不是放行。"""
    async def gate(ns):
        raise RuntimeError("集群连不上")

    with pytest.raises(NamespaceNotVisible):
        await _run_gate("team-a", gate, backend)
    assert backend.queries == []


async def test_the_gate_asks_the_session_kubeconfig_whether_the_namespace_is_listed():
    """`_namespace_visible` 的判据就是会话 kubeconfig 的 `list_namespace` 结果。"""
    from app.domain.entities.resources import Namespace
    from app.interface.api.v1.dependencies import _namespace_visible

    class _K8s:
        def __init__(self, names):
            self._names = names

        async def list_namespaces(self, cluster):
            return [
                Namespace(name=n, status="Active", labels={}, age_seconds=None)
                for n in self._names
            ]

    gate = _namespace_visible(lambda: _K8s(["team-a"]))
    assert await gate("team-a") is True
    assert await gate("team-b") is False


async def test_a_403_from_list_namespaces_is_a_denial_not_a_pass():
    """列命名空间被拒 = 看不见（`NamespaceNotVisible`），不是「当作没权限但放行」。"""
    from kubernetes.client.exceptions import ApiException

    from app.interface.api.v1.dependencies import _namespace_visible

    class _K8s:
        async def list_namespaces(self, cluster):
            raise ApiException(status=403, reason="Forbidden")

    gate = _namespace_visible(lambda: _K8s())
    with pytest.raises(NamespaceNotVisible, match="没有读取命名空间 team-b 的权限"):
        await gate("team-b")


def test_the_403_reaches_the_reader_as_403(client, monkeypatch):
    """HTTP 层：看不见的命名空间是 403，而且不是 400/500/空结果。"""
    from app.application.use_cases.history_logs import (
        HistoryUseCases, NamespaceNotVisible,
    )

    async def gate(ns):
        return False

    class _GatedUC(HistoryUseCases):
        def __init__(self, backend):
            super().__init__(backend, namespace_visible=gate)

    app.dependency_overrides[history_uc] = lambda: _GatedUC(backend)

    r = client.get("/api/v1/logs/history?namespace=team-b")
    assert r.status_code == 403, r.text
    assert "team-b" in r.json()["detail"]


# ── /logs/history/hits ───────────────────────────────────────────────────


def test_hits_without_backend_is_unavailable_not_an_empty_histogram(unconfigured_client):
    """没配后端时不能说「这段时间没有日志」。

    空分布会让读者以为这段时间是安静的 —— 而真相是那条链路根本不通。
    """
    r = unconfigured_client.get("/api/v1/logs/history/hits?namespace=prod")
    assert r.status_code == 200
    out = r.json()
    assert out["available"] is False
    assert out["buckets"] == []
    assert "没有配置" in out["unavailable_reason"]


def test_hits_returns_the_buckets_the_backend_gave(client, backend):
    from app.application.ports.historical_logs import HistoryHitBucket, HistoryHits

    backend.hits_result = HistoryHits(
        buckets=(
            HistoryHitBucket(start=1000, end=2000, count=3, errors=1),
            HistoryHitBucket(start=2000, end=3000, count=0, errors=0),
        ),
        step_ms=1000,
        total=42,
    )
    r = client.get("/api/v1/logs/history/hits?namespace=prod&buckets=12")
    assert r.status_code == 200
    out = r.json()
    assert out["available"] is True
    assert out["step_ms"] == 1000
    assert out["total"] == 42
    # 空桶留着 —— 丢掉它会让两次尖峰看起来挨在一起。
    assert [b["count"] for b in out["buckets"]] == [3, 0]
    assert backend.hits_calls[0][1] == 12


def test_hits_says_its_level_counting_is_approximate(client, backend):
    """带级别条件时，接口必须说这张图是**近似**口径。

    分布是后端分桶数出来的 —— 精确判定要读回整个范围逐行分类，那正是
    「廉价统计整个范围」要避免的。所以图与列表的口径可能不同，而这件事
    必须由接口说出来（界面据此显示说明）。
    """
    r = client.get("/api/v1/logs/history/hits?namespace=prod&level=err")
    assert r.status_code == 200
    out = r.json()
    assert out["level_approximate"] is True
    # 分布永远不做后置精筛。
    assert out["level_exact"] is False


def test_hits_without_a_level_condition_is_not_approximate(client, backend):
    r = client.get("/api/v1/logs/history/hits?namespace=prod")
    assert r.status_code == 200
    out = r.json()
    assert out["level_approximate"] is False
    assert out["level_exact"] is False


def test_hits_takes_the_unrecognised_level_like_search_does(client, backend):
    """`level=unknown` 在分布端点上也要被认（芯片点出来的那个词）。

    校验与解析必须用同一份认知 —— 否则「列表认它、图不认它」，点一枚
    芯片在两个界面得到两个结果。
    """
    r = client.get("/api/v1/logs/history/hits?namespace=prod&level=unknown")
    assert r.status_code == 200
    out = r.json()
    assert out["level_approximate"] is True
    assert backend.hits_calls[0][0].level == "unknown"


def test_hits_forwards_the_same_conditions_as_the_list(client, backend):
    r = client.get(
        "/api/v1/logs/history/hits?namespace=prod&pod=web-0&container=app"
        "&query=level:err&level=err&regex=true&case_sensitive=true"
        "&since=2h&until=1h&keyword=refused",
    )
    assert r.status_code == 200
    q, _ = backend.hits_calls[0]
    assert q.namespace == "prod"
    assert q.pod == "web-0"
    assert q.container == "app"
    assert q.query == "level:err"
    assert q.level == "err"
    assert q.regex is True and q.case_sensitive is True
    assert q.keyword == "refused"


def test_hits_rejects_an_unparseable_window_with_400(client):
    r = client.get("/api/v1/logs/history/hits?namespace=prod&since=not-a-time")
    assert r.status_code == 400


def test_hits_rejects_an_unknown_level_with_400(client):
    r = client.get("/api/v1/logs/history/hits?namespace=prod&level=wat")
    assert r.status_code == 400


def test_hits_returns_403_when_the_namespace_is_not_visible(backend):
    """分布也是日志的读法 —— 同一条权限闸，403 不是 404。"""
    from app.application.use_cases.history_logs import HistoryUseCases

    async def not_visible(namespace: str) -> bool:
        return False

    uc = HistoryUseCases(backend, namespace_visible=not_visible)

    class _UC:
        async def hits(self, **kwargs):
            return await uc.hits(**kwargs)

    app.dependency_overrides[history_uc] = lambda: _UC()
    try:
        r = TestClient(app).get("/api/v1/logs/history/hits?namespace=team-b")
        assert r.status_code == 403
        assert backend.hits_calls == [], '被拒的调用不该碰后端'
    finally:
        app.dependency_overrides.clear()


def test_hits_rejects_too_many_buckets(client):
    r = client.get("/api/v1/logs/history/hits?namespace=prod&buckets=999")
    assert r.status_code == 422
