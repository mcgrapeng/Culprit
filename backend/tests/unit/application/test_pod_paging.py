"""服务端分页 / 排序 / 分面（use_case 层）。

以前这一页拉全集群、筛选排序切片全在前端（代码自称「分页器是假的」）。
现在 `list_pods` 收下 attention / sort / dir / limit / offset 并返回
分面计数 —— 这些测试钉住每一项的语义，尤其是**边界**（不给 limit 是全量、
offset 越界是空页而不是报错、分面在另一个分面的约束下算）。
"""
from __future__ import annotations

from app.application.use_cases.pods import PodUseCases
from app.domain.entities.resources import Container, Pod


def container(
    name: str = "app", *, ready: bool = True, state: str = "running",
    reason: str | None = None, restart_count: int = 0,
) -> Container:
    return Container(
        name=name, image="img:1", ready=ready, state=state,
        restart_count=restart_count, reason=reason,
    )


def pod(
    name: str, *, ns: str = "default", phase: str = "Running",
    node: str | None = "n1", age_seconds: int | None = 3600,
    containers: list[Container] | None = None,
) -> Pod:
    return Pod(
        name=name, namespace=ns, phase=phase, node=node, pod_ip="1.1.1.1",
        age_seconds=age_seconds, created_at=None,
        containers=containers if containers is not None else [container()],
    )


class Repo:
    """只实现 list_pods / get_pod —— 其它方法用不到。"""

    def __init__(self, pods: list[Pod]):
        self.pods = pods
        self.calls = 0

    async def list_pods(self, cluster, namespace, selector, search, status):
        self.calls += 1
        items = self.pods
        if namespace and namespace != "_all":
            items = [p for p in items if p.namespace == namespace]
        if search:
            q = search.lower()
            items = [p for p in items if q in p.name.lower()]
        return items

    async def get_pod(self, ref):
        for p in self.pods:
            if p.name == ref.name and p.namespace == ref.namespace:
                return p
        raise KeyError(ref.name)


# 5 个 Pod：1 个坏了、1 个要人看一眼、3 个健康；重启数与年龄各异。
PODS = [
    pod("alpha", containers=[container(state="waiting", reason="CrashLoopBackOff")]),
    pod("bravo", ns="kube-system", node="n2", age_seconds=60),
    pod("charlie", containers=[container(ready=True, restart_count=50)]),
    pod("delta", age_seconds=7200),
    pod("echo", ns="other", node=None, age_seconds=None),
]


def uc() -> PodUseCases:
    # 缓存是模块级的、键是 `scope|cluster|ns|search|label` —— 与
    # test_resource_use_cases.py 共用 scope "s" 会串（两边都是空搜索词，
    # 同一格缓存）。独立的 scope 让这组用例自洽。
    return PodUseCases("paging", Repo(PODS))


# ── 分页 ──────────────────────────────────────────────────────────────────

async def test_limit_takes_only_one_page():
    r = await uc().list_pods(None, None, "all", None, None, limit=2)
    assert len(r.items) == 2
    # total 是筛选后、分页前的条数 —— 翻页器用它算总页数。
    assert r.total == 5


async def test_offset_and_limit_page_through():
    u = uc()
    p1 = await u.list_pods(None, None, "all", None, None, limit=2, offset=0)
    p2 = await u.list_pods(None, None, "all", None, None, limit=2, offset=2)
    p3 = await u.list_pods(None, None, "all", None, None, limit=2, offset=4)
    names = [i.name for i in p1.items + p2.items + p3.items]
    # 三页不重不漏。
    assert len(names) == 5
    assert len(set(names)) == 5


async def test_offset_past_the_end_is_an_empty_page_not_an_error():
    r = await uc().list_pods(None, None, "all", None, None, limit=2, offset=99)
    assert r.items == []
    assert r.total == 5


async def test_no_limit_returns_everything():
    """旧的调用方式（不给 limit）照旧是全量 —— 向后兼容。"""
    r = await uc().list_pods(None, None, "all", None, None)
    assert len(r.items) == 5


# ── 排序 ──────────────────────────────────────────────────────────────────

async def test_default_sort_is_name_ascending():
    r = await uc().list_pods(None, None, "all", None, None)
    assert [i.name for i in r.items] == ["alpha", "bravo", "charlie", "delta", "echo"]


async def test_restarts_descending_puts_the_worst_first():
    """值班的人第一件事：按重启倒序，罪魁在前。"""
    r = await uc().list_pods(None, None, "all", None, None, sort="restarts", dir="desc")
    assert r.items[0].name == "charlie"  # 50 次
    assert r.items[0].restart_count == 50


async def test_phase_sort_orders_by_verdict_not_phase():
    """按 phase 排，273 个 Running 挤在一起，唯一坏掉的那个排在它们中间。
    排序跟着判定走：坏的在前。"""
    r = await uc().list_pods(None, None, "all", None, None, sort="phase", dir="asc")
    assert r.items[0].name == "alpha"  # 判定 error，尽管 phase 也是 Running


async def test_age_sort_puts_unknown_age_last():
    r = await uc().list_pods(None, None, "all", None, None, sort="age", dir="asc")
    # echo 没有年龄（age_seconds=None）—— 未知的年龄不是「最老」，排最后。
    assert r.items[-1].name == "echo"


async def test_unknown_sort_key_falls_back_to_name():
    r = await uc().list_pods(None, None, "all", None, None, sort="nonsense")
    assert [i.name for i in r.items] == ["alpha", "bravo", "charlie", "delta", "echo"]


async def test_containers_sort_counts_ready_containers():
    r = await uc().list_pods(None, None, "all", None, None, sort="containers", dir="asc")
    assert r.items[0].name == "alpha"  # 0 个就绪


# ── 筛选 ──────────────────────────────────────────────────────────────────

async def test_status_error_keeps_only_the_broken_one():
    r = await uc().list_pods(None, None, "error", None, None)
    assert [i.name for i in r.items] == ["alpha"]


async def test_attention_keeps_everything_that_needs_a_look():
    r = await uc().list_pods(None, None, "all", None, None, attention=True)
    names = sorted(i.name for i in r.items)
    assert names == ["alpha", "charlie"]


async def test_status_and_attention_intersect():
    """两个分面同时开是交集，不是并集。"""
    r = await uc().list_pods(None, None, "warning", None, None, attention=True)
    assert [i.name for i in r.items] == ["charlie"]


async def test_filter_narrows_total_not_just_the_window():
    """total 是**筛选后**的条数：翻页器算总页数用它。"""
    r = await uc().list_pods(None, None, "error", None, None, limit=1)
    assert r.total == 1


async def test_scope_total_is_the_range_not_the_filtered_set():
    """副标题「筛后 N / 共 M」：M 是范围内总数，不受 status / attention 约束。"""
    r = await uc().list_pods(None, None, "error", None, None, attention=True)
    assert r.total == 1
    assert r.scope_total == 5


# ── 分面计数 ──────────────────────────────────────────────────────────────

async def test_facets_count_within_the_other_facet():
    """「点了会看到几行」是这些数字唯一的含义 —— 所以状态桶跟着 attention 收窄。"""
    r = await uc().list_pods(None, None, "all", None, None, attention=True)
    # attention 开着：all = 2（alpha + charlie），不是 5。
    assert r.facets.status["all"] == 2
    assert r.facets.status["error"] == 1
    assert r.facets.status["warning"] == 1
    assert r.facets.status["ok"] == 0


async def test_attention_facet_counts_within_status():
    r = await uc().list_pods(None, None, "error", None, None)
    # status=error 约束下，要人看一眼的是 alpha 一个。
    assert r.facets.attention == 1


async def test_phase_filter_gets_its_own_facet_bucket():
    """/?status=Failed 旧深链在菜单里也要有它那一档的计数。"""
    r = await uc().list_pods(None, None, "Failed", None, None)
    assert "Failed" in r.facets.status


# ── 判定随每个 Pod 返回 ───────────────────────────────────────────────────

async def test_every_item_carries_the_verdict():
    r = await uc().list_pods(None, None, "all", None, None)
    by_name = {i.name: i for i in r.items}
    assert by_name["alpha"].verdict == "error"
    assert by_name["alpha"].verdict_kind == "container"
    assert by_name["charlie"].verdict == "warning"
    assert by_name["charlie"].verdict_kind == "restarts"
    # 健康的不出声：None 是「没话可说」，不是读不到。
    assert by_name["delta"].verdict is None
    assert by_name["delta"].verdict_kind is None


async def test_get_pod_carries_the_verdict_too():
    """详情页的病历条读的是同一个字段 —— 列表与详情必须同源。"""
    from app.domain.value_objects.primitives import ResourceRef
    r = await uc().get_pod(ResourceRef(cluster="", namespace="default", kind="Pod", name="alpha"))
    assert r.verdict == "error"


# ── 缓存 ──────────────────────────────────────────────────────────────────

async def test_paging_does_not_multiply_cache_slots():
    """筛选 / 排序 / 翻页是同一份数据的读法，不是它的身份 —— 不该各打一次
    apiserver。"""
    repo = Repo(PODS)
    # 缓存是模块级的（跨用例共享），所以这个用例用**自己的 scope** ——
    # 否则前面的用例早就把这一格填满了，repo.calls 恒为 0。
    u = PodUseCases("paging-cache-scope", repo)
    await u.list_pods(None, None, "all", None, None)
    await u.list_pods(None, None, "error", None, None)
    await u.list_pods(None, None, "all", None, None, sort="restarts", dir="desc")
    await u.list_pods(None, None, "all", None, None, limit=2, offset=2)
    assert repo.calls == 1
