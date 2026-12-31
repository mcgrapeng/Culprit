"""Log use case: read & stream pod logs with severity classification + filtering."""
from __future__ import annotations

from typing import Iterator

from app.application.dto import LogStreamParams
from app.application.ports.outbound import K8sRepositoryPort
from app.domain.services.log_classifier import get_classifier
from app.domain.services.log_parser import parse_timestamp, strip_app_prefix
from app.domain.services.log_query import severity_bucket
from app.domain.services.since import since_cutoff, until_to_datetime
from app.domain.value_objects.enums import LogSeverity
from app.domain.value_objects.primitives import LogFilter, ResourceRef


class LogUseCases:
    def __init__(self, repo: K8sRepositoryPort):
        self._repo = repo
        self._classifier = get_classifier()

    async def read_history(
        self, ref: ResourceRef, container: str | None, tail: int,
        since: str | None = None,
        previous: bool = False,
        until: str | None = None,
    ) -> list[LogStreamParams]:
        kw = {}
        if until and until.strip():
            kw["until"] = until
        entries = await self._repo.read_logs(
            ref, container, tail, since=since, previous=previous, **kw,
        )
        return [self._enrich(e) for e in entries]

    def stream(
        self, ref: ResourceRef, container: str | None, tail: int,
        stop_event=None,
        since: str | None = None,
        until: str | None = None,
    ) -> Iterator[LogStreamParams]:
        """Follow a pod's logs, optionally bounded to `[since, until]`.

        A past `until` means the reader asked for a closed window, not a live
        tail: lines after the bound must not roll into the panel. Lines with
        an unparseable timestamp are kept (we don't know when they were
        written — dropping them would turn "unknown" into "absent").
        """
        lo = None
        hi = None
        if since and since.strip():
            try:
                lo = since_cutoff(since)
            except ValueError:
                lo = parse_timestamp(since)
        if until and until.strip():
            try:
                hi = until_to_datetime(until)
            except ValueError:
                hi = parse_timestamp(until)
        for entry in self._repo.stream_logs(ref, container, tail, stop_event=stop_event):
            # `None` is the repo's poll-boundary marker (this poll is done,
            # flush what it produced). It carries no content and must not be
            # classified or enriched.
            if entry is None:
                yield None  # type: ignore[misc]
                continue
            if lo is not None or hi is not None:
                moment = parse_timestamp(entry.timestamp)
                if moment is not None:
                    if lo is not None and moment < lo:
                        continue
                    if hi is not None and moment > hi:
                        continue
            yield self._enrich(entry)

    def _enrich(self, entry) -> LogStreamParams:
        # The repository already split the apiserver's timestamp off the
        # line: `entry.timestamp` is the line's real time and `entry.content`
        # is the line itself. This used to re-parse the content, which no
        # longer carried a timestamp, and fall back to "now" — so every row
        # of the history showed the moment the log was fetched, and the
        # follow-stream showed the real per-line times. The two paths
        # disagreed, and neither one was right.
        #
        # The application's own `<timestamp> <LEVEL>` prefix goes too: the
        # panel shows the time in its column and the level in its badge, so
        # keeping the prefix meant every row printed both facts twice — and
        # a line that says "INFO" next to a badge that says "ERROR" is a
        # contradiction the reader has to resolve. The classification runs
        # BEFORE the strip, on the untouched line.
        severity = self._classifier.classify(entry.content)
        return LogStreamParams(
            timestamp=entry.timestamp, content=strip_app_prefix(entry.content),
            container=entry.container,
            severity=severity.value,
        )


def _severity_of(raw: str) -> LogSeverity:
    try:
        return LogSeverity(raw)
    except ValueError:
        return LogSeverity.UNKNOWN


def apply_filter(entry: LogStreamParams, flt: LogFilter) -> bool:
    """Apply a LogFilter to a classified entry. Pure."""
    if not flt.is_active():
        return True
    if flt.container and entry.container != flt.container:
        return False
    if flt.severities:
        requested = {_severity_of(s) for s in flt.severities}
        entry_sev = _severity_of(entry.severity)
        # 阈值语义（「warn 及以上」）走**共享的档位阶梯** `severity_bucket`
        # （`log_query.py`）—— 与 `LogQueryMatcher` 和前端 `mapLevel` 同一把
        # 尺子。此前这里用 `LogSeverity.rank()`（trace=0 / debug=1 / info=2 /
        # notice=3），把 trace 判成比 debug 低一档，于是同一个「级别下限」
        # 三个入口给出三套行集：`level=debug` 排除 TRACE、`level:debug` 与
        # 前端 include 它。档位阶梯里 trace/debug/info/notice 同属档 1（「有
        # 级别」的行），所以 `level=debug` 与 `level:info` 都保留所有已识别
        # 级别的行 —— 与前端芯片、查询语法逐字一致。
        #
        # UNKNOWN 没有档位（0）且永不通过真实阈值；只要 UNKNOWN 的请求只
        # 命中未分类行。
        known = [s for s in requested if s is not LogSeverity.UNKNOWN]
        if known:
            threshold = min(max(severity_bucket(s), 1) for s in known)
            if severity_bucket(entry_sev) < threshold:
                return False
        elif entry_sev is not LogSeverity.UNKNOWN:
            return False
    if flt.since:
        # Compare instants, not strings. The client sends its own ISO shape
        # ("2026-10-20T10:00:00Z") while the entries carry milliseconds
        # ("2026-10-20T10:00:00.000Z"), and a lexicographic comparison of
        # the two drops or keeps the wrong lines around the boundary.
        cutoff = parse_timestamp(flt.since)
        moment = parse_timestamp(entry.timestamp)
        if cutoff is not None and moment is not None and moment < cutoff:
            return False
    if flt.keyword:
        haystack = entry.content.lower() if flt.case_insensitive else entry.content
        needle = flt.keyword.lower() if flt.case_insensitive else flt.keyword
        if needle not in haystack:
            return False
    return True
