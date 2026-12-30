"""按查询语法在内存里匹配行 —— 服务端取证的筛选层。

这一层此前**不存在**：`log_query.py` 只解析查询，`log_classifier.py` 只定级，
中间那一步（把查询应用到行上）只有前端有（`useLogFilters.ts`）。服务端
取证要在**读回集群之后**按读者的查询筛行，所以它必须存在。

**口径必须与前端一致** —— 否则同一个查询在面板里筛出 20 行、在取证里
筛出 3 行，读者会以为其中一个是错的。
"""
from __future__ import annotations

from app.domain.services.log_match import (
    LogQueryMatcher,
    MatchableLine,
    extract_trace_id,
    filter_lines,
    parse_json_fields,
)


def _line(content="x", *, container="app", pod="web-1", severity="info", ts=""):
    return MatchableLine(
        content=content, container=container, pod=pod, severity=severity, timestamp=ts,
    )


class TestLevelTerms:
    """`level:err` 是**下限**语义 —— error 及以上，不是「恰好等于 error」。"""

    def test_error_matches_error_and_above(self):
        m = LogQueryMatcher.parse("level:err")
        assert m.matches(_line(severity="error"))
        assert m.matches(_line(severity="critical"))
        assert m.matches(_line(severity="fatal"))

    def test_error_excludes_below(self):
        m = LogQueryMatcher.parse("level:err")
        assert not m.matches(_line(severity="warn"))
        assert not m.matches(_line(severity="info"))
        assert not m.matches(_line(severity="debug"))

    def test_unknown_severity_never_satisfies_a_real_threshold(self):
        """没认出级别的行**不进**任何真实档位。

        与前端 `rowSeverityRank` 同一口径：unknown 的 rank 是 0，不是 1 ——
        它在「INFO+」这一档里以前算 INFO，于是芯片写着「INFO+ 513」而真相
        是 513 行都没被认出来。
        """
        m = LogQueryMatcher.parse("level:info")
        assert not m.matches(_line(severity="unknown"))

    def test_unknown_term_matches_only_unrecognised_lines(self):
        m = LogQueryMatcher.parse("level:unknown")
        assert m.matches(_line(severity="unknown"))
        assert not m.matches(_line(severity="error"))

    def test_a_threshold_matches_a_higher_threshold(self):
        m = LogQueryMatcher.parse("level>=warn")
        assert m.matches(_line(severity="warn"))
        assert m.matches(_line(severity="error"))
        assert not m.matches(_line(severity="info"))


class TestAttributionTerms:
    def test_container_is_exact_and_case_insensitive(self):
        m = LogQueryMatcher.parse("container:app")
        assert m.matches(_line(container="app"))
        assert m.matches(_line(container="APP"))
        assert not m.matches(_line(container="app-sidecar"))

    def test_pod_is_exact(self):
        m = LogQueryMatcher.parse("pod:web-1")
        assert m.matches(_line(pod="web-1"))
        assert not m.matches(_line(pod="web-10"))

    def test_a_line_without_attribution_never_matches_a_pod_term(self):
        """单 Pod 的行没有归属字段。

        不回落成文本匹配 —— 后端能拿到归属的行才有 pod 字段，没有就是
        没有，猜一个会把无关的行拉进来。
        """
        m = LogQueryMatcher.parse("pod:web-1")
        assert not m.matches(_line(pod=""))


class TestJsonTerms:
    def test_value_match_is_exact(self):
        m = LogQueryMatcher.parse("result=success")
        assert m.matches(_line('{"result":"success"}'))
        assert not m.matches(_line('{"result":"successful"}'))

    def test_a_non_json_line_is_kept_not_hidden(self):
        """这一行不是 JSON —— 它的「result」是什么没人知道。

        **保留**这一行，不是排除它：读者写 `result=success` 时心里是
        「这条的结果是成功」，而一行纯文本根本不是结构化日志 —— 它的
        「result」是什么没人知道。把它留下等于把「不知道」说成「匹配」；
        把它丢掉等于**藏证据**，而藏证据比说错更坏。

        与前端 `useLogFilters.ts` 的 `jsonFieldMatchForLine(l, ...) !== 'miss'`
        同一口径 —— `unknown` 这一态对正条件与排除条件都是「不构成理由」。
        """
        m = LogQueryMatcher.parse("result=success")
        assert m.matches(_line("result=success plain text"))

    def test_dotted_path_reads_nested_fields(self):
        m = LogQueryMatcher.parse("http.status=500")
        assert m.matches(_line('{"http":{"status":500}}'))

    def test_a_missing_field_is_kept_not_hidden(self):
        """这一行是 JSON，但没有 `result` 这个字段 → 同样保留。

        理由与上面那条一样：`unknown` 不构成排除的理由。字段**读得出来
        但值不等**（`miss`）才排除。
        """
        m = LogQueryMatcher.parse("result=success")
        assert m.matches(_line('{"other":"success"}'))

    def test_a_field_whose_value_differs_is_excluded(self):
        """`miss` 才是真的不匹配 —— 值不等就排除。"""
        m = LogQueryMatcher.parse("result=success")
        assert not m.matches(_line('{"result":"failed"}'))

    def test_a_key_that_is_not_a_field_of_this_batch_falls_back_to_substring(self):
        """`a=b` 可能是 base64 的一段 —— 不是这批日志的字段名就按子串找。

        前端 `jsonKeyIsField` 是同一件事（前端**知道**这批日志有哪些字段名，
        所以那个判断是有依据的）。
        """
        m = LogQueryMatcher.parse("a=b").with_json_keys(frozenset({"result"}))
        assert m.matches(_line("payload a=b here"))
        assert not m.matches(_line("nothing to see"))

    def test_ansi_wrapped_json_is_still_json(self):
        """日志库常给 JSON 着色 —— 那恰恰是最该读懂的 JSON 行。"""
        m = LogQueryMatcher.parse("result=success")
        assert m.matches(_line('\x1b[31m{"result":"success"}\x1b[0m'))


class TestTraceTerms:
    def test_trace_matches_the_uuid_in_the_line(self):
        uuid = "9f2c1a3d-4b5e-4f60-8a71-b2c3d4e5f607"
        m = LogQueryMatcher.parse(f"trace:{uuid}")
        assert m.matches(_line(f"handling request {uuid}"))

    def test_trace_does_not_match_a_different_uuid(self):
        other = "11111111-2222-4333-8444-555555555555"
        m = LogQueryMatcher.parse(f"trace:{other}")
        assert not m.matches(_line("handling request 9f2c1a3d-4b5e-4f60-8a71-b2c3d4e5f607"))


class TestExclusions:
    def test_an_excluded_term_removes_the_line(self):
        m = LogQueryMatcher.parse("-healthcheck")
        assert not m.matches(_line("GET /healthcheck 200"))
        assert m.matches(_line("GET /api/users 200"))

    def test_an_exclusion_of_an_unreadable_json_field_keeps_the_line(self):
        """`-result=success` 不该把纯文本行一起藏掉。

        读不懂字段 ≠ 命中了那个字段。所以排除项与正条件走**同一条**判定，
        但排除项的结果是「保留」而不是「不保留」。
        """
        m = LogQueryMatcher.parse("-result=success")
        assert m.matches(_line("just a text line"))

    def test_exclusions_combine_with_inclusions(self):
        m = LogQueryMatcher.parse("level:error -timeout")
        assert m.matches(_line("connection refused", severity="error"))
        assert not m.matches(_line("error: timeout", severity="error"))


class TestBareWordsAndLegacy:
    def test_a_bare_word_is_a_case_insensitive_substring(self):
        m = LogQueryMatcher.parse("Timeout")
        assert m.matches(_line("upstream TIMEOUT after 30s"))

    def test_a_bare_word_also_matches_the_container_and_the_severity(self):
        """裸词匹配 **content / container / severity** 三个字段。

        前端 `makeTextMatcher` 是这么做的（`useLogFilters.ts:86-102`）。
        少一个字段，同一个查询在两个页面给出的行数就不同 —— 而这两个页面
        用的是同一门语言。
        """
        m = LogQueryMatcher.parse("app")
        assert m.matches(_line("nothing here", container="app"))
        m2 = LogQueryMatcher.parse("error")
        assert m2.matches(_line("nothing here", container="c", severity="error"))

    def test_an_unparseable_query_falls_back_to_a_substring_over_the_whole_string(self):
        """悬空引号 → 整串按子串匹配（与前端同一条线）。"""
        m = LogQueryMatcher.parse('"unclosed')
        assert m.matches(_line('say "unclosed here'))
        assert not m.matches(_line("nothing to see"))

    def test_the_legacy_fallback_also_covers_container_and_severity(self):
        """legacy（悬空引号那条路）与裸词是同一套字段口径。

        needle 是**整串原文**（含那个没闭合的引号）—— 与前端
        `compileText(legacy, o)` 同一件事。
        """
        m = LogQueryMatcher.parse('"unclosed')
        assert m.matches(_line('say "unclosed here'))
        assert m.matches(_line("nothing here", container='"unclosed'))
        assert m.matches(_line("nothing here", container="c", severity='"unclosed'))

    def test_an_empty_query_matches_everything(self):
        m = LogQueryMatcher.parse("")
        assert m.matches(_line("anything"))


class TestTermsCombine:
    def test_all_inclusions_must_hold(self):
        m = LogQueryMatcher.parse("level:error container:app")
        assert m.matches(_line(severity="error", container="app"))
        assert not m.matches(_line(severity="error", container="web"))
        assert not m.matches(_line(severity="info", container="app"))


class TestHelpers:
    def test_parse_json_fields_returns_none_for_plain_text(self):
        assert parse_json_fields("plain text") is None

    def test_parse_json_fields_returns_none_for_non_object_json(self):
        assert parse_json_fields("[1,2,3]") is None

    def test_extract_trace_id_finds_the_first_uuid(self):
        uuid = "9f2c1a3d-4b5e-4f60-8a71-b2c3d4e5f607"
        assert extract_trace_id(f"a {uuid} b") == uuid

    def test_extract_trace_id_returns_none_when_there_is_none(self):
        assert extract_trace_id("no uuid here") is None

    def test_filter_lines_keeps_the_original_order(self):
        lines = [_line("a"), _line("b"), _line("c")]
        out = filter_lines(lines, LogQueryMatcher.parse("b"))
        assert [l.content for l in out] == ["b"]


# ── trace id 的形态 ──────────────────────────────────────────────────────
#
# `log_query._TRACE_RE` 放行 `[0-9a-f-]{8,}` —— W3C / OpenTelemetry 的 32 位
# 无连字符 hex、Jaeger 的 16 位 hex、还有仓库自己测试里用的 `trace:9f2c11ab`
# 都被解析成 `TermField.TRACE`。而 `extract_trace_id` 只认带连字符的标准 UUID，
# 于是这些查询**永远 0 命中** —— 读者从 Tempo / Jaeger / traceparent 头复制一个
# 标准 trace ID 去搜，屏幕与取证都返回空，模型据此答「未观察到该 trace」。
#
# 认定不了就别当 trace 的理由仍然成立：这里认的是「16 或 32 位纯 hex」这类
# 明确的 trace 形态，不是任意字符串。


class TestTraceIdShapes:
    def test_a_w3c_trace_id_is_extracted(self):
        """OpenTelemetry / W3C `traceparent` 的 32 位 hex。"""
        tid = "4bf92f3577b34da6a3ce929d0e0e4736"
        assert extract_trace_id(f'{{"traceId":"{tid}","msg":"boom"}}') == tid

    def test_a_jaeger_trace_id_is_extracted(self):
        """Jaeger 的 16 位 hex。"""
        tid = "9f2c11ab3d4e5f60"
        assert extract_trace_id(f"trace_id={tid} boom") == tid

    def test_a_hyphenated_uuid_is_still_extracted(self):
        uuid = "9f2c1a3d-4b5e-4f60-8a71-b2c3d4e5f607"
        assert extract_trace_id(f"a {uuid} b") == uuid

    def test_a_w3c_trace_id_query_matches_its_line(self):
        tid = "4bf92f3577b34da6a3ce929d0e0e4736"
        m = LogQueryMatcher.parse(f"trace:{tid}")
        assert m.matches(_line(f'{{"traceId":"{tid}","msg":"boom"}}')) is True

    def test_a_jaeger_trace_id_query_matches_its_line(self):
        tid = "9f2c11ab3d4e5f60"
        m = LogQueryMatcher.parse(f"trace:{tid}")
        assert m.matches(_line(f"trace_id={tid} boom")) is True

    def test_a_short_hex_is_not_treated_as_a_trace_id(self):
        """8 位 hex 不是任何一种标准 trace 形态。

        `test_victorialogs_adapter.py` 里的 `trace:9f2c11ab` 是**任意示例值**，
        不是「8 位是合法 trace」—— 历史检索那条路走字段/子串匹配，不经过这里。
        认下它会把 `status=deadbeefcafe` 这类普通 hex 值当成 trace 拉进来。
        """
        assert extract_trace_id('{"traceId":"9f2c11ab"}') is None
        m = LogQueryMatcher.parse("trace:9f2c11ab")
        assert m.matches(_line('{"traceId":"9f2c11ab","msg":"boom"}')) is False

    def test_a_trace_query_does_not_match_a_different_trace(self):
        m = LogQueryMatcher.parse("trace:4bf92f3577b34da6a3ce929d0e0e4736")
        assert m.matches(_line('{"traceId":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}')) is False

    def test_an_ordinary_word_is_not_mistaken_for_a_trace_id(self):
        """认定不了就别当 trace —— 认错了会把无关的行拉进来。"""
        assert extract_trace_id("connection refused") is None
        assert extract_trace_id("status=deadbeefcafe") is None


# ── 跨行 UUID：哪个 UUID 是「这条 trace」──────────────────────────────
#
# 一行 JSON 里常有多个 UUID：`httpRequestId`（每请求唯一）与
# `applicationSessionId`（跨行共享）。「哪几行属于同一次请求」要看**跨行共享**
# 的那个 —— 前端 `buildTraceIdMap` 就是这么选的（频次最高优先，并列取行内
# 最靠前）。
#
# 而后端 `extract_trace_id` 取**行内第一个** UUID。于是同一个 `trace:` 查询在
# 屏幕与取证里筛出**不同的行** —— 读者点了竖条看到 5 行，拿去问 AI 时模型
# 只拿到 1 行。


def _batch_matcher(query: str, lines: list[MatchableLine]):
    """按整批行算出 trace 映射的 matcher —— 与前端 {trace:...} 同一口径。"""
    return LogQueryMatcher.parse(query).with_trace_ids_from(
        [l.content for l in lines]
    )


def test_a_shared_uuid_wins_over_a_per_request_uuid():
    """每行一个唯一 httpRequestId + 一个跨行共享的 session id。

    读者问 `trace:<session>` 时，这几行都该命中 —— 而不是「行内第一个 UUID
    恰好等于 session」的那些行。
    """
    req = "11111111-1111-4111-8111-111111111111"
    sess = "22222222-2222-4222-8222-222222222222"
    lines = [
        _line(f'{{"httpRequestId":"{req}","applicationSessionId":"{sess}","msg":"a"}}'),
        _line(f'{{"httpRequestId":"33333333-3333-4333-8333-333333333333",'
              f'"applicationSessionId":"{sess}","msg":"b"}}'),
    ]
    m = _batch_matcher(f"trace:{sess}", lines)
    assert [m.matches(l) for l in lines] == [True, True], (
        "跨行共享的那个 UUID 才是这条 trace —— 后端此前取行内第一个，"
        "只命中第一行"
    )


def test_without_batch_context_it_still_takes_the_first_uuid():
    """没有整批上下文时照旧取行内第一个（逐行匹配的老语义不变）。"""
    req = "11111111-1111-4111-8111-111111111111"
    sess = "22222222-2222-4222-8222-222222222222"
    line = _line(f'{{"httpRequestId":"{req}","applicationSessionId":"{sess}"}}')
    m = LogQueryMatcher.parse(f"trace:{sess}")
    assert m.matches(line) is False, "没有批次上下文时取行内第一个（= req）"
    m2 = LogQueryMatcher.parse(f"trace:{req}")
    assert m2.matches(line) is True


def test_a_tie_picks_each_line_first_uuid_in_line():
    """频次并列时**每一行各自**取行内最靠前的那一个（前端 `choose` 同一规则）。

    不是「全批统一取某个最高频」—— 并列就没有最高频，于是退回逐行取第一个。
    """
    a = "aaaaaaaa-1111-4111-8111-111111111111"
    b = "bbbbbbbb-2222-4222-8222-222222222222"
    lines = [
        _line(f'{{"x":"{a}","y":"{b}"}}'),
        _line(f'{{"x":"{b}","y":"{a}"}}'),
    ]
    # 两个 UUID 都出现 2 次 → 并列 → 第 1 行取 a（行内靠前），第 2 行取 b。
    from app.domain.services.log_match import build_trace_id_map
    mapping = build_trace_id_map([l.content for l in lines])
    assert mapping[lines[0].content] == a
    assert mapping[lines[1].content] == b


def test_a_w3c_trace_id_still_matches_across_lines():
    """32 位 hex 的 trace id 同样按跨行共享选（不是只对 UUID 生效）。"""
    w3c = "4bf92f3577b34da6a3ce929d0e0e4736"
    req = "11111111-1111-4111-8111-111111111111"
    lines = [
        _line(f'{{"httpRequestId":"{req}","traceId":"{w3c}"}}'),
        _line(f'{{"httpRequestId":"33333333-3333-4333-8333-333333333333",'
              f'"traceId":"{w3c}"}}'),
    ]
    m = _batch_matcher(f"trace:{w3c}", lines)
    assert [m.matches(l) for l in lines] == [True, True]
class TestClassifyKeepsExclusionsHard:
    """排除项比「正条件读不出字段」更硬 —— 顺序反了会放回该排除的行。

    `status=500 -healthz` 作用在纯文本行 `healthz ok` 上：`-healthz` 命中，所以
    这一行**必须**被排除，不能因为「status 字段读不出来」而回到 kept_unknown。
    """

    def test_an_excluded_line_is_a_miss_even_when_a_field_is_unreadable(self):
        line = _line("healthz ok")
        m = LogQueryMatcher.parse("status=500 -healthz")
        assert m.classify(line) == "miss"
        assert m.matches(line) is False

    def test_an_unreadable_field_with_no_exclusion_is_kept_unknown(self):
        line = _line("connection refused")
        m = LogQueryMatcher.parse("status=500")
        assert m.classify(line) == "kept_unknown"
        assert m.matches(line) is True

    def test_exclusion_only_query_is_unaffected(self):
        m = LogQueryMatcher.parse("-healthz")
        assert m.classify(_line("healthz ok")) == "miss"
        assert m.classify(_line("boom")) == "match"
