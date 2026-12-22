"""Log severity classifier.

Pure function, no IO. Implements multi-pattern recognition covering:
- Java/Kotlin (logback, log4j2, JUL)
- Python (logging, loguru)
- Go (logrus, zap, stdlib)
- Node.js (pino, winston, bunyan)
- Rust (env_logger, log, tracing)
- Generic CRITICAL/FATAL/ERROR/WARN/INFO/DEBUG/TRACE keywords

Compiled once at import time; bounded regex count for predictable perf.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from app.domain.value_objects.enums import LogSeverity


# ANSI SGR escape sequences must be stripped before matching: an inline
# "\x1b[34mdebug" puts 'm' before 'd', killing the \b word boundary that the
# DEBUG/INFO rules rely on — coloured lines used to classify as UNKNOWN.
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")

# The level word at the START of a line is authoritative (pino/winston/
# loguru style: "warn [api] api error ...") — it beats in-content keywords,
# which are often part of the message text itself. Optional leading
# timestamp ("2026-10-09 03:28:56 warn …" / "06:02:42 warn …") is skipped.
_LEADING_RE = re.compile(
    r"^\s*(?:\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\s*|[0-9]{1,2}:[0-9]{2}:[0-9]{2}(?:[.,]\d+)?\s+)?"
    r"(TRACE|DEBUG|INFO|INFORMATION|NOTICE|WARN|WARNING|ERROR|ERRO|CRITICAL|FATAL|PANIC)\b",
    re.IGNORECASE,
)
_LEADING_LEVEL: dict[str, LogSeverity] = {
    "trace": LogSeverity.TRACE,
    "debug": LogSeverity.DEBUG,
    "info": LogSeverity.INFO, "information": LogSeverity.INFO,
    "notice": LogSeverity.NOTICE,
    "warn": LogSeverity.WARN, "warning": LogSeverity.WARN,
    "error": LogSeverity.ERROR, "erro": LogSeverity.ERROR,
    "critical": LogSeverity.CRITICAL, "fatal": LogSeverity.FATAL,
    "panic": LogSeverity.CRITICAL,
}

# Structured level key-value — logfmt (`level=info`, Go logrus/containerd/
# grafana-agent style) and zap/pino JSON (`{"level":"error"}` / `{"level":30}`).
# `err` is logfmt shorthand and is not in the leading-word map.
_KV_LEVEL: dict[str, LogSeverity] = {**_LEADING_LEVEL, "err": LogSeverity.ERROR}
# pino/bunyan numeric levels (10..60).
_PINO_LEVEL: dict[int, LogSeverity] = {
    10: LogSeverity.TRACE,
    20: LogSeverity.DEBUG,
    30: LogSeverity.INFO,
    40: LogSeverity.WARN,
    50: LogSeverity.ERROR,
    60: LogSeverity.FATAL,
}
_LOGFMT_KV = re.compile(
    r'\s*(?P<key>[A-Za-z_][A-Za-z0-9_.-]*)='
    r'(?:"(?P<dq>(?:[^"\\]|\\.)*)"|\'(?P<sq>[^\']*)\'|(?P<bare>[^\s]+))'
)
_ANCHORED_COLON_LEVEL = re.compile(
    r"^\s*(?:level|lvl|loglevel|severity)\s*:\s*['\"]?"
    r"(TRACE|DEBUG|INFO|INFORMATION|NOTICE|WARN|WARNING|ERROR|ERRO|ERR|CRITICAL|FATAL|PANIC|\d{1,3})"
    r"\b",
    re.IGNORECASE,
)


def _level_from_raw(raw: object) -> LogSeverity | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return _PINO_LEVEL.get(raw)
    if isinstance(raw, str):
        value = raw.strip().strip("'\"")
        if not value:
            return None
        if value.isdigit():
            return _PINO_LEVEL.get(int(value))
        return _KV_LEVEL.get(value.lower())
    return None


def _structured_level(line: str) -> LogSeverity | None:
    """Parse an app-authored level from a JSON or leading-logfmt prefix.

    Only top-level JSON `level`/`lvl`/`loglevel`/`severity`, leading logfmt
    key=value pairs (before `msg`/`message`) and an anchored `severity: x`
    prefix count. A body phrase like `wrote config with level=error` is not
    an app level marker.
    """
    stripped = line.lstrip()
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, dict):
            for key in ("level", "lvl", "loglevel", "severity"):
                if key in parsed:
                    sev = _level_from_raw(parsed[key])
                    if sev is not None:
                        return sev
            # Valid JSON without a recognized top-level level: do not treat
            # `level=error` inside its message text as a structured marker.
            return None
    pos = 0
    while pos < len(line):
        m = _LOGFMT_KV.match(line, pos)
        if not m:
            break
        key = m.group("key").lower()
        raw = m.group("dq")
        if raw is None:
            raw = m.group("sq")
        if raw is None:
            raw = m.group("bare")
        if key in ("level", "lvl", "loglevel", "severity"):
            sev = _level_from_raw(raw)
            if sev is not None:
                return sev
        if key in ("msg", "message"):
            break
        pos = m.end()
    m = _ANCHORED_COLON_LEVEL.match(line)
    if m:
        return _level_from_raw(m.group(1))
    return None


# Emoji level markers (MCP / agent logs write "…07:43:31.102Z ℹ️ message"):
# an explicit signal that sits after the timestamp, so a leading-level regex
# never sees it and the line falls through to UNKNOWN. It beats in-content
# keywords — a line marked ⚠️ is a warning even if its text says "error" —
# but not a leading level word, which is the app's own marker.
# Longer keys first: "⚠️" is U+26A0 U+FE0F and must win over bare U+26A0.
_EMOJI_LEVEL: dict[str, LogSeverity] = {
    "🔴": LogSeverity.ERROR, "❌": LogSeverity.ERROR, "🛑": LogSeverity.ERROR,
    "🟡": LogSeverity.WARN, "⚠️": LogSeverity.WARN, "⚠": LogSeverity.WARN,
    "🔵": LogSeverity.INFO, "ℹ️": LogSeverity.INFO, "ℹ": LogSeverity.INFO,
    "🟢": LogSeverity.INFO,
}
_EMOJI_RE = re.compile("|".join(map(re.escape, _EMOJI_LEVEL)))


# Each rule: (severity, compiled_pattern). Order matters — first match wins.
# Patterns are intentionally specific (word-bounded, case-insensitive) to avoid
# matching "informational" → INFO; and "error_count" → ERROR. We require a
# token boundary OR standard timestamped form.
_RULES: tuple[tuple[LogSeverity, re.Pattern[str]], ...] = (
    # CRITICAL/FATAL first — most urgent
    (LogSeverity.CRITICAL, re.compile(r"(?<![=:])\b(?:CRITICAL|FATAL)\b|\bSEGV\b", re.IGNORECASE)),
    (LogSeverity.CRITICAL, re.compile(r"\bpanic(?:ked)?\b|segfault|Traceback \(most recent call last\)", re.IGNORECASE)),
    # Stack-trace markers (Python/Rust/Node) => ERROR
    # ERROR — keyword case-insensitive ("error"/"Error"/"ERROR"); exception
    # class names stay case-sensitive (CamelCase only).
    (LogSeverity.ERROR, re.compile(r"(?<![=:])\b(?:ERROR|ERRO)\b", re.IGNORECASE)),
    (LogSeverity.ERROR, re.compile(r"Exception:|TypeError|ValueError|KeyError|AttributeError|IOError|RuntimeError|NullPointerException|IllegalStateException")),
    (LogSeverity.ERROR, re.compile(r"\b(?:failed|failure|errno=|exit code [1-9])", re.IGNORECASE)),
    # WARN
    (LogSeverity.WARN, re.compile(r"(?<![=:])\b(?:WARN|WARNING)\b|\bdeprecat(?:ed|ion)\b", re.IGNORECASE)),
    # NOTICE
    (LogSeverity.NOTICE, re.compile(r"(?<![=:])\bNOTICE\b", re.IGNORECASE)),
    # INFO — word-bounded, not preceded by alpha (avoid "info_button")
    (LogSeverity.INFO, re.compile(r"(?:^|\s|\[)(?:INFO|INFORMATION)\b", re.IGNORECASE)),
    # DEBUG
    (LogSeverity.DEBUG, re.compile(r"(?<![=:])\bDEBUG\b|\bdbg\b", re.IGNORECASE)),
    # TRACE
    (LogSeverity.TRACE, re.compile(r"(?<![=:])\bTRACE\b", re.IGNORECASE)),
)


class LogSeverityClassifier:
    """Stateless classifier. Safe for concurrent use."""

    __slots__ = ()

    def classify(self, line: str) -> LogSeverity:
        """Return the most severe matching severity. UNKNOWN if no match."""
        if not line:
            return LogSeverity.UNKNOWN
        line = _ANSI_RE.sub("", line)
        # Leading level word wins (authoritative app level marker).
        m = _LEADING_RE.match(line)
        if m:
            return _LEADING_LEVEL[m.group(1).lower()]
        # Structured level (logfmt / JSON) carries the same authority as a
        # leading word: it is the app's own marker, not message text. So it
        # also beats in-content keywords — `level=info msg="FATAL: x"` is an
        # info line whose message mentions FATAL, not a fatal line.
        structured = _structured_level(line)
        if structured is not None:
            return structured
        # Emoji marker before the keyword rules — see _EMOJI_LEVEL.
        # shortcut: searched anywhere in the line, not anchored after the
        # timestamp; an emoji quoted mid-message outranks the message's own
        # keywords. Anchor it if a log format starts quoting these glyphs.
        emoji = _EMOJI_RE.search(line)
        if emoji:
            return _EMOJI_LEVEL[emoji.group(0)]
        for severity, pattern in _RULES:
            if pattern.search(line):
                return severity
        return LogSeverity.UNKNOWN

    def classify_batch(self, lines: list[str]) -> list[LogSeverity]:
        return [self.classify(l) for l in lines]


@lru_cache(maxsize=1)
def get_classifier() -> LogSeverityClassifier:
    return LogSeverityClassifier()
