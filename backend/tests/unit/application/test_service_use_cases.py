"""Service 用例：筛选、分面、排序、搜索。

重点不在「能不能返回一个列表」，而在几个容易错的语义：

* **读不到不是 0** —— `endpoint_count = None` 的行不能被当成「后面没有 Pod」；
* **分面的数字是「点了会看到几行」** —— 与 Pod 页同一个口径；
* **一个拼错的筛选值不能悄悄变成「全部」**；
* **无 selector 的 Service 不该被计进「坏了」**。
"""
from __future__ import annotations

import pytest

from app.application.use_cases.services import ServiceUseCases
from app.domain.entities.resources import Service, ServicePort


def _svc(name: str, **overrides) -> Service:
    base = dict(
        name=name,
        namespace="default",
        type="ClusterIP",
        cluster_ip="10.96.0.10",
        external_ips=(),
        ports=(ServicePort(name="http", port=80, target_port="8080",
                           protocol="TCP", node_port=None),),
        selector={"app": name},
        age_seconds=600,
        labels={},
        endpoint_count=3,
        not_ready_endpoint_count=0,
    )
    base.update(overrides)
    return Service(**base)


class FakeServiceRepo:
    def __init__(self, services: list[Service]) -> None:
        self.services = services

    async def list_services(self, cluster, namespace):
        items = self.services
        if namespace and namespace != "_all":
            items = [s for s in items if s.namespace == namespace]
        return items

    # 其它 port 方法用不到，但 Protocol 上的东西不该让 fake 看起来半残 ——
    # 这些用例只调 list_services。
    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def list_pods(self, *a, **kw): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_events(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def read_logs(self, *a, **kw): return []
    def stream_logs(self, *a, **kw): return iter([])


@pytest.fixture
def uc() -> ServiceUseCases:
    repo = FakeServiceRepo([
        _svc("healthy-a"),                                    # 3 个就绪地址
        _svc("healthy-b", endpoint_count=5),
        _svc("broken", endpoint_count=0, not_ready_endpoint_count=2),   # no_endpoints
        _svc("lonely", endpoint_count=1),                      # single_endpoint
        _svc("unreadable", endpoint_count=None),               # endpoints_unreadable
    ])
    return ServiceUseCases("scope-test", repo)


# ── 判定随行返回 ────────────────────────────────────────────────────────


async def test_the_verdict_is_computed_by_the_backend(uc):
    """判定是后端算的 —— 前端读字段，不自己判一遍。"""
    out = await uc.list_services(None, None)
    by_name = {s.name: s for s in out.items}
    assert by_name["healthy-a"].verdict_tone == "success"
    assert by_name["broken"].verdict_tone == "error"
    assert by_name["broken"].verdict_issue == "no_endpoints"
    assert by_name["lonely"].verdict_tone == "success"
    assert by_name["lonely"].verdict_issue == "single_endpoint"
    assert by_name["unreadable"].verdict_issue == "endpoints_unreadable"
    assert "endpoints" in by_name["unreadable"].verdict_unknown_dimensions


async def test_an_unreadable_count_stays_null_in_the_dto(uc):
    """**读不到不是 0。** 这是这一层最重要的一条。"""
    out = await uc.list_services(None, None)
    by_name = {s.name: s for s in out.items}
    assert by_name["unreadable"].endpoint_count is None
    assert by_name["broken"].endpoint_count == 0


# ── 分面 ────────────────────────────────────────────────────────────────


async def test_facets_count_what_you_would_see_after_clicking(uc):
    out = await uc.list_services(None, None)
    # 5 个：3 个 ok（含单地址 advisory）、1 个 error、1 个 warning（读不到）
    assert out.facets["all"] == 5
    assert out.facets["error"] == 1
    assert out.facets["warning"] == 1
    assert out.facets["ok"] == 3


async def test_filters_by_bucket(uc):
    out = await uc.list_services(None, None, status="error")
    assert [s.name for s in out.items] == ["broken"]
    assert out.total == 1
    # 范围内总数不受筛选影响 —— 副标题「筛后 N / 共 M」要这两个数并排。
    assert out.scope_total == 5


async def test_filters_by_a_specific_issue(uc):
    out = await uc.list_services(None, None, status="no_endpoints")
    assert [s.name for s in out.items] == ["broken"]


async def test_a_typo_in_the_filter_does_not_become_all(uc):
    """一个拼错的筛选值不该悄悄变成「全部」—— 那会让读者以为筛选没生效。"""
    out = await uc.list_services(None, None, status="no_endpoint")
    assert out.items == []
    assert out.total == 0


# ── 排序 ────────────────────────────────────────────────────────────────


async def test_sorts_by_name_descending(uc):
    out = await uc.list_services(None, None, sort="name", dir="desc")
    names = [s.name for s in out.items]
    assert names == sorted(names, reverse=True)


async def test_sorts_by_endpoints_and_puts_unreadable_last(uc):
    """读不到（None）排最后 —— 未知的不该占「最少」的位置。"""
    out = await uc.list_services(None, None, sort="endpoints", dir="asc")
    names = [s.name for s in out.items]
    assert names[-1] == "unreadable", f"None 应该排最后，得到：{names}"
    assert names[0] == "broken"  # 0 是最少


async def test_an_unknown_sort_key_falls_back_to_name(uc):
    out = await uc.list_services(None, None, sort="nonsense")
    assert [s.name for s in out.items] == sorted(
        [s.name for s in out.items], key=str.casefold,
    )


# ── 搜索 ────────────────────────────────────────────────────────────────


async def test_search_matches_the_name(uc):
    out = await uc.list_services(None, None, search="broken")
    assert [s.name for s in out.items] == ["broken"]


async def test_search_matches_the_selector_values(uc):
    """搜 selector 是反向排查的入口：「哪个 Service 选了我的 Pod」。"""
    out = await uc.list_services(None, None, search="healthy-b")
    assert [s.name for s in out.items] == ["healthy-b"]


async def test_search_matches_the_cluster_ip(uc):
    out = await uc.list_services(None, None, search="10.96.0.10")
    assert len(out.items) == 5  # 所有 fixture 都用同一个 IP


# ── 无 selector 的 Service 不被计进「坏了」 ─────────────────────────────


async def test_a_selectorless_service_is_not_counted_as_broken():
    repo = FakeServiceRepo([
        _svc("ext", type="ExternalName", selector={}, endpoint_count=None, ports=()),
    ])
    uc = ServiceUseCases("s", repo)
    out = await uc.list_services(None, None)
    assert out.items[0].verdict_tone == "success"
    assert out.facets["error"] == 0
