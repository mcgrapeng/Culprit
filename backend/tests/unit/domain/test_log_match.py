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
