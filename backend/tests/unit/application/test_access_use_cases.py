"""Ingress / PVC / HPA 用例：判定挂上、分面、筛选、排序。

重点不在「能不能返回列表」，而在那几条语义：
分面的数字是「点了会看到几行」、拼错的筛选值不变成「全部」、以及
`None` 不当 0。
"""
from __future__ import annotations

import pytest

from app.application.use_cases.access import AccessUseCases
from app.domain.entities.resources import (
    HorizontalPodAutoscaler,
    Ingress,
    PersistentVolumeClaim,
)


def _ing(name: str, **kw) -> Ingress:
    base = dict(
        name=name, namespace="default", class_name="nginx",
        load_balancer_ips=("1.2.3.4",), hosts=(f"{name}.example.com",),
        tls_count=1, backend_services=("web",),
        load_balancer_readable=True, age_seconds=600,
    )
    base.update(kw)
    return Ingress(**base)


def _pvc(name: str, **kw) -> PersistentVolumeClaim:
    base = dict(
        name=name, namespace="default", phase="Bound",
        capacity="10Gi", access_modes=("ReadWriteOnce",),
        storage_class_name="standard", volume_name=f"pv-{name}",
        age_seconds=600,
    )
    base.update(kw)
    return PersistentVolumeClaim(**base)


def _hpa(name: str, **kw) -> HorizontalPodAutoscaler:
    base = dict(
        name=name, namespace="default",
        target_kind="Deployment", target_name=name,
        min_replicas=1, max_replicas=10,
        current_replicas=3, desired_replicas=3,
        metrics_unavailable=False, age_seconds=600,
    )
    base.update(kw)
    return HorizontalPodAutoscaler(**base)


class FakeAccessRepo:
    def __init__(self, *, ings=(), pvcs=(), hpas=()) -> None:
        self.ings = list(ings)
        self.pvcs_ = list(pvcs)
        self.hpas = list(hpas)

    def _scope(self, rows, namespace):
        if namespace and namespace != "_all":
            return [r for r in rows if r.namespace == namespace]
        return rows

    async def list_ingresses(self, cluster, namespace):
        return self._scope(self.ings, namespace)

    async def list_pvcs(self, cluster, namespace):
        return self._scope(self.pvcs_, namespace)

    async def list_hpas(self, cluster, namespace):
        return self._scope(self.hpas, namespace)

    # 其它 port 方法用不到，但 Protocol 上的东西不该让 fake 看起来半残。
    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def list_pods(self, *a, **kw): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_events(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def list_workloads(self, cluster, namespace, kind): return []
    async def read_logs(self, *a, **kw): return []
    def stream_logs(self, *a, **kw): return iter([])


@pytest.fixture
def uc():
    return AccessUseCases("scope-access-test", FakeAccessRepo(
        ings=[
            _ing("ok"),
            _ing("no-lb", load_balancer_ips=()),
            _ing("no-class", class_name=None),
        ],
        pvcs=[
            _pvc("bound"),
            _pvc("pending", phase="Pending"),
            _pvc("lost", phase="Lost"),
        ],
        hpas=[
            _hpa("ok"),
            _hpa("no-metrics", metrics_unavailable=True),
            _hpa("maxed", current_replicas=10, max_replicas=10),
        ],
    ))


# ── Ingress ────────────────────────────────────────────────────────────


async def test_ingress_verdict_is_attached(uc):
    out = await uc.list_ingresses(None, None)
    by = {i.name: i for i in out.items}
    assert by["ok"].verdict_tone == "success"
    assert by["no-lb"].verdict_tone == "error"
    assert by["no-lb"].verdict_issue == "no_load_balancer"
    assert by["no-class"].verdict_issue == "no_class"


async def test_ingress_issue_filter_does_not_collide_across_namespaces():
    """两个命名空间各有一个同名 Ingress —— `issues` 按 name 建字典，后者覆盖前者。

    `prod/web` 没有入口地址（error），`staging/web` 有（success）：
    `?status=no_load_balancer` 一条都筛不到，因为字典里 `web` 的 issue 被
    后写的那条覆盖成了 None。
    """
    ings = [
        _ing("web", namespace="prod", load_balancer_ips=(), load_balancer_readable=True),
        _ing("web", namespace="staging", load_balancer_ips=("1.2.3.4",)),
    ]
    repo = FakeAccessRepo(ings=ings)
    u = AccessUseCases("dev", repo)
    out = await u.list_ingresses(None, None, status="no_load_balancer")
    names = [(i.namespace, i.name) for i in out.items]
    assert names == [("prod", "web")], f"prod/web 没有入口地址，应能按 no_load_balancer 筛到，实际 {names}"


async def test_ingress_facets_are_what_a_click_shows(uc):
    out = await uc.list_ingresses(None, None)
    assert out.facets == {"all": 3, "error": 1, "warning": 1, "ok": 1}


async def test_ingress_status_filter(uc):
    out = await uc.list_ingresses(None, None, status="error")
    assert [i.name for i in out.items] == ["no-lb"]


async def test_ingress_search_matches_host_and_address(uc):
    out = await uc.list_ingresses(None, None, search="no-lb.example.com")
    assert [i.name for i in out.items] == ["no-lb"]
    out2 = await uc.list_ingresses(None, None, search="1.2.3.4")
    assert out2.total == 2


# ── PVC ────────────────────────────────────────────────────────────────


async def test_pvc_verdict_is_attached(uc):
    out = await uc.list_pvcs(None, None)
    by = {i.name: i for i in out.items}
    assert by["bound"].verdict_tone == "success"
    assert by["pending"].verdict_tone == "error"
    assert by["pending"].verdict_issue == "pending"
    assert by["lost"].verdict_issue == "lost"


async def test_pvc_facets(uc):
    out = await uc.list_pvcs(None, None)
    assert out.facets == {"all": 3, "error": 2, "warning": 0, "ok": 1}


async def test_pvc_search_matches_storage_class(uc):
    out = await uc.list_pvcs(None, None, search="standard")
    assert out.total == 3


# ── HPA ────────────────────────────────────────────────────────────────


async def test_hpa_verdict_is_attached(uc):
    out = await uc.list_hpas(None, None)
    by = {i.name: i for i in out.items}
    assert by["ok"].verdict_tone == "success"
    assert by["no-metrics"].verdict_tone == "error"
    assert by["no-metrics"].verdict_issue == "metrics_unavailable"
    assert by["maxed"].verdict_issue == "at_max_replicas"


async def test_hpa_unreadable_replicas_stays_null():
    uc = AccessUseCases("scope-hpa-null", FakeAccessRepo(
        hpas=[_hpa("unknown", current_replicas=None)],
    ))
    out = await uc.list_hpas(None, None)
    item = out.items[0]
    assert item.current_replicas is None
    assert item.verdict_issue == "replicas_unreadable"


async def test_an_unknown_status_matches_nothing(uc):
    out = await uc.list_hpas(None, None, status="bogus")
    assert out.items == []
    assert out.total == 0


async def test_namespace_filter_scopes_the_list():
    repo = FakeAccessRepo(ings=[
        _ing("a", namespace="prod"), _ing("b", namespace="staging"),
    ])
    uc = AccessUseCases("scope-access-ns2", repo)
    out = await uc.list_ingresses(None, "prod")
    assert [i.name for i in out.items] == ["a"]
    assert out.scope_total == 1


# ── 排序 ────────────────────────────────────────────────────────────────
#
# 三条链路的 SORT_KEYS 都是 name|namespace|age（与 ServicesView 同一套）。
# 这几条在审计里被点名缺失 —— 后端暴露了 sort=name|namespace|age，但
# 之前没有任何断言，界面上也没入口。

async def test_ingress_sorts_by_name_descending():
    repo = FakeAccessRepo(ings=[_ing("a"), _ing("b"), _ing("c")])
    uc = AccessUseCases("scope-sort-ing-1", repo)
    out = await uc.list_ingresses(None, None, sort="name", dir="desc")
    assert [i.name for i in out.items] == ["c", "b", "a"]


async def test_pvc_sorts_by_namespace():
    repo = FakeAccessRepo(pvcs=[
        _pvc("z", namespace="b"), _pvc("a", namespace="a"),
    ])
    uc = AccessUseCases("scope-sort-pvc-1", repo)
    out = await uc.list_pvcs(None, None, sort="namespace", dir="asc")
    assert [i.namespace for i in out.items] == ["a", "b"]


async def test_hpa_sorts_by_age_and_puts_unreadable_last():
    repo = FakeAccessRepo(hpas=[
        _hpa("young", age_seconds=10),
        _hpa("unknown", age_seconds=None),
        _hpa("old", age_seconds=1000),
    ])
    uc = AccessUseCases("scope-sort-hpa-1", repo)
    out = await uc.list_hpas(None, None, sort="age", dir="asc")
    assert [i.name for i in out.items] == ["young", "old", "unknown"]


async def test_an_unknown_sort_key_falls_back_to_name():
    repo = FakeAccessRepo(ings=[_ing("b"), _ing("a")])
    uc = AccessUseCases("scope-sort-ing-2", repo)
    out = await uc.list_ingresses(None, None, sort="nonsense")
    assert [i.name for i in out.items] == ["a", "b"]


async def test_sort_order_survives_a_status_filter():
    """筛选与排序不相互覆盖 —— 筛完再排，不是排完再筛。"""
    repo = FakeAccessRepo(ings=[
        _ing("c", load_balancer_ips=()),
        _ing("a", load_balancer_ips=()),
        _ing("ok-one"),
    ])
    uc = AccessUseCases("scope-sort-ing-3", repo)
    out = await uc.list_ingresses(None, None, status="error",
                                  sort="name", dir="desc")
    assert [i.name for i in out.items] == ["c", "a"]
