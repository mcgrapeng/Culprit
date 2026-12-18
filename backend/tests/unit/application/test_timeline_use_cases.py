"""时间线用例：读不到 → unreadable，而不是静默的空。

时间线存在的理由是把「昨天还好好的」变成有顺序的事实。它的失败模式与别
的页不同：一个来源读不到时，**整页 502 什么也答不了**，而少一个来源仍然
能回答「刚才发生了什么」。所以这里断言的是「少了什么、说出来了没有」。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.application.use_cases import timeline as timeline_mod
from app.application.use_cases.timeline import TimelineUseCases
from app.infrastructure.cache.ttl_cache import invalidate_scope


def _event(**kw):
    base = dict(
        name="e1", namespace="default", type="Warning", reason="BackOff",
        message="restarting", involved_kind="Pod", involved_name="web-1",
        count=2, first_seen="2026-01-01T00:00:00Z",
        last_seen="2026-01-01T01:00:00Z",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _rs(**kw):
    base = dict(
        kind="ReplicaSet", name="web-abc", namespace="default", revision=2,
        created_at="2026-01-01T02:00:00Z", owner_kind="Deployment",
        owner_name="web", images=("nginx:1.25",),
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _pod(**kw):
    base = dict(
        name="web-1", namespace="default",
        containers=[SimpleNamespace(
            name="app", started_at="2026-01-01T00:30:00Z", restart_count=2)],
    )
    base.update(kw)
    return SimpleNamespace(**base)


class FakeRepo:
    """只实现时间线会调用的三个读，其余全空。"""

    def __init__(self, *, events=(), workloads=(), pods=(),
                 fail=()):
        self._events = list(events)
        self._workloads = list(workloads)
        self._pods = list(pods)
        self._fail = set(fail)
        #: 传给 `list_events` 的 limit —— 断言它不会提前截断。
        self.event_limits: list[int] = []

    async def list_events(self, cluster, namespace, involved, limit):
        self.event_limits.append(limit)
        if "events" in self._fail:
            raise RuntimeError("forbidden")
        return self._events

    async def list_workloads(self, cluster, namespace, kind):
        if "workloads" in self._fail:
            raise RuntimeError("forbidden")
        return self._workloads

    async def list_pods(self, cluster, namespace, label_selector, search, status):
        if "pods" in self._fail:
            raise RuntimeError("forbidden")
        return self._pods

    # Protocol 的其余部分 —— 时间线不调用它们。
    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def list_ingresses(self, cluster, namespace): return []
    async def list_pvcs(self, cluster, namespace): return []
    async def list_hpas(self, cluster, namespace): return []
    async def read_logs(self, *a, **kw): return []
    def stream_logs(self, *a, **kw): return iter([])


@pytest.fixture(autouse=True)
def _fresh_cache():
    """每个用例一个干净缓存 —— 否则上一个用例的时间线会被读到。"""
    invalidate_scope("test")
    yield
    invalidate_scope("test")


class TestHappyPath:
    async def test_the_three_sources_land_on_one_axis(self):
        uc = TimelineUseCases("test", FakeRepo(
            events=[_event()], workloads=[_rs()], pods=[_pod()]))
        out = await uc.what_changed(None, "default")
        assert out.total == 3
        assert {i.kind for i in out.items} == {
            "event", "rollout", "container_start"}
        assert out.unreadable == []
        assert out.truncated is False
        assert out.undated == 0

    async def test_items_are_sorted_newest_first(self):
        uc = TimelineUseCases("test", FakeRepo(
            events=[_event(last_seen="2026-01-01T01:00:00Z")],
            workloads=[_rs(created_at="2026-01-01T03:00:00Z")],
            pods=[_pod()],
        ))
        out = await uc.what_changed(None, "default")
        ats = [i.at for i in out.items]
        assert ats == sorted(ats, reverse=True)
        assert out.items[0].kind == "rollout"


class TestUnreadable:
    async def test_an_unreadable_event_source_is_reported_not_hidden(self):
        """读不到事件时，轴是空的 —— 但 `unreadable` 必须说是 `events`。

        「没有事件」与「读不到事件」是两句完全不同的话，而它们在这一页
        上的样子只差这个字段。
        """
        uc = TimelineUseCases("test", FakeRepo(
            workloads=[_rs()], pods=[_pod()], fail=("events",)))
        out = await uc.what_changed(None, "default")
        assert out.unreadable == ["events"]
        assert out.total == 2  # 另外两类还在

    async def test_unreadable_workloads_is_reported(self):
        uc = TimelineUseCases("test", FakeRepo(
            events=[_event()], fail=("workloads",)))
        out = await uc.what_changed(None, "default")
        assert "workloads" in out.unreadable

    async def test_unreadable_pods_is_reported(self):
        uc = TimelineUseCases("test", FakeRepo(
            events=[_event()], fail=("pods",)))
        out = await uc.what_changed(None, "default")
        assert "pods" in out.unreadable

    async def test_all_sources_unreadable_gives_an_empty_axis_with_three_names(self):
        uc = TimelineUseCases("test", FakeRepo(fail=("events", "workloads", "pods")))
        out = await uc.what_changed(None, "default")
        assert out.items == []
        assert out.total == 0
        assert set(out.unreadable) == {"events", "workloads", "pods"}


class TestTruncation:
    async def test_over_the_limit_sets_truncated_and_keeps_total(self):
        events = [
            _event(name=f"e{i}", last_seen=f"2026-01-01T{i:02d}:00:00Z")
            for i in range(1, 10)
        ]
        uc = TimelineUseCases("test", FakeRepo(events=events))
        out = await uc.what_changed(None, "default", limit=3)
        assert len(out.items) == 3
        assert out.total == 9
        assert out.truncated is True

    async def test_under_the_limit_is_not_truncated(self):
        uc = TimelineUseCases("test", FakeRepo(events=[_event()]))
        out = await uc.what_changed(None, "default", limit=50)
        assert out.truncated is False


class TestNoPreTruncation:
    async def test_events_are_read_with_no_limit_so_total_is_honest(self):
        """事件不能提前截 —— 否则 `total` 不是「截断前的总数」。

        真实集群：374 条事件，接口说 `total: 215`（另外 13 个 RS +5 个
        容器会到 392）。那是两刀截断：一次在 adapter，一次在轴。
        adapter 的 `limit` 是页大小不是「最近 N 条」（它自己全量拉后本地
        排序），所以传 0 = 全部。
        """
        repo = FakeRepo(events=[_event()])
        await TimelineUseCases("test", repo).what_changed(None, "default")
        assert repo.event_limits == [0]


class TestCache:
    async def test_a_second_call_hits_the_cache(self):
        repo = FakeRepo(events=[_event()])
        uc = TimelineUseCases("test", repo)
        first = await uc.what_changed(None, "default")
        # 任一个来源读不到时结果会变 —— 若还在读集群，这次会看到 unreadable。
        repo._fail.add("events")
        second = await uc.what_changed(None, "default")
        assert second.unreadable == [] == first.unreadable

    async def test_a_different_namespace_is_a_different_slot(self):
        repo = FakeRepo(events=[_event()])
        uc = TimelineUseCases("test", repo)
        await uc.what_changed(None, "default")
        repo._events = []
        other = await uc.what_changed(None, "kube-system")
        # 另一个命名空间是另一档 —— 它不该被 default 的结果填满。
        assert other.total == 0

    async def test_a_different_limit_is_a_different_slot(self):
        """limit 必须在缓存键里。

        不带它，先 limit=200 再 limit=10 会拿到 200 条，而 `truncated`
        还是 False —— 关于响应自身形状的假话。
        """
        events = [
            _event(name=f"e{i}", last_seen=f"2026-01-01T{i:02d}:00:00Z")
            for i in range(1, 10)
        ]
        uc = TimelineUseCases("test", FakeRepo(events=events))
        wide = await uc.what_changed(None, "default", limit=50)
        narrow = await uc.what_changed(None, "default", limit=3)
        assert narrow.total == wide.total == 9
        assert len(narrow.items) == 3
        assert narrow.truncated is True
        assert len(wide.items) == 9
        assert wide.truncated is False
