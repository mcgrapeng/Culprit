"""历史检索用例 —— 「不可用」与「零条」的分野。

这是本片最要紧的一条保证：

- **零条**：后端说「查过了，没有匹配的」。关于集群的事实。
- **不可用**：后端没配 / 连不上 / 超时。关于**我们与后端之间那条链路**
  的事实。

把后者说成前者，一个配错的历史后端就会让整个集群看起来「从来没出过
事」—— 值班的人会据此认定「没问题」。
"""
from __future__ import annotations

import pytest

from app.application.ports.historical_logs import (
    HistoryBackendUnavailable,
    HistoryHitBucket,
    HistoryHits,
    HistoryPage,
    HistoryQuery,
)
from app.application.use_cases.history_logs import HistoryUseCases
from app.domain.entities.resources import LogEntry
from app.domain.value_objects.primitives import ResourceRef


class _FakeBackend:
    name = "fake"

    def __init__(
        self, entries=None, error: Exception | None = None, available=True,
        has_more: bool = False, trace_match: str = "",
        hits: HistoryHits | None = None,
        honor_offset: bool = False,
    ):
        self._entries = entries or []
        self._error = error
        self._available = available
        self._has_more = has_more
        self._trace_match = trace_match
        self._hits = hits or HistoryHits()
        self._honor_offset = honor_offset
        self.queries: list[HistoryQuery] = []
        self.hits_calls: list[tuple[HistoryQuery, int]] = []

    async def available(self) -> bool:
        return self._available

    async def search(self, query: HistoryQuery) -> HistoryPage:
        self.queries.append(query)
        if self._error is not None:
            raise self._error
        # **按 limit 裁剪**（`limit` 是硬上限 —— 真实适配器就是这么做的）。
        # 不裁的话这个 fake 会比真后端「大方」：它一次给出全部 entries，
        # 于是「后端只给了 `limit` 行」这个前提在测试里不成立，深翻页那个
        # 死循环也就测不出来。
        #
        # `offset` 默认**不裁**（从 0 开始给）—— 既有用例断言的是「这一页
        # 拿到几行」，它们不关心 offset 被谁跳过。要看分块扫描的用例传
        # `honor_offset=True`：那时 fake 得像真后端那样按 offset 跳过，否则
        # 第二块会把第一块的行再给一遍，测试就为错的原因通过了。
        start = max(0, query.offset) if self._honor_offset else 0
        want = max(1, query.limit)
        window = self._entries[start:start + want]
        return HistoryPage(
            entries=tuple(window),
            has_more=self._has_more or len(self._entries) > start + want,
            trace_match=self._trace_match,
        )

    async def hits(self, query: HistoryQuery, *, buckets: int = 40) -> HistoryHits:
        self.hits_calls.append((query, buckets))
        if self._error is not None:
            raise self._error
        return self._hits


def _entry(
    content: str = "boom", ts: str = "2026-12-12T10:00:00.000Z",
    pod: str | None = None,
) -> LogEntry:
    return LogEntry(timestamp=ts, content=content, container="app", pod=pod)


# ── 没配置后端 ─────────────────────────────────────────────────────────


async def test_without_a_backend_it_says_so_rather_than_returning_zero_rows():
    """没配后端 ≠ 查过了没有。"""
    uc = HistoryUseCases(None)
    out = await uc.search(namespace="prod")
    assert out.available is False
    assert out.total == 0
    # 原因要说清楚 —— 读者得知道是自己没配，而不是「这个 Pod 干净」。
    assert "没有配置" in out.unavailable_reason
    assert out.backend == ""


# ── 后端可用 ───────────────────────────────────────────────────────────


async def test_returns_the_rows_when_the_backend_answers():
    backend = _FakeBackend([_entry("first"), _entry("second")])
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod")
    assert out.available is True
    assert out.total == 2
    assert out.backend == "fake"
    assert out.items[0].content == "first"


async def test_every_row_carries_its_pod_attribution():
    """跨 Pod 搜到一行错误，读者必须知道是哪个副本打的。

    `total` / 级别 / 内容都对，却没有 `pod`，等于把「哪个副本出事了」
    这个唯一有用的事实丢掉了。
    """
    backend = _FakeBackend([
        _entry("boom", pod="web-1"),
        _entry("boom", ts="2026-12-12T10:00:01.000Z", pod="web-2"),
    ])
    out = await HistoryUseCases(backend).search(namespace="prod")
    assert [i.pod for i in out.items] == ["web-1", "web-2"]


async def test_total_is_the_page_size_and_has_more_is_passed_through():
    """`total` 是本页行数，**不是总数** —— 后端不给总数，我们不编一个。

    「后面还有没有」是适配器多要一行换来的事实，原样透传，不在这里
    重新推断。
    """
    backend = _FakeBackend([_entry("a"), _entry("b")], has_more=True)
    out = await HistoryUseCases(backend).search(namespace="prod", limit=2)
    assert out.total == 2
    assert out.has_more is True


async def test_an_empty_page_reports_no_more_rows():
    backend = _FakeBackend([])
    out = await HistoryUseCases(backend).search(namespace="prod")
    assert out.total == 0
    assert out.has_more is False


async def test_the_trace_match_kind_is_passed_through():
    """`trace:` 走的是字段精确匹配还是正文回落 —— 如实报出去。"""
    backend = _FakeBackend([], trace_match="field")
    out = await HistoryUseCases(backend).search(namespace="prod", query="trace:abc")
    assert out.trace_match == "field"


async def test_sort_reaches_the_backend_and_defaults_to_ascending():
    """方向是适配器的事（它才懂后端怎么排），但用例必须把它传下去。"""
    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    await uc.search(namespace="prod", sort="desc")
    assert backend.queries[0].sort == "desc"

    await uc.search(namespace="prod")
    assert backend.queries[1].sort == "asc"


async def test_an_unavailable_page_reports_no_has_more():
    """读不到的那一次不能带 `has_more=True` —— 那不是「还有更多」，是没查到。"""
    backend = _FakeBackend(error=HistoryBackendUnavailable("部分结果"))
    out = await HistoryUseCases(backend).search(namespace="prod")
    assert out.available is False
    assert out.has_more is False
    assert out.total == 0


async def test_an_empty_result_is_available_and_zero():
    """查过了，确实没有 —— 这是可用状态下的零条。"""
    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod")
    assert out.available is True
    assert out.total == 0
    assert out.unavailable_reason == ""


async def test_the_query_reaches_the_backend_verbatim():
    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    await uc.search(
        namespace="prod", pod="web-0", container="app",
        since="2h", until="1h", keyword="boom", limit=42,
    )
    q = backend.queries[0]
    assert q.namespace == "prod"
    assert q.pod == "web-0"
    assert q.container == "app"
    assert q.since == "2h"
    assert q.until == "1h"
    assert q.keyword == "boom"
    assert q.limit == 42


async def test_an_unparseable_since_is_an_input_error_not_an_unavailable_backend():
    """认不出的 `since` 是输入错误 —— 不能落成「后端不可用」。"""
    backend = _FakeBackend([])
    with pytest.raises(ValueError):
        await HistoryUseCases(backend).search(namespace="prod", since="not-a-time")
    assert backend.queries == []


async def test_an_unparseable_until_is_an_input_error():
    backend = _FakeBackend([])
    with pytest.raises(ValueError):
        await HistoryUseCases(backend).search(namespace="prod", until="not-a-time")
    assert backend.queries == []


async def test_an_inverted_window_is_an_input_error():
    """`since=1h` / `until=2h` 是倒的：结束时刻比起点早。

    短格式是「从现在往前推 N」，所以 `until` 比 `since` 更早。这种窗口里
    没有任何一行能存在 —— 直接说输入错了，不要拿去扫后端。
    """
    backend = _FakeBackend([])
    with pytest.raises(ValueError):
        await HistoryUseCases(backend).search(namespace="prod", since="1h", until="2h")
    assert backend.queries == []


async def test_blank_optionals_become_none_not_empty_strings():
    """空串不是「一个叫空串的 Pod」—— 是「不筛 Pod」。"""
    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    await uc.search(namespace="prod", pod="", container="", since="", keyword="")
    q = backend.queries[0]
    assert q.pod is None
    assert q.container is None
    assert q.since is None
    assert q.keyword is None


# ── 后端不可用 ─────────────────────────────────────────────────────────


async def test_a_backend_failure_is_unavailable_not_zero_rows():
    """读不到就说读不到。"""
    backend = _FakeBackend(error=HistoryBackendUnavailable("connection refused"))
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod")
    assert out.available is False
    assert out.total == 0
    assert "connection refused" in out.unavailable_reason
    # 后端名仍然要给 —— 读者要知道是哪条路不通。
    assert out.backend == "fake"


async def test_an_unavailable_backend_is_not_the_same_as_an_empty_one():
    """两条路的结果必须能分辨。"""
    down = await HistoryUseCases(
        _FakeBackend(error=HistoryBackendUnavailable("down")),
    ).search(namespace="prod")
    empty = await HistoryUseCases(_FakeBackend([])).search(namespace="prod")
    assert down.available != empty.available
    assert down.unavailable_reason != empty.unavailable_reason


# ── 分类与清洗 ─────────────────────────────────────────────────────────


async def test_rows_are_classified_and_stripped_like_the_live_path():
    """历史行与当前行的处理必须一样 —— 否则同一个词在两个面板里级别不同。"""
    backend = _FakeBackend([
        LogEntry(
            timestamp="2026-12-12T10:00:00.000Z",
            content="2026-12-12 10:00:00 ERROR something broke",
            container="app",
        ),
    ])
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod")
    assert out.items[0].severity == "error"
    # 应用自己的 `<timestamp> <LEVEL>` 前缀被去掉（面板自己显示时间和级别）。
    assert not out.items[0].content.startswith("2026-12-12 10:00:00 ERROR")
    assert "something broke" in out.items[0].content


# ── 默认路径不受影响 ───────────────────────────────────────────────────


async def test_the_live_log_path_is_untouched_by_the_history_backend():
    """历史后端的存在**不改变**读当前实例的那条路。

    这是「可选」的底线：装了/配了历史后端，读当前实例的日志必须还是
    原来那个样子 —— 同一个结果、同一套分类、同一份时间戳。
    """
    from app.application.use_cases.logs import LogUseCases

    class _Repo:
        def __init__(self, entries):
            self.entries = entries
            self.previous_flags = []

        async def read_logs(self, ref, container, tail, since=None, previous=False):
            self.previous_flags.append(previous)
            return list(self.entries)

        def stream_logs(self, ref, container, tail, stop_event=None):
            yield from self.entries

    entries = [
        LogEntry(
            timestamp="2026-12-12T10:00:00.000Z",
            content="2026-12-12 10:00:00 ERROR boom",
            container="app",
        ),
    ]

    # 没有历史后端时。
    repo_without = _Repo(entries)
    plain = await LogUseCases(repo_without).read_history(
        ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p"),
        None, 10,
    )

    # 配了历史后端时 —— 那条路**一点也不能变**。
    repo_with = _Repo(entries)
    HistoryUseCases(_FakeBackend())
    with_backend = await LogUseCases(repo_with).read_history(
        ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p"),
        None, 10,
    )

    assert plain == with_backend
    assert plain[0].severity == "error"
    assert plain[0].timestamp == "2026-12-12T10:00:00.000Z"


async def test_the_previous_flag_still_reaches_the_apiserver_path():
    """`--previous` 走的是 apiserver，与历史后端无关。

    它读的是**上一个实例**（崩溃前那一轮）；历史后端读的是**所有历史**。
    两者不能混 —— 所以历史后端开着也不该影响 `--previous` 的读法。
    """
    from app.application.use_cases.logs import LogUseCases

    class _Repo:
        def __init__(self):
            self.previous_flags = []

        async def read_logs(self, ref, container, tail, since=None, previous=False):
            self.previous_flags.append(previous)
            return []

        def stream_logs(self, ref, container, tail, stop_event=None):
            return iter([])

    repo = _Repo()
    await LogUseCases(repo).read_history(
        ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p"),
        None, 10, previous=True,
    )
    assert repo.previous_flags == [True]



# ── query 语法 / 分页 / 收窄声明 ────────────────────────────────────────


async def test_query_syntax_reaches_the_backend_and_blank_becomes_none():
    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    # 带 `level:` 的查询会超取并在后端精筛 —— 见下面的级别节。
    await uc.search(namespace="prod", query="container:app -healthz", limit=10, offset=20)
    q = backend.queries[0]
    assert q.query == "container:app -healthz"
    assert q.offset == 20

    await uc.search(namespace="prod", query="")
    assert backend.queries[1].query is None


async def test_a_wide_window_is_reported_as_narrowed_not_silently():
    """读者要 90 天、上限 30 天：报 `narrowed_from`，不静默。"""
    from datetime import datetime, timedelta, timezone

    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    start = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat().replace("+00:00", "Z")
    out = await uc.search(namespace="prod", since=start)
    assert out.narrowed_from == start


async def test_a_wide_window_reaches_the_backend_as_the_same_query_object():
    """用例报的收窄与适配器实际查的窗口是同一份逻辑。"""
    from datetime import datetime, timedelta, timezone

    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    start = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat().replace("+00:00", "Z")
    await uc.search(namespace="prod", since=start)
    assert backend.queries[0].since == start


async def test_a_narrow_window_is_not_reported_as_narrowed():
    from datetime import datetime, timedelta, timezone

    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    start = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
    out = await uc.search(namespace="prod", since=start)
    assert out.narrowed_from == ""


# ── 级别下限（读者点的芯片 → level 参数） ───────────────────────────────


async def test_the_level_reaches_the_backend():
    """芯片点出来的级别是一个**条件**，不是一个前端显示。

    前端把它显示成一枚芯片，但筛的是后端 —— 所以它必须走到后端的查询里，
    否则前端只能筛当前页（读者会以为「整个范围就这些」）。
    """
    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    await uc.search(namespace="prod", level="err")
    assert backend.queries[0].level == "err"


async def test_an_unknown_level_word_is_an_input_error_not_an_unavailable_backend():
    """认不出的级别词是**输入错误** —— 与 since/until 同一个理由。

    读者按提示去修后端连接，而真正要改的是自己填的级别。
    """
    backend = _FakeBackend([], error=HistoryBackendUnavailable("后端挂了"))
    uc = HistoryUseCases(backend)
    with pytest.raises(ValueError, match="level"):
        await uc.search(namespace="prod", level="nope")
    # **没有**走到后端 —— 错误在任何读取之前就抛了。
    assert backend.queries == []


async def test_a_blank_level_means_no_level_condition():
    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    await uc.search(namespace="prod", level="  ")
    assert backend.queries[0].level is None


async def test_no_level_means_no_level_condition():
    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    await uc.search(namespace="prod")
    assert backend.queries[0].level is None


async def test_the_unknown_level_word_is_accepted_as_a_level():
    """`unknown` 是**一等档位**，不是拼错的词。

    查询语法早就认它（`level:unknown` / `level>=unknown` / `severity:unknown`
    三处入口），级别下限判定也认它（`is_at_least` 的 `unknown_only`）。
    校验用的 `is_known_level` 不认它，于是 `level=unknown` 这个参数在读取
    之前就被当成「输入错误」扔回 400 —— 同一件事，两条路给出不同的答案。

    读者点的是「未识别」那一枚芯片；芯片点出来的东西必须是能用的。
    """
    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    await uc.search(namespace="prod", level="unknown")
    assert backend.queries[0].level == "unknown"


async def test_the_unknown_level_filter_keeps_only_the_unclassified_lines():
    """`level=unknown` 只留**级别认不出来**的行。

    它不是「错误」也不是「信息」—— 是**没有级别**的那些行。实时的「未识别」
    芯片是同一件事，同一个意思。
    """
    backend = _FakeBackend([
        _entry("plain line with no level at all"),
        _entry('level=error msg="boom"'),
        _entry("level=info msg=hello"),
    ])
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod", level="unknown")
    assert out.level_exact is True
    assert out.total == 1
    assert "no level at all" in out.items[0].content


async def test_a_level_floor_never_keeps_an_unclassified_line():
    """「≥ 某档」不包含**没有级别**的行 —— 它连档位都没有。

    未识别的行有自己的芯片（与另两页的「未识别」一致）。若它同时被
    「≥ INFO」收走，那枚芯片说的就不是读者以为的那件事。
    """
    backend = _FakeBackend([
        _entry("plain line with no level at all"),
        _entry('level=info msg=hello'),
    ])
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod", level="info")
    assert out.level_exact is True
    assert out.total == 1
    assert "hello" in out.items[0].content


async def test_the_regex_and_case_sensitive_flags_reach_the_backend():
    """两枚开关是**后端条件** —— 前端显示成开关，筛的是后端。"""
    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    await uc.search(namespace="prod", regex=True, case_sensitive=True)
    assert backend.queries[0].regex is True
    assert backend.queries[0].case_sensitive is True


async def test_the_flags_default_to_off():
    backend = _FakeBackend([])
    uc = HistoryUseCases(backend)
    await uc.search(namespace="prod")
    assert backend.queries[0].regex is False
    assert backend.queries[0].case_sensitive is False


# ── 级别条件：粗筛 → 后端精筛 → 如实报告 ────────────────────────────────


async def test_a_level_condition_is_re_filtered_by_the_classifier():
    """`level:` 是**近似**的粗筛，精确判定要在读回来之后做。

    维多利亚日志（LogsQL）侧只能按候选字段名 OR + 正文级别词 + OTel 数值
    区间近似 —— 它不是 Culprit 的分类器。一行 `"level=info msg='FATAL: x'"`
    在 LogsQL 侧可能被 `level:err` 的正文词命中，而分类器说它是 info。

    所以带级别条件时必须再筛一遍；否则同一个 `level:err` 在实时面板与
    历史检索里给出不同的行。
    """
    backend = _FakeBackend([
        _entry("ERROR boom"),
        _entry("level=info msg='FATAL: x'"),
        _entry("INFO ok"),
    ])
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod", level="err")

    # 只留下分类器认作 error 的那一行。
    assert [i.content for i in out.items] == ["boom"]
    assert out.level_exact is True
    # 读了 3 行、筛掉 2 行 —— 读者能当场核对。
    assert out.level_read == 3
    assert out.level_dropped == 2


async def test_a_level_term_inside_the_query_is_re_filtered_too():
    """`query` 里的 `level:err` 与 `level` 参数是同一件事 —— 同样要精筛。"""
    backend = _FakeBackend([_entry("ERROR a"), _entry("INFO b")])
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod", query="level:err")
    assert [i.content for i in out.items] == ["a"]
    assert out.level_exact is True
    assert out.level_dropped == 1


async def test_without_a_level_condition_there_is_no_re_filter():
    """没有级别条件就不精筛 —— 行为与以前逐字相同（offset 也不动）。"""
    backend = _FakeBackend([_entry("INFO a"), _entry("ERROR b")])
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod", query="container:app", limit=10, offset=20)
    assert out.level_exact is False
    assert out.level_dropped == 0
    # `level_read` 是「交给这次精筛多少行」—— 没有精筛就是 0，不是「这一页
    # 有多少行」（那个数是 `total`）。
    assert out.level_read == 0
    assert backend.queries[0].offset == 20
    # 不带级别条件时这一页跳过的就是请求的那 20 行 —— 原样回报。
    assert out.offset == 20
    assert len(out.items) == 2


async def test_the_level_overfetches_and_slices_the_page_after_filtering():
    """精筛会改变行位置 → offset 必须在精筛之后切片。

    不超取的话，`limit=2` 只读回 2 行，筛掉 1 行就只剩 1 行 —— 读者以为
    「只有这一行符合」。所以读 `want * 4`。
    """
    entries = [_entry("INFO nope")] * 3 + [_entry("ERROR yes")] * 4
    backend = _FakeBackend(entries)
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod", level="err", limit=2, offset=0)
    q = backend.queries[0]
    # 从 0 读、读得比一页多（超取），offset 不交给后端。
    assert q.offset == 0
    assert q.limit == 8
    assert [i.content for i in out.items] == ["yes", "yes"]
    assert out.has_more is True
    # `offset` 说的是「这一页在返回的行集里跳过了多少行」—— 第一页是 0。
    assert out.offset == 0


async def test_the_second_page_does_not_repeat_or_skip_lines():
    """第二页接着精筛后的集合走，不重复也不漏（`offset` 是精筛后的）。"""
    entries = [_entry("ERROR 1"), _entry("ERROR 2"), _entry("ERROR 3")]
    backend = _FakeBackend(entries)
    uc = HistoryUseCases(backend)
    page2 = await uc.search(namespace="prod", level="err", limit=2, offset=2)
    assert [i.content for i in page2.items] == ["3"]
    assert page2.has_more is False
    # 报给读者的是**这一页跳过了多少行**（2），不是交给后端的那个（0）——
    # 报 0 等于说「这是第一页」，翻页器会把读者绕回同一起点。
    assert page2.offset == 2


async def test_an_excluded_level_term_is_also_re_filtered():
    """`-level:err` 同样要精确判 —— 否则排除掉的是「像 err」的行。"""
    backend = _FakeBackend([
        _entry("ERROR a"),
        _entry("INFO b"),
        _entry("level=info msg='ERROR inside text'"),
    ])
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod", query="-level:err")
    # 分类器认作 error 的那一行被排除；info 行（哪怕正文含 ERROR 词）保留。
    assert [i.content for i in out.items] == ["b", "level=info msg='ERROR inside text'"]


async def test_the_unavailable_path_does_not_invent_level_counts():
    backend = _FakeBackend([], error=HistoryBackendUnavailable("挂了"))
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod", level="err")
    assert out.available is False
    assert out.level_read == 0
    assert out.level_dropped == 0


# ── hits（整个范围的分布） ─────────────────────────────────────────────


async def test_hits_without_a_backend_says_why_instead_of_an_empty_chart():
    """没配后端 ≠ 这段时间没有日志。空分布会被读成后者。"""
    out = await HistoryUseCases(None).hits(namespace="prod")
    assert out.available is False
    assert out.buckets == []
    assert "没有配置" in out.unavailable_reason


async def test_hits_passes_the_same_conditions_as_search():
    """图与列表必须说同一批行 —— 条件不同的话那是另一回事。"""
    backend = _FakeBackend()
    uc = HistoryUseCases(backend)
    await uc.hits(
        namespace="prod", pod="web-0", container="app",
        since="2h", until="1h", keyword="refused",
        query="level:err", level="err", regex=True, case_sensitive=True,
        buckets=12,
    )
    q, buckets = backend.hits_calls[0]
    assert q.namespace == "prod"
    assert q.pod == "web-0"
    assert q.container == "app"
    assert q.since == "2h"
    assert q.until == "1h"
    assert q.keyword == "refused"
    assert q.query == "level:err"
    assert q.level == "err"
    assert q.regex is True and q.case_sensitive is True
    assert buckets == 12


async def test_hits_maps_buckets_and_total_into_the_dto():
    backend = _FakeBackend(hits=HistoryHits(
        buckets=(
            HistoryHitBucket(start=1000, end=2000, count=3, errors=1),
            HistoryHitBucket(start=2000, end=3000, count=0, errors=0),
        ),
        step_ms=1000,
        total=42,
        window_floor="2026-12-03T00:00:00Z",
    ))
    out = await HistoryUseCases(backend).hits(namespace="prod")
    assert out.available is True
    assert out.step_ms == 1000
    # `total` 是后端的真数 —— 不是把桶加起来（这里桶加起来只有 3）。
    assert out.total == 42
    assert [b.count for b in out.buckets] == [3, 0]
    assert out.buckets[0].errors == 1
    # 补的窗口下限要如实报出去。
    assert out.window_floor == "2026-12-03T00:00:00Z"


async def test_hits_backend_failure_is_unavailable_not_an_empty_histogram():
    backend = _FakeBackend(error=HistoryBackendUnavailable("连不上"))
    out = await HistoryUseCases(backend).hits(namespace="prod")
    assert out.available is False
    assert "连不上" in out.unavailable_reason
    assert out.buckets == []


async def test_hits_checks_the_namespace_gate_before_touching_the_backend():
    """与 `search` 同一条权限闸 —— 分布也是日志的读法。"""
    from app.application.use_cases.history_logs import NamespaceNotVisible

    async def not_visible(namespace: str) -> bool:
        return False

    backend = _FakeBackend()
    uc = HistoryUseCases(backend, namespace_visible=not_visible)
    with pytest.raises(NamespaceNotVisible):
        await uc.hits(namespace="team-b")
    assert backend.hits_calls == [], '被拒的调用不该碰后端'


async def test_hits_rejects_an_unparseable_window_like_search_does():
    """非法时间窗是**输入错误**（400），不是「后端不可用」。"""
    uc = HistoryUseCases(_FakeBackend())
    with pytest.raises(ValueError):
        await uc.hits(namespace="prod", since="not-a-time")


async def test_a_deep_page_with_a_level_filter_does_not_report_more_while_empty():
    """深翻页：`has_more=True` 而这一页是空的 —— 那是一个死循环。

    带级别条件时后端从 0 读、超取 `want * 4`，而那个数被 `MAX_HISTORY_LINES`
    (5000) 截住。于是 `offset=1300 limit=500` 时 `want=1800`、`want*4=7200`
    被截成 5000 —— 而读者要的第 1300..1800 行**就在这 5000 行里**，
    只是精筛之后被 `kept[1300:1800]` 切到了外面（或者那一段本来就没了）。

    这一条钉的是那句自相矛盾的话：**「后面还有」而这一页什么都没有**。
    翻页器拿到它会再点一次「下一页」，而下一页同样空 —— 永远。
    """
    # 2000 行 ERROR：精筛全留。读者翻到第 1300 行起的一页。
    entries = [_entry(f"ERROR {i}") for i in range(2000)]
    backend = _FakeBackend(entries, has_more=True, honor_offset=True)
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod", level="err", limit=500, offset=1300)
    q = backend.queries[0]
    # 后端只被要了 5000 行（上限），而真实需要 1800 行。
    assert q.limit == 5000
    # 这一页应该拿得到 500 行 —— 1300..1800 全在收进来的 2000 行里。
    assert len(out.items) == 500


async def test_a_page_past_the_overfetch_cap_is_not_empty_with_more_flag_on():
    """**死循环**：`offset` 越过 `fetch_limit` 之后，每翻一页都空而 `has_more` 一直是 True。

    `fetch_limit = min(want * 4, MAX_HISTORY_LINES)`，而 `MAX_HISTORY_LINES`
    是 5000。读者翻到 `offset=6000`（`limit=500`）时：

    - `want = 6500`，`fetch_limit = 5000` —— 只跟后端要了 5000 行；
    - `kept` 至多 5000 行，而 `sliced = kept[6000:6500]` 取到的是**空集**；
    - `has_more` = `len(kept) > 6500`（False）**或** `page.has_more`（True，因为
      适配器多要了一行、确实还有 5000 行之后的那些）→ **True**。

    于是界面显示「后面还有」而这一页一行都没有。读者点「下一页」，同一件事
    再来一遍 —— 永远翻不到底，也永远回不到头。
    """
    entries = [_entry(f"ERROR {i}") for i in range(9000)]
    backend = _FakeBackend(entries, has_more=True, honor_offset=True)
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod", level="err", limit=500, offset=6000)
    assert not (out.has_more and not out.items), (
        "has_more=True 而这一页是空的 —— 翻页器会陷进一个永远到不了的下一页"
    )


async def test_hitting_the_scan_cap_stops_paging_and_says_so():
    """撞上扫描上限：不再说「后面还有」，并如实报 `level_scan_capped`。

    带级别条件时要「从 0 往后数」，而一次能要到的行数是硬上限 —— 深翻页
    只能靠多趟往返。趟数有上限（`_LEVEL_SCAN_MAX_CHUNKS`），撞上去说明
    我们**没有**走完整个范围：此时 `has_more` 必须是 False（否则界面给出
    一个永远空的「下一页」），而 `level_scan_capped` 让界面能说「结果停在
    这里，不是没有更多」。
    """
    # 每行都**不**符合级别条件 —— 精筛一行都留不下，于是「凑够一页」这个
    # 目标永远达不到，只能一路扫到撞上限。块大小是 `limit*4` = 2000 行、
    # 上限 10 块，所以要有两万行以上才撞得上（9000 行会先被扫完）。
    entries = [_entry(f"INFO noise {i}") for i in range(30000)]
    backend = _FakeBackend(entries, has_more=True, honor_offset=True)
    uc = HistoryUseCases(backend)
    out = await uc.search(namespace="prod", level="err", limit=500, offset=0)

    assert out.level_scan_capped is True
    assert out.has_more is False, "撞上限还说「后面还有」= 一个永远空的下一页"
    assert out.items == []
    # 扫了有上限那么多块，不是把 9000 行全扫一遍。
    assert 1 < len(backend.queries) <= 10
