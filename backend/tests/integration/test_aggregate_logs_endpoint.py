"""`GET /api/v1/logs/aggregate` 的端点契约。

端点层验：路由在不在、权限是 pods.logs、参数范围、以及四个 Pod 计数
（读不到 ≠ 没有日志）确实出现在响应里。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.resources import LogEntry, Pod, Workload
from app.main import create_app


def _pod(name, ns="default", labels=None):
    return Pod(
        name=name, namespace=ns, phase="Running", node="n1", pod_ip="10.0.0.1",
        age_seconds=60, created_at=None, labels=labels or {"app": "web"},
    )


def _workload(**kw):
    base = dict(
        kind="Deployment", name="web", namespace="default",
        desired_replicas=2, ready_replicas=2,
        selector_labels={"app": "web"},
    )
    base.update(kw)
    return Workload(**base)


class FakeK8s:
    def __init__(self, *, workloads=(), pods=(), logs=None, fail_logs=()):
        self._workloads = list(workloads)
        self._pods = list(pods)
        self._logs = logs or {}
        self._fail_logs = set(fail_logs)
        #: 每次 read_logs 收到的 since —— 用来证明 since 真的传到了每个 Pod。
        self.since_calls: list[str | None] = []
        #: 每次 read_logs 收到的 until —— 证明 upper bound 也按 Pod 透传。
        self.until_calls: list[str | None] = []

    async def list_workloads(self, cluster, namespace, kind):
        return [w for w in self._workloads if w.kind == kind]

    async def list_pods(self, *a, **kw):
        return self._pods

    async def read_logs(self, ref, container, tail_lines, since, previous=False,
                        until=None):
        self.since_calls.append(since)
        self.until_calls.append(until)
        if ref.name in self._fail_logs:
            raise RuntimeError("forbidden")
        return list(self._logs.get(ref.name, []))

    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_events(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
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


def _client_and_k8s(**kw) -> tuple[TestClient, FakeK8s]:
    """同时拿回 client 与它背后的 FakeK8s —— 断言「读了几次」要用。"""
    from app.interface.api.v1.dependencies import k8s_repo

    k8s = FakeK8s(**kw)
    app = create_app()
    app.dependency_overrides[k8s_repo] = lambda: k8s
    return TestClient(app), k8s


def _entry(content="x", ts="2026-01-01T00:00:01Z", container="app"):
    return LogEntry(timestamp=ts, content=content, container=container,
                    severity="info")


@pytest.fixture
def client() -> TestClient:
    return _client(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={
            "web-1": [_entry("from web-1", "2026-01-01T00:00:02Z")],
            "web-2": [_entry("from web-2", "2026-01-01T00:00:01Z")],
        },
    )


URL = "/api/v1/logs/aggregate?namespace=default&name=web"


def test_the_endpoint_answers(client):
    r = client.get(URL)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2
    assert body["pods_total"] == 2
    assert body["pods_read"] == 2


def test_lines_are_sorted_and_attributed(client):
    body = client.get(URL).json()
    assert [i["content"] for i in body["items"]] == ["from web-2", "from web-1"]
    assert [i["pod"] for i in body["items"]] == ["web-2", "web-1"]
    assert all(i["container"] for i in body["items"])


def test_an_unreadable_pod_is_reported_not_dropped():
    body = _client(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={"web-1": [_entry()]},
        fail_logs=("web-2",),
    ).get(URL).json()
    assert body["unreadable_pods"] == ["web-2"]
    assert body["pods_read"] == 1


def test_an_unreadable_selector_is_flagged():
    body = _client(
        workloads=[_workload(selector_labels={})],
        pods=[_pod("web-1")],
    ).get(URL).json()
    assert body["selector_readable"] is False


def test_a_missing_workload_is_a_404(client):
    r = client.get("/api/v1/logs/aggregate?namespace=default&name=nope")
    assert r.status_code == 404


def test_an_unknown_kind_is_a_400(client):
    r = client.get(URL + "&kind=Job")
    assert r.status_code == 400


def test_a_credential_is_masked_on_the_aggregate_path():
    """聚合是一条新的日志出口 —— 不得绕开服务端脱敏。

    这是约束的硬要求：新增的导出/聚合/MCP 路径不得绕开 `log_redact.py`。
    """
    body = _client(
        workloads=[_workload()],
        pods=[_pod("web-1")],
        logs={"web-1": [_entry("password=hunter2 api_key=sk-secret-1234567890")]},
    ).get(URL).json()
    content = body["items"][0]["content"]
    assert "hunter2" not in content
    assert "sk-secret" not in content
    assert body["redacted_count"] >= 2


def test_the_redacted_count_is_reported_even_when_zero(client):
    """蔽了几处是读者能核对的数 —— 没蔽也要明确给 0，不能是缺字段。"""
    assert client.get(URL).json()["redacted_count"] == 0


def test_tail_lines_is_bounded(client):
    assert client.get(URL + "&tail_lines=1").status_code == 422
    assert client.get(URL + "&tail_lines=99999").status_code == 422


def test_the_route_refuses_the_legacy_cluster_param(client):
    assert client.get(URL + "&cluster=dev").status_code == 400


def test_since_is_passed_to_every_pods_log_read():
    """`since` 按 Pod 透传 —— 同一个时间窗裁在每个副本的日志上。"""
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={"web-1": [_entry()], "web-2": [_entry()]},
    )
    r = c.get(URL + "&since=5m")
    assert r.status_code == 200, r.text
    # 并发读，顺序不定；内容才是契约。
    assert sorted(k8s.since_calls) == ["5m", "5m"]


def test_an_unparseable_since_is_a_400_not_unreadable_pods():
    """坏 since 必须在读任何 Pod 之前被拒。

    否则 `gather_pods` 会把它记成「每个 Pod 都读不到」，端点回 200 + 0 行
    + 全部 Pod 进 unreadable_pods ——「你输入错了」被渲染成「我们读不到
    日志」。
    """
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={"web-1": [_entry()], "web-2": [_entry()]},
    )
    r = c.get(URL + "&since=not-a-time")
    assert r.status_code == 400, r.text
    assert "since" in r.json()["detail"]
    assert k8s.since_calls == []


def test_an_over_long_since_is_rejected_by_the_schema(client):
    assert client.get(URL + "&since=" + "5" * 65).status_code == 422


def test_a_bad_since_on_a_missing_workload_is_a_400_not_a_404():
    """校验顺序：坏 since 在任何读取之前被拒 —— 包括「这个工作负载不存在」。

    如果顺序反过来，读者会拿到 404 去查一个其实存在的名字，而真正的问题
    （参数写错了）被藏起来。
    """
    c, k8s = _client_and_k8s(workloads=[], pods=[])
    r = c.get("/api/v1/logs/aggregate?namespace=default&name=nope&since=not-a-time")
    assert r.status_code == 400, r.text
    assert k8s.since_calls == []


def test_until_is_passed_to_every_pods_log_read():
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={"web-1": [_entry()], "web-2": [_entry()]},
    )
    r = c.get(URL + "&until=2026-01-01T00:00:00Z")
    assert r.status_code == 200, r.text
    # 归一后的 UTC ISO 才是穿到每个 Pod 的值
    assert sorted(k8s.until_calls) == [
        "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"]


def test_an_unparseable_until_is_a_400_not_unreadable_pods():
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        logs={"web-1": [_entry()], "web-2": [_entry()]},
    )
    r = c.get(URL + "&until=not-a-time")
    assert r.status_code == 400, r.text
    assert "until" in r.json()["detail"]
    assert k8s.until_calls == []


def test_an_until_before_since_is_a_400_not_unreadable_pods():
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1")],
        logs={"web-1": [_entry()]},
    )
    r = c.get(URL + "&since=1h&until=2h")
    assert r.status_code == 400, r.text
    assert "until" in r.json()["detail"]
    assert k8s.until_calls == []


def test_an_over_long_until_is_rejected_by_the_schema(client):
    assert client.get(URL + "&until=" + "5" * 65).status_code == 422


def test_a_bad_until_on_a_missing_workload_is_a_400_not_a_404():
    c, k8s = _client_and_k8s(workloads=[], pods=[])
    r = c.get("/api/v1/logs/aggregate?namespace=default&name=nope&until=not-a-time")
    assert r.status_code == 400, r.text
    assert k8s.until_calls == []


def test_a_since_too_large_for_since_seconds_is_a_400_not_unreadable_pods():
    """一个超出 int64 的短格式同样在读任何 Pod 之前被拒。"""
    c, k8s = _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1")],
        logs={"web-1": [_entry()]},
    )
    r = c.get(URL + "&since=99999999999999999999d")
    assert r.status_code == 400, r.text
    assert k8s.since_calls == []


def _filter_client() -> tuple[TestClient, FakeK8s]:
    return _client_and_k8s(
        workloads=[_workload()],
        pods=[_pod("web-1")],
        logs={"web-1": [
            _entry("INFO starting", "2026-01-01T00:00:01Z"),
            _entry("ERROR request failed", "2026-01-01T00:00:02Z"),
            _entry("plain line", "2026-01-01T00:00:03Z"),
        ]},
    )


def test_level_filters_lines_server_side_and_keeps_the_response_contract():
    c, _ = _filter_client()
    body = c.get(URL + "&level=error").json()
    assert [i["content"] for i in body["items"]] == ["request failed"]
    # Response shape unchanged.
    for key in ("total", "truncated", "redacted_count", "selector_readable",
                "pods_total", "pods_read", "unreadable_pods", "skipped_pods",
                "items"):
        assert key in body
    assert body["pods_read"] == 1


def test_query_filters_lines_case_insensitively_server_side():
    c, _ = _filter_client()
    body = c.get(URL + "&query=REQUEST").json()
    assert [i["content"] for i in body["items"]] == ["request failed"]


def test_the_query_parameter_understands_the_query_language():
    """`level:err` 是**级别条件**，不是「找写着 level:err 的行」。

    以前这里是字面子串 → 0 行 → 读者以为「这个工作负载没有 ERROR」。
    那是**一句关于集群的假事实**，而它由一个看起来很正常的筛选框造成。
    """
    c, _ = _filter_client()
    body = c.get(URL + "&query=level:err").json()
    # 样本里有一行 ERROR、两行非 ERROR → 只留那一行。
    assert [i["content"] for i in body["items"]] == ["request failed"]
    # 分母是**符合条件且读到的行数** —— 不是「轴上一共多少行」。
    assert body["total"] == 1


def test_a_query_that_matches_nothing_reports_zero_not_an_error():
    c, _ = _filter_client()
    body = c.get(URL + "&query=no-such-string-anywhere").json()
    assert body["total"] == 0
    assert body["items"] == []
    # 读到了（0 行命中 ≠ 读不到）。
    assert body["pods_read"] == 1


def test_an_unknown_level_is_a_400_before_any_pod_is_read():
    c, k8s = _filter_client()
    r = c.get(URL + "&level=bogus")
    assert r.status_code == 400, r.text
    assert "level" in r.json()["detail"]
    assert k8s.since_calls == []


def test_an_over_long_query_is_rejected_by_the_schema(client):
    assert client.get(URL + "&query=" + "x" * 201).status_code == 422


# ── 实时流（`GET /logs/aggregate/stream`） ──────────────────────────────


class StreamK8s(FakeK8s):
    """A fake whose `stream_logs` yields the given per-pod entries once then None
    (one poll), so a stream test terminates."""

    def __init__(self, *, streams=None, **kw):
        super().__init__(**kw)
        self._streams = streams or {}
        self.stream_calls = []

    def stream_logs(self, ref, container, tail_lines, stop_event=None):
        self.stream_calls.append((ref.name, container))
        for e in self._streams.get(ref.name, []):
            yield e
        yield None  # poll boundary — flush this poll's lines


def _stream_client(**kw):
    from app.interface.api.v1.dependencies import k8s_repo

    k8s = StreamK8s(**kw)
    app = create_app()
    app.dependency_overrides[k8s_repo] = lambda: k8s
    return TestClient(app), k8s



def _sse_events(body: str) -> list[tuple[str, str]]:
    """把 sse-starlette 的输出（CRLF 帧）解成 `[(event, data)]`。"""
    out: list[tuple[str, str]] = []
    norm = body.replace("\r\n", "\n")
    for block in norm.split("\n\n"):
        ev = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                ev = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:"):].strip())
        if data_lines:
            out.append((ev, "\n".join(data_lines)))
    return out


def _stream_lines(body: str) -> list[dict]:
    lines: list[dict] = []
    for ev, data in _sse_events(body):
        if ev == "log":
            lines.extend(json.loads(data))
    return lines

STREAM_URL = "/api/v1/logs/aggregate/stream?namespace=default&name=web"


def test_the_stream_pushes_lines_with_attribution_and_ends():
    client, k8s = _stream_client(
        workloads=[_workload()],
        pods=[_pod("web-1"), _pod("web-2")],
        streams={
            "web-1": [_entry("from web-1", "2026-01-01T00:00:02Z")],
            "web-2": [_entry("from web-2", "2026-01-01T00:00:01Z")],
        },
    )
    with client.stream("GET", STREAM_URL) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
    assert "event: log" in body
    assert "event: end" in body
    # 两条行都带归属 —— 那是聚合的全部意义。
    lines = _stream_lines(body)
    assert {(l["pod"], l["content"]) for l in lines} == {
        ("web-1", "from web-1"), ("web-2", "from web-2"),
    }
    assert all(l["container"] for l in lines)
    # 两个 Pod 都被跟了。
    assert sorted(name for name, _ in k8s.stream_calls) == ["web-1", "web-2"]


def test_the_stream_rejects_a_bad_since_before_reading_any_pod():
    client, k8s = _stream_client(
        workloads=[_workload()], pods=[_pod("web-1")], streams={},
    )
    r = client.get(f"{STREAM_URL}&since=not-a-window")
    assert r.status_code == 400
    assert not k8s.stream_calls


def test_the_stream_rejects_an_unknown_workload_with_404():
    client, k8s = _stream_client(
        workloads=[_workload()], pods=[_pod("web-1")], streams={},
    )
    r = client.get("/api/v1/logs/aggregate/stream?namespace=default&name=ghost")
    assert r.status_code == 404
    assert not k8s.stream_calls


def test_the_stream_applies_the_same_query_filter():
    client, _ = _stream_client(
        workloads=[_workload()],
        pods=[_pod("web-1")],
        streams={"web-1": [
            # `severity` 是分类器按级别词从内容里判出来的，查询 `level:error`
            # 看的是它 —— 这里的 content 带 ERROR 前缀是为了分类器认出它。
            _entry("ERROR boom", "2026-01-01T00:00:02Z"),
            _entry("INFO fine", "2026-01-01T00:00:01Z"),
        ]},
    )
    with client.stream("GET", f"{STREAM_URL}&query=level:error") as resp:
        body = "".join(resp.iter_text())
    assert [l["content"] for l in _stream_lines(body)] == ["boom"]
    assert all(l["severity"] == "error" for l in _stream_lines(body))


def test_the_stream_masks_credentials_in_streamed_lines():
    client, _ = _stream_client(
        workloads=[_workload()],
        pods=[_pod("web-1")],
        # 长得像 token 的字符串（假的，不是凭据）。
        streams={"web-1": [_entry("boom token=abcdef123456")]},  # gitleaks:allow
    )
    with client.stream("GET", STREAM_URL) as resp:
        body = "".join(resp.iter_text())
    assert "abcdef123456" not in body


# ── 正则 / 区分大小写（与前端开关同一门语言） ─────────────────────────


def test_matcher_honours_case_sensitive_and_regex():
    """纯匹配器两档语义：`case_sensitive` 区分大小写，`regex` 把裸词当正则。"""
    from app.domain.services.log_match import LogQueryMatcher, MatchableLine

    m_case = LogQueryMatcher.parse("ERROR", case_sensitive=True)
    assert m_case.matches(MatchableLine(content="error here", container="app", severity="info")) is False
    assert m_case.matches(MatchableLine(content="ERROR here", container="app", severity="info")) is True

    # 默认（不区分大小写）与从前逐字相同。
    m_default = LogQueryMatcher.parse("error")
    assert m_default.matches(MatchableLine(content="ERROR here", container="app", severity="info")) is True

    m_re = LogQueryMatcher.parse(r"err\d+", regex=True)
    assert m_re.matches(MatchableLine(content="err42", container="app", severity="info")) is True
    assert m_re.matches(MatchableLine(content="err", container="app", severity="info")) is False


def test_bad_regex_falls_back_to_literal_like_the_frontend():
    """非法正则回落成字面量 —— 读者打到一半的半个括号不该筛出 0 行。"""
    from app.domain.services.log_match import LogQueryMatcher, MatchableLine

    m = LogQueryMatcher.parse("err(", regex=True)
    assert m.matches(MatchableLine(content="err( here", container="app", severity="info")) is True
    assert m.matches(MatchableLine(content="other", container="app", severity="info")) is False


def test_aggregate_endpoint_passes_regex_and_case_sensitive():
    """端点把两个开关接到同一门语言上。

    注意用词：`_entry("INFO TimeOut x")` 经 log_parser 剥掉应用前缀后落盘是
    `TimeOut x` —— 级别词在行首会被解析掉，所以查询词用 `TimeOut` 而不是
    `ERROR`（否则断言测的其实是解析器，不是大小写开关）。
    """
    client = _client(
        workloads=[_workload()],
        pods=[_pod("web-1")],
        logs={"web-1": [_entry("INFO TimeOut x"), _entry("INFO timeout y")]},
    )
    r = client.get(
        "/api/v1/logs/aggregate?namespace=default&name=web"
        "&query=TimeOut&case_sensitive=true",
    )
    assert r.status_code == 200
    assert [l["content"] for l in r.json()["items"]] == ["TimeOut x"]

    # 不区分大小写时两行都在。
    r2 = client.get("/api/v1/logs/aggregate?namespace=default&name=web&query=timeout")
    assert r2.status_code == 200
    assert sorted(l["content"] for l in r2.json()["items"]) == ["TimeOut x", "timeout y"]

    # 正则：`^timeout` 只命中全小写那行（区分大小写）。
    r3 = client.get(
        "/api/v1/logs/aggregate?namespace=default&name=web"
        "&query=^timeout&regex=true&case_sensitive=true",
    )
    assert r3.status_code == 200
    assert [l["content"] for l in r3.json()["items"]] == ["timeout y"]
