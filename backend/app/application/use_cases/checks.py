"""检查器的用例：读快照 → 跑规则 → 分面/筛选/搜索。

## 缓存的是快照，不是发现

发现是快照的纯函数。缓存发现等于把「上一次集群的样子」不当成「现在的
样子」—— 那会藏住这个功能存在的理由。缓存快照则和缓存其它资源列表是同
一件正常的事（`ScopedCaches`、`cache_ttl_nodes`），而规则求值花不了几毫秒
（38 条纯函数在一个几百对象的快照上）。

## 「一条发现都没有」与「没查到对象」

`scope_total` 是快照里被检查的资源总数。把它一起给出去，读者才能区分
「集群查过了，没问题」和「什么都没查（权限 / 空 namespace）」。
"""
from __future__ import annotations

from app.application.dto.checks import ChecksOut, FindingOut, RuleOut
from app.application.ports.outbound import K8sRepositoryPort
from app.domain.entities.checks import ClusterSnapshot
from app.domain.services.checks.model import FindingRecord
from app.domain.services.checks.registry import ALL_RULES, run
from app.infrastructure.cache.ttl_cache import ScopedCaches
from app.infrastructure.config.settings import get_settings

_snapshot_cache: ScopedCaches[ClusterSnapshot] = ScopedCaches(max_slots=16)

SORT_KEYS = ("severity", "name", "namespace", "rule")
DEFAULT_DIR = "asc"
SEVERITIES = ("error", "warning", "info")


def _cache_key(scope: str, cluster: str | None, namespace: str | None) -> str:
    """缓存键**必须带电 scope**。

    少了它，两个不同会话（各自有不同的 kubeconfig / 权限）会拿到同一份
    快照 —— 不只是测试互相污染，是跨会话的读越界。`<scope>|…` 的形状
    也让 `invalidate_scope` 能按前缀匹配。
    """
    return f"{scope}|snapshot|{cluster or ''}|{namespace or ''}"


def _scope_total(snap: ClusterSnapshot) -> int:
    """这次快照里有多少个对象被检查。"""
    return (
        len(snap.workloads) + len(snap.pods) + len(snap.services)
        + len(snap.ingresses) + len(snap.pvcs) + len(snap.hpas)
        + len(snap.pdbs) + len(snap.network_policies) + len(snap.nodes)
        + len(snap.namespaces)
    )


#: 快照里「读不到」的规则族 → 被它们挡住的规则 id。
#:
#: 这些规则在 `checks/rules_*.py` 里会 `return` 掉（读不到时跳过，
#: 不把「不知道」说成「没有」）。但「跳过」只发生在 domain 里 —— DTO 上
#: 没有痕迹，界面于是照样说「38 条规则全部通过」。
_UNREADABLE_RULES: tuple[tuple[str, str], ...] = (
    ("pdbs_readable", "workload.single_replica_no_pdb"),
    ("pdbs_readable", "cluster.pdb_selects_nothing"),
    ("pdbs_readable", "cluster.pdb_blocks_eviction"),
    ("netpols_readable", "cluster.namespace_without_netpol"),
    ("netpols_readable", "cluster.netpol_selects_nothing"),
    ("netpols_readable", "cluster.netpol_deny_all"),
    ("deprecated_api_served", "cluster.deprecated_api_served"),
)


def _skipped_rules(snap: ClusterSnapshot) -> list[str]:
    """这次快照读不到的规则族 —— 那些规则没有跑过。

    `deprecated_api_served is None` 是「没读到 discovery」那一条；PDB 与
    NetworkPolicy 是显式的 readable 旗标。
    """
    unreadable = {
        "pdbs_readable": not snap.pdbs_readable,
        "netpols_readable": not snap.netpols_readable,
        "deprecated_api_served": snap.deprecated_api_served is None,
    }
    return [rule_id for flag, rule_id in _UNREADABLE_RULES if unreadable[flag]]


def _to_out(rec: FindingRecord) -> FindingOut:
    return FindingOut(
        rule_id=rec.rule_id,
        severity=rec.severity.value,
        category=rec.category,
        title=rec.title,
        kind=rec.kind,
        name=rec.name,
        namespace=rec.namespace,
        message=rec.message,
        detail=dict(rec.detail),
    )


def _matches(status: str, sev: str, rule_id: str) -> bool:
    """按严重度或具体 rule_id 筛。`all` 不筛。

    拼错的值不匹配任何行 —— 它不该悄悄变成「全部」。
    """
    if status == "all":
        return True
    if status in SEVERITIES:
        return sev == status
    return rule_id == status


def _sort(items: list[FindingOut], sort: str, dir: str) -> list[FindingOut]:
    # 严重度已经在 registry.run 里排过，这里只按请求的键重排。
    if sort == "name":
        items.sort(key=lambda i: (i.name.casefold(), i.rule_id))
    elif sort == "namespace":
        items.sort(key=lambda i: ((i.namespace or "").casefold(), i.name.casefold()))
    elif sort == "rule":
        items.sort(key=lambda i: (i.rule_id, i.name.casefold()))
    else:  # severity
        order = {"error": 0, "warning": 1, "info": 2}
        items.sort(key=lambda i: (order.get(i.severity, 3), i.name.casefold(),
                                  i.rule_id))
    if dir == "desc":
        items.reverse()
    return items


class ChecksUseCases:
    """检查器的唯一入口。"""

    def __init__(self, scope: str, repo: K8sRepositoryPort) -> None:
        self._scope = scope
        self._repo = repo

    async def list_checks(
        self, cluster: str | None, namespace: str | None,
        status: str | None = None, search: str | None = None,
        sort: str = "severity", dir: str = DEFAULT_DIR,
    ) -> ChecksOut:
        cache = _snapshot_cache.get(
            _cache_key(self._scope, cluster, namespace),
            float(get_settings().cache_ttl_nodes),
        )

        async def _load() -> ClusterSnapshot:
            return await self._repo.read_check_snapshot(cluster, namespace)

        snap = await cache.get_or_load(_load)
        findings = run(snap)
        items = [_to_out(f) for f in findings]

        if search:
            q = search.lower()
            items = [
                i for i in items
                if q in i.name.lower()
                or (i.namespace and q in i.namespace.lower())
                or q in i.rule_id.lower()
                or q in i.message.lower()
                or q in i.kind.lower()
            ]

        facets = {"all": len(items)}
        for sev in SEVERITIES:
            facets[sev] = sum(1 for i in items if i.severity == sev)

        filtered = [
            i for i in items if _matches(status or "all", i.severity, i.rule_id)
        ]
        items_sorted = _sort(filtered, sort, dir)

        rules = [
            RuleOut(id=r.id, severity=r.severity.value, category=r.category,
                    title=r.title)
            for r in ALL_RULES
        ]
        return ChecksOut(
            total=len(items_sorted),
            facets=facets,
            scope_total=_scope_total(snap),
            rules_total=len(ALL_RULES),
            rules=rules,
            skipped_rules=_skipped_rules(snap),
            items=items_sorted,
        )
