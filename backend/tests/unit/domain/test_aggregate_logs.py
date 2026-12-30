"""聚合日志的纯函数 —— 选择器匹配、合并顺序、归属、截断。"""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from app.domain.services.aggregate_logs import (
    AggregatedLine,
    gather_pods,
    matches_selector,
    merge,
    pods_for,
)


def _pod(name="web-1", ns="default", labels=None):
    return SimpleNamespace(name=name, namespace=ns, labels=labels or {"app": "web"})


def _entry(content="line", ts="2026-01-01T00:00:01Z", container="app", severity="info"):
    return SimpleNamespace(
        timestamp=ts, content=content, container=container, severity=severity)


class TestMatchesSelector:
    def test_all_pairs_must_match(self):
        assert matches_selector({"app": "web"}, {"app": "web", "tier": "front"})

    def test_a_missing_label_does_not_match(self):
        assert not matches_selector({"app": "web"}, {"tier": "front"})

    def test_a_different_value_does_not_match(self):
        assert not matches_selector({"app": "web"}, {"app": "api"})

    def test_an_empty_selector_matches_nothing(self):
        """空 selector 必须返回 False。

        与 `checks/helpers.py::selector_matches` 的语义相反 —— 那里空 selector
        是「整个 namespace」（PDB/Netpol 的 K8s 语义）。在这里空 selector 是
        「没读到 selector」，此时匹配全部 Pod 会把整个命名空间的日志都算到
        这个工作负载头上 —— 关于归属的假话。
        """
        assert not matches_selector({}, {"app": "web"})


class TestPodsFor:
    def test_returns_only_the_matching_pods(self):
        pods = [
            _pod("a", labels={"app": "web"}),
            _pod("b", labels={"app": "api"}),
            _pod("c", labels={"app": "web"}),
        ]
        assert [p.name for p in pods_for({"app": "web"}, pods)] == ["a", "c"]

    def test_sorted_by_name_for_a_repeatable_axis(self):
        pods = [_pod("c", labels={"app": "web"}),
                _pod("a", labels={"app": "web"}),
                _pod("b", labels={"app": "web"})]
        assert [p.name for p in pods_for({"app": "web"}, pods)] == ["a", "b", "c"]

    def test_an_empty_selector_selects_no_pods(self):
        pods = [_pod("a")]
        assert pods_for({}, pods) == []


class TestMerge:
    def test_lines_are_sorted_by_time(self):
        lines = [
            AggregatedLine("2026-01-01T00:00:03Z", "c", "web-2", "app"),
            AggregatedLine("2026-01-01T00:00:01Z", "a", "web-1", "app"),
            AggregatedLine("2026-01-01T00:00:02Z", "b", "web-1", "app"),
        ]
        assert [l.content for l in merge(lines).lines] == ["a", "b", "c"]

    def test_each_line_keeps_its_pod_attribution(self):
        lines = [
            AggregatedLine("2026-01-01T00:00:01Z", "a", "web-1", "app"),
            AggregatedLine("2026-01-01T00:00:02Z", "b", "web-2", "sidecar"),
        ]
        out = merge(lines).lines
        assert [(l.pod, l.container) for l in out] == [
            ("web-1", "app"), ("web-2", "sidecar")]

    def test_truncation_keeps_the_newest_lines_in_ascending_order(self):
        """截断保留**最新**的 limit 行 —— 页面写着「只显示最近 N 行」。

        保留最早的那几行会把刚发生的行丢掉，读者看到的就是一段错的（最旧
        的）时间窗。返回仍按时间升序：轴是一段从左到右读的时间轴。
        """
        lines = [AggregatedLine(f"2026-01-01T00:00:0{i}Z", str(i), "web-1", "app")
                 for i in range(10)]
        out = merge(lines, limit=5)
        assert [l.content for l in out.lines] == ["5", "6", "7", "8", "9"]
        assert [l.timestamp for l in out.lines] == [
            "2026-01-01T00:00:05Z", "2026-01-01T00:00:06Z",
            "2026-01-01T00:00:07Z", "2026-01-01T00:00:08Z",
            "2026-01-01T00:00:09Z",
        ]
        assert out.total == 10
        assert out.truncated is True

    def test_total_is_the_count_before_truncation(self):
        lines = [AggregatedLine(f"2026-01-01T00:00:0{i}Z", str(i), "web-1", "app")
                 for i in range(5)]
        out = merge(lines, limit=2)
        assert len(out.lines) == 2
        assert out.total == 5
        assert out.truncated is True

    def test_not_truncated_when_everything_fits(self):
        lines = [AggregatedLine("2026-01-01T00:00:01Z", "a", "web-1", "app")]
        out = merge(lines, limit=100)
        assert out.total == 1
        assert out.truncated is False

    def test_ties_are_broken_deterministically(self):
        same_ts = "2026-01-01T00:00:00Z"
        lines = [
            AggregatedLine(same_ts, "x", "web-2", "app"),
            AggregatedLine(same_ts, "x", "web-1", "app"),
        ]
        first = [l.pod for l in merge(lines).lines]
        second = [l.pod for l in merge(list(reversed(lines))).lines]
        assert first == second

    def test_ties_with_truncation_keep_the_same_lines_for_any_input_order(self):
        """裁到尾部的这一刀也不能变成「留哪几行取决于输入顺序」。

        定序先于截断，所以同时间戳时裁出来的尾部是稳定的。
        """
        same_ts = "2026-01-01T00:00:00Z"
        lines = [AggregatedLine(same_ts, n, n, "app") for n in "abcde"]
        first = [l.pod for l in merge(lines, limit=2).lines]
        second = [l.pod for l in merge(list(reversed(lines)), limit=2).lines]
        assert first == second == ["d", "e"]


class TestGatherPods:
    async def test_lines_from_all_pods_land_on_one_axis(self):
        pods = [_pod("web-1"), _pod("web-2")]

        async def read_one(pod):
            return [_entry(f"hello from {pod.name}")]

        out = await gather_pods(pods, read_one=read_one)
        assert out.total == 2
        assert out.pods_total == 2
        assert out.pods_read == 2
        assert {l.pod for l in out.lines} == {"web-1", "web-2"}

    async def test_an_unreadable_pod_does_not_fail_the_batch(self):
        pods = [_pod("web-1"), _pod("web-2")]

        async def read_one(pod):
            if pod.name == "web-2":
                raise RuntimeError("forbidden")
            return [_entry("ok")]

        out = await gather_pods(pods, read_one=read_one)
        assert out.unreadable_pods == ("web-2",)
        assert out.pods_read == 1
        assert out.total == 1

    async def test_a_pod_with_zero_lines_still_counts_as_read(self):
        """读到 0 行 ≠ 读不到。两者在 `pods_read` 上必须分开。"""
        pods = [_pod("web-1")]

        async def read_one(pod):
            return []

        out = await gather_pods(pods, read_one=read_one)
        assert out.pods_read == 1
        assert out.unreadable_pods == ()
        assert out.total == 0

    async def test_pods_over_the_cap_are_skipped_and_named(self):
        pods = [_pod(f"web-{i}") for i in range(10)]
        seen = []

        async def read_one(pod):
            seen.append(pod.name)
            return []

        out = await gather_pods(pods, read_one=read_one, max_pods=3)
        assert out.pods_total == 10
        assert out.pods_read == 3
        assert len(out.skipped_pods) == 7
        assert len(seen) == 3

    async def test_concurrency_is_capped(self):
        """同时读的 Pod 数不超过上限 —— 一个 200 副本的 Deployment 不能
        同时占 apiserver 200 个连接。"""
        pods = [_pod(f"web-{i}") for i in range(12)]
        active = 0
        peak = 0

        async def read_one(pod):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await _tick()
            active -= 1
            return []

        await gather_pods(pods, read_one=read_one, concurrency=3)
        assert peak <= 3

    async def test_a_hanging_pod_times_out_and_is_reported_unreadable(self):
        """一个卡住的 Pod 不能拖住整条轴 —— 超时进 unreadable_pods。"""
        pods = [_pod("web-1"), _pod("hung"), _pod("web-2")]

        async def read_one(pod):
            if pod.name == "hung":
                await asyncio.Event().wait()
            return [_entry(f"from {pod.name}")]

        started = time.monotonic()
        out = await gather_pods(pods, read_one=read_one, per_pod_timeout=0.05)
        elapsed = time.monotonic() - started
        assert elapsed < 1.0
        assert out.unreadable_pods == ("hung",)
        assert out.pods_read == 2
        assert {l.content for l in out.lines} == {"from web-1", "from web-2"}

    async def test_redaction_runs_off_the_event_loop(self, monkeypatch):
        """脱敏是同步 CPU 工作 —— 放到线程里，别把事件循环钉住。"""
        import app.domain.services.aggregate_logs as mod

        ticks = 0
        stop = False

        def slow_redact(lines):
            time.sleep(0.15)
            return list(lines), 0

        async def ticker():
            nonlocal ticks
            while not stop:
                ticks += 1
                await asyncio.sleep(0.01)

        monkeypatch.setattr(mod, "redact_lines", slow_redact)

        async def read_one(pod):
            return [_entry("hello")]

        task = asyncio.create_task(ticker())
        try:
            out = await gather_pods([_pod("web-1")], read_one=read_one)
        finally:
            stop = True
            await task
        assert out.lines[0].content == "hello"
        assert ticks >= 3

    async def test_the_axis_lines_are_sorted_by_time(self):
        pods = [_pod("web-1"), _pod("web-2")]

        async def read_one(pod):
            if pod.name == "web-1":
                return [_entry("late", ts="2026-01-01T00:00:10Z")]
            return [_entry("early", ts="2026-01-01T00:00:01Z")]

        out = await gather_pods(pods, read_one=read_one)
        assert [l.content for l in out.lines] == ["early", "late"]

    async def test_max_lines_truncates_the_merged_axis(self):
        pods = [_pod("web-1")]

        async def read_one(pod):
            return [_entry(str(i), ts=f"2026-01-01T00:00:{i:02d}Z")
                    for i in range(20)]

        out = await gather_pods(pods, read_one=read_one, max_lines=5)
        assert len(out.lines) == 5
        assert out.total == 20
        assert out.truncated is True
        # 裁掉的是最旧的 15 行，轴上是最近 5 行。
        assert [l.content for l in out.lines] == ["15", "16", "17", "18", "19"]


class TestRedactionOnTheAggregateAxis:
    """聚合是一条新的日志出口 —— 不得绕开 `log_redact` 那一份实现。"""

    async def test_a_credential_never_reaches_the_axis(self):
        pods = [_pod("web-1")]

        async def read_one(pod):
            return [_entry("password=hunter2")]

        out = await gather_pods(pods, read_one=read_one)
        assert "hunter2" not in out.lines[0].content
        assert "password=***" in out.lines[0].content

    async def test_the_count_is_reported(self):
        pods = [_pod("web-1")]

        async def read_one(pod):
            return [
                _entry("api_key=sk-secret-1234567890"),
                _entry("Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc"),
            ]

        out = await gather_pods(pods, read_one=read_one)
        assert out.redacted_count >= 2

    async def test_redaction_preserves_the_line_count(self):
        """遮蔽只在行内发生 —— 行数是读者看到的行数。"""
        pods = [_pod("web-1")]

        async def read_one(pod):
            return [_entry("password=a"), _entry("ok"), _entry("token=b")]

        out = await gather_pods(pods, read_one=read_one)
        assert len(out.lines) == 3
        assert out.total == 3

    async def test_a_clean_line_has_no_count(self):
        pods = [_pod("web-1")]

        async def read_one(pod):
            return [_entry("listening on :8080")]

        out = await gather_pods(pods, read_one=read_one)
        assert out.redacted_count == 0
        assert out.lines[0].content == "listening on :8080"

    async def test_a_pem_block_is_masked_across_lines(self):
        """私钥块跨行 —— 逐行蔽会漏掉 BEGIN 之后那些行。"""
        pods = [_pod("web-1")]

        async def read_one(pod):
            return [
                _entry("-----BEGIN RSA PRIVATE KEY-----"),
                _entry("MIIEowIBAAKCAQEA"),
                _entry("-----END RSA PRIVATE KEY-----"),
            ]

        out = await gather_pods(pods, read_one=read_one)
        assert all("MIIEowIBAAKCAQEA" not in l.content for l in out.lines)


async def _tick():
    """Yield to the loop once —— 让并发窗口真的能重叠。"""
    import asyncio

    await asyncio.sleep(0)


# ── 「没有上一轮」不是「读不到」 ────────────────────────────────────────
#
# `previous=True` 时 adapter 会抛 `NoPreviousInstanceError`（容器从未重启过，
# 没有上一轮可读）。而 `gather_pods` 的 `except Exception` 把它吞成
# `unreadable_pods` —— prompt 于是告诉模型「这些 Pod 的日志读不到」，模型据此
# 答「日志读取失败」，读者去查一个不存在的权限/网络问题。
#
# 真相是「它从未重启过」—— 一个关于这个 Pod 的**事实**，而且是好消息。


class TestNoPreviousInstance:
    async def test_a_pod_without_a_previous_instance_is_not_unreadable(self):
        from app.domain.services.no_previous_instance import NoPreviousInstanceError

        pods = [_pod("web-1"), _pod("web-2")]

        async def read_one(pod):
            if pod.name == "web-2":
                raise NoPreviousInstanceError("app")
            return [_entry("ok")]

        out = await gather_pods(pods, read_one=read_one)
        assert out.unreadable_pods == (), (
            "从未重启过不是「读不到」—— 它是关于这个 Pod 的事实"
        )
        assert "web-2" in out.no_previous_instance_pods
        assert out.pods_read == 2, "它读到了：答案是「没有上一轮」"

    async def test_a_real_failure_is_still_unreadable(self):
        pods = [_pod("web-1")]

        async def read_one(pod):
            raise RuntimeError("forbidden")

        out = await gather_pods(pods, read_one=read_one)
        assert out.unreadable_pods == ("web-1",)
        assert out.no_previous_instance_pods == ()

    async def test_a_timeout_is_still_unreadable(self):
        pods = [_pod("web-1")]

        async def read_one(pod):
            raise TimeoutError()

        out = await gather_pods(pods, read_one=read_one)
        assert out.unreadable_pods == ("web-1",)
        assert out.no_previous_instance_pods == ()

    async def test_the_two_are_reported_separately(self):
        from app.domain.services.no_previous_instance import NoPreviousInstanceError

        pods = [_pod("web-1"), _pod("web-2"), _pod("web-3")]

        async def read_one(pod):
            if pod.name == "web-1":
                raise NoPreviousInstanceError("app")
            if pod.name == "web-2":
                raise RuntimeError("forbidden")
            return [_entry("ok")]

        out = await gather_pods(pods, read_one=read_one)
        assert out.no_previous_instance_pods == ("web-1",)
        assert out.unreadable_pods == ("web-2",)
        assert out.pods_read == 2
