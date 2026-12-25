"""VictoriaLogs 适配器 —— 查询怎么拼、响应怎么翻。

这些测试盯住三件事：

1. **LogsQL 拼对了** —— 字段名带点要加引号，精确等值过滤是
   `"field":="value"`，不是 `"field"="value"`。
2. **响应按真实 NDJSON 解析** —— `/select/logsql/query` 一行一个扁平对象
   （`_msg` / `_time` / `kubernetes.*` 在顶层），不是 `{"hits": [...]}`。
3. **「读不到」与「零条」分开** —— 后端挂了抛
   `HistoryBackendUnavailable`，不是一个空列表。
4. **只读** —— 适配器只发查询，从不改集群里的任何东西。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.application.ports.historical_logs import (
    HistoryBackendUnavailable,
    HistoryQuery,
)
from app.infrastructure.logs.victorialogs import (
    MAX_HISTORY_LINES,
    MAX_QUERY_WINDOW_SECONDS,
    VictoriaLogsAdapter,
)


class _RecordingTransport(httpx.AsyncBaseTransport):
    """记录请求，回放预设的响应。"""

    def __init__(self, response: httpx.Response | None = None, error: Exception | None = None):
        self.requests: list[httpx.Request] = []
        self._response = response
        self._error = error

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self._error is not None:
            raise self._error
        assert self._response is not None
        return self._response


def _adapter(
    response: httpx.Response | None = None,
    error: Exception | None = None,
) -> tuple[VictoriaLogsAdapter, _RecordingTransport]:
    transport = _RecordingTransport(response, error)
    client = httpx.AsyncClient(transport=transport)
    return VictoriaLogsAdapter("http://vl:9428", client=client), transport


def _ndjson(*records: dict) -> httpx.Response:
    """真实 VictoriaLogs 响应：一行一个 JSON 对象（NDJSON）。"""
    body = "\n".join(json.dumps(r, separators=(",", ":")) for r in records)
    if body:
        body += "\n"
    return httpx.Response(200, text=body)


def _legacy_hits(*hits: dict) -> httpx.Response:
    """旧适配器/旧 mock 的 `{"hits": [...]}` 形状 —— 仍兼容，但不再是默认。"""
    return httpx.Response(200, json={"hits": list(hits)})


def _form(request: httpx.Request) -> dict[str, str]:
    """The POST body, decoded.

    httpx form-encodes it, so the raw bytes are not readable — and reading
    them raw would make the assertions depend on the encoding rather than
    on what the adapter actually sent.
    """
    from urllib.parse import parse_qsl

    return dict(parse_qsl(request.content.decode()))


# ── 查询怎么拼 ─────────────────────────────────────────────────────────


async def test_query_filters_by_namespace_and_pod():
    adapter, transport = _adapter(_ndjson())
    await adapter.search(
        HistoryQuery(namespace="prod", pod="web-0", container="app"),
    )
    form = _form(transport.requests[0])
    # 字段名带点 —— 必须加引号；精确等值过滤用 `:="value"`。
    assert '"kubernetes.namespace":="prod"' in form["query"]
    assert '"kubernetes.pod.name":="web-0"' in form["query"]
    assert '"kubernetes.container.name":="app"' in form["query"]


async def test_query_quotes_values_that_contain_quotes():
    """一个带引号的 Pod 名不能把查询拼坏。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace='pro"d'))
    form = _form(transport.requests[0])
    assert '"kubernetes.namespace":="pro\\"d"' in form["query"]


async def test_query_escapes_backslashes_and_newlines():
    """反斜杠与换行必须转义成 Go 风格字符串字面量。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace='a"b\\c\nd'))
    form = _form(transport.requests[0])
    assert '"kubernetes.namespace":="a\\"b\\\\c\\nd"' in form["query"]


async def test_query_uses_substring_match_for_the_keyword():
    """关键词是子串匹配：读者搜的是 trace id 片段、错误码片段。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", keyword="9f2c"))
    form = _form(transport.requests[0])
    assert '*"9f2c"*' in form["query"]


async def test_query_without_filters_matches_everything():
    """没有条件时是全量匹配 —— limit 必须真的兜住。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace=""))
    form = _form(transport.requests[0])
    assert form["query"] == "*"
    assert form["limit"] != str(MAX_HISTORY_LINES)  # 请求自己的 limit 更小


async def test_limit_is_clamped_to_the_adapter_ceiling():
    """读者请求 100000 行时，适配器必须自己再收一刀。

    这是**读**操作 —— 一个只读界面也能把别人的服务打挂。
    """
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", limit=100_000))
    form = _form(transport.requests[0])
    assert form["limit"] == str(MAX_HISTORY_LINES)


async def test_time_window_is_forwarded():
    adapter, transport = _adapter(_ndjson())
    await adapter.search(
        HistoryQuery(namespace="prod", since="2026-12-12T10:00:00Z", until="2026-12-12T11:00:00Z"),
    )
    form = _form(transport.requests[0])
    assert form["start"] == "2026-12-12T10:00:00Z"
    assert form["end"] == "2026-12-12T11:00:00Z"
    assert form["sort_direction"] == "asc"


async def test_results_are_sorted_ascending():
    """前端依赖正序 —— 后端排不排都得自己排。"""
    adapter, _ = _adapter(_ndjson(
        {"_time": "2026-12-12T10:00:02.000Z", "_msg": "later"},
        {"_time": "2026-12-12T10:00:01.000Z", "_msg": "earlier"},
    ))
    entries = await adapter.search(HistoryQuery(namespace="prod"))
    assert [e.content for e in entries] == ["earlier", "later"]


# ── 响应怎么翻（真实 NDJSON） ──────────────────────────────────────────


async def test_reads_message_and_container_from_the_response():
    adapter, _ = _adapter(_ndjson({
        "_time": "2026-12-12T10:00:01.123456789Z",
        "_msg": "hello",
        "kubernetes.container.name": "app",
    }))
    entries = await adapter.search(HistoryQuery(namespace="prod"))
    assert len(entries) == 1
    assert entries[0].content == "hello"
    assert entries[0].container == "app"


async def test_normalizes_the_timestamp_to_milliseconds():
    """VictoriaLogs 给纳秒；Culprit 约定是毫秒。

    两处形状不一致时，字符串比较（排序、按时间过滤）会错。
    """
    adapter, _ = _adapter(_ndjson({
        "_time": "2026-12-12T10:00:01.123456789Z",
        "_msg": "hello",
    }))
    entries = await adapter.search(HistoryQuery(namespace="prod"))
    assert entries[0].timestamp == "2026-12-12T10:00:01.123Z"


async def test_skips_blank_lines_and_handles_crlf():
    body = (
        "\r\n"
        '{"_time":"2026-12-12T10:00:02Z","_msg":"second"}\r\n'
        "\r\n"
        '{"_time":"2026-12-12T10:00:01Z","_msg":"first"}\r\n'
        "\r\n"
    )
    adapter, _ = _adapter(httpx.Response(200, text=body))
    entries = await adapter.search(HistoryQuery(namespace="prod"))
    assert [e.content for e in entries] == ["first", "second"]


async def test_reads_fields_when_the_message_is_not_at_the_top_level():
    """兼容旧的 `fields` 嵌套形状（旧 mock）；顶层优先。"""
    adapter, _ = _adapter(_ndjson({
        "_time": "2026-12-12T10:00:01Z",
        "fields": {"_msg": "from fields", "kubernetes.container.name": "c"},
    }))
    entries = await adapter.search(HistoryQuery(namespace="prod"))
    assert entries[0].content == "from fields"
    assert entries[0].container == "c"


async def test_legacy_hits_shape_is_still_tolerated():
    adapter, _ = _adapter(_legacy_hits({
        "_time": "2026-12-12T10:00:01Z",
        "_msg": "from hits",
        "fields": {"kubernetes.container.name": "c"},
    }))
    entries = await adapter.search(HistoryQuery(namespace="prod"))
    assert entries[0].content == "from hits"
    assert entries[0].container == "c"


async def test_empty_body_is_zero_results_not_unavailable():
    """真实后端没有匹配时返回空的响应流。"""
    adapter, _ = _adapter(httpx.Response(200, text=""))
    assert await adapter.search(HistoryQuery(namespace="prod")) == []


async def test_empty_ndjson_is_available_and_zero():
    """查到了，确实没有 —— 这是关于集群的事实。"""
    adapter, _ = _adapter(_ndjson())
    entries = await adapter.search(HistoryQuery(namespace="prod"))
    assert entries == []


async def test_a_malformed_ndjson_line_raises_unavailable():
    """半截/损坏的响应不能当成「零条」或悄悄丢掉。"""
    adapter, _ = _adapter(httpx.Response(
        200,
        text='{"_time":"2026-12-12T10:00:01Z","_msg":"ok"}\n{"_time":',
    ))
    with pytest.raises(HistoryBackendUnavailable):
        await adapter.search(HistoryQuery(namespace="prod"))


async def test_a_non_object_ndjson_line_raises_unavailable():
    adapter, _ = _adapter(httpx.Response(
        200,
        text='{"_time":"2026-12-12T10:00:01Z","_msg":"ok"}\n[1,2]\n',
    ))
    with pytest.raises(HistoryBackendUnavailable):
        await adapter.search(HistoryQuery(namespace="prod"))


# ── 「读不到」与「零条」 ───────────────────────────────────────────────


async def test_a_transport_failure_raises_unavailable():
    """连不上 —— 这是关于我们与后端之间那条链路的事实，不是「零条」。"""
    adapter, _ = _adapter(error=httpx.ConnectError("refused"))
    with pytest.raises(HistoryBackendUnavailable):
        await adapter.search(HistoryQuery(namespace="prod"))


async def test_a_server_error_raises_unavailable():
    adapter, _ = _adapter(httpx.Response(503, text="unavailable"))
    with pytest.raises(HistoryBackendUnavailable):
        await adapter.search(HistoryQuery(namespace="prod"))


async def test_a_client_error_raises_unavailable_not_empty():
    """4xx 是查询本身有问题（比如 LogsQL 写错了）。

    把它当「零条」的话，读者会以为这个 Pod 从来没出过错 —— 而真相是
    「我们的查询被拒绝了」。
    """
    adapter, _ = _adapter(httpx.Response(400, text="bad query"))
    with pytest.raises(HistoryBackendUnavailable):
        await adapter.search(HistoryQuery(namespace="prod"))


async def test_a_non_json_response_raises_unavailable():
    adapter, _ = _adapter(httpx.Response(200, text="<html>proxy error</html>"))
    with pytest.raises(HistoryBackendUnavailable):
        await adapter.search(HistoryQuery(namespace="prod"))


async def test_a_response_without_a_recognized_record_raises_unavailable():
    """不认识的响应形状 —— 不能当成「零条」。"""
    adapter, _ = _adapter(httpx.Response(200, json={"something": "else"}))
    with pytest.raises(HistoryBackendUnavailable):
        await adapter.search(HistoryQuery(namespace="prod"))


async def test_available_is_false_when_the_backend_is_down():
    adapter, _ = _adapter(error=httpx.ConnectError("refused"))
    assert await adapter.available() is False


async def test_available_is_false_on_a_server_error():
    adapter, _ = _adapter(httpx.Response(503))
    assert await adapter.available() is False


async def test_available_is_true_on_a_healthy_backend():
    adapter, _ = _adapter(httpx.Response(200, text="OK"))
    assert await adapter.available() is True


# ── 只读 ───────────────────────────────────────────────────────────────


async def test_only_issues_read_only_requests():
    """这个适配器**只读**。

    它不写、不删、不改集群里的任何东西 —— 它甚至不需要 kubeconfig。
    """
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod"))
    for request in transport.requests:
        assert request.method in ("GET", "POST"), request.method
    # 唯一的 POST 是给查询接口的（查询用 POST 是因为 LogsQL 可能很长）。
    for request in transport.requests:
        if request.method == "POST":
            assert "/select/logsql/query" in str(request.url)


# ── 字段名可配 ─────────────────────────────────────────────────────────
#
# 官方约定是 `kubernetes.*`，但客户的摄取配置可能用别的标签名。
# 把字段名写死在适配器里，就只能接「官方约定那一种」—— 而现场遇到的
# 往往是后者。


def _adapter_with_fields(**fields) -> tuple[VictoriaLogsAdapter, _RecordingTransport]:
    transport = _RecordingTransport(_ndjson(), None)
    client = httpx.AsyncClient(transport=transport)
    return VictoriaLogsAdapter("http://vl:9428", client=client, **fields), transport


async def test_the_namespace_filter_uses_the_default_field():
    adapter, transport = _adapter_with_fields()
    await adapter.search(HistoryQuery(namespace="prod"))
    assert '"kubernetes.namespace":="prod"' in _form(transport.requests[0])["query"]


async def test_the_field_names_are_configurable():
    """客户改了摄取标签名时，适配器要能跟着改。"""
    adapter, transport = _adapter_with_fields(
        namespace_field="k8s.ns.name",
        pod_field="k8s.pod",
        container_field="k8s.container",
    )
    await adapter.search(
        HistoryQuery(namespace="prod", pod="web-1", container="app")
    )
    body = _form(transport.requests[0])
    assert '"k8s.ns.name":="prod"' in body["query"]
    assert '"k8s.pod":="web-1"' in body["query"]
    assert '"k8s.container":="app"' in body["query"]


async def test_an_empty_field_name_falls_back_to_the_default():
    """配置成空串 = 没说 —— 用默认值，别把查询写成 `" "=...`。"""
    adapter, transport = _adapter_with_fields(namespace_field="")
    await adapter.search(HistoryQuery(namespace="prod"))
    assert '"kubernetes.namespace":="prod"' in _form(transport.requests[0])["query"]


async def test_the_container_name_is_read_from_the_configured_field():
    """查询与解析用**同一个**字段名。

    不然会出现「筛得出但显示不出容器名」—— 查询按一个名字筛，解析按另一个
    名字找。
    """
    transport = _RecordingTransport(
        _ndjson({"_msg": "boom", "_time": "2026-01-01T00:00:00Z",
                 "k8s.container": "app"}),
        None,
    )
    client = httpx.AsyncClient(transport=transport)
    adapter = VictoriaLogsAdapter(
        "http://vl:9428", client=client, container_field="k8s.container",
    )
    entries = await adapter.search(HistoryQuery(namespace="prod"))
    assert entries[0].container == "app"


# ── 时间窗收窄 ─────────────────────────────────────────────────────────
#
# 历史后端里可能横跨几个月，而「跨月检索」通常是「扫全表」—— 那不是
# Culprit 该替读者做的事，也不是一个**只读**界面该对别人的服务做的事。


async def test_a_wide_window_is_narrowed_to_the_most_recent_part():
    """窗口太长 → 保留最近的一段。"""
    adapter, transport = _adapter_with_fields()
    now = datetime.now(timezone.utc)
    start = (now - timedelta(days=90)).isoformat().replace("+00:00", "Z")
    await adapter.search(HistoryQuery(namespace="prod", since=start))
    body = _form(transport.requests[0])
    sent_start = body["start"]
    # 收窄后的窗口不超过 30 天。
    parsed = datetime.fromisoformat(sent_start.replace("Z", "+00:00"))
    assert (now - parsed).total_seconds() <= MAX_QUERY_WINDOW_SECONDS + 60


async def test_a_narrow_window_is_left_alone():
    """窗口本来就窄 → 原样送出去（不做无谓的改写）。

    「窄」是相对**现在**说的 —— 起点用「7 天前」这种相对形式最稳（不受
    测试跑在哪一天的影响）。
    """
    adapter, transport = _adapter_with_fields()
    now = datetime.now(timezone.utc)
    start = (now - timedelta(days=3)).isoformat().replace("+00:00", "Z")
    await adapter.search(HistoryQuery(namespace="prod", since=start))
    assert _form(transport.requests[0])["start"] == start


async def test_an_unreadable_since_is_not_narrowed():
    """认不出来的起点 = 「不知道」，不是「太宽」。

    宁可让后端自己处理一个它认识的格式 —— 我们猜错了就把查询改坏了。
    """
    adapter, transport = _adapter_with_fields()
    await adapter.search(HistoryQuery(namespace="prod", since="yesterday-ish"))
    assert _form(transport.requests[0])["start"] == "yesterday-ish"


async def test_no_since_means_no_start_bound():
    """没给起点 → 不收窄（后端自己处理）。

    「没给起点」与「起点读不出来」是两回事：前者是「不限」，后者是
    「不知道」。这里断言的是**没有起点**这个形状 —— 表单里没有 `start`
    字段（httpx 会省掉空值）。
    """
    adapter, transport = _adapter_with_fields()
    await adapter.search(HistoryQuery(namespace="prod"))
    body = _form(transport.requests[0])
    assert "start" not in body or body["start"] == ""


async def test_a_relative_since_is_understood():
    """`7d` 这种相对形式读者会写 —— 它按「现在」算。

    7 天在 30 天的窗口内，所以**不收窄**，但起点要被翻成绝对时间 ——
    后端不认 `7d` 这种写法。
    """
    adapter, transport = _adapter_with_fields()
    await adapter.search(HistoryQuery(namespace="prod", since="7d"))
    body = _form(transport.requests[0])
    parsed = datetime.fromisoformat(body["start"].replace("Z", "+00:00"))
    span = (datetime.now(timezone.utc) - parsed).total_seconds()
    assert 6 * 86400 < span < 8 * 86400


# ── 真实响应回放：解析 + 过滤语法 + 级别/时间/limit ────────────────────

#: 一段官方文档形状的 NDJSON 回放夹具：字段扁平、_time 纳秒、含空行。
REPLAY_NDJSON = (
    '{"_msg":"ERROR timeout talking to db","_stream":"{}",'
    '"_time":"2026-12-12T10:00:03.123456789Z",'
    '"kubernetes.container.name":"app","kubernetes.namespace":"prod",'
    '"kubernetes.pod.name":"web-1","level":"error"}\n'
    "\n"
    '{"_msg":"INFO listening on :8080","_stream":"{}",'
    '"_time":"2026-12-12T10:00:01.000000001Z",'
    '"kubernetes.container.name":"app","kubernetes.namespace":"prod",'
    '"kubernetes.pod.name":"web-1","level":"info"}\n'
    "\n"
    '{"_msg":"WARN retrying request","_time":"2026-12-12T10:00:02Z",'
    '"kubernetes.container.name":"worker","kubernetes.namespace":"prod",'
    '"kubernetes.pod.name":"web-2","level":"warn"}\n'
)


async def test_replay_of_real_ndjson_parses_filters_time_limit_and_levels():
    """回放真实形状响应：解析 → 排序 → 归一化时间 → 命中级别分类。

    同一次请求的表单同时证明过滤条件、时间窗与 limit 都被翻成了真实
    LogsQL 参数（服务端在真实部署里执行过滤/截断；回放夹具不重新过滤）。
    """
    from app.application.use_cases.history_logs import HistoryUseCases

    adapter, transport = _adapter(httpx.Response(200, text=REPLAY_NDJSON))
    out = await HistoryUseCases(adapter).search(
        namespace="prod",
        pod="web-1",
        container="app",
        since="2026-12-12T09:00:00Z",
        until="2026-12-12T11:00:00Z",
        keyword="timeout",
        limit=2,
    )
    form = _form(transport.requests[0])
    assert '"kubernetes.namespace":="prod"' in form["query"]
    assert '"kubernetes.pod.name":="web-1"' in form["query"]
    assert '"kubernetes.container.name":="app"' in form["query"]
    assert '*"timeout"*' in form["query"]
    assert form["start"] == "2026-12-12T09:00:00Z"
    assert form["end"] == "2026-12-12T11:00:00Z"
    assert form["limit"] == "2"
    assert form["sort_direction"] == "asc"

    assert out.available is True
    assert out.total == 3
    assert [i.timestamp for i in out.items] == [
        "2026-12-12T10:00:01.000Z",
        "2026-12-12T10:00:02.000Z",
        "2026-12-12T10:00:03.123Z",
    ]
    assert [i.severity for i in out.items] == ["info", "warn", "error"]
    assert [i.container for i in out.items] == ["app", "worker", "app"]


# ── 查询语法（与前端同一门语言）与分页 ────────────────────────────────


async def test_query_syntax_translates_level_and_negation_to_logsql():
    """`level:err -healthz` 与实时面板同义：级别下限 + 排除项。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", query="level:err -healthz"))
    logsql = _form(transport.requests[0])["query"]
    assert '"kubernetes.namespace":="prod"' in logsql
    # 级别下限翻成对常见级别字段/消息的 OR，且大小写不敏感。
    assert '(?i)^(?:error|err' in logsql
    assert '"_msg":~' in logsql
    # 排除项包成 NOT (...)。
    assert 'NOT (*"healthz"*)' in logsql


async def test_query_syntax_translates_container_pod_trace_and_json_fields():
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(
        namespace="prod",
        query='container:app pod:"web-1" trace:9f2c11ab status=500 "connection refused"',
    ))
    logsql = _form(transport.requests[0])["query"]
    assert '"kubernetes.container.name":="app"' in logsql
    assert '"kubernetes.pod.name":="web-1"' in logsql
    assert '*"9f2c11ab"*' in logsql
    assert '"status":="500"' in logsql
    assert '*"connection refused"*' in logsql


async def test_unparseable_query_falls_back_to_substring_like_the_ui():
    """悬空引号：整串按子串匹配 —— 与前端 legacy 语义一致。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", query='error "unterminated'))
    logsql = _form(transport.requests[0])["query"]
    assert '*"error \\"unterminated"*' in logsql


async def test_offset_is_forwarded_only_when_non_zero():
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", limit=50, offset=100))
    form = _form(transport.requests[0])
    assert form["offset"] == "100"
    assert form["limit"] == "50"

    adapter2, transport2 = _adapter(_ndjson())
    await adapter2.search(HistoryQuery(namespace="prod", limit=50))
    assert "offset" not in _form(transport2.requests[0])
