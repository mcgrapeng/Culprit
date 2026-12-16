"""K8s SDK objects → Domain Entity mappers. Pure functions, easy to test."""
from __future__ import annotations

from datetime import datetime, timezone

from app.domain.entities.resources import (
    Container,
    K8sEvent,
    Namespace,
    Node,
    OwnerReference,
    Pod,
)
from app.domain.value_objects.enums import ContainerState, NodeStatus, PodPhase


def _parse_dt(raw: str | datetime | None) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw
    try:
        # stdlib since 3.11 accepts the "Z" suffix and offsets natively.
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _age_seconds(raw: str | datetime | None, now: datetime) -> int | None:
    dt = _parse_dt(raw)
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0, int((now - dt).total_seconds()))


def _container_state(cstatus) -> tuple[str, str | None, str | None]:
    state = cstatus.state
    # K8s allows container status with state unset (rare but real during
    # admission races) — never let it crash a whole pod list response.
    if state is None:
        return ContainerState.UNKNOWN.value, None, None
    if state.waiting:
        return ContainerState.WAITING.value, state.waiting.reason, state.waiting.message
    if state.terminated:
        return ContainerState.TERMINATED.value, state.terminated.reason, state.terminated.message
    if state.running:
        return ContainerState.RUNNING.value, None, None
    return ContainerState.UNKNOWN.value, None, None


def map_pod(pod_obj, *, cluster: str = "", now: datetime | None = None) -> Pod:
    """Map a single Pod. `now` is hoisted by callers doing batch maps."""
    cs = pod_obj.status.container_statuses or []
    containers: list[Container] = []
    for c in cs:
        state_name, reason, msg = _container_state(c)
        started_at = (
            str(c.state.running.started_at)
            if c.state is not None and c.state.running
            else None
        )
        containers.append(
            Container(
                name=c.name, image=c.image, ready=c.ready, state=state_name,
                restart_count=c.restart_count, reason=reason, message=msg,
                started_at=started_at,
            )
        )

    refs = pod_obj.metadata.owner_references or []
    owner = OwnerReference(kind=refs[0].kind, name=refs[0].name) if refs else None

    phase = PodPhase.parse(getattr(pod_obj.status, "phase", None)).value
    reason = pod_obj.status.reason
    message = pod_obj.status.message
    if not reason and pod_obj.status.conditions:
        for cond in pod_obj.status.conditions:
            if cond.status == "False" and cond.type == "Ready":
                reason, message = cond.reason, cond.message
                break

    # ponytail: `now` hoisted — for a 5000-pod list this saves 5000 syscalls.
    age = _age_seconds(pod_obj.metadata.creation_timestamp, now or datetime.now(timezone.utc))
    return Pod(
        name=pod_obj.metadata.name,
        namespace=pod_obj.metadata.namespace,
        phase=phase,
        node=pod_obj.spec.node_name,
        pod_ip=pod_obj.status.pod_ip,
        age_seconds=age,
        created_at=str(pod_obj.metadata.creation_timestamp) if pod_obj.metadata.creation_timestamp else None,
        reason=reason,
        message=message,
        labels=dict(pod_obj.metadata.labels or {}),
        containers=containers,
        owner=owner,
        cluster=cluster,
    )


def map_namespace(ns_obj, *, cluster: str = "", now: datetime | None = None) -> Namespace:
    return Namespace(
        name=ns_obj.metadata.name,
        status=ns_obj.status.phase or "Active",
        labels=dict(ns_obj.metadata.labels or {}),
        age_seconds=_age_seconds(ns_obj.metadata.creation_timestamp, now or datetime.now(timezone.utc)),
        cluster=cluster,
    )


def map_node(
    node_obj, *, pod_count: int = 0, not_ready_pod_count: int | None = None,
    cluster: str = "", now: datetime | None = None,
) -> Node:
    status = NodeStatus.UNKNOWN.value
    not_ready_reason: str | None = None
    not_ready_message: str | None = None
    memory_pressure: bool | None = None
    disk_pressure: bool | None = None
    pid_pressure: bool | None = None
    network_unavailable: bool | None = None

    for c in node_obj.status.conditions or []:
        # Ready
        if c.type == "Ready":
            status = NodeStatus.READY.value if c.status == "True" else NodeStatus.NOT_READY.value
            if c.status != "True":
                # **没就绪的原因**（2026-12：节点级 AI 通路）。
                #
                # kubelet 在这条 condition 上给 reason（KubeletNotReady 等）与
                # message（一整段诊断文本）。两者都是**读到的**事实 —— 拿不到
                # 就是 None，不是空串：空串会被读成「节点没给出原因」，而真相
                # 可能是「apiserver 的这条 condition 里就没带 reason」。
                # `getattr` 而不是 `c.reason`：apiserver 省略的字段在
                # SDK 对象上可能根本不存在这个属性，而一个缺失的诊断字段
                # 不该让整个节点列表取不到。
                not_ready_reason = (getattr(c, "reason", None) or None)
                not_ready_message = (getattr(c, "message", None) or None)
            continue
        # 压力条件：Condition 存在但 status != True = 没有压力。
        # **condition 不存在 = 读不到**（None），不是「没有压力」。
        if c.type == "MemoryPressure":
            memory_pressure = c.status == "True"
        elif c.type == "DiskPressure":
            disk_pressure = c.status == "True"
        elif c.type == "PIDPressure":
            pid_pressure = c.status == "True"
        elif c.type == "NetworkUnavailable":
            network_unavailable = c.status == "True"

    roles = tuple(
        k.replace("node-role.kubernetes.io/", "")
        for k in (node_obj.metadata.labels or {}).keys()
        if k.startswith("node-role.kubernetes.io/")
    ) or ("worker",)

    cap = node_obj.status.capacity or {}
    alloc = node_obj.status.allocatable or {}
    # nodeInfo can be absent (seen live: a minimal apiserver response) — a
    # missing field on one node must not crash the whole node list.
    info = node_obj.status.node_info
    # allocatable.pods 是 kubelet --max-pods 的真值（各集群 30/110/250 不等）。
    # 拿不到就留 None，别在任何地方编一个默认上限。
    pod_cap = alloc.get("pods")
    return Node(
        name=node_obj.metadata.name,
        status=status,
        roles=roles,
        kubelet_version=info.kubelet_version if info else "",
        os_image=info.os_image if info else "",
        cpu_capacity=cap.get("cpu", ""),
        memory_capacity=cap.get("memory", ""),
        cpu_allocatable=alloc.get("cpu", ""),
        memory_allocatable=alloc.get("memory", ""),
        pod_count=pod_count,
        allocatable_pods=int(pod_cap) if pod_cap is not None and str(pod_cap).isdigit() else None,
        age_seconds=_age_seconds(node_obj.metadata.creation_timestamp, now or datetime.now(timezone.utc)),
        cluster=cluster,
        not_ready_reason=not_ready_reason,
        not_ready_message=not_ready_message,
        memory_pressure=memory_pressure,
        disk_pressure=disk_pressure,
        pid_pressure=pid_pressure,
        network_unavailable=network_unavailable,
        not_ready_pod_count=not_ready_pod_count,
    )


def map_event(ev_obj) -> K8sEvent:
    involved = ev_obj.involved_object
    # New-style events (events.k8s.io/v1) carry no last_timestamp; the
    # observed time lives in series.lastObservedTime. Fall back so they
    # don't sort as "oldest".
    last = ev_obj.last_timestamp
    if not last:
        series = getattr(ev_obj, "series", None)
        last = getattr(series, "last_observed_time", None) if series else None
    return K8sEvent(
        name=ev_obj.metadata.name,
        namespace=ev_obj.metadata.namespace or "",
        type=ev_obj.type or "Normal",
        reason=ev_obj.reason or "",
        message=ev_obj.message or "",
        involved_kind=involved.kind if involved else "",
        involved_name=involved.name if involved else "",
        count=ev_obj.count or 0,
        first_seen=str(ev_obj.first_timestamp) if ev_obj.first_timestamp else None,
        last_seen=str(last) if last else None,
    )


def map_pods_batch(items, *, cluster: str = "") -> list:
    """Convenience: hoist `now` once for a list of pods."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    return [map_pod(p, cluster=cluster, now=now) for p in items]


def map_nodes_batch(
    items, *, pod_count_by_node: dict | None = None,
    not_ready_pod_count_by_node: dict | None = None, cluster: str = "",
) -> list:
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    pod_count_by_node = pod_count_by_node or {}
    not_ready_pod_count_by_node = not_ready_pod_count_by_node or {}
    return [
        map_node(
            n,
            pod_count=pod_count_by_node.get(n.metadata.name, 0),
            not_ready_pod_count=not_ready_pod_count_by_node.get(n.metadata.name),
            cluster=cluster,
            now=now,
        )
        for n in items
    ]


def map_namespaces_batch(items, *, cluster: str = "") -> list:
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    return [map_namespace(ns, cluster=cluster, now=now) for ns in items]