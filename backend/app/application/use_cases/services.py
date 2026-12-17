"""Service use cases — cached reads with the verdict attached.

判定在**后端**算（`domain/services/service_verdict.py`），随每个 Service
返回。前端读字段，不再自己判一遍 —— 与 `pod_verdict.py` / `node_verdict.py`
同一个理由：判定必须只有一份。

## 为什么 Service 有分面而 Node 没有

Service 页要回答的第一句话是「有没有不通的」—— 那就是一个筛选（`?status=`
或 `?issue=`）加一组计数。Node 页没有这个问题（节点少，一屏就看完了）。
"""
from __future__ import annotations

from app.application.dto.services import ServiceListOut, ServiceOut
from app.application.ports.outbound import K8sRepositoryPort
from app.domain.entities.resources import Service
from app.domain.services.service_verdict import service_verdict
from app.infrastructure.cache.ttl_cache import ScopedCaches
from app.infrastructure.config.settings import get_settings

_caches: ScopedCaches[list[ServiceOut]] = ScopedCaches(max_slots=64)

# 排序键。与前端列头同名同义。
SORT_KEYS = ("name", "namespace", "type", "endpoints", "age")
DEFAULT_SORT = "name"
DEFAULT_DIR = "asc"

# 判定桶。`all` = 不筛。
ISSUE_BUCKETS = ("all", "error", "warning", "ok")


def _cache_key(scope: str, cluster: str | None, namespace: str | None) -> str:
    # `<scope>|…` 前缀是 `invalidate_scope` 匹配的东西。
    return f"{scope}|{cluster or ''}|{namespace or ''}"


def _cache_for(key: str):
    # 复用 nodes 的 TTL 设置：两者都是「读集群的静态资源列表」，同一个
    # 新鲜度预期。不新造一个配置项。
    return _caches.get(key, float(get_settings().cache_ttl_nodes))


def _str_cmp(a: str, b: str) -> int:
    ca, cb = a.casefold(), b.casefold()
    return (ca > cb) - (ca < cb)


def _to_out(svc: Service) -> ServiceOut:
    """实体 → DTO，并把判定挂上。

    判定吃实体（`domain.entities.resources.Service`），DTO 是传输形状 ——
    所以这里先算再放回去，与 `use_cases/nodes.py::_with_verdict` 同一个形状。
    """
    out = ServiceOut.model_validate(svc)
    out.age_seconds = svc.age_seconds
    v = service_verdict(svc)
    out.verdict_tone = v.tone.value
    out.verdict_issue = v.issue.value if v.issue is not None else None
    out.verdict_unknown_dimensions = list(v.unknown_dimensions)
    return out


def _bucket(svc: ServiceOut) -> str:
    """这个 Service 落在哪个桶里（error / warning / ok）。"""
    tone = svc.verdict_tone
    if tone == "error":
        return "error"
    if tone == "warning":
        return "warning"
    return "ok"


def _matches(status: str, svc: ServiceOut) -> bool:
    """按判定桶或具体 issue 筛。`all` 不筛。"""
    if status == "all":
        return True
    if status in ("error", "warning", "ok"):
        return _bucket(svc) == status
    # 具体一条 issue（`no_endpoints` 等）：只留那一条。未知的值不匹配任何行
    # —— 一个拼错的筛选值不该悄悄变成「全部」。
    return svc.verdict_issue == status


def _search_hit(svc: ServiceOut, q: str) -> bool:
    """搜索命中：名字 / 命名空间 / selector 的键值 / cluster IP。

    selector 也搜 —— 「哪个 Service 选了我的 Pod」是反向排查的入口。
    """
    if q in svc.name.lower() or q in svc.namespace.lower():
        return True
    if svc.cluster_ip and q in svc.cluster_ip.lower():
        return True
    return any(q in k.lower() or q in v.lower() for k, v in svc.selector.items())


def _sort_key(svc: ServiceOut, key: str):
    """排序键。

    `endpoints` 把**读不到**（None）排最后：未知不是「最少」。用
    `(是 None, 数)` 的元组就能表达，不需要特判方向。
    """
    if key == "endpoints":
        return (svc.endpoint_count is None, svc.endpoint_count or 0)
    if key == "age":
        return (svc.age_seconds is None, svc.age_seconds or 0)
    if key == "type":
        return svc.type
    if key == "namespace":
        return (svc.namespace.casefold(), svc.name.casefold())
    return svc.name.casefold()


class ServiceUseCases:
    def __init__(self, scope: str, repo: K8sRepositoryPort) -> None:
        self._scope = scope
        self._repo = repo

    async def list_services(
        self, cluster: str | None, namespace: str | None,
        status: str | None = None, search: str | None = None,
        sort: str = DEFAULT_SORT, dir: str = DEFAULT_DIR,
    ) -> ServiceListOut:
        cache = _cache_for(_cache_key(self._scope, cluster, namespace))

        async def _load() -> list[Service]:
            return await self._repo.list_services(cluster, namespace)

        services = await cache.get_or_load(_load)
        items = [_to_out(s) for s in services]

        if search:
            q = search.lower()
            items = [s for s in items if _search_hit(s, q)]

        # 分面：每个数字都是在**这个状态筛选之前**的那批上算的 —— 也就是
        # 「换个状态会看到几行」。与 Pod 页同一个口径。
        counts = {"all": len(items)}
        for b in ("error", "warning", "ok"):
            counts[b] = sum(1 for s in items if _bucket(s) == b)

        status_key = status or "all"
        filtered = [s for s in items if _matches(status_key, s)]

        key = sort if sort in SORT_KEYS else DEFAULT_SORT
        filtered.sort(key=lambda s: _sort_key(s, key), reverse=(dir == "desc"))

        return ServiceListOut(
            total=len(filtered),
            items=filtered,
            facets=counts,
            scope_total=len(services),
        )
