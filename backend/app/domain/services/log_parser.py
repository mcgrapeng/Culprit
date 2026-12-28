"""Log line parser: separates raw pod-log output into (timestamp, content)."""
from __future__ import annotations

import re
from datetime import datetime, timezone

# ISO 8601 with T separator (k8s CRI default) OR space separator (Node.js /
# many app frameworks that don't bother). Both forms may be followed by an
# optional fractional second + Z / timezone offset.
_TS_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?Z?(?:[+-]\d{2}:?\d{2})?)\s+(?P<rest>.*)$"
)

# The application's own prefix: `<timestamp> <LEVEL> …`.
#
# The panel already renders both facts — the line's time in its own column,
# the level in its own badge — so a line that keeps them spends its first
# twenty-odd characters saying the same thing twice. Measured on a real
# 10,000-line panel, that was 42% of the row before the message started.
#
# The shapes, in the wild:
#   2026-11-09 02:00:19.123 INFO  [exec-1] com.example - message
#   2026-11-09T02:00:19Z INFO com.example - message
#   02:00:19 INFO message
#   \x1b[32m2026-11-09 02:00:19 INFO message      (coloured)
#
# The ANSI escapes are kept: they colour the rest of the line, and the panel
# renders them.
_ANSI = r"(?:\x1b\[[0-9;]*[a-zA-Z])*"
_APP_TS_RE = re.compile(
    rf"^(?P<ansi>{_ANSI})\s*"
    r"(?:\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d{1,9})?(?:Z|[+-]\d{2}:?\d{2})?\s+"
    r"|\d{1,2}:\d{2}:\d{2}(?:[.,]\d{1,9})?\s+)"
)
_APP_LEVEL_RE = re.compile(
    rf"^(?P<ansi>{_ANSI})\s*"
    r"(?P<level>TRACE|DEBUG|INFO|INFORMATION|NOTICE|WARN|WARNING|ERROR|ERRO|"
    r"CRITICAL|FATAL|PANIC)\b(?:\s+|$)",
    re.IGNORECASE,
)


def strip_app_prefix(line: str) -> str:
    """Remove the application's own `<timestamp> <LEVEL>` prefix from a line.

    Only the prefix goes; the message that follows is the app's, untouched.
    A line without that shape is returned as it came in.
    """
    if not line:
        return line
    m = _APP_TS_RE.match(line)
    if m:
        line = m.group("ansi") + line[m.end():]
    m = _APP_LEVEL_RE.match(line)
    if m:
        word = m.group("level")
        # The convention is UPPERCASE ("INFO"), and some frameworks use
        # lowercase ("info"). Mixed case ("Info about the outage") is a
        # sentence that happens to start with a level word, not a level
        # marker — it stays.
        if word.isupper() or word.islower():
            line = m.group("ansi") + line[m.end():]
    return line


def split_log_lines(raw: str) -> list[str]:
    """把一段原始日志切成行 —— **只认 `\\n`**。

    为什么不用 `str.splitlines()`：它除了 `\\n` 还会在 `\\r`、`\\x0b`、
    `\\x0c`、`\\x1c`–`\\x1e`、`\\x85`、`\\u2028`、`\\u2029` 处断行，而这些
    在日志里是**内容**，不是换行：

    - 进度条用 `\\r` 覆盖写同一行（`10%\\r20%\\r30%`）。按 `\\r` 切开会把
      一行切成几十个片段，片段各自没有时间戳 —— `parse_log_line` 于是回落到
      `now`，流式去重键每轮都变，同一段每 2 秒重复上屏一次。
    - `\\x0c`（换页）、`\\x1c`（文件分隔符）、`\\x85`（NEL）、`\\u2028`
      （行分隔符）会出现在序列化过的消息体里，把一行 JSON 切成两半。

    前端 `frontend/src/domain/services/logFormat.ts` 的 `splitLogLines` 只按
    `\\n` 切 —— 两端必须同一个语义，否则后端切出来的「行」到了界面上又被
    切成别的行。

    `\\r\\n` 归一成 `\\n`（它确实是换行）；孤立的 `\\r` 留在行内（覆盖写）。
    空行**不丢** —— 两条读路各自决定要不要跳过（读历史跳空行，流式跳纯空白
    行），判据不同就各判各的。
    """
    if not raw:
        return []
    return raw.replace("\r\n", "\n").split("\n")


def parse_timestamp(ts: str) -> datetime | None:
    """Parse a timestamp the app emitted or received. None if unparseable."""
    text = ts[:-1] + "+00:00" if ts.endswith("Z") else ts
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    # A stamp with no offset is ambiguous. Treat it as UTC rather than
    # guessing a zone, so the value never silently shifts under the reader.
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _format_timestamp(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def normalize_timestamp(ts: str) -> str:
    """One shape for every timestamp the app emits: UTC, milliseconds, 'Z'.

    The apiserver stamps nanoseconds ("2026-10-20T10:29:42.005658389Z"). The
    ECMAScript date-time format allows three fractional digits, so a
    nine-digit stamp is not portable — a browser that rejects it renders the
    raw UTC string in the time column instead of a local time. One shape
    everywhere also means two timestamps can be compared as strings, which
    is what the `since` filter does.
    """
    dt = parse_timestamp(ts)
    if dt is None:
        return ts
    return _format_timestamp(dt)


def line_timestamp(raw: str) -> str | None:
    """The timestamp the line itself carried, or None when it carried none.

    Unlike `parse_log_line`, this never invents `now`: callers that cut a
    window on the line's time (the `until` upper bound) must not decide an
    unstamped line is newer than the cutoff just because it arrived later.
    """
    if not raw:
        return None
    m = _TS_RE.match(raw)
    return normalize_timestamp(m.group("ts")) if m else None


def parse_timestamped_line(
    raw: str, container: str = "", *, now: datetime | None = None,
) -> tuple[str, str, datetime | None]:
    """Return (timestamp_iso, content, moment).

    `moment` is the line's own timestamp as a datetime, or None when the line
    carried no parseable timestamp. On an unstamped line the returned
    `timestamp_iso` still falls back to `now` for display, but `moment` stays
    None so a time-window cut (`until`) can keep the line instead of
    pretending it arrived at `now`. Parsing once here saves callers from
    re-matching and re-normalizing the timestamp string per line.
    """
    if not raw:
        return (now_iso(now), "", None)
    m = _TS_RE.match(raw)
    if not m:
        return (now_iso(now), raw, None)
    raw_ts = m.group("ts")
    moment = parse_timestamp(raw_ts)
    if moment is None:
        return (raw_ts, m.group("rest"), None)
    return (_format_timestamp(moment), m.group("rest"), moment)


def parse_log_line(raw: str, container: str, *, now: datetime | None = None) -> tuple[str, str]:
    """Return (timestamp_iso, content). If no timestamp in line, use `now`."""
    ts, content, _ = parse_timestamped_line(raw, now=now)
    return ts, content


def now_iso(now: datetime | None = None) -> str:
    """The current time, in the same shape as every other timestamp."""
    return normalize_timestamp((now or datetime.now(timezone.utc)).isoformat())
