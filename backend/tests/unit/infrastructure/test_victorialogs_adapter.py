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
    # 大小写不敏感的子串：`*"9f2c"*` 是**敏感**的（官方文档明说），
    # `i("9f2c")` 又是整词匹配（不匹配 `trace9f2c`）—— 都不对。
    assert form["query"] == (
        '"kubernetes.namespace":="prod" "_msg":~"(?i)9f2c"'
    )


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

    发出的是 `MAX + 1`：多要的那一行只用来回答「本页之外还有没有」
    （LogsQL 不给总数），不返回给读者 —— 读者拿到的仍然至多 MAX 行。
    """
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", limit=100_000))
    form = _form(transport.requests[0])
    assert form["limit"] == str(MAX_HISTORY_LINES + 1)


async def test_time_window_is_forwarded():
    """`until` 是**含**的，VL 的 `end` 是 `[start, end)` —— 送出时加 1 微秒。

    不转的话，恰好落在 `until` 那一毫秒的行在历史页看不到，而单 Pod
    面板看得到（它按 `moment > cutoff` 裁）。同一个窗口在两个面必须给出
    同一行集。
    """
    adapter, transport = _adapter(_ndjson())
    await adapter.search(
        HistoryQuery(namespace="prod", since="2026-12-12T10:00:00Z", until="2026-12-12T11:00:00Z"),
    )
    form = _form(transport.requests[0])
    assert form["start"] == "2026-12-12T10:00:00Z"
    assert form["end"] == "2026-12-12T11:00:00.000001Z"
    assert form["sort_direction"] == "asc"


async def test_results_are_sorted_ascending():
    """前端依赖正序 —— 后端排不排都得自己排。"""
    adapter, _ = _adapter(_ndjson(
        {"_time": "2026-12-12T10:00:02.000Z", "_msg": "later"},
        {"_time": "2026-12-12T10:00:01.000Z", "_msg": "earlier"},
    ))
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert [e.content for e in page.entries] == ["earlier", "later"]
    assert page.has_more is False


async def test_sort_desc_returns_newest_first():
    """`sort=desc` 把最新的一行放在最前面 —— 值班最想看的是「最近那段」。"""
    adapter, transport = _adapter(_ndjson(
        {"_time": "2026-12-12T10:00:01.000Z", "_msg": "earlier"},
        {"_time": "2026-12-12T10:00:02.000Z", "_msg": "later"},
    ))
    page = await adapter.search(HistoryQuery(namespace="prod", sort="desc"))
    assert [e.content for e in page.entries] == ["later", "earlier"]
    assert _form(transport.requests[0])["sort_direction"] == "desc"


# ── 响应怎么翻（真实 NDJSON） ──────────────────────────────────────────


async def test_reads_message_and_container_from_the_response():
    adapter, _ = _adapter(_ndjson({
        "_time": "2026-12-12T10:00:01.123456789Z",
        "_msg": "hello",
        "kubernetes.container.name": "app",
    }))
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert len(page.entries) == 1
    assert page.entries[0].content == "hello"
    assert page.entries[0].container == "app"


async def test_reads_the_pod_attribution_from_the_configured_field():
    """跨 Pod 检索：一行错误必须能回答「是哪个副本打的」。

    没有它，搜到的一整墙行没有任何办法区分副本 —— 而这条路存在的
    全部理由就是跨 Pod。
    """
    adapter, _ = _adapter(_ndjson({
        "_time": "2026-12-12T10:00:01Z",
        "_msg": "boom",
        "kubernetes.container.name": "app",
        "kubernetes.pod.name": "web-2",
    }))
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert page.entries[0].pod == "web-2"
    assert page.entries[0].container == "app"


async def test_an_unreadable_pod_field_is_unknown_not_a_blank_pod_name():
    """读不到 Pod 名就留 `None` —— 不编一个叫空串的 Pod。"""
    adapter, _ = _adapter(_ndjson({"_time": "2026-12-12T10:00:01Z", "_msg": "x"}))
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert page.entries[0].pod is None


async def test_the_pod_name_is_read_from_the_nested_fields_shape():
    """旧的 `fields` 嵌套形状同样要读出归属。"""
    adapter, _ = _adapter(_ndjson({
        "_time": "2026-12-12T10:00:01Z",
        "fields": {"_msg": "boom", "kubernetes.pod.name": "web-1"},
    }))
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert page.entries[0].pod == "web-1"


async def test_normalizes_the_timestamp_to_milliseconds():
    """VictoriaLogs 给纳秒；Culprit 约定是毫秒。

    两处形状不一致时，字符串比较（排序、按时间过滤）会错。
    """
    adapter, _ = _adapter(_ndjson({
        "_time": "2026-12-12T10:00:01.123456789Z",
        "_msg": "hello",
    }))
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert page.entries[0].timestamp == "2026-12-12T10:00:01.123Z"


async def test_skips_blank_lines_and_handles_crlf():
    body = (
        "\r\n"
        '{"_time":"2026-12-12T10:00:02Z","_msg":"second"}\r\n'
        "\r\n"
        '{"_time":"2026-12-12T10:00:01Z","_msg":"first"}\r\n'
        "\r\n"
    )
    adapter, _ = _adapter(httpx.Response(200, text=body))
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert [e.content for e in page.entries] == ["first", "second"]


async def test_a_ndjson_record_with_a_unicode_line_separator_is_one_record():
    """`\\u2028` / `\\x85` 是**内容**，不是换行。

    `str.splitlines()` 会在它们那里把一条合法 NDJSON 记录切成两半，两半都
    解析失败，整次检索被报成「读不到」—— 而事实是后端给了完整的一页。
    """
    body = (
        '{"_time":"2026-12-12T10:00:01Z","_msg":"a\\u2028b"}\n'
        '{"_time":"2026-12-12T10:00:02Z","_msg":"c\\u0085d"}\n'
    )
    adapter, _ = _adapter(httpx.Response(200, text=body))
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert [e.content for e in page.entries] == ["a\u2028b", "c\x85d"]


async def test_reads_fields_when_the_message_is_not_at_the_top_level():
    """兼容旧的 `fields` 嵌套形状（旧 mock）；顶层优先。"""
    adapter, _ = _adapter(_ndjson({
        "_time": "2026-12-12T10:00:01Z",
        "fields": {"_msg": "from fields", "kubernetes.container.name": "c"},
    }))
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert page.entries[0].content == "from fields"
    assert page.entries[0].container == "c"


async def test_legacy_hits_shape_is_still_tolerated():
    adapter, _ = _adapter(_legacy_hits({
        "_time": "2026-12-12T10:00:01Z",
        "_msg": "from hits",
        "fields": {"kubernetes.container.name": "c"},
    }))
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert page.entries[0].content == "from hits"
    assert page.entries[0].container == "c"


async def test_empty_body_is_zero_results_not_unavailable():
    """真实后端没有匹配时返回空的响应流。"""
    adapter, _ = _adapter(httpx.Response(200, text=""))
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert page.entries == ()
    assert page.has_more is False


async def test_empty_ndjson_is_available_and_zero():
    """查到了，确实没有 —— 这是关于集群的事实。"""
    adapter, _ = _adapter(_ndjson())
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert page.entries == ()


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


async def test_a_partial_response_is_unavailable_not_a_short_page():
    """`VL-Partial-Response: true` = 有存储节点不可用，只拿到一部分行。

    把这一部分当成「查过了，只有这些」，读者会据此认定「这个 Pod 从来没
    出过错」—— 那是关于集群的一句假事实。所以是「不可用」，且说清楚
    为什么。
    """
    adapter, _ = _adapter(httpx.Response(
        200,
        text='{"_time":"2026-12-12T10:00:01Z","_msg":"ok"}\n',
        headers={"VL-Partial-Response": "true"},
    ))
    with pytest.raises(HistoryBackendUnavailable, match="部分结果"):
        await adapter.search(HistoryQuery(namespace="prod"))


async def test_a_partial_response_on_an_empty_body_is_not_zero_rows():
    """最危险的一种：一个节点没回 → 0 行 + partial。

    空 body 平时是「查到了，确实没有」，这一次不是。
    """
    adapter, _ = _adapter(httpx.Response(
        200, text="", headers={"VL-Partial-Response": "true"},
    ))
    with pytest.raises(HistoryBackendUnavailable):
        await adapter.search(HistoryQuery(namespace="prod"))


async def test_a_complete_response_header_is_not_treated_as_partial():
    """`false` = 完整；`unknown`（无缓冲流式查询）不是本次查询的部分证据。

    我们不是流式查询，完整时它就是 `false`。
    """
    for value in ("false", "unknown"):
        adapter, _ = _adapter(httpx.Response(
            200,
            text='{"_time":"2026-12-12T10:00:01Z","_msg":"ok"}\n',
            headers={"VL-Partial-Response": value},
        ))
        page = await adapter.search(HistoryQuery(namespace="prod"))
        assert len(page.entries) == 1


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
    page = await adapter.search(HistoryQuery(namespace="prod"))
    assert page.entries[0].container == "app"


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
    assert '"_msg":~"(?i)timeout"' in form["query"]
    assert form["start"] == "2026-12-12T09:00:00Z"
    assert form["end"] == "2026-12-12T11:00:00.000001Z"
    # 多要一行（`limit + 1`）：`has_more` 的唯一诚实来源 —— LogsQL 不给总数。
    assert form["limit"] == "3"
    assert form["sort_direction"] == "asc"

    assert out.available is True
    # `total` 是**本页**行数（limit=2），不是总数。回放夹具不重新过滤，
    # 所以 3 行里裁掉多要的那一行，剩下的是本页最早的两行。
    assert out.total == 2
    assert out.has_more is True
    assert [i.timestamp for i in out.items] == [
        "2026-12-12T10:00:01.000Z",
        "2026-12-12T10:00:02.000Z",
    ]
    assert [i.severity for i in out.items] == ["info", "warn"]
    assert [i.container for i in out.items] == ["app", "worker"]
    # 跨 Pod 检索：每行带归属，读者才知道是哪个副本打的。
    assert [i.pod for i in out.items] == ["web-1", "web-2"]


# ── 查询语法（与前端同一门语言）与分页 ────────────────────────────────


async def test_query_syntax_translates_level_and_negation_to_logsql():
    """`level:err -healthz` 与实时面板同义：级别下限 + 排除项。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", query="level:err -healthz"))
    logsql = _form(transport.requests[0])["query"]
    assert '"kubernetes.namespace":="prod"' in logsql
    # 级别下限翻成对常见级别字段/消息的 OR，且大小写不敏感。词表与
    # `log_classifier.py` 对齐：`erro`（log4j 缩写）也要认 —— 否则同一
    # 级别词在实时面有级别、在历史面查不到。
    assert '(?i)^(?:error|err|erro|' in logsql
    assert '"_msg":~' in logsql
    # OTel 集群的级别只在 `severity_text` / `severity_number` 里。
    assert '"severity_text":~' in logsql
    assert '"severity_number":>=17' in logsql
    # 排除项包成 NOT (...)，子串匹配同样是大小写不敏感的正则。
    assert 'NOT ("_msg":~"(?i)healthz")' in logsql


async def test_query_syntax_translates_container_pod_trace_and_json_fields():
    adapter, transport = _adapter(_ndjson())
    page = await adapter.search(HistoryQuery(
        namespace="prod",
        query='container:app pod:"web-1" trace:9f2c11ab status=500 "connection refused"',
    ))
    logsql = _form(transport.requests[0])["query"]
    assert '"kubernetes.container.name":="app"' in logsql
    assert '"kubernetes.pod.name":="web-1"' in logsql
    # 没配 trace 字段：回落正文子串，**并且**把「回落」如实报出去 ——
    # OTel 集群把 trace id 放在独立字段里，正文里根本没有。
    assert '"_msg":~"(?i)9f2c11ab"' in logsql
    assert page.trace_match == "message"
    assert '"status":="500"' in logsql
    assert '"_msg":~"(?i)connection\\\\ refused"' in logsql


async def test_a_configured_trace_field_matches_exactly_and_reports_it():
    """配了 trace 字段 → 精确匹配它，而不是在正文里扫。

    OTel 集群的正文里根本没有 trace id —— 扫正文等于永远查不到。
    """
    adapter, transport = _adapter_with_fields(trace_field="trace_id")
    page = await adapter.search(HistoryQuery(namespace="prod", query="trace:9f2c11ab"))
    logsql = _form(transport.requests[0])["query"]
    assert '"trace_id":="9f2c11ab"' in logsql
    assert '"_msg":~"(?i)9f2c11ab"' not in logsql
    assert page.trace_match == "field"


async def test_a_query_without_a_trace_term_reports_no_trace_match():
    """没有 `trace:` 条件时 `trace_match` 是空串 —— 不是「message」。"""
    adapter, _ = _adapter(_ndjson())
    page = await adapter.search(HistoryQuery(namespace="prod", query="level:err"))
    assert page.trace_match == ""


async def test_unparseable_query_falls_back_to_substring_like_the_ui():
    """悬空引号：整串按子串匹配 —— 与前端 legacy 语义一致。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", query='error "unterminated'))
    logsql = _form(transport.requests[0])["query"]
    # 同样大小写不敏感，且引号被正确转义 —— 读者输入不能把查询拼坏。
    assert logsql == (
        '"kubernetes.namespace":="prod" "_msg":~"(?i)error\\\\ \\"unterminated"'
    )


async def test_a_regex_metacharacter_in_the_keyword_is_literal_not_a_wildcard():
    """关键词里的 `.` 不是通配符 —— 它是读者搜的那段文本本身。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", keyword="a.b"))
    assert '"_msg":~"(?i)a\\\\.b"' in _form(transport.requests[0])["query"]


async def test_offset_is_forwarded_only_when_non_zero():
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", limit=50, offset=100))
    form = _form(transport.requests[0])
    assert form["offset"] == "100"
    # 多要一行用于 `has_more`。
    assert form["limit"] == "51"

    adapter2, transport2 = _adapter(_ndjson())
    await adapter2.search(HistoryQuery(namespace="prod", limit=50))
    assert "offset" not in _form(transport2.requests[0])


async def test_the_level_parameter_translates_exactly_like_the_level_query_term():
    """芯片点出来的级别与手写的 `level:err` 必须是**同一个东西**。

    它们走同一条翻译路径 —— 另开一条的话，两边迟早会漂，而漂掉的正是
    读者最常用的那个条件（级别）。
    """
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", level="err"))
    from_param = _form(transport.requests[0])["query"]

    adapter2, transport2 = _adapter(_ndjson())
    await adapter2.search(HistoryQuery(namespace="prod", query="level:err"))
    from_query = _form(transport2.requests[0])["query"]

    assert from_param == from_query
    assert '(?i)^(?:error|err|erro|' in from_param


async def test_the_level_parameter_and_a_level_query_term_are_anded():
    """两个都给时是 AND —— 不是「后者覆盖前者」。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(
        HistoryQuery(namespace="prod", level="err", query="container:app")
    )
    logsql = _form(transport.requests[0])["query"]
    assert '"kubernetes.container.name":="app"' in logsql
    assert '(?i)^(?:error|err|erro|' in logsql


async def test_no_level_parameter_leaves_the_query_alone():
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod"))
    logsql = _form(transport.requests[0])["query"]
    assert '(?i)^(?:error|err|erro|' not in logsql


async def test_a_json_condition_unpacks_the_message_before_filtering():
    """`key=value` 指的是 JSON 行**里面**的字段。

    k8s 应用常把整行 JSON 写进 `_msg` —— 那种字段在后端**不存在**，
    直接过滤它只会得到零行，而零行会被读成「这个条件没匹配到任何东西」。

    所以顺序是：先 `unpack_json` 解包，再 `| filter` 过滤。
    """
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", query="status=500"))
    logsql = _form(transport.requests[0])["query"]
    assert '| unpack_json from "_msg"' in logsql
    # 过滤在**管道之后** —— 前置过滤看不到解包出来的字段。
    unpack_at = logsql.index('unpack_json')
    filter_at = logsql.index('| filter ')
    assert unpack_at < filter_at
    assert '"status":="500"' in logsql


async def test_a_json_condition_alongside_other_conditions_keeps_them_all():
    """JSON 条件不吃掉别的条件 —— 全部是 AND。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(
        HistoryQuery(namespace="prod", query="container:app status=500")
    )
    logsql = _form(transport.requests[0])["query"]
    assert '"kubernetes.container.name":="app"' in logsql
    assert '| unpack_json from "_msg"' in logsql
    assert '"status":="500"' in logsql


async def test_no_json_condition_means_no_unpack_pipe():
    """没有 JSON 条件时**不加**那条管道 —— 多一条管道就是多一份开销。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", query="level:err"))
    logsql = _form(transport.requests[0])["query"]
    assert "unpack_json" not in logsql


async def test_a_regex_condition_becomes_a_regexp_filter():
    """正则开关打开 → 裸词按正则翻译（RE2 方言）。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(
        HistoryQuery(namespace="prod", query="timeout|deadline", regex=True)
    )
    logsql = _form(transport.requests[0])["query"]
    assert '"_msg":~"(?i)timeout|deadline"' in logsql


async def test_a_case_sensitive_condition_drops_the_insensitive_flag():
    """区分大小写 → 不带 `(?i)`。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(
        HistoryQuery(namespace="prod", query="Timeout", case_sensitive=True)
    )
    logsql = _form(transport.requests[0])["query"]
    assert '"_msg":~"Timeout"' in logsql
    assert "(?i)" not in logsql


async def test_a_regex_re2_cannot_compile_falls_back_to_a_literal():
    """RE2 编不过的正则按**字面量**处理 —— 不让后端返回 400。

    反向引用与环视是 JS 有、RE2 没有的语法。让它一路传到 VictoriaLogs
    会变成「历史检索不可用」，而真相是「读者写了一个这里不支持的正则」。
    """
    adapter, transport = _adapter(_ndjson())
    await adapter.search(
        HistoryQuery(namespace="prod", query=r"(a)\1", regex=True)
    )
    logsql = _form(transport.requests[0])["query"]
    # 转义了 → 当成字面量，而不是原样发出去。
    # （LogsQL 的字符串字面量本身还要再转义一次，所以是两层。）
    assert r"\\(a\\)\\\\1" in logsql


async def test_a_regex_the_parser_rejects_falls_back_to_a_literal():
    """编不过的正则（任何语法错）都回落成字面量。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(
        HistoryQuery(namespace="prod", query="(unclosed", regex=True)
    )
    logsql = _form(transport.requests[0])["query"]
    assert r"\(unclosed" in logsql


async def test_without_the_regex_flag_a_word_is_still_a_literal_substring():
    """没开正则 → 字面子串（不变的行为）。"""
    adapter, transport = _adapter(_ndjson())
    await adapter.search(HistoryQuery(namespace="prod", query="timeout|deadline"))
    logsql = _form(transport.requests[0])["query"]
    # `|` 被转义 → 它是一个字面字符，不是交替。
    assert r"timeout\\|deadline" in logsql


# ── hits（整个范围的分布） ───────────────────────────────────────────────


def _hits_json(timestamps: list[str], values: list[int], total: int) -> httpx.Response:
    """`/select/logsql/hits` 的真实响应形状。"""
    return httpx.Response(200, json={
        "hits": [{
            "fields": {}, "timestamps": timestamps, "values": values, "total": total,
        }],
    })


@pytest.mark.asyncio
async def test_hits_posts_to_the_hits_endpoint():
    adapter, transport = _adapter(_hits_json(["2024-01-01T00:00:00Z"], [7], 7))
    await adapter.hits(HistoryQuery(namespace="prod"), buckets=40)
    req = transport.requests[0]
    assert req.url.path == "/select/logsql/hits"
    form = _form(req)
    assert "query" in form and "end" in form and "step" in form
    # **没给起点也要有界**：VL 的 `start` 缺省 = 取库里最早一条日志的时间 ——
    # 一个跑了一年的后端会从一年前开始分桶。所以我们按 30 天上限补一个起点。
    assert "start" in form
    out = await adapter.hits(HistoryQuery(namespace="prod"), buckets=40)
    assert out.window_floor, '补的起点要如实报出去' 


@pytest.mark.asyncio
async def test_hits_rebuilds_an_even_grid_and_fills_empty_buckets():
    """空隙补 0 —— 丢掉空桶会让两次尖峰看起来挨在一起。"""
    adapter, transport = _adapter(_hits_json(
        ["2024-01-01T00:00:00Z", "2024-01-01T02:00:00Z"],
        [5, 9],
        14,
    ))
    # 显式给一个 3 小时的窗（不给起点会被补一个 30 天的下限）。
    out = await adapter.hits(HistoryQuery(
        namespace="prod",
        since="2024-01-01T00:00:00Z", until="2024-01-01T03:00:00Z",
    ), buckets=3)
    assert out.step_ms == 3_600_000  # 3 小时 / 3 桶 → 1 小时一格
    # 中间那一格必须存在、count 为 0。
    assert [b.count for b in out.buckets] == [5, 0, 9]
    assert out.total == 14
    assert out.window_floor == '', '读者给了起点就不该有兜底下限' 


@pytest.mark.asyncio
async def test_hits_total_comes_from_the_response_not_the_sum():
    """`total` 是后端的真数 —— 桶被截断时它比把桶加起来大。"""
    adapter, _ = _adapter(_hits_json(["2024-01-01T00:00:00Z"], [3], 999))
    out = await adapter.hits(HistoryQuery(namespace="prod"), buckets=40)
    assert out.total == 999
    assert sum(b.count for b in out.buckets) == 3


@pytest.mark.asyncio
async def test_hits_empty_response_is_an_empty_histogram_not_an_error():
    adapter, _ = _adapter(httpx.Response(200, json={"hits": []}))
    out = await adapter.hits(HistoryQuery(namespace="prod"), buckets=40)
    assert out.buckets == ()
    assert out.total == 0


@pytest.mark.asyncio
async def test_hits_5xx_raises_unavailable():
    adapter, _ = _adapter(httpx.Response(503, text="boom"))
    with pytest.raises(HistoryBackendUnavailable):
        await adapter.hits(HistoryQuery(namespace="prod"), buckets=40)


@pytest.mark.asyncio
async def test_hits_partial_response_raises_unavailable():
    """部分响应不是完整分布 —— 不能当成「这段时间就是这个量」。"""
    adapter, _ = _adapter(httpx.Response(
        200, json={"hits": []},
        headers={"VL-Partial-Response": "true"},
    ))
    with pytest.raises(HistoryBackendUnavailable):
        await adapter.hits(HistoryQuery(namespace="prod"), buckets=40)


@pytest.mark.asyncio
async def test_hits_not_json_raises_unavailable():
    adapter, _ = _adapter(httpx.Response(200, text="<html>oops</html>"))
    with pytest.raises(HistoryBackendUnavailable):
        await adapter.hits(HistoryQuery(namespace="prod"), buckets=40)


@pytest.mark.asyncio
async def test_hits_uses_the_same_query_conditions_as_search():
    """图与列表必须是同一批行 —— 否则 fig 说的是另一回事。"""
    adapter, transport = _adapter(_hits_json(["2024-01-01T00:00:00Z"], [1], 1))
    q = HistoryQuery(
        namespace="prod", pod="web-0", container="app",
        keyword="refused", query="level:err", level="err",
    )
    await adapter.hits(q, buckets=40)
    form = _form(transport.requests[0])
    logsql = form["query"]
    # namespace / pod / container 都在（精确等值过滤）。
    assert '"kubernetes.namespace":="prod"' in logsql
    assert '"kubernetes.pod.name":="web-0"' in logsql
    assert '"kubernetes.container.name":="app"' in logsql
