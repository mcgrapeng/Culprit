"""聚合日志用例：以工作负载为入口，解析它的 Pod，再合并日志。"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.application.use_cases.aggregate_logs import AggregateLogUseCases
from app.application.use_cases.logs import LogUseCases
from app.domain.entities.resources import LogEntry, Pod, Workload


def _workload(name="web", ns="default", kind="Deployment", selector=None):
    return Workload(
        kind=kind, name=name, namespace=ns,
        desired_replicas=2, ready_replicas=2,
        selector_labels=selector if selector is not None else {"app": "web"},
    )


def _pod(name, ns="default", labels=None):
    return Pod(
        name=name, namespace=ns, phase="Running", node="n1", pod_ip="10.0.0.1",
        age_seconds=60, created_at=None, labels=labels or {"app": "web"},
    )


class FakeRepo:
    def __init__(self, *, workloads=(), pods=(), logs=None, fail_logs=()):
        self._workloads = list(workloads)
        self._pods = list(pods)
        #: pod name → list[LogEntry]
        self._logs = logs or {}
        self._fail_logs = set(fail_logs)
        self.until_calls: list[str | None] = []
        self.previous_calls: list[bool] = []

    async def list_workloads(self, cluster, namespace, kind):
        return [w for w in self._workloads if w.kind == kind]

    async def list_pods(self, cluster, namespace, label_selector, search, status):
        return self._pods

    async def read_logs(self, ref, container, tail_lines, since, previous=False,
                        until=None):
        self.until_calls.append(until)
        self.previous_calls.append(previous)
        if ref.name in self._fail_logs:
            raise RuntimeError("forbidden")
        return list(self._logs.get(ref.name, []))

    # Protocol 其余部分
    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_events(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def list_ingresses(self, cluster, namespace): return []
    async def list_pvcs(self, cluster, namespace): return []
    async def list_hpas(self, cluster, namespace): return []
    def stream_logs(self, *a, **kw): return iter([])


def _uc(repo: FakeRepo) -> AggregateLogUseCases:
    return AggregateLogUseCases("test", repo, LogUseCases(repo))


def _entry(content="line", ts="2026-01-01T00:00:01Z", container="app"):
    return LogEntry(timestamp=ts, content=content, container=container,
                    severity="info")


class TestSelectingPods:
    async def test_the_workload_selector_picks_its_pods(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1"), _pod("other-1", labels={"app": "api"})],
            logs={"web-1": [_entry()]},
        )
        out = await _uc(repo).read_workload_logs(None, "default", "Deployment", "web")
        assert out.pods_total == 1
        assert out.pods_read == 1
        assert {i.pod for i in out.items} == {"web-1"}

    async def test_a_workload_that_does_not_exist_raises(self):
        repo = FakeRepo(workloads=[], pods=[_pod("web-1")])
        with pytest.raises(LookupError):
            await _uc(repo).read_workload_logs(None, "default", "Deployment", "nope")

    async def test_an_unknown_kind_raises_a_value_error(self):
        repo = FakeRepo()
        with pytest.raises(ValueError):
            await _uc(repo).read_workload_logs(None, "default", "Job", "web")

    async def test_an_unreadable_selector_is_flagged_not_treated_as_no_pods(self):
        """selector 读不到（空）不能变成「这个工作负载没有 Pod」。"""
        repo = FakeRepo(workloads=[_workload(selector={})], pods=[_pod("web-1")])
        out = await _uc(repo).read_workload_logs(None, "default", "Deployment", "web")
        assert out.selector_readable is False
        assert out.pods_total == 0


class TestMergingLogs:
    async def test_lines_from_multiple_pods_are_merged_and_attributed(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1"), _pod("web-2")],
            logs={
                "web-1": [_entry("a", "2026-01-01T00:00:02Z")],
                "web-2": [_entry("b", "2026-01-01T00:00:01Z")],
            },
        )
        out = await _uc(repo).read_workload_logs(None, "default", "Deployment", "web")
        assert out.total == 2
        # 按时间排：web-2 的行在前。
        assert [i.content for i in out.items] == ["b", "a"]
        assert [i.pod for i in out.items] == ["web-2", "web-1"]

    async def test_each_line_carries_pod_and_container(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1")],
            logs={"web-1": [_entry("x", container="sidecar")]},
        )
        out = await _uc(repo).read_workload_logs(None, "default", "Deployment", "web")
        assert (out.items[0].pod, out.items[0].container) == ("web-1", "sidecar")

    async def test_passing_container_narrows_every_pod_to_that_container(self):
        """container 参数透传给单 Pod 那一层（它自己按容器名读）。"""
        seen: list[str | None] = []

        class Recording(FakeRepo):
            async def read_logs(self, ref, container, tail_lines, since,
                                previous=False):
                seen.append(container)
                return [_entry()]

        repo = Recording(
            workloads=[_workload()],
            pods=[_pod("web-1"), _pod("web-2")],
        )
        await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", container="app")
        assert seen == ["app", "app"]


class TestUnreadable:
    async def test_a_pod_whose_logs_fail_is_named_not_dropped(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1"), _pod("web-2")],
            logs={"web-1": [_entry()]},
            fail_logs=("web-2",),
        )
        out = await _uc(repo).read_workload_logs(None, "default", "Deployment", "web")
        assert out.unreadable_pods == ["web-2"]
        assert out.pods_read == 1
        assert out.total == 1

    async def test_a_pod_with_no_lines_is_read_not_unreadable(self):
        repo = FakeRepo(workloads=[_workload()], pods=[_pod("web-1")], logs={})
        out = await _uc(repo).read_workload_logs(None, "default", "Deployment", "web")
        assert out.pods_read == 1
        assert out.unreadable_pods == []
        assert out.total == 0


class TestRedactionOnTheAggregatePath:
    """聚合日志不得绕开服务端脱敏（约束的硬要求）。"""

    async def test_a_credential_is_masked_before_it_reaches_the_caller(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1")],
            logs={"web-1": [_entry("password=hunter2")]},
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web")
        assert "hunter2" not in out.items[0].content
        assert out.redacted_count >= 1

    async def test_a_clean_workload_reports_zero(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1")],
            logs={"web-1": [_entry("listening on :8080")]},
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web")
        assert out.redacted_count == 0
        assert out.items[0].content == "listening on :8080"


class TestTailPerPod:
    async def test_tail_lines_is_passed_per_pod(self):
        """tail 是按 Pod 的 —— 与 kubectl logs --all-containers --tail=N 同口径。"""
        tails: list[int] = []

        class Recording(FakeRepo):
            async def read_logs(self, ref, container, tail_lines, since,
                                previous=False):
                tails.append(tail_lines)
                return []

        repo = Recording(workloads=[_workload()], pods=[_pod("web-1"), _pod("web-2")])
        await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", tail_lines=123)
        assert tails == [123, 123]


class TestSinceWindow:
    async def test_since_reaches_every_pods_read(self):
        """since 按 Pod 透传 —— 每个 Pod 的日志都裁在同一个时间窗上。"""
        seens: list[str | None] = []

        class Recording(FakeRepo):
            async def read_logs(self, ref, container, tail_lines, since,
                                previous=False):
                seens.append(since)
                return [_entry()]

        repo = Recording(workloads=[_workload()], pods=[_pod("web-1"), _pod("web-2")])
        await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", since="5m")
        # 并发读，顺序不定；两个 Pod 都拿到同一个窗口才是契约。
        assert sorted(seens) == ["5m", "5m"]

    async def test_since_is_absent_when_the_caller_gives_none(self):
        seens: list[str | None] = []

        class Recording(FakeRepo):
            async def read_logs(self, ref, container, tail_lines, since,
                                previous=False):
                seens.append(since)
                return []

        repo = Recording(workloads=[_workload()], pods=[_pod("web-1")])
        await _uc(repo).read_workload_logs(None, "default", "Deployment", "web")
        assert seens == [None]

    async def test_until_reaches_every_pods_read(self):
        repo = FakeRepo(workloads=[_workload()], pods=[_pod("web-1"), _pod("web-2")])
        await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", until="2026-01-01T00:00:00Z")
        assert sorted(x for x in repo.until_calls if x) == [
            "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"]

    async def test_until_short_form_is_normalized_before_the_adapter(self):
        repo = FakeRepo(workloads=[_workload()], pods=[_pod("web-1")])
        await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", until="5m")
        assert repo.until_calls and repo.until_calls[0].endswith("Z")

    async def test_a_bad_until_raises_before_any_pod_is_read(self):
        calls: list[str] = []

        class Recording(FakeRepo):
            async def read_logs(self, ref, container, tail_lines, since,
                                previous=False, until=None):
                calls.append(ref.name)
                return [_entry()]

        repo = Recording(workloads=[_workload()], pods=[_pod("web-1"), _pod("web-2")])
        with pytest.raises(ValueError) as exc:
            await _uc(repo).read_workload_logs(
                None, "default", "Deployment", "web", until="not-a-time")
        assert calls == []
        assert "until" in str(exc.value)

    async def test_until_not_after_since_raises_before_any_pod_is_read(self):
        calls: list[str] = []

        class Recording(FakeRepo):
            async def read_logs(self, ref, container, tail_lines, since,
                                previous=False, until=None):
                calls.append(ref.name)
                return [_entry()]

        repo = Recording(workloads=[_workload()], pods=[_pod("web-1")])
        with pytest.raises(ValueError) as exc:
            await _uc(repo).read_workload_logs(
                None, "default", "Deployment", "web", since="1h", until="2h")
        assert calls == []
        assert "until" in str(exc.value)

    async def test_a_bad_since_raises_before_any_pod_is_read(self):
        """坏 since 必须是 ValueError，**不能**变成「全部 Pod 读不到」。

        `gather_pods` 把每个 Pod 的异常都记进 unreadable_pods，所以一旦让
        坏 since 传到 adapter 去抛，读者看到的就是 200 + 0 行 + 全部 Pod
        「读不到」—— 输入错误被说成了集群事实。
        """
        calls: list[str] = []

        class Recording(FakeRepo):
            async def read_logs(self, ref, container, tail_lines, since,
                                previous=False):
                calls.append(ref.name)
                return [_entry()]

        repo = Recording(workloads=[_workload()], pods=[_pod("web-1"), _pod("web-2")])
        with pytest.raises(ValueError) as exc:
            await _uc(repo).read_workload_logs(
                None, "default", "Deployment", "web", since="not-a-time")
        # 一次 Pod 日志读都没发生；错误信息点名参数是什么。
        assert calls == []
        assert "since" in str(exc.value)


class TestServerSideFilters:
    async def test_level_keeps_threshold_and_above_and_drops_unknown(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1")],
            logs={"web-1": [
                _entry("INFO starting"),
                _entry("WARN slow"),
                _entry("ERROR boom"),
                _entry("plain line"),
            ]},
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", level="warn")
        assert sorted(i.content for i in out.items) == ["boom", "slow"]
        assert out.pods_read == 1

    async def test_level_unknown_matches_only_unclassified_lines(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1")],
            logs={"web-1": [_entry("INFO starting"), _entry("plain line")]},
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", level="unknown")
        assert [i.content for i in out.items] == ["plain line"]

    async def test_query_filters_content_case_insensitively(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1")],
            logs={"web-1": [_entry("connection REFUSED"), _entry("listening")]},
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", query="refused")
        assert [i.content for i in out.items] == ["connection REFUSED"]

    async def test_the_query_understands_the_query_language(self):
        """`level:err` 是**级别条件**，不是「找写着 level:err 的行」。

        以前这里是字面子串，于是 `level:err` → 0 行 → 读者以为「这个
        工作负载没有 ERROR」。那是**一句关于集群的假事实**，而它由一个
        看起来很正常的筛选框造成。
        """
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1")],
            logs={"web-1": [
                _entry("ERROR connection REFUSED"),
                _entry("INFO listening"),
            ]},
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", query="level:err")
        assert [i.content for i in out.items] == ["connection REFUSED"]

    async def test_the_query_can_exclude(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1")],
            logs={"web-1": [
                _entry("ERROR timeout happened"),
                _entry("ERROR timeout on healthz"),
            ]},
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", query="level:err -healthz")
        assert [i.content for i in out.items] == ["timeout happened"]

    async def test_the_query_can_filter_by_pod(self):
        """`pod:` 条件看的是行的**归属** —— 聚合页的存在意义。"""
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1"), _pod("web-2")],
            logs={
                "web-1": [_entry("from one")],
                "web-2": [_entry("from two")],
            },
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", query="pod:web-2")
        assert [(i.pod, i.content) for i in out.items] == [("web-2", "from two")]

    async def test_total_counts_the_matching_lines_not_the_whole_axis(self):
        """分母是「符合条件且读到的行数」。

        报轴的条数会让读者看到「命中 1 / 共 3 行」—— 而那 3 行里 2 行
        **根本没被筛过**。分母该说的是「符合你条件的、我们读到的行」。
        """
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1")],
            logs={"web-1": [
                _entry("ERROR boom"),
                _entry("INFO fine"),
                _entry("INFO also fine"),
            ]},
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", query="level:err")
        assert out.total == 1
        assert len(out.items) == 1

    async def test_a_plain_word_still_matches_like_a_substring(self):
        """向后兼容：普通文本的查询行为不变。"""
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1")],
            logs={"web-1": [_entry("connection REFUSED"), _entry("listening")]},
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", query="refused")
        assert [i.content for i in out.items] == ["connection REFUSED"]

    async def test_a_query_is_parsed_before_any_pod_is_read(self):
        """查询语法在**任何 Pod 读之前**解析。

        解析本身是**宽容**的（与前端同一门语言）：`container:`（空 payload）
        回落成裸词条件，而不是报错 —— 读者还在输入时不该被打断。

        但解析这一步必须发生在读集群**之前**：解析器一旦抛错，那是 400
        （输入错误）；若一路传到 adapter 才抛，`gather_pods` 会把每个 Pod
        的异常都记成「读不到」—— 把「输入错了」说成「我们读不到日志」。
        """
        calls: list[str] = []

        class Recording(FakeRepo):
            async def read_logs(self, ref, container, tail_lines, since,
                                previous=False, until=None):
                calls.append(ref.name)
                return [_entry()]

        repo = Recording(workloads=[_workload()], pods=[_pod("web-1")])
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", query="level:err")
        # 读发生了（宽容解析不拦），而且条件**生效**了 —— 不是字面子串。
        assert calls == ["web-1"]
        assert out.total == 0  # _entry() 是 "line"，没有 ERROR

    async def test_a_filter_that_matches_nothing_still_counts_the_pod_as_read(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1")],
            logs={"web-1": [_entry("listening on :8080")]},
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", query="not-there")
        assert out.total == 0
        assert out.pods_read == 1
        assert out.unreadable_pods == []

    async def test_a_bad_level_raises_before_any_pod_is_read(self):
        calls: list[str] = []

        class Recording(FakeRepo):
            async def read_logs(self, ref, container, tail_lines, since,
                                previous=False, until=None):
                calls.append(ref.name)
                return [_entry()]

        repo = Recording(workloads=[_workload()], pods=[_pod("web-1")])
        with pytest.raises(ValueError) as exc:
            await _uc(repo).read_workload_logs(
                None, "default", "Deployment", "web", level="bogus")
        assert calls == []
        assert "level" in str(exc.value)


class TestCrossPodTraceSelection:
    """聚合日志页也按**跨行共享**的 trace id 筛（与前端同一口径）。

    一行 JSON 里常有多个 UUID：`httpRequestId`（每请求唯一）与
    `applicationSessionId`（跨行共享）。前端 `buildTraceIdMap` 按跨行频次选，
    后端此前逐行取**行内第一个** —— 同一个 `trace:` 查询筛出不同的行。

    跨 Pod 才有意义：同一个 session 的行可能分散在几个副本上（聚合页最多
    40 个 Pod），频次要跨 Pod 数。
    """

    SESS = "22222222-2222-4222-8222-222222222222"
    REQ = "11111111-1111-4111-8111-111111111111"

    def _json_entry(self, req: str, sess: str, pod_msg: str):
        return _entry(
            f'{{"httpRequestId":"{req}","applicationSessionId":"{sess}","msg":"{pod_msg}"}}',
        )

    async def test_a_cross_pod_shared_trace_id_matches_every_pod(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1"), _pod("web-2")],
            logs={
                "web-1": [self._json_entry(self.REQ, self.SESS, "one")],
                "web-2": [self._json_entry(
                    "33333333-3333-4333-8333-333333333333", self.SESS, "two")],
            },
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", query=f"trace:{self.SESS}")
        assert sorted(i.pod for i in out.items) == ["web-1", "web-2"], (
            "跨 Pod 共享的 trace id 要在两个副本上都命中 —— 逐行取行内第一个 "
            "UUID 只会命中第一行"
        )


class TestPreviousInstance:
    """聚合日志也要能读**上一轮**（崩溃前那一轮）。

    单 Pod 日志面板早就有这个开关（`previous=true`），但聚合这条路径没有：
    `AggregatedLogsView` 上没有开关、路由不接受 `previous`、用例不传下去。
    于是一个 Deployment 整体 CrashLoopBackOff 时，读者在聚合页看不到
    **崩溃前**那一轮 —— 而那正是根因所在。
    """

    async def test_the_previous_flag_reaches_each_pods_log_read(self):
        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1"), _pod("web-2")],
            logs={"web-1": [_entry("crashed line")], "web-2": [_entry("crashed 2")]},
        )
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", previous=True)
        assert repo.previous_calls == [True, True], (
            "聚合页读的是每个 Pod 的上一轮 —— 开关必须传到每一次读"
        )
        assert out.total == 2
        assert [] == getattr(out, "no_previous_instance_pods", [])

    async def test_a_never_restarted_pod_is_not_reported_as_unreadable(self):
        """有的 Pod 从未重启过 —— 那不是「读不到」，要单独一档。"""
        from app.domain.services.no_previous_instance import NoPreviousInstanceError

        repo = FakeRepo(
            workloads=[_workload()],
            pods=[_pod("web-1"), _pod("web-2")],
            logs={"web-1": [_entry("crashed line")]},
        )

        async def _read(ref, container, tail_lines, since, previous=False, until=None):
            if ref.name == "web-2":
                raise NoPreviousInstanceError(ref.name)
            return [_entry("crashed line")]

        repo.read_logs = _read
        out = await _uc(repo).read_workload_logs(
            None, "default", "Deployment", "web", previous=True)
        assert out.no_previous_instance_pods == ["web-2"]
        assert out.unreadable_pods == []
        assert out.total == 1
