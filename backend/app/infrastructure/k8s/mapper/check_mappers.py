"""把 Kubernetes SDK 对象映射成检查器的快照事实。

与 `mapper/mappers.py` 的分工：那些 mapper 产出**列表页的形状**（`Pod`、
`Workload`、`Service`），这里的 mapper 产出**检查器要的形状**
（`ContainerFacts`、`WorkloadFacts`）。

## 「没写」与「读不到」在这一层就分清

Kubernetes 的 spec 默认值在这里是**确定的布尔值**：`has_readiness_probe`
为 False 是「spec 里没写这个探针」——这是 Kubernetes 的默认，不是我们没
读到。而「读不到整个 spec」（对象没有 spec）时容器列表是空的，规则会跳过
（空）而不是把每个容器都报一遍。

## securityContext 的两级继承

`runAsUser` / `privileged` 可以写在 pod 级 securityContext 上，也可以写在
容器级。容器级的覆盖 pod 级。所以这里要按容器算一遍 —— 只看容器级会把
「pod 级写了 runAsUser: 1000」的算成 root。
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.domain.entities.checks import (
    ClusterSnapshot,
    ContainerFacts,
    NetworkPolicyFacts,
    PodDisruptionBudgetFacts,
    WorkloadFacts,
)
from app.domain.entities.resources import (
    HorizontalPodAutoscaler,
    Ingress,
    Namespace,
    Node,
    PersistentVolumeClaim,
    Pod,
    Service,
)


def _get(obj, *path, default=None):
    cur = obj
    for name in path:
        if cur is None:
            return default
        cur = getattr(cur, name, None)
    return default if cur is None else cur


def _quantity(value) -> str | None:
    """Kubernetes 的 resource quantity 在 SDK 里是 str。空就是没写。"""
    if value is None:
        return None
    s = str(value)
    return s or None


def _container_facts(c, pod_sc, *, is_init: bool) -> ContainerFacts:
    """一个容器。`pod_sc` 是 pod 级 securityContext（容器级覆盖它）。"""
    sec = _get(c, "security_context")
    res = _get(c, "resources")
    req = _get(res, "requests") or {}
    lim = _get(res, "limits") or {}

    # 两级继承：容器级有值就用容器级的，否则用 pod 级的。
    def _effective(attr: str):
        cur = _get(sec, attr)
        if cur is None:
            cur = _get(pod_sc, attr)
        return cur

    run_as_user = _effective("run_as_user")
    run_as_non_root = _effective("run_as_non_root")

    # runAsUser=0 是明确的 root；runAsNonRoot=true 是明确的非 root。
    # 两个都没写 → Kubernetes 的默认是 root，但那是「没声明」不是「声明了
    # 要 root」—— 这里只在明确写了 0 的时候才算 root。
    runs_as_root = bool(run_as_user == 0)

    return ContainerFacts(
        name=_get(c, "name") or "",
        image=_get(c, "image") or "",
        has_readiness_probe=_get(c, "readiness_probe") is not None,
        has_liveness_probe=_get(c, "liveness_probe") is not None,
        has_startup_probe=_get(c, "startup_probe") is not None,
        cpu_request=_quantity(req.get("cpu") if isinstance(req, dict) else None),
        memory_request=_quantity(req.get("memory") if isinstance(req, dict) else None),
        cpu_limit=_quantity(lim.get("cpu") if isinstance(lim, dict) else None),
        memory_limit=_quantity(lim.get("memory") if isinstance(lim, dict) else None),
        privileged=bool(_get(sec, "privileged")),
        allow_privilege_escalation=bool(_get(sec, "allow_privilege_escalation")),
        read_only_root_fs=bool(_get(sec, "read_only_root_filesystem")),
        run_as_root=runs_as_root,
        is_init=is_init,
    )


def map_workload_facts(obj, *, kind: str) -> WorkloadFacts:
    """一个 Deployment / StatefulSet / DaemonSet / ReplicaSet 的 pod template。

    模板里的容器是 `spec.containers` + `spec.initContainers` —— init 也带上
    （`is_init=True`），规则会跳过它们；这里不是「过滤掉」而是把事实说全，
    由规则决定要不要看。
    """
    spec = _get(obj, "spec")
    tmpl = _get(spec, "template")
    pod_spec = _get(tmpl, "spec")
    pod_sc = _get(pod_spec, "security_context")

    containers: list[ContainerFacts] = []
    for c in (_get(pod_spec, "containers") or []):
        containers.append(_container_facts(c, pod_sc, is_init=False))
    for c in (_get(pod_spec, "init_containers") or []):
        containers.append(_container_facts(c, pod_sc, is_init=True))

    selector = _get(_get(spec, "selector"), "match_labels") or {}
    pod_labels = _get(_get(tmpl, "metadata"), "labels") or {}
    meta = _get(obj, "metadata")
    status = _get(obj, "status")

    if kind == "DaemonSet":
        desired = _get(status, "desired_number_scheduled")
        ready = _get(status, "number_ready")
    else:
        desired = _get(spec, "replicas")
        ready = _get(status, "ready_replicas")

    automount = _get(pod_spec, "automount_service_account_token")

    return WorkloadFacts(
        kind=kind,
        name=_get(meta, "name") or "",
        namespace=_get(meta, "namespace") or "",
        desired_replicas=int(desired) if desired is not None else None,
        ready_replicas=int(ready) if ready is not None else None,
        selector_labels=dict(selector),
        pod_labels=dict(pod_labels),
        containers=tuple(containers),
        host_network=bool(_get(pod_spec, "host_network")),
        host_pid=bool(_get(pod_spec, "host_pid")),
        host_ipc=bool(_get(pod_spec, "host_ipc")),
        # Kubernetes 的默认是 true —— 没写就是挂。
        automount_sa_token=(
            True if automount is None else bool(automount)
        ),
        service_account_name=_get(pod_spec, "service_account_name"),
    )


def map_pdb_facts(obj) -> PodDisruptionBudgetFacts:
    spec = _get(obj, "spec")
    status = _get(obj, "status")
    meta = _get(obj, "metadata")
    sel = _get(_get(spec, "selector"), "match_labels") or {}
    return PodDisruptionBudgetFacts(
        name=_get(meta, "name") or "",
        namespace=_get(meta, "namespace") or "",
        selector_labels=dict(sel),
        min_available=(
            str(spec.min_available)
            if _get(spec, "min_available") is not None else None
        ),
        max_unavailable=(
            str(spec.max_unavailable)
            if _get(spec, "max_unavailable") is not None else None
        ),
        current_healthy=(
            int(status.current_healthy)
            if _get(status, "current_healthy") is not None else None
        ),
        desired_healthy=(
            int(status.desired_healthy)
            if _get(status, "desired_healthy") is not None else None
        ),
        expected_pods=(
            int(status.expected_pods)
            if _get(status, "expected_pods") is not None else None
        ),
    )


def map_netpol_facts(obj) -> NetworkPolicyFacts:
    spec = _get(obj, "spec")
    meta = _get(obj, "metadata")
    sel = _get(_get(spec, "pod_selector"), "match_labels") or {}
    return NetworkPolicyFacts(
        name=_get(meta, "name") or "",
        namespace=_get(meta, "namespace") or "",
        pod_selector_labels=dict(sel),
        policy_types=tuple(_get(spec, "policy_types") or ()),
        ingress_rule_count=len(_get(spec, "ingress") or []),
        egress_rule_count=len(_get(spec, "egress") or []),
    )


def deprecated_api_groups() -> tuple[str, ...]:
    """已知的已废弃 API 组版本。

    这是一份静态表 —— 它不是 discovery 的替代，而是「discovery 报出来的
    版本里，哪些算废弃」。真要读当前集群 serve 了哪些，得看 adapter 的
    discovery 调用（返回 None 表示没读到）。
    """
    return (
        "extensions/v1beta1",
        "apps/v1beta1",
        "apps/v1beta2",
        "networking.k8s.io/v1beta1",
        "policy/v1beta1",
        "batch/v1beta1",
        "rbac.authorization.k8s.io/v1beta1",
        "autoscaling/v2beta1",
        "autoscaling/v2beta2",
        "storage.k8s.io/v1beta1",
        "discovery.k8s.io/v1beta1",
    )


def filter_deprecated_served(served: list[str] | None) -> tuple[str, ...] | None:
    """把 discovery 报出来的组版本过滤成「废弃的那些」。

    `served is None` → `None`（没读到 discovery）—— 这条链上最重要的一个
    `None`：把它变成空 tuple 就是说「没有废弃 API」，而真相是没读到。
    """
    if served is None:
        return None
    known = set(deprecated_api_groups())
    return tuple(sorted(a for a in served if a in known))
