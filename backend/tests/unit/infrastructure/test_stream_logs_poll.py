"""`stream_logs` follows by polling self-terminating snapshots.

The streaming API is unusable against this cluster — every variant leaves the
apiserver holding a chunked response until the read times out (measured: 30s
ReadTimeoutError for `since_seconds=5`, for `follow=True`, and for both). The
old implementation therefore produced a stream that lived exactly as long as
its read timeout and then died of an exception, reconnected by the browser,
forever. A preloaded read returns in about a second, so this polls those.

These tests pin the properties that matter: overlap between consecutive polls
is not re-sent, a poll is capped at the panel's own buffer so one chatty pod
cannot turn a poll into megabytes, a quiet pod backs off instead of hammering
the apiserver, a deleted pod ends the stream, and a transient error does not.
"""
from __future__ import annotations

import asyncio
import threading
import time
from typing import List

import pytest
from kubernetes.client.exceptions import ApiException

from app.domain.value_objects.primitives import ResourceRef
from app.infrastructure.k8s import adapter as adapter_mod

REF = ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p")


class _OneContainerPod:
    """Mixin: the adapter resolves the pod's container list before a
    container-less read.

    The apiserver refuses a container-less read on a multi-container pod,
    so the adapter asks the pod which containers it has and reads them one
    by one. These fakes model a one-container pod, which keeps the
    scripted log bodies in the order the test wrote them.
    """

    def read_namespaced_pod(self, **kw):  # noqa: N802 - SDK name
        class _C:
            name = "app"

        class _Spec:
            containers = [_C()]
            init_containers = []

        class _Pod:
            spec = _Spec()

        return _Pod()


class _Api(_OneContainerPod):
    """Answers a scripted sequence of log bodies, one per poll.

    `honour_tail` makes it answer the way the node does — the last N lines of
    what it holds — so a test about truncation has something real to bite on.
    Off by default: most tests here are about the poll's own behaviour, not the
    node's.
    """

    def __init__(self, script: List[str], *, honour_tail: bool = False) -> None:
        self.script = script
        self.honour_tail = honour_tail
        self.calls: List[float] = []
        self.kwargs: List[dict] = []

    def read_namespaced_pod_log(self, **kw):  # noqa: N802 - SDK name
        self.calls.append(time.monotonic())
        self.kwargs.append(kw)
        body = self.script.pop(0) if self.script else ""
        tail = kw.get("tail_lines")
        if self.honour_tail and tail:
            lines = body.splitlines(keepends=True)
            body = "".join(lines[-int(tail):])
        return body


def _repo(api) -> adapter_mod.KubernetesAdapter:
    repo = object.__new__(adapter_mod.KubernetesAdapter)
    repo._pool = type("P", (), {"get": staticmethod(lambda *a, **k: (api, "ctx"))})()
    repo._session_token = "tok"
    repo._kubeconfig_path = None
    repo._timeout = 5
    return repo


def _drive(repo, stop: threading.Event, want: int, budget: float = 5.0):
    """Run the generator on a thread until `want` lines or the budget expires."""
    box: List = []

    def run():
        try:
            for e in repo.stream_logs(REF, None, 200, stop_event=stop):
                box.append(e.content)
                if len(box) >= want:
                    return
        except Exception as exc:  # surfaced by the assertions below
            box.append(exc)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    deadline = time.monotonic() + budget
    while len(box) < want and time.monotonic() < deadline:
        time.sleep(0.02)
    stop.set()
    t.join(timeout=5)
    return box


def test_consecutive_polls_do_not_resend_overlapping_lines(monkeypatch):
    # `since_seconds` re-reads the tail, so poll 2 sees everything poll 1
    # already sent. Re-sending it would double the panel.
    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: None)
    body = "2026-01-01T00:00:00Z line-a\n2026-01-01T00:00:01Z line-b\n"
    api = _Api([body] * 30)

    got = _drive(_repo(api), threading.Event(), want=2)

    # The content carries the LINE, not the apiserver's timestamp prefix —
    # the history path strips it, so the follow-stream has to as well.
    assert got == ["line-a", "line-b"]


def test_a_progress_bar_is_one_line_and_is_not_resent_every_poll(monkeypatch):
    """The symptom: `10%\\r20%\\r30%` re-appeared every 2 seconds.

    `splitlines()` cut it at every `\\r`, and the fragments carried no
    timestamp, so `parse_log_line` fell back to "now" — a NEW dedup key on
    every poll, so the same bytes were emitted again and again. Splitting
    only on `\\n` keeps the stamp on the line and the key stable.

    The generator is consumed past a SECOND poll on purpose: stopping after
    the first line (the old shape of this test) never sees the duplicate.
    """
    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: None)
    body = "2026-01-01T00:00:00Z downloading 10%\r20%\r30%\n"
    api = _Api([body] * 6)
    repo = _repo(api)
    stop = threading.Event()

    emitted: list[str] = []
    polls_after_first = 0

    def run():
        nonlocal polls_after_first
        # Every container ends its poll with a `None` flush marker, so
        # "how many polls completed" is countable from the output itself.
        for e in repo.stream_logs(REF, None, 200, stop_event=stop):
            if e is None:
                polls_after_first += 1
                if polls_after_first >= 3:
                    return
                continue
            emitted.append(e.content)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    deadline = time.monotonic() + 5.0
    while polls_after_first < 3 and time.monotonic() < deadline:
        time.sleep(0.02)
    stop.set()
    t.join(timeout=5)

    # One line, with its own stamp — not three fragments stamped "now",
    # and NOT re-emitted by the second and third polls.
    assert polls_after_first >= 3, "the follow loop must have completed 3 polls"
    assert emitted == ["downloading 10%\r20%\r30%"]


def test_read_window_covers_the_longest_backoff():
    """The invariant the quiet-pod line loss came from.

    The gap between two polls is the READ plus the SLEEP — a poll that wakes
    after the backoff re-reads a window that has to reach back over that
    whole gap, or the lines written while the previous poll was still
    reading fall out of the window and are gone for good. A window narrower
    than (read + sleep) silently drops every line written into a quiet gap
    — reproduced against a live pod, where probe lines written between polls
    never reached the panel.
    """
    assert (
        adapter_mod._STREAM_SINCE_SECONDS
        >= adapter_mod._STREAM_MAX_INTERVAL + adapter_mod._STREAM_READ_TIMEOUT
    )


def test_the_read_window_shrinks_with_the_poll_interval():
    """窗口自适应，但每次都必须盖住一整轮（睡眠 + 读 + 时钟偏差）。

    少一秒，写进空档里的那行就掉出窗口，永远到不了面板。
    """
    for interval in (adapter_mod._STREAM_MIN_INTERVAL, adapter_mod._STREAM_MAX_INTERVAL):
        w = adapter_mod._window_seconds(interval)
        assert w >= interval + adapter_mod._STREAM_READ_TIMEOUT, (interval, w)
    # 活跃轮询的窗口要比最长退避的那个小，不然自适应没意义。
    assert adapter_mod._window_seconds(adapter_mod._STREAM_MIN_INTERVAL) < adapter_mod._STREAM_SINCE_SECONDS


def test_a_poll_reads_the_whole_window_not_the_callers_backfill_tail(monkeypatch):
    """The apiserver answers with the last N lines OF the window.

    So the poll's tail must cover the window, never the caller's backfill
    number. Asking for `tail_lines=200` on a 14-20s window means a pod that
    wrote 500 lines in that window gets its first 300 dropped — they never
    reach the client, and the next poll's window has already moved past them.
    The panel's 10k buffer cannot recover what it never received, so "the
    panel would have dropped them anyway" is false.

    The caller's number is honoured where the contract lives: `read_logs`, the
    backfill the panel's initial lines come from (see
    `test_the_history_read_still_honours_the_requested_tail`).
    """
    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: None)
    api = _Api(["2026-01-01T00:00:00Z x\n"] * 5)

    _drive(_repo(api), threading.Event(), want=1)

    assert api.kwargs, "no polls were made"
    # `_drive` follows with tail=200 — the SSE default, and the value that
    # must NOT become the poll's cap.
    assert {kw.get("tail_lines") for kw in api.kwargs} == {
        adapter_mod._STREAM_MAX_TAIL
    }


def test_a_burst_larger_than_the_backfill_tail_is_not_truncated_away(monkeypatch):
    """A window holding more lines than `tail_lines` must deliver all of them.

    This is the loss the previous version had: it passed the caller's tail
    (200) to the apiserver, which answers with the last 200 lines of the
    window, so the 300 before them were gone for good. The fake apiserver
    here honours `tail_lines` the way the node does — last N of what it holds.
    """
    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: None)
    lines = [f"2026-01-01T00:00:{i:02d}Z line-{i}\n" for i in range(500)]
    api = _Api(["".join(lines)], honour_tail=True)

    # `_drive` follows with tail=200: the caller's backfill number, which must
    # not become the poll's cap.
    got = _drive(_repo(api), threading.Event(), want=500)

    assert len(got) == 500, f"only {len(got)} of 500 lines arrived"
    assert got[0].endswith("line-0"), got[0]
    assert got[-1].endswith("line-499"), got[-1]


def test_the_poll_cap_cannot_be_inflated_by_an_absurd_caller_value(monkeypatch):
    """One poll must never become unbounded, whatever the caller asks for.

    The poll's cap is `_STREAM_MAX_TAIL` — the ceiling we can afford (the
    panel's own buffer). A bogus/absurd `tail_lines` cannot raise it.
    """
    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: None)
    api = _Api(["2026-01-01T00:00:00Z x\n"] * 5)
    stop = threading.Event()

    box = []

    def run():
        for e in _repo(api).stream_logs(REF, None, 10_000_000, stop_event=stop):
            if e is not None:
                box.append(e)
                return

    t = threading.Thread(target=run, daemon=True)
    t.start()
    deadline = time.monotonic() + 5.0
    while not box and time.monotonic() < deadline:
        time.sleep(0.02)
    stop.set()
    t.join(timeout=5)

    assert api.kwargs, "no polls were made"
    assert {kw.get("tail_lines") for kw in api.kwargs} == {
        adapter_mod._STREAM_MAX_TAIL
    }


def test_the_dedup_window_covers_the_largest_possible_poll():
    """The next poll re-reads the window, so everything a poll sent has to
    still be remembered — or it comes back as a duplicate. The largest a poll
    can be is `_STREAM_MAX_TAIL`, so the dedup window has to cover at least
    that."""
    assert adapter_mod._STREAM_DEDUP_WINDOW >= adapter_mod._STREAM_MAX_TAIL


def test_the_history_read_still_honours_the_requested_tail():
    """The client's tail contract lives on the backfill, not on the poll.

    The follow poll reads the whole window so a burst cannot be truncated
    away; the history read still asks the apiserver for exactly the number
    of lines the client asked for.
    """
    api = _Api(["2026-01-01T00:00:00Z x\n"])

    asyncio.run(_repo(api).read_logs(REF, None, 123, None))

    assert [kw.get("tail_lines") for kw in api.kwargs] == [123]


def test_every_poll_reads_a_whole_window(monkeypatch):
    """What the loop actually asks the apiserver for.

    Pins the `since_seconds` the polls send, so a future edit cannot narrow
    the window without this file noticing. The window now shrinks with the
    poll interval, so what is pinned is the invariant: every poll's window
    covers one whole poll, and never exceeds the longest backoff's needs.
    """
    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: None)
    api = _Api(["2026-01-01T00:00:00Z x\n"] * 5)

    _drive(_repo(api), threading.Event(), want=1)

    assert api.kwargs, "no polls were made"
    smallest = adapter_mod._window_seconds(adapter_mod._STREAM_MIN_INTERVAL)
    assert smallest >= adapter_mod._STREAM_MIN_INTERVAL + adapter_mod._STREAM_READ_TIMEOUT
    assert {kw["since_seconds"] for kw in api.kwargs} <= {
        adapter_mod._STREAM_SINCE_SECONDS, smallest
    }
    assert all(kw["since_seconds"] >= smallest for kw in api.kwargs)
    assert {kw["timestamps"] for kw in api.kwargs} == {True}


def test_a_quiet_pod_backs_off_instead_of_polling_every_two_seconds(monkeypatch):
    # The point of the backoff: an idle log panel must not cost an API call
    # every two seconds for the rest of the shift.
    waited: List[float] = []
    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: waited.append(s))

    # BaseException, not Exception: the loop's `except Exception` deliberately
    # swallows transport errors and keeps polling, so an Exception subclass
    # would be treated as a blip and the loop would never end.
    class _Done(BaseException):
        pass

    class _Quiet(_OneContainerPod):
        def __init__(self):
            self.calls = 0

        def read_namespaced_pod_log(self, **kw):
            self.calls += 1
            if self.calls > 12:
                raise _Done
            return ""

    # A stop_event that never trips, so the loop's `stop_event.wait(interval)`
    # records the backoff instead of really sleeping for 15 seconds.
    class _EternalStop:
        def is_set(self):
            return False

        def wait(self, s):
            waited.append(s)
            return False

    api = _Quiet()
    with pytest.raises(_Done):
        list(_repo(api).stream_logs(REF, None, 200, stop_event=_EternalStop()))

    assert api.calls >= 8, api.calls
    assert waited == sorted(waited), waited
    assert max(waited) <= adapter_mod._STREAM_MAX_INTERVAL, waited
    assert waited[-1] > 2.0, waited


def test_a_slow_but_live_pod_keeps_the_tail_live(monkeypatch):
    """A pod that writes a line every few seconds is not quiet.

    The backoff keyed on "did this poll emit" — so a pod with a gap between
    lines looked silent on every poll that happened to catch no line, and
    the interval doubled to the max. Measured against a live pod writing one
    line every ten seconds: the tail was median 7.17s stale and up to 7.9s,
    with the panel still claiming it was live. "Live" stopped meaning live.

    The pod IS producing, so the poll has to stay live. The quiet-pod test
    above still pins the other half: a pod that produces nothing backs off.
    """
    waited: List[float] = []
    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: waited.append(s))

    class _Done(BaseException):
        pass

    class _Slow(_OneContainerPod):
        """One line every fourth poll — a ten-second cadence at two-second polls.

        The first poll emits: a follow stream's first poll re-reads the
        window and always finds the pod's recent lines, so the stream starts
        busy and only afterwards has to recognise a slow producer as busy.
        """

        def __init__(self):
            self.calls = 0

        def read_namespaced_pod_log(self, **kw):
            self.calls += 1
            if self.calls > 12:
                raise _Done
            # 第一轮就产出（follow 流的第一轮重读窗口、必然有内容），
            # 之后每四轮一行 —— 十秒一行、两秒一轮的节奏。
            return "2026-01-01T00:00:00Z tick\n" if self.calls % 4 == 1 else ""

    class _EternalStop:
        def is_set(self):
            return False

        def wait(self, s):
            waited.append(s)
            return False

    with pytest.raises(_Done):
        list(_repo(_Slow()).stream_logs(REF, None, 200, stop_event=_EternalStop()))

    assert waited, "the loop never slept"
    # The gap between two polls is what a new line waits. Anything over the
    # live interval is the tail going stale.
    assert max(waited) <= adapter_mod._STREAM_MIN_INTERVAL, waited


def test_a_deleted_pod_ends_the_stream_instead_of_retrying_forever(monkeypatch):
    # 404 is the apiserver saying the container is gone — a real end of stream,
    # which is what lets the SSE endpoint send `end` rather than looping on an
    # error until the client gives up.
    class _Gone(_OneContainerPod):
        def __init__(self):
            self.calls = 0

        def read_namespaced_pod_log(self, **kw):
            self.calls += 1
            raise ApiException(status=404, reason="Not Found")

    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: pytest.fail("slept"))
    api = _Gone()

    assert list(_repo(api).stream_logs(REF, None, 200, stop_event=threading.Event())) == []
    assert api.calls == 1


def test_a_transient_error_does_not_end_the_stream(monkeypatch):
    # A 500 must not kill the panel: an apiserver restart should not blank it.
    class _Flaky(_OneContainerPod):
        def __init__(self):
            self.calls = 0

        def read_namespaced_pod_log(self, **kw):
            self.calls += 1
            if self.calls == 1:
                raise ApiException(status=500, reason="boom")
            return "2026-01-01T00:00:00Z recovered\n"

    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: None)
    api = _Flaky()

    got = _drive(_repo(api), threading.Event(), want=1)

    assert got == ["recovered"]


def test_stop_event_set_upfront_means_no_poll_at_all():
    # A closed tab must not keep the worker thread alive for the rest of the
    # backoff interval, nor spend an API call discovering there is nothing to do.
    api = _Api([""] * 10)
    stop = threading.Event()
    stop.set()

    assert list(_repo(api).stream_logs(REF, None, 200, stop_event=stop)) == []
    assert len(api.calls) == 0, "polled despite stop_event already being set"


def test_timestamp_less_lines_are_still_deduplicated_across_polls(monkeypatch):
    # Regression, found on a real cluster rather than reasoned about.
    # Containers usually do not prefix their output, so the apiserver's line
    # has no timestamp of its own and `parse_log_line` falls back to "now".
    # Deduplicating on that fallback stamped the same line with a different
    # second on every poll, so the key never matched and every overlapping line
    # was re-sent — a live pod showed 95 lines for 46 distinct ones, going
    # backwards as it went. `timestamps=True` makes the apiserver supply a real
    # stamp, so the key is stable.
    waited: List[float] = []
    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: waited.append(s))

    class _Done(BaseException):
        pass

    stamp = "2026-10-20T03:45:12.123456789Z"

    class _Api2(_OneContainerPod):
        def __init__(self):
            self.calls = 0

        def read_namespaced_pod_log(self, **kw):
            self.calls += 1
            if self.calls > 6:
                raise _Done
            assert kw.get("timestamps") is True, "stream must ask for timestamps"
            # Same two lines on every poll, as an overlapping tail looks.
            return f"{stamp} tick-a\n{stamp} tick-b\n"

    class _EternalStop:
        def is_set(self):
            return False

        def wait(self, s):
            return False

    api = _Api2()
    seen = []
    with pytest.raises(_Done):
        for e in _repo(api).stream_logs(REF, None, 200, stop_event=_EternalStop()):
            if e is not None:
                seen.append(e.content)

    assert len(seen) == 2, f"re-sent overlapping lines across {api.calls} polls: {seen}"


# ── 权限拒绝不能当瞬时抖动吞掉 ─────────────────────────────────────────────

@pytest.mark.parametrize("status", [401, 403])
def test_a_permission_denial_propagates_instead_of_looping(monkeypatch, status):
    """The cluster refused the log read. Retrying would loop forever and the
    panel would show a permanent "reconnecting" instead of "no permission".
    `stream_logs` must raise so the SSE route can send a `denied` event."""
    class _Denied(_OneContainerPod):
        def __init__(self):
            self.calls = 0

        def read_namespaced_pod_log(self, **kw):
            self.calls += 1
            raise ApiException(status=status, reason="Forbidden")

    monkeypatch.setattr(adapter_mod.time, "sleep", lambda s: pytest.fail("slept"))
    api = _Denied()

    with pytest.raises(ApiException) as exc:
        list(_repo(api).stream_logs(REF, None, 200, stop_event=threading.Event()))
    assert exc.value.status == status
    assert api.calls == 1
