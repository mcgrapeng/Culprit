"""集群级的检查规则：NetworkPolicy、PDB、废弃 API、节点条件。

这些不是「某一个资源写错了」，而是「这个集群缺了一层」——「这个
namespace 没有任何 NetworkPolicy」「这个 PDB 匹配不到 Pod」「集群还在
serve 已废弃的 API」。它们同样只看快照，不发起调用。
"""
from __future__ import annotations

import math

from app.domain.entities.checks import ClusterSnapshot, PodDisruptionBudgetFacts
from app.domain.services.checks.helpers import selector_matches
from app.domain.services.checks.model import Finding, Rule, Severity

CATEGORY = "cluster"


def _namespace_without_netpol(snap: ClusterSnapshot):
    """这个 namespace 里有 Pod，但一条 NetworkPolicy 都没有。

    Kubernetes 的默认是「所有 Pod 互相可达」。没有 NetworkPolicy 不是
    「错」——但如果一个集群从来没写过，那它就是平的：任何被攻陷的 Pod 都
    能直连数据库。

    只对「有 Pod 的 namespace」报 —— 空 namespace 报它没有意义（也会
    刷屏）。
    """
    if not snap.netpols_readable:
        return
    namespaces_with_pods = {p.namespace for p in snap.pods if p.namespace}
    netpol_ns = {n.namespace for n in snap.network_policies}
    for ns in sorted(namespaces_with_pods):
        if ns not in netpol_ns:
            yield Finding(
                "Namespace", ns, ns,
                "no NetworkPolicy — every pod in it is reachable from every other",
            )


def _netpol_selects_nothing(snap: ClusterSnapshot):
    """NetworkPolicy 的 podSelector 匹配不到任何 Pod。

    仅当这个 namespace 里确实有 Pod 时才判（与 Service 那条同一理由）。
    """
    ns_with_pods = {p.namespace for p in snap.pods}
    for np in snap.network_policies:
        if np.namespace not in ns_with_pods:
            continue
        if np.pod_selector_labels and not any(
            selector_matches(np.pod_selector_labels, p.labels)
            for p in snap.pods
            if p.namespace == np.namespace
        ):
            yield Finding(
                "NetworkPolicy", np.name, np.namespace,
                "podSelector matches no pod in this namespace",
            )


def _netpol_deny_all_without_rules(snap: ClusterSnapshot):
    """policyTypes 里声明了 Ingress/Egress，但一条规则都没给。

    那是「全部拒绝」——一个刻意的策略可以这样写，但绝大多数时候是抄了模板
    忘了填 rules，于是这个 namespace 里的所有进/出都被挡住。
    """
    for np in snap.network_policies:
        if "Ingress" in np.policy_types and np.ingress_rule_count == 0:
            yield Finding(
                "NetworkPolicy", np.name, np.namespace,
                "policyTypes has Ingress but no ingress rule — this denies all ingress",
            )
        if "Egress" in np.policy_types and np.egress_rule_count == 0:
            yield Finding(
                "NetworkPolicy", np.name, np.namespace,
                "policyTypes has Egress but no egress rule — this denies all egress",
            )


def _pdb_selects_nothing(snap: ClusterSnapshot):
    for pdb in snap.pdbs:
        if not pdb.selector_labels:
            continue  # 空 selector = 整个 namespace，那是合法的写法。
        if pdb.expected_pods == 0:
            yield Finding(
                "PodDisruptionBudget", pdb.name, pdb.namespace,
                "selector matches no pod — the PDB protects nothing",
            )


def _pct_ceil(raw: str, total: int | None) -> int | None:
    """把 `50%` 折算成 Pod 数（向上取整，与 K8s 一致）。total 未知就 None。"""
    if total is None or total <= 0 or not raw.endswith("%"):
        return None
    try:
        pct = float(raw[:-1])
    except ValueError:
        return None
    if pct < 0:
        return None
    return math.ceil(total * pct / 100)


def _pdb_desired_healthy(pdb: PodDisruptionBudgetFacts) -> int | None:
    """这个 PDB 要求至少留住多少 Pod —— controller 自己的 `desiredHealthy`
    在就用它；读不到时从 spec 的 minAvailable / maxUnavailable 折算。

    此前规则只认「minAvailable 是纯数字」那一种形状，于是
    - `maxUnavailable: 0`（等于一个都不许赶走）与
    - `minAvailable: 50%`（百分比）
    都被静默跳过，而 `kubectl drain` 会真的卡住。
    """
    if pdb.desired_healthy is not None:
        return pdb.desired_healthy
    expected = pdb.expected_pods
    if pdb.min_available is not None:
        raw = pdb.min_available.strip()
        if raw.isdigit():
            return int(raw)
        return _pct_ceil(raw, expected)
    if pdb.max_unavailable is not None:
        raw = pdb.max_unavailable.strip()
        if raw == "0":
            # 一个都不许不可用 —— 留住全部（期望数未知时按当前数算，仍会挡住）。
            return expected if expected is not None else pdb.current_healthy
        if raw.isdigit() and expected is not None:
            return expected - int(raw)
        pct = _pct_ceil(raw, expected)
        if pct is not None and expected is not None:
            return expected - pct
    return None


def _pdb_blocks_all_evictions(snap: ClusterSnapshot):
    """currentHealthy 已经 <= 该留住的 Pod 数 —— 现在连一个节点都不许 drain。

    这条是「drain 卡住了」最常见的根因，而 `kubectl drain` 只会说
    "Cannot evict pod as it would violate the pod's disruption budget"，
    不会指向这条 PDB。
    """
    for pdb in snap.pdbs:
        needed = _pdb_desired_healthy(pdb)
        if (
            pdb.current_healthy is not None
            and needed is not None
            and pdb.current_healthy <= needed
        ):
            yield Finding(
                "PodDisruptionBudget", pdb.name, pdb.namespace,
                f"currentHealthy ({pdb.current_healthy}) <= desiredHealthy "
                f"({needed}) — a drain will block",
            )


def _deprecated_api_served(snap: ClusterSnapshot):
    """集群还在 serve 已废弃的 API 组版本。

    `deprecated_api_served is None` = 没读到 discovery —— 跳过，不说
    「没有废弃 API」。这是这个仓库唯一不能犯的那条错。
    """
    if snap.deprecated_api_served is None:
        return
    for api in snap.deprecated_api_served:
        yield Finding(
            "Cluster", "cluster", None,
            f"deprecated API group/version still served: {api}",
            (("api", api),),
        )


def _node_not_ready(snap: ClusterSnapshot):
    for n in snap.nodes:
        if n.status == "NotReady":
            reason = n.not_ready_reason or "no reason reported"
            yield Finding(
                "Node", n.name, None,
                f"NotReady — {reason}",
            )


def _node_pressure(snap: ClusterSnapshot):
    """内存/磁盘/PID 压力。None = 读不到，不报。"""
    for n in snap.nodes:
        for dim, label in (
            (n.memory_pressure, "MemoryPressure"),
            (n.disk_pressure, "DiskPressure"),
            (n.pid_pressure, "PIDPressure"),
        ):
            if dim is True:
                yield Finding(
                    "Node", n.name, None,
                    f"{label} is true",
                    (("condition", label),),
                )


RULES: tuple[Rule, ...] = (
    Rule("cluster.namespace_without_netpol", Severity.INFO, CATEGORY,
         "Namespace has no NetworkPolicy", _namespace_without_netpol),
    Rule("cluster.netpol_selects_nothing", Severity.WARNING, CATEGORY,
         "NetworkPolicy selects no pod", _netpol_selects_nothing),
    Rule("cluster.netpol_deny_all", Severity.WARNING, CATEGORY,
         "NetworkPolicy denies all traffic",
         _netpol_deny_all_without_rules),
    Rule("cluster.pdb_selects_nothing", Severity.WARNING, CATEGORY,
         "PodDisruptionBudget protects nothing", _pdb_selects_nothing),
    Rule("cluster.pdb_blocks_eviction", Severity.WARNING, CATEGORY,
         "PodDisruptionBudget blocks eviction", _pdb_blocks_all_evictions),
    Rule("cluster.deprecated_api_served", Severity.WARNING, CATEGORY,
         "Deprecated API still served", _deprecated_api_served),
    Rule("node.not_ready", Severity.ERROR, CATEGORY,
         "Node is NotReady", _node_not_ready),
    Rule("node.pressure", Severity.WARNING, CATEGORY,
         "Node reports resource pressure", _node_pressure),
)
