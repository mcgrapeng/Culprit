"""Pod use cases — cached reads via TTLCache, with server-side paging.

Ponytail: cache is module-level (not per-instance) so requests share state.
Each (cluster, filter-combo) gets its own cache slot, bounded by FIFO eviction.

## 缓存的是原始 Pod 列表，不是分页结果

筛选、排序、分页都在缓存**之后**做：换筛选、换排序、翻页都命中同一份
快照，不会每个组合各打一次 apiserver。键里因此**没有** status / sort / page
—— 它们是这份数据的读法，不是它的身份。

## 为什么判定在这一层

服务端分页必须按判定筛选和排序，而判定原本只在前端。现在后端是唯一源
（`app/domain/services/pod_verdict.py`），每个 Pod 带着 `verdict` /
`verdict_kind` 回去，前端读字段。
"""
from __future__ import annotations

from functools import cmp_to_key
from typing import Callable

from app.application.dto import PodFacetsOut, PodListOut, PodOut
from app.application.ports.outbound import K8sRepositoryPort
from app.domain.entities.resources import Pod
from app.domain.services.pod_verdict import (
    pod_matches_filter,
    pod_needs_attention,
    pod_verdict_kind,
    pod_verdict_rank,
    pod_verdict_tone,
    ready_count,
)
from app.domain.value_objects.primitives import LabelSelector, ResourceRef
from app.infrastructure.cache.ttl_cache import ScopedCaches
from app.infrastructure.config.settings import get_settings

# Module-level shared cache. Bounded to MAX_SLOTS via FIFO eviction.
# One slot per (session, cluster, scope combo) — the scope combos are far fewer
# than before, since paging/sorting/filtering no longer multiply the key.
MAX_SLOTS = 32
_caches: ScopedCaches[list[Pod]] = ScopedCaches(max_slots=MAX_SLOTS)

# 排序键与 frontend/src/composables/usePodSorting.ts 的 PodSortKey 同名同义。
SORT_KEYS = ("name", "namespace", "phase", "containers", "restarts", "node", "age")
DEFAULT_SORT = "name"
DEFAULT_DIR = "asc"

# 单页上限。100 是前端最大的每页条数；给 1000 的余量而不是 100，是为了让
# 「导出当前筛选」这类未来的读法不必改契约 —— 但仍然有界，不接受无上限。
MAX_LIMIT = 1000


def _list_key(scope: str, cluster: str | None, namespace: str | None,
              search: str | None, label_selector: str | None) -> str:
    return f"{scope}|{cluster or ''}|{namespace or ''}|{search or ''}|{label_selector or ''}"


def _cache_for(key: str):
    return _caches.get(key, float(get_settings().cache_ttl_pods))


def _str_cmp(a: str, b: str) -> int:
    """近似前端的 `localeCompare`：大小写不敏感地比。

    K8s 的名字（RFC 1123）全是小写，所以这与逐码点比较在真实数据上等价；
    casefold 只是让「大小写混排」这种合成数据也不至于排出反直觉的顺序
    （逐码点会把 'B' 排在 'a' 前面）。
    """
    ca, cb = a.casefold(), b.casefold()
    return (ca > cb) - (ca < cb)


def _age_minutes(pod: Pod) -> float:
    """年龄排序键。拿不到年龄排最后（Infinity）—— 未知的年龄不是「最老」。

    后端用 `age_seconds` 原值，比前端解析格式化后的字符串（`format_age`
    把 90s 和 100s 都写成 "1m"）更精确：同一档内的顺序后端分得开，前端分
    不开。这是精度提升，不是语义分歧。
    """
    return float("inf") if pod.age_seconds is None else pod.age_seconds / 60


def _compare(a: Pod, b: Pod, key: str) -> int:
    """与 usePodSorting.ts 的 compare() 逐条对应。"""
    if key == "restarts":
        return a.restart_count - b.restart_count
    if key == "containers":
        return ready_count(a) - ready_count(b)
    if key == "age":
        return (_age_minutes(a) > _age_minutes(b)) - (_age_minutes(a) < _age_minutes(b))
    if key == "phase":
        # 状态列显示的是判定，排序也该按判定。按 phase 排，273 个 Running
        # 挤在一起，唯一坏掉的那个排在它们中间 —— 值班的人按「状态」找不到
        # 该看的那个。所以先按判定（坏的在前），同档再按 phase。
        rank = pod_verdict_rank(b) - pod_verdict_rank(a)
        return rank if rank != 0 else _str_cmp(a.phase, b.phase)
    if key == "node":
        return _str_cmp(a.node or "", b.node or "")
    if key == "namespace":
        return _str_cmp(a.namespace, b.namespace)
    return _str_cmp(a.name, b.name)


def _to_out(pod: Pod) -> PodOut:
    out = PodOut.model_validate(pod)
    tone = pod_verdict_tone(pod)
    out.verdict = tone.value if tone is not None else None
    out.verdict_kind = pod_verdict_kind(pod)
    return out


def _facets(pods: list[Pod], status: str, attention: bool) -> PodFacetsOut:
    """分面计数：每个分面的数字在**另一个分面**的约束下算。

    「点了会看到几行」是这些数字唯一的含义 —— 所以状态桶要跟着
    attention 收窄，attention 要跟着 status 收窄。以前前端自己算，开
    「只看待处理」+ 选「正常」时表 0 行、「0 个结果」而下拉仍写「正常 · 273」。
    """
    pool = [p for p in pods if not attention or pod_needs_attention(p)]
    counts: dict[str, int] = {"all": len(pool)}
    for bucket in ("error", "warning", "ok"):
        counts[bucket] = sum(1 for p in pool if pod_matches_filter(p, bucket))
    # 传入的若是 phase 值（?status=Failed 旧深链），下拉里也要有它那一档。
    if status not in counts:
        counts[status] = sum(1 for p in pool if pod_matches_filter(p, status))
    attention_count = sum(
        1 for p in pods
        if pod_needs_attention(p) and (status == "all" or pod_matches_filter(p, status))
    )
    return PodFacetsOut(status=counts, attention=attention_count)


class PodUseCases:
    def __init__(self, scope: str, repo: K8sRepositoryPort) -> None:
        self._scope = scope
        self._repo = repo

    async def list_pods(
        self, cluster: str | None, namespace: str | None,
        status: str | None, search: str | None, label_selector: str | None,
        *,
        attention: bool = False,
        sort: str = DEFAULT_SORT,
        dir: str = DEFAULT_DIR,
        limit: int | None = None,
        offset: int = 0,
    ) -> PodListOut:
        """一页 Pod + 分面计数。

        五个位置参数保持原样（现有调用点与测试都不必改）；分页相关的一律
        关键字、都有默认值 —— 不给就是「全量、按名称升序」，与旧行为一致。

        `status` 的筛选从 adapter 挪到这里：adapter 只按 phase 过滤，而
        「坏了」是一个判定桶（那个坏掉的 Pod phase 还是 Running）。同一个
        参数在两层各有一半语义，正是当初前端不敢把筛选交给后端的原因。
        """
        selector = LabelSelector.parse(label_selector)
        cache = _cache_for(_list_key(self._scope, cluster, namespace, search, label_selector))

        async def _load() -> list[Pod]:
            # status 交给下面的判定筛选；adapter 拿 None（它只认 phase）。
            return await self._repo.list_pods(cluster, namespace, selector, search, None)

        pods = await cache.get_or_load(_load)

        status_key = status or "all"
        filtered = [p for p in pods if pod_matches_filter(p, status_key)]
        if attention:
            filtered = [p for p in filtered if pod_needs_attention(p)]

        key = sort if sort in SORT_KEYS else DEFAULT_SORT
        sign = -1 if dir == "desc" else 1
        ordered = sorted(filtered, key=cmp_to_key(lambda a, b: _compare(a, b, key) * sign))

        total = len(ordered)
        start = max(0, offset)
        window = ordered[start:start + limit] if limit is not None else ordered[start:]

        return PodListOut(
            total=total,
            items=[_to_out(p) for p in window],
            facets=_facets(pods, status_key, attention),
            # 范围内总数：副标题「筛后 N / 共 M」里的 M。不受 status /
            # attention 约束 —— 那两个是筛选，不是范围。
            scope_total=len(pods),
        )

    async def get_pod(self, ref: ResourceRef) -> PodOut:
        return _to_out(await self._repo.get_pod(ref))
