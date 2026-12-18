"""时间线的纯函数 —— 排序、截断、未读 / 未定时的区分。"""
from __future__ import annotations

from types import SimpleNamespace
from datetime import datetime, timezone

import pytest

from app.domain.services.timeline import (
    KIND_CONTAINER_START,
    KIND_EVENT,
    KIND_ROLLOUT,
    TimelineFact,
    build_timeline,
    collect,
    count_undated,
    facts_from_events,
    facts_from_pods,
    facts_from_workloads,
    parse_moment,
)


def _event(**kw):
    base = dict(
        name="e1", namespace="default", type="Warning", reason="BackOff",
        message="restarting", involved_kind="Pod", involved_name="web-1",
        count=3, first_seen="2026-01-01T00:00:00Z",
        last_seen="2026-01-01T01:00:00Z",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _pod(name="web-1", ns="default", containers=()):
    return SimpleNamespace(name=name, namespace=ns, containers=list(containers))


def _container(name="app", started_at="2026-01-01T00:30:00Z", restarts=2):
    return SimpleNamespace(name=name, started_at=started_at, restart_count=restarts)


def _rs(name="web-abc", ns="default", revision=2, created_at="2026-01-01T02:00:00Z",
        owner="web", owner_kind="Deployment"):
    return SimpleNamespace(
        kind="ReplicaSet", name=name, namespace=ns, revision=revision,
        created_at=created_at, owner_kind=owner_kind, owner_name=owner,
        images=("nginx:1.25",),
    )


class TestParseMoment:
    def test_z_suffix_parses(self):
        assert parse_moment("2026-01-01T00:00:00Z") == datetime(
            2026, 1, 1, tzinfo=timezone.utc)

    def test_offset_parses(self):
        assert parse_moment("2026-01-01T08:00:00+08:00") == datetime(
            2026, 1, 1, tzinfo=timezone.utc)

    def test_naive_is_assumed_utc(self):
        assert parse_moment("2026-01-01T00:00:00") == datetime(
            2026, 1, 1, tzinfo=timezone.utc)

    @pytest.mark.parametrize("raw", [None, "", "   ", "not a date", "2026-13-99"])
    def test_unparseable_is_none_not_epoch(self, raw):
        """解析不了 → None。绝不能当成 1970 年：那会把一条坏数据排到轴底。"""
        assert parse_moment(raw) is None


class TestFactsFromEvents:
    def test_uses_last_seen_not_first_seen(self):
        """一个从 1 月起重复的事件，最近一次是现在 —— 它该排在最上面。"""
        facts = facts_from_events([_event(
            first_seen="2026-01-01T00:00:00Z", last_seen="2026-12-18T02:00:00Z")])
        assert facts[0].at == "2026-12-18T02:00:00Z"

    def test_falls_back_to_first_seen_when_last_is_missing(self):
        facts = facts_from_events([_event(last_seen=None)])
        assert facts[0].at == "2026-01-01T00:00:00Z"

    def test_an_event_with_neither_timestamp_is_skipped(self):
        assert facts_from_events([_event(last_seen=None, first_seen=None)]) == []

    def test_event_carries_severity_and_count(self):
        facts = facts_from_events([_event()])
        f = facts[0]
        assert f.kind == KIND_EVENT
        assert f.severity == "Warning"
        assert f.count == 3
        assert f.subject_name == "web-1"
        assert f.subject_kind == "Pod"

    def test_a_zero_count_becomes_none_not_zero(self):
        """count=0 是「没读到这个字段」的默认，不是「发生了 0 次」。"""
        facts = facts_from_events([_event(count=0)])
        assert facts[0].count is None


class TestFactsFromWorkloads:
    def test_a_replicaset_with_revision_is_a_rollout(self):
        facts = facts_from_workloads([_rs()])
        assert len(facts) == 1
        f = facts[0]
        assert f.kind == KIND_ROLLOUT
        assert f.revision == 2
        assert f.subject_kind == "Deployment"
        assert f.subject_name == "web"
        assert "rev 2" in f.title

    def test_a_replicaset_without_revision_is_not_a_rollout(self):
        """手工建的 RS 没有 revision 注解 —— 不是一次发布，进轴会伪造 rev 0。"""
        assert facts_from_workloads([_rs(revision=None)]) == []

    def test_other_kinds_are_not_rollouts(self):
        for kind in ("Deployment", "StatefulSet", "DaemonSet"):
            w = _rs()
            w.kind = kind
            assert facts_from_workloads([w]) == []

    def test_a_replicaset_without_created_at_is_skipped(self):
        assert facts_from_workloads([_rs(created_at=None)]) == []

    def test_the_owner_is_used_when_present_by_own_name(self):
        facts = facts_from_workloads([_rs(owner=None)])
        # 没有属主就用 RS 自己的名字，不说「这是某人的第几版」。
        assert facts[0].subject_name == "web-abc"


class TestFactsFromPods:
    def test_each_container_start_is_a_fact(self):
        facts = facts_from_pods([_pod(containers=[
            _container("app"), _container("sidecar")])])
        assert len(facts) == 2
        assert {f.title for f in facts} == {
            "web-1/app started", "web-1/sidecar started"}
        assert all(f.kind == KIND_CONTAINER_START for f in facts)

    def test_a_container_without_started_at_is_skipped(self):
        assert facts_from_pods([_pod(containers=[_container(started_at=None)])]) == []

    def test_restart_count_is_mentioned_but_not_a_fact_of_its_own(self):
        """重启次数不是带时间的事实 —— 它只在 detail 里，不单独成条。"""
        facts = facts_from_pods([_pod(containers=[_container(restarts=7)])])
        assert len(facts) == 1
        assert "7" in facts[0].detail


class TestBuildTimeline:
    def _facts(self):
        return [
            TimelineFact(kind=KIND_EVENT, at="2026-01-01T00:00:00Z", title="old"),
            TimelineFact(kind=KIND_EVENT, at="2026-01-03T00:00:00Z", title="new"),
            TimelineFact(kind=KIND_ROLLOUT, at="2026-01-02T00:00:00Z", title="mid"),
        ]

    def test_sorted_newest_first(self):
        t = build_timeline(self._facts())
        assert [f.title for f in t.facts] == ["new", "mid", "old"]

    def test_total_is_the_count_before_truncation(self):
        t = build_timeline(self._facts(), limit=2)
        assert len(t.facts) == 2
        assert t.total == 3
        assert t.truncated is True

    def test_not_truncated_when_everything_fits(self):
        t = build_timeline(self._facts(), limit=10)
        assert t.total == 3
        assert t.truncated is False

    def test_limit_zero_does_not_throw_everything_away(self):
        t = build_timeline(self._facts(), limit=0)
        assert len(t.facts) == 3

    def test_an_unparseable_timestamp_goes_to_undated_not_the_axis(self):
        t = build_timeline([
            TimelineFact(kind=KIND_EVENT, at="2026-01-01T00:00:00Z", title="ok"),
            TimelineFact(kind=KIND_EVENT, at="garbage", title="bad"),
        ])
        assert [f.title for f in t.facts] == ["ok"]
        assert t.undated == 1
        assert t.total == 1

    def test_ties_break_deterministically(self):
        """同一时刻的事实次序必须稳定 —— 两次请求不能给出不同顺序。"""
        same = "2026-01-01T00:00:00Z"
        facts = [
            TimelineFact(kind=KIND_EVENT, at=same, title="b"),
            TimelineFact(kind=KIND_EVENT, at=same, title="a"),
        ]
        first = [f.title for f in build_timeline(facts).facts]
        second = [f.title for f in build_timeline(list(reversed(facts))).facts]
        assert first == second

    def test_unreadable_is_carried_through(self):
        t = build_timeline([], unreadable=("events",))
        assert t.unreadable == ("events",)

    def test_empty_axis_is_not_truncated(self):
        t = build_timeline([])
        assert t.total == 0
        assert t.truncated is False
        assert t.facts == ()


class TestCollect:
    def test_all_three_sources_land_on_one_axis(self):
        t = collect(
            events=[_event()],
            workloads=[_rs()],
            pods=[_pod(containers=[_container()])],
        )
        kinds = {f.kind for f in t.facts}
        assert kinds == {KIND_EVENT, KIND_ROLLOUT, KIND_CONTAINER_START}
        # 三条都进了轴，总数为 3。
        assert t.total == 3

    def test_undated_counts_objects_missing_a_timestamp(self):
        t = collect(
            events=[_event(last_seen=None, first_seen=None)],
            workloads=[],
            pods=[_pod(containers=[_container(started_at=None)])],
        )
        assert t.undated == 2
        assert t.facts == ()

    def test_unreadable_sources_are_reported(self):
        t = collect(events=[], workloads=[], pods=[], unreadable=("events", "workloads"))
        assert t.unreadable == ("events", "workloads")


class TestCountUndated:
    def test_counts_events_and_containers_without_timestamps(self):
        n = count_undated(
            [_event(last_seen=None, first_seen=None)],
            [_pod(containers=[_container(), _container(started_at=None)])],
        )
        assert n == 2
