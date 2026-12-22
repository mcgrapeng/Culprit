"""Workload use cases — cached reads with the verdict attached.

判定在后端算（`domain/services/workload_verdict.py`），随每个工作负载返回。
前端读字段，不再自己判一遍 —— 与 pod / node / service 判定同一个理由。

## 为什么四个 kind 共用一个 use case

它们在「能不能用」上是同一个形状（期望副本 vs 就绪副本），差字段名已经被
mapper 吃掉了。四个 use case 会把同一段筛选/排序/分面代码抄四遍，然后四份
会漂 —— 那正是这个仓库一直在防的事。

`kind` 是**筛选的一部分**（`?kind=Deployment`），不是路由的一部分：
`/api/v1/workloads` 一个端点覆盖四个资源，与 Service 一个端点覆盖所有
Service 是同一种形态。路由分四个的话，「我的 Deployment 怎么了」和「我的
StatefulSet 怎么了」要维护两条一模一样的链路。
"""
from __future__ import annotations

from app.application.dto.workloads import WorkloadListOut, WorkloadOut
from app.application.ports.outbound import K8sRepositoryPort
from app.domain.entities.resources import Workload
from app.domain.services.workload_verdict import workload_verdict
from app.domain.value_objects.enums import WORKLOAD_KINDS
from app.infrastructure.cache.ttl_cache import ScopedCaches
from app.infrastructure.config.settings import get_settings

_caches: ScopedCaches[list[Workload]] = ScopedCaches(max_slots=64)

# 排序键。与前端列头同名同义。
SORT_KEYS = ("name", "namespace", "kind", "ready", "age")
DEFAULT_SORT = "name"
DEFAULT_DIR = "asc"

# 判定桶。`all` = 不筛。
ISSUE_BUCKETS = ("all", "error", "warning", "ok")

# 支持的 kind。清单在 domain 里（`WORKLOAD_KINDS`），这里只留一个本名 ——
# callers 与测试 import 的是 `KINDS`。
KINDS = WORKLOAD_KINDS


def _cache_key(scope: str, kind: str, cluster: str | None, namespace: str | None) -> str:
    # `<scope>|…` 前缀是 `invalidate_scope` 匹配的东西。`kind` 是缓存键的
    # 一部分：四个 kind 是四份不同的数据，不是同一份数据的四个读法。
    return f"{scope}|{kind}|{cluster or ''}|{namespace or ''}"


def _cache_for(key: str):
    # 复用 nodes 的 TTL：都是「读集群的静态资源列表」，同一个新鲜度预期。
    return _caches.get(key, float(get_settings().cache_ttl_nodes))


def _to_out(w: Workload) -> WorkloadOut:
    """实体 → DTO，并把判定挂上。

    判定吃实体，DTO 是传输形状 —— 先算再放回去，与 `use_cases/services.py`
    的 `_to_out` 同一个形状。
    """
    out = WorkloadOut.model_validate(w)
    out.age_seconds = w.age_seconds
    v = workload_verdict(w)
    out.verdict_tone = v.tone.value
    out.verdict_issue = v.issue.value if v.issue is not None else None
    out.verdict_unknown_dimensions = list(v.unknown_dimensions)
    return out


def _bucket(item: WorkloadOut) -> str:
    """这个工作负载落在哪个桶里（error / warning / ok）。"""
    tone = item.verdict_tone
    if tone == "error":
        return "error"
    if tone == "warning":
        return "warning"
    return "ok"


def _matches(status: str, item: WorkloadOut) -> bool:
    """按判定桶或具体 issue 筛。`all` 不筛。"""
    if status == "all":
        return True
    if status in ("error", "warning", "ok"):
        return _bucket(item) == status
    # 具体一条 issue（`none_ready` 等）：只留那一条。未知的值不匹配任何行
    # —— 一个拼错的筛选值不该悄悄变成「全部」。
    return item.verdict_issue == status


def _search_hit(item: WorkloadOut, q: str) -> bool:
    """搜索命中：名字 / 命名空间 / 镜像名。

    镜像也搜 —— 「是哪个 Deployment 还用着那个有洞的镜像」是反向排查的入口。
    """
    if q in item.name.lower() or q in item.namespace.lower():
        return True
    return any(q in img.lower() for img in item.images)


def _sort_key(item: WorkloadOut, key: str):
    """排序键。

    `ready` 把**读不到**（None）排最后：未知不是「最少」。用
    `(是 None, 数)` 的元组就能表达，不需要特判方向。
    """
    if key == "ready":
        return (item.ready_replicas is None, item.ready_replicas or 0)
    if key == "age":
        return (item.age_seconds is None, item.age_seconds or 0)
    if key == "kind":
        return item.kind
    if key == "namespace":
        return (item.namespace.casefold(), item.name.casefold())
    return item.name.casefold()


class WorkloadUseCases:
    def __init__(self, scope: str, repo: K8sRepositoryPort) -> None:
        self._scope = scope
        self._repo = repo

    async def list_workloads(
        self, cluster: str | None, namespace: str | None,
        kind: str = "Deployment",
        status: str | None = None, search: str | None = None,
        sort: str = DEFAULT_SORT, dir: str = DEFAULT_DIR,
    ) -> WorkloadListOut:
        # 未知的 kind 直接回空，**不**抛异常 —— 一个拼错的查询参数不该让整页
        # 500。分面会同时回 0，读者看到的是「这一类没有东西」而不是错误页。
        # 调用方（路由）已经用 Enum 限制了合法值；这里是第二道。
        if kind not in KINDS:
            return WorkloadListOut(total=0, items=[], facets={"all": 0}, scope_total=0)

        cache = _cache_for(_cache_key(self._scope, kind, cluster, namespace))

        async def _load() -> list[Workload]:
            return await self._repo.list_workloads(cluster, namespace, kind)

        workloads = await cache.get_or_load(_load)
        items = [_to_out(w) for w in workloads]

        if search:
            q = search.lower()
            items = [i for i in items if _search_hit(i, q)]

        # 分面：每个数字都是在**这个状态筛选之前**的那批上算的 —— 也就是
        # 「换个状态会看到几行」。与 Service / Pod 页同一个口径。
        counts = {"all": len(items)}
        for b in ("error", "warning", "ok"):
            counts[b] = sum(1 for i in items if _bucket(i) == b)

        status_key = status or "all"
        filtered = [i for i in items if _matches(status_key, i)]

        key = sort if sort in SORT_KEYS else DEFAULT_SORT
        filtered.sort(key=lambda i: _sort_key(i, key), reverse=(dir == "desc"))

        return WorkloadListOut(
            total=len(filtered),
            items=filtered,
            facets=counts,
            scope_total=len(workloads),
        )
