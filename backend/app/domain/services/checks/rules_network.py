"""Service / Ingress / PVC / HPA 的检查规则。

与 `*_verdict.py` 的区别：verdict 说「这一行现在是什么颜色」，检查器说
「这一行违反了哪条写法规矩」。同一条 Service 可以 verdict 是 success 而
检查器仍然报「selector 匹配不到任何 Pod」—— 因为 success 说的是「有就绪
地址」，而 selector 空说的是「它压根不选 Pod」。两件事。

规则只看快照里的字段，不发起任何调用。
"""
from __future__ import annotations

from app.domain.entities.checks import ClusterSnapshot
from app.domain.services.checks.helpers import selector_matches
from app.domain.services.checks.model import Finding, Rule, Severity

CATEGORY = "network"


# ── Service ──────────────────────────────────────────────────────────────


def _service_selector_empty(snap: ClusterSnapshot):
    """selector 为空、不是 ExternalName，**而且读到的就绪地址数确实是 0**。

    ExternalName 型 Service 本来就不选 Pod —— 它只是个 DNS 别名。把它算
    进这条规则会把每一个 ExternalName 服务都标红。

    **手写 Endpoints 的 Service 不是缺陷。** 这与 `service_verdict.py` 的判定
    同口径：无 selector 的 Service 地址不由 selector 维护（`has_selector` 为
    False，不判 `no_endpoints`），所以只要它后面真有地址（`endpoint_count > 0`）
    就不能说「selects no pods」。`endpoint_count is None`（没读到 Endpoints）
    同理 —— 读不到不是零。只有「selector 为空 + 读到的地址数是 0」才是这个
    Service 后面确实什么都没有。
    """
    for s in snap.services:
        if s.type == "ExternalName":
            continue
        if not s.selector and s.endpoint_count == 0:
            yield Finding(
                "Service", s.name, s.namespace,
                "selector is empty and there are no ready endpoints — this Service reaches no pods",
            )


def _service_selector_matches_nothing(snap: ClusterSnapshot):
    """selector 非空，但集群里没有任何 Pod 带着那些 label。

    仅当快照里有这个 namespace 的 Pod 才判 —— 一个没有 Pod 的 namespace
    里，这条规则会说「selector 匹配不到任何 Pod」，而那只是「还没有 Pod」。
    读不到 Pod 列表时（`pods` 为空）也不该把每个 Service 都报一遍。
    """
    by_ns: dict[tuple[str, str], bool] = {}
    for s in snap.services:
        if s.type == "ExternalName" or not s.selector:
            continue
        key = (s.namespace, s.name)
        if key not in by_ns:
            by_ns[key] = any(
                selector_matches(s.selector, p.labels)
                for p in snap.pods
                if p.namespace == s.namespace
            )
        if not by_ns[key] and any(p.namespace == s.namespace for p in snap.pods):
            yield Finding(
                "Service", s.name, s.namespace,
                "selector matches no pod in this namespace",
                tuple(sorted(s.selector.items())),
            )


def _service_no_ready_endpoints(snap: ClusterSnapshot):
    """后端读到了 endpooint 数且为 0（不是 None）。"""
    for s in snap.services:
        if s.type == "ExternalName":
            continue
        if s.endpoint_count == 0 and s.selector:
            yield Finding(
                "Service", s.name, s.namespace,
                "no ready endpoints — traffic reaches nothing",
            )


def _service_external_ips_without_lb(snap: ClusterSnapshot):
    """ClusterIP 型 Service 带了 externalIPs。

    externalIPs 是绕过云 LB 的裸 IP —— 它把节点 IP 直接暴露出去，云厂商
    的安全组看不到这层。这不算「错」，但值得知道。
    """
    for s in snap.services:
        if s.type == "ClusterIP" and s.external_ips:
            yield Finding(
                "Service", s.name, s.namespace,
                f"ClusterIP Service exposes externalIPs {', '.join(s.external_ips)}",
            )


# ── Ingress ──────────────────────────────────────────────────────────────


def _ingress_no_load_balancer(snap: ClusterSnapshot):
    """读到了 status 且 loadBalancer 里为空 —— 没有 controller 认领它。"""
    for i in snap.ingresses:
        if i.load_balancer_readable and not i.load_balancer_ips:
            yield Finding(
                "Ingress", i.name, i.namespace,
                "no ingress address — nothing claimed this Ingress",
            )


def _ingress_no_class(snap: ClusterSnapshot):
    for i in snap.ingresses:
        if not i.class_name:
            yield Finding(
                "Ingress", i.name, i.namespace,
                "no ingressClassName — depends on a cluster default",
            )


def _ingress_missing_backend_service(snap: ClusterSnapshot):
    """Ingress 指向的后端 Service 在这个 namespace 里不存在。

    这条规则要看「快照里有没有这个 Service」—— 但**只有在这个 namespace
    确实有 Service 列表时才判**，否则「读不到 Service 列表」会被说成
    「每个 Ingress 的后端都不存在」。
    """
    namespaces_with_services = {s.namespace for s in snap.services}
    for i in snap.ingresses:
        if i.namespace not in namespaces_with_services:
            continue
        have = {s.name for s in snap.services if s.namespace == i.namespace}
        for backend in i.backend_services:
            if backend not in have:
                yield Finding(
                    "Ingress", i.name, i.namespace,
                    f"backend service {backend} does not exist in this namespace",
                    (("backend", backend),),
                )


def _ingress_no_tls(snap: ClusterSnapshot):
    for i in snap.ingresses:
        if i.tls_count == 0 and i.hosts:
            yield Finding(
                "Ingress", i.name, i.namespace,
                "serves hostnames over plain http — no TLS configured",
            )


# ── PVC ──────────────────────────────────────────────────────────────────


def _pvc_pending(snap: ClusterSnapshot):
    for p in snap.pvcs:
        if p.phase == "Pending":
            yield Finding(
                "PersistentVolumeClaim", p.name, p.namespace,
                "still Pending — every pod that mounts it is Pending too",
            )


def _pvc_lost(snap: ClusterSnapshot):
    for p in snap.pvcs:
        if p.phase == "Lost":
            yield Finding(
                "PersistentVolumeClaim", p.name, p.namespace,
                "Lost — the backing volume is gone",
            )


def _pvc_no_storage_class(snap: ClusterSnapshot):
    for p in snap.pvcs:
        if not p.storage_class_name:
            yield Finding(
                "PersistentVolumeClaim", p.name, p.namespace,
                "no storageClassName — depends on a cluster default",
            )


# ── HPA ──────────────────────────────────────────────────────────────────


def _hpa_metrics_unavailable(snap: ClusterSnapshot):
    for h in snap.hpas:
        if h.metrics_unavailable is True:
            yield Finding(
                "HorizontalPodAutoscaler", h.name, h.namespace,
                "no metrics at all — the HPA does nothing",
            )


def _hpa_at_max(snap: ClusterSnapshot):
    for h in snap.hpas:
        if (
            h.current_replicas is not None
            and h.max_replicas is not None
            and h.current_replicas >= h.max_replicas
        ):
            yield Finding(
                "HorizontalPodAutoscaler", h.name, h.namespace,
                f"at max replicas ({h.max_replicas}) — cannot scale further",
            )


def _hpa_min_equals_max(snap: ClusterSnapshot):
    for h in snap.hpas:
        if (
            h.min_replicas is not None
            and h.max_replicas is not None
            and h.min_replicas == h.max_replicas
        ):
            yield Finding(
                "HorizontalPodAutoscaler", h.name, h.namespace,
                f"min and max are both {h.min_replicas} — it cannot scale at all",
            )


RULES: tuple[Rule, ...] = (
    Rule("service.selector_empty", Severity.WARNING, CATEGORY,
         "Service selector is empty", _service_selector_empty),
    Rule("service.selector_matches_nothing", Severity.ERROR, CATEGORY,
         "Service selector matches no pod", _service_selector_matches_nothing),
    Rule("service.no_ready_endpoints", Severity.ERROR, CATEGORY,
         "Service has no ready endpoints", _service_no_ready_endpoints),
    Rule("service.external_ips", Severity.INFO, CATEGORY,
         "ClusterIP Service with externalIPs", _service_external_ips_without_lb),
    Rule("ingress.no_load_balancer", Severity.ERROR, CATEGORY,
         "Ingress has no address", _ingress_no_load_balancer),
    Rule("ingress.no_class", Severity.WARNING, CATEGORY,
         "Ingress has no ingressClassName", _ingress_no_class),
    Rule("ingress.missing_backend", Severity.ERROR, CATEGORY,
         "Ingress backend Service does not exist",
         _ingress_missing_backend_service),
    Rule("ingress.no_tls", Severity.INFO, CATEGORY,
         "Ingress serves no TLS", _ingress_no_tls),
    Rule("pvc.pending", Severity.ERROR, CATEGORY,
         "PVC is Pending", _pvc_pending),
    Rule("pvc.lost", Severity.ERROR, CATEGORY,
         "PVC is Lost", _pvc_lost),
    Rule("pvc.no_storage_class", Severity.WARNING, CATEGORY,
         "PVC has no storageClassName", _pvc_no_storage_class),
    Rule("hpa.metrics_unavailable", Severity.ERROR, CATEGORY,
         "HPA has no metrics", _hpa_metrics_unavailable),
    Rule("hpa.at_max_replicas", Severity.INFO, CATEGORY,
         "HPA is at max replicas", _hpa_at_max),
    Rule("hpa.min_equals_max", Severity.WARNING, CATEGORY,
         "HPA min equals max", _hpa_min_equals_max),
)
