"""Workload 用例：筛选、分面、排序、搜索。

重点在几个容易错的语义：

* **读不到不是 0** —— `ready_replicas = None` 的行不能被当成「一个就绪的都
  没有」；
* **分面的数字是「点了会看到几行」** —— 与 Service / Pod 页同一个口径；
* **拼错的筛选值不能悄悄变成「全部」**；
* **未知的 kind 回空列表**，不是 500。
"""
from __future__ import annotations

import pytest

from app.application.use_cases.workloads import WorkloadUseCases
from app.domain.entities.resources import Workload


def _w(name: str, **overrides) -> Workload:
    base = dict(
        kind="Deployment",
        name=name,
        namespace="default",
        desired_replicas=3,
        ready_replicas=3,
        available_replicas=3,
        updated_replicas=3,
        images=("nginx:1.25",),
        age_seconds=600,
        labels={},
    )
    base.update(overrides)
    return Workload(**base)


class FakeWorkloadRepo:
    def __init__(self, workloads: list[Workload]) -> None:
        self.workloads = workloads

    async def list_workloads(self, cluster, namespace, kind):
        items = [w for w in self.workloads if w.kind == kind]
        if namespace and namespace != "_all":
            items = [w for w in items if w.namespace == namespace]
        return items

    # 其它 port 方法用不到，但 Protocol 上的东西不该让 fake 看起来半残。
    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def list_pods(self, *a, **kw): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_events(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def read_logs(self, *a, **kw): return []
    def stream_logs(self, *a, **kw): return iter([])


@pytest.fixture
def uc():
    return WorkloadUseCases("scope-test", FakeWorkloadRepo([
        _w("healthy"),
        _w("broken", ready_replicas=0),
        _w("half", ready_replicas=1),
        _w("unknown-replicas", ready_replicas=None),
    ]))


async def test_verdict_is_attached_by_the_backend(uc):
    """判定在后端算 —— 前端只读字段。"""
    out = await uc.list_workloads(None, None)
    by_name = {i.name: i for i in out.items}
    assert by_name["healthy"].verdict_tone == "success"
    assert by_name["broken"].verdict_tone == "error"
    assert by_name["broken"].verdict_issue == "none_ready"
    assert by_name["half"].verdict_tone == "warning"
    assert by_name["half"].verdict_issue == "partial_ready"


async def test_unreadable_replicas_is_not_a_failure(uc):
    """`None` 不能被当成 0。

    这是这个仓库唯一不能犯的错：「一个就绪的都没有」是关于集群的事实，
    「我们没读到」是关于这个资源的事实。
    """
    out = await uc.list_workloads(None, None)
    item = {i.name: i for i in out.items}["unknown-replicas"]
    assert item.ready_replicas is None
    assert item.verdict_issue == "replicas_unreadable"
    assert item.verdict_tone == "warning"


async def test_facets_count_what_a_click_would_show(uc):
    """分面的数字是「点了会看到几行」—— 与 Service / Pod 页同一个口径。"""
    out = await uc.list_workloads(None, None)
    assert out.facets == {"all": 4, "error": 1, "warning": 2, "ok": 1}


async def test_status_filter_narrows_to_one_bucket(uc):
    out = await uc.list_workloads(None, None, status="error")
    assert [i.name for i in out.items] == ["broken"]
    # total 是**筛选后**的，scope_total 是这个范围内的总数 —— 两者并排才是
    # 「筛后 N / 共 M」。
    assert out.total == 1
    assert out.scope_total == 4


async def test_a_specific_issue_filter_works(uc):
    out = await uc.list_workloads(None, None, status="partial_ready")
    assert [i.name for i in out.items] == ["half"]


async def test_an_unknown_status_matches_nothing(uc):
    """拼错的筛选值不该悄悄变成「全部」。"""
    out = await uc.list_workloads(None, None, status="bogus")
    assert out.items == []
    assert out.total == 0


async def test_search_matches_name_and_image(uc):
    out = await uc.list_workloads(None, None, search="hal")
    assert [i.name for i in out.items] == ["half"]
    out2 = await uc.list_workloads(None, None, search="nginx")
    assert out2.total == 4


async def test_sort_by_ready_puts_unreadable_last(uc):
    """`None` 不是「最少」—— 提问「哪个最差」时未知不该排在最前面。"""
    out = await uc.list_workloads(None, None, sort="ready", dir="asc")
    names = [i.name for i in out.items]
    assert names[-1] == "unknown-replicas"


async def test_kind_filters_to_that_resource_kind():
    repo = FakeWorkloadRepo([
        _w("dep", kind="Deployment"),
        _w("sts", kind="StatefulSet"),
        _w("ds", kind="DaemonSet"),
        _w("rs", kind="ReplicaSet"),
    ])
    uc = WorkloadUseCases("scope-kind-test", repo)
    for kind in ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet"):
        out = await uc.list_workloads(None, None, kind=kind)
        assert [i.kind for i in out.items] == [kind]


async def test_an_unknown_kind_returns_an_empty_list_not_a_500():
    """拼错的 kind 不该让整页 500。"""
    uc = WorkloadUseCases("scope-unknown-kind", FakeWorkloadRepo([_w("dep")]))
    out = await uc.list_workloads(None, None, kind="NotAKind")
    assert out.items == []
    assert out.total == 0
    assert out.facets == {"all": 0}


async def test_namespace_filter_scopes_the_list():
    repo = FakeWorkloadRepo([
        _w("a", namespace="prod"),
        _w("b", namespace="staging"),
    ])
    uc = WorkloadUseCases("scope-ns-test", repo)
    out = await uc.list_workloads(None, "prod")
    assert [i.name for i in out.items] == ["a"]
    assert out.scope_total == 1
