"""Ingress / PVC / HPA 的用例。

三条判定的形式不同，但**分面/筛选/搜索/排序是同一套** —— 那是「怎么把这
批行读出来」，不是判定本身。所以这三页共用一组辅助函数，判定各自一份
（`domain/services/access_verdict.py`）。
"""
from __future__ import annotations

from app.application.dto.access import (
    HPAOut,
    HPAListOut,
    IngressListOut,
    IngressOut,
    PVCListOut,
    PVCOut,
)
from app.application.ports.outbound import K8sRepositoryPort
from app.domain.services.access_verdict import (
    hpa_verdict,
    ingress_verdict,
    pvc_verdict,
)
from app.infrastructure.cache.ttl_cache import ScopedCaches
from app.infrastructure.config.settings import get_settings

_ingress_cache: ScopedCaches[list] = ScopedCaches(max_slots=32)
_pvc_cache: ScopedCaches[list] = ScopedCaches(max_slots=32)
_hpa_cache: ScopedCaches[list] = ScopedCaches(max_slots=32)

SORT_KEYS = ("name", "namespace", "age")
DEFAULT_SORT = "name"
DEFAULT_DIR = "asc"


def _cache_for(caches, scope: str, cluster: str | None, namespace: str | None):
    # `<scope>|…` 是 invalidate_scope 匹配的前缀。
    key = f"{scope}|{cluster or ''}|{namespace or ''}"
    # 复用 nodes 的 TTL：都是「读集群的静态资源列表」。
    return caches.get(key, float(get_settings().cache_ttl_nodes))


def _bucket(tone: str) -> str:
    if tone == "error":
        return "error"
    if tone == "warning":
        return "warning"
    return "ok"


def _matches(status: str, item, issue: str | None) -> bool:
    """按判定桶或具体 issue 筛。`all` 不筛。

    一个拼错的筛选值不匹配任何行 —— 它不该悄悄变成「全部」。
    """
    if status == "all":
        return True
    if status in ("error", "warning", "ok"):
        return _bucket(item.verdict_tone) == status
    return issue == status


def _facets(items: list) -> dict[str, int]:
    counts = {"all": len(items)}
    for b in ("error", "warning", "ok"):
        counts[b] = sum(1 for i in items if _bucket(i.verdict_tone) == b)
    return counts


def _sort(items: list, sort: str, dir: str) -> list:
    key = sort if sort in SORT_KEYS else DEFAULT_SORT
    if key == "age":
        items.sort(key=lambda i: (i.age_seconds is None, i.age_seconds or 0))
    elif key == "namespace":
        items.sort(key=lambda i: (i.namespace.casefold(), i.name.casefold()))
    else:
        items.sort(key=lambda i: i.name.casefold())
    if dir == "desc":
        items.reverse()
    return items


class AccessUseCases:
    """Ingress / PVC / HPA 三条读取。"""

    def __init__(self, scope: str, repo: K8sRepositoryPort) -> None:
        self._scope = scope
        self._repo = repo

    # ── Ingress ────────────────────────────────────────────────────

    async def list_ingresses(
        self, cluster: str | None, namespace: str | None,
        status: str | None = None, search: str | None = None,
        sort: str = DEFAULT_SORT, dir: str = DEFAULT_DIR,
    ) -> IngressListOut:
        cache = _cache_for(_ingress_cache, self._scope, cluster, namespace)

        async def _load():
            return await self._repo.list_ingresses(cluster, namespace)

        rows = await cache.get_or_load(_load)
        items: list[IngressOut] = []
        # 键是 (namespace, name) —— 两个命名空间各有一个同名 Ingress 时，
        # 按 name 建字典后写的那条会覆盖前者：prod/web 没有入口地址，
        # `?status=no_load_balancer` 却一条都筛不到。
        issues: dict[tuple[str, str], str | None] = {}
        for r in rows:
            out = IngressOut.model_validate(r)
            out.age_seconds = r.age_seconds
            v = ingress_verdict(r)
            out.verdict_tone = v.tone.value
            out.verdict_issue = v.issue.value if v.issue else None
            out.verdict_unknown_dimensions = list(v.unknown_dimensions)
            items.append(out)
            issues[(out.namespace, out.name)] = out.verdict_issue

        if search:
            q = search.lower()
            items = [
                i for i in items
                if q in i.name.lower() or q in i.namespace.lower()
                or any(q in h.lower() for h in i.hosts)
                or any(q in ip.lower() for ip in i.load_balancer_ips)
            ]
        facets = _facets(items)
        filtered = [
            i for i in items
            if _matches(status or "all", i, issues.get((i.namespace, i.name)))
        ]
        items_sorted = _sort(filtered, sort, dir)
        return IngressListOut(
            total=len(items_sorted), items=items_sorted,
            facets=facets, scope_total=len(rows),
        )

    # ── PVC ────────────────────────────────────────────────────────

    async def list_pvcs(
        self, cluster: str | None, namespace: str | None,
        status: str | None = None, search: str | None = None,
        sort: str = DEFAULT_SORT, dir: str = DEFAULT_DIR,
    ) -> PVCListOut:
        cache = _cache_for(_pvc_cache, self._scope, cluster, namespace)

        async def _load():
            return await self._repo.list_pvcs(cluster, namespace)

        rows = await cache.get_or_load(_load)
        items: list[PVCOut] = []
        for r in rows:
            out = PVCOut.model_validate(r)
            out.age_seconds = r.age_seconds
            v = pvc_verdict(r)
            out.verdict_tone = v.tone.value
            out.verdict_issue = v.issue.value if v.issue else None
            out.verdict_unknown_dimensions = list(v.unknown_dimensions)
            items.append(out)

        if search:
            q = search.lower()
            items = [
                i for i in items
                if q in i.name.lower() or q in i.namespace.lower()
                or (i.storage_class_name and q in i.storage_class_name.lower())
                or (i.volume_name and q in i.volume_name.lower())
            ]
        facets = _facets(items)
        filtered = [
            i for i in items if _matches(status or "all", i, i.verdict_issue)
        ]
        items_sorted = _sort(filtered, sort, dir)
        return PVCListOut(
            total=len(items_sorted), items=items_sorted,
            facets=facets, scope_total=len(rows),
        )

    # ── HPA ────────────────────────────────────────────────────────

    async def list_hpas(
        self, cluster: str | None, namespace: str | None,
        status: str | None = None, search: str | None = None,
        sort: str = DEFAULT_SORT, dir: str = DEFAULT_DIR,
    ) -> HPAListOut:
        cache = _cache_for(_hpa_cache, self._scope, cluster, namespace)

        async def _load():
            return await self._repo.list_hpas(cluster, namespace)

        rows = await cache.get_or_load(_load)
        items: list[HPAOut] = []
        for r in rows:
            out = HPAOut.model_validate(r)
            out.age_seconds = r.age_seconds
            v = hpa_verdict(r)
            out.verdict_tone = v.tone.value
            out.verdict_issue = v.issue.value if v.issue else None
            out.verdict_unknown_dimensions = list(v.unknown_dimensions)
            items.append(out)

        if search:
            q = search.lower()
            items = [
                i for i in items
                if q in i.name.lower() or q in i.namespace.lower()
                or q in i.target_name.lower()
            ]
        facets = _facets(items)
        filtered = [
            i for i in items if _matches(status or "all", i, i.verdict_issue)
        ]
        items_sorted = _sort(filtered, sort, dir)
        return HPAListOut(
            total=len(items_sorted), items=items_sorted,
            facets=facets, scope_total=len(rows),
        )
