"""Tests for domain services + value objects."""
import pytest

from app.domain.services.duration import format_age
from app.domain.services.log_parser import (
    normalize_timestamp,
    parse_log_line,
    parse_timestamped_line,
    split_log_lines,
    strip_app_prefix,
)
from app.domain.value_objects.enums import PodPhase
from app.domain.value_objects.primitives import LabelSelector, LogFilter


# ── PodPhase ────────────────────────────────────────────────────────────────
def test_phase_parse_valid():
    assert PodPhase.parse("Running") is PodPhase.RUNNING


def test_phase_parse_invalid():
    assert PodPhase.parse("garbage") is PodPhase.UNKNOWN


def test_phase_parse_none():
    assert PodPhase.parse(None) is PodPhase.UNKNOWN


def test_phase_health():
    assert PodPhase.RUNNING.is_healthy
    assert PodPhase.SUCCEEDED.is_healthy
    assert not PodPhase.FAILED.is_healthy


# ── LabelSelector ───────────────────────────────────────────────────────────
def test_label_selector_parse():
    sel = LabelSelector.parse("app=foo, tier=backend")
    assert sel.pairs == {"app": "foo", "tier": "backend"}
    assert sel.to_query() == "app=foo,tier=backend"


def test_label_selector_empty():
    sel = LabelSelector.parse(None)
    assert sel.pairs == {}
    assert sel.to_query() is None


def test_label_selector_malformed():
    sel = LabelSelector.parse("app, =value, foo=bar")
    # malformed tokens skipped
    assert sel.pairs == {"foo": "bar"}


# ── LogFilter ───────────────────────────────────────────────────────────────
def test_log_filter_inactive():
    f = LogFilter()
    assert not f.is_active()


def test_log_filter_keyword_active():
    f = LogFilter(keyword="error")
    assert f.is_active()


# ── parse_log_line ───────────────────────────────────────────────────────────
def test_parse_with_iso_timestamp():
    line = "2024-01-01T12:34:56.789Z INFO hello world"
    ts, content = parse_log_line(line, "app")
    assert ts == "2024-01-01T12:34:56.789Z"
    assert content == "INFO hello world"


def test_parse_without_timestamp():
    line = "just a plain log line"
    ts, content = parse_log_line(line, "app")
    assert "T" in ts  # ISO format
    assert content == line


def test_parse_empty():
    ts, content = parse_log_line("", "app")
    assert content == ""


def test_nanosecond_stamps_are_normalised_to_milliseconds():
    # The apiserver stamps nine fractional digits. The ECMAScript date-time
    # format allows three, so a nine-digit stamp is not portable — a browser
    # that rejects it renders the raw UTC string in the time column instead
    # of a local time.
    ts, content = parse_log_line(
        "2026-10-20T10:29:42.050646139Z hello world", "app"
    )
    assert ts == "2026-10-20T10:29:42.050Z"
    assert content == "hello world"


def test_parse_timestamped_line_exposes_the_parsed_moment_once():
    ts, content, moment = parse_timestamped_line(
        "2026-10-20T10:29:42.050646139Z hello world", "app"
    )
    assert ts == "2026-10-20T10:29:42.050Z"
    assert content == "hello world"
    assert moment is not None
    assert moment.isoformat() == "2026-10-20T10:29:42.050646+00:00"
    # `parse_log_line` keeps the exact same (ts, content) contract.
    assert parse_log_line("2026-10-20T10:29:42.050646139Z hello world", "app") == (
        ts, content,
    )


def test_parse_timestamped_line_moment_is_none_when_unstamped():
    ts, content, moment = parse_timestamped_line("plain line", "app")
    assert ts
    assert content == "plain line"
    assert moment is None
    assert parse_timestamped_line("", "app")[1:] == ("", None)


# ── split_log_lines ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("sep", [
    "\r",       # 进度条覆盖写：10%\r20%\r30% 是**一行**
    "\x0b",     # vertical tab
    "\x0c",     # form feed（序列化过的消息体里会出现）
    "\x1c",     # file separator
    "\x85",     # NEL
    "\u2028",   # unicode line separator
    "\u2029",   # unicode paragraph separator
])
def test_split_log_lines_treats_non_newline_separators_as_content(sep):
    """`str.splitlines()` 会在这些字符处断行 —— 那是 bug，不是特性。

    进度条按 `\\r` 切开后，每个片段都没有时间戳，解析回落到 `now`，流式
    去重键每轮都变，同一段输出每 2 秒重复上屏一次。前端 `logFormat.ts`
    只按 `\\n` 切，两端必须同一个语义。
    """
    # 自检：这些字符**确实**会让 splitlines 断行（否则这条测试没在钉任何东西）。
    assert len(f"a{sep}b".splitlines()) == 2
    assert split_log_lines(f"a{sep}b") == [f"a{sep}b"]


def test_split_log_lines_splits_on_newlines_and_normalizes_crlf():
    assert split_log_lines("a\nb\n") == ["a", "b", ""]
    assert split_log_lines("a\r\nb\r\n") == ["a", "b", ""]
    # 空行不丢：两条读路各自决定要不要跳过（读历史跳空行，流式跳纯空白行）。
    assert split_log_lines("a\n\nb") == ["a", "", "b"]
    assert split_log_lines("") == []


# ── strip_app_prefix ────────────────────────────────────────────────────────
@pytest.mark.parametrize("line,expected", [
    # The shapes, in the wild.
    ("2026-11-09 02:00:19.123 INFO  [exec-1] com.example - message",
     "[exec-1] com.example - message"),
    ("2026-11-09T02:00:19Z INFO com.example - message",
     "com.example - message"),
    ("02:00:19 INFO message", "message"),
    # The timestamp alone (no level word) goes too.
    ("2026-11-09 02:00:19,123 message", "message"),
    # A line without that shape is left alone.
    ("just a message", "just a message"),
    ("[exec-1] com.example - message", "[exec-1] com.example - message"),
    # Indentation is part of the message: a stack trace's shape lives in it.
    ("    at com.example.Foo.bar(Foo.java:42)", "    at com.example.Foo.bar(Foo.java:42)"),
    # The ANSI escapes stay: they colour the rest of the line.
    ("\x1b[32m2026-11-09 02:00:19 INFO message", "\x1b[32mmessage"),
    # A sentence that happens to start with a level word is not a level
    # marker — only UPPERCASE and lowercase conventions are.
    ("Info about the outage", "Info about the outage"),
    ("info: waiting for the queue", "info: waiting for the queue"),
])
def test_strip_app_prefix_removes_the_apps_own_timestamp_and_level(line, expected):
    # The panel shows the time in its column and the level in its badge, so
    # a line that keeps its own prefix prints both facts twice — 42% of a
    # row before the message starts.
    assert strip_app_prefix(line) == expected


def test_normalize_timestamp_handles_offsets_and_keeps_one_shape():
    assert normalize_timestamp("2026-10-20T10:29:42Z") == "2026-10-20T10:29:42.000Z"
    assert normalize_timestamp("2026-10-20T10:29:42+00:00") == "2026-10-20T10:29:42.000Z"
    # An offset is converted, not dropped: 18:29+08:00 is 10:29 UTC.
    assert normalize_timestamp("2026-10-20T18:29:42+08:00") == "2026-10-20T10:29:42.000Z"
    # Unparseable input is left alone rather than mangled.
    assert normalize_timestamp("not a time") == "not a time"


# ── format_age ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("seconds,expected", [
    (30, "30s"),
    (90, "1m"),
    (3600, "1h"),
    (86400, "1d"),
    (None, None),
    (-5, None),
])
def test_format_age(seconds, expected):
    assert format_age(seconds) == expected
