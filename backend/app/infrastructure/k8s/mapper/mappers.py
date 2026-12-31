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
    Service,
    ServicePort,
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


def _last_exit(cstatus) -> tuple[str | None, str | None, str | None, int | None]:
    """`lastState` —— **上一轮**退出的事实。

    返回 `(state, reason, message, exit_code)`；没有上一轮时四个都是 None。

    上一轮是重启过的容器的根因所在：现在跑着的那一轮**已经不带**上次失败的
    原因（`state.running` 只有 `startedAt`），而 OOMKilled / CrashLoopBackOff
    的「为什么」写在上一轮里。

    老 apiserver 或精简的 status 可能没有 `last_state` 这个属性 —— 用
    `getattr` 兜住，绝不让一个 Pod 的列表 500。
    """
    last = getattr(cstatus, "last_state", None) or getattr(cstatus, "lastState", None)
    if last is None:
        return None, None, None, None
    if getattr(last, "terminated", None) is not None:
        term = last.terminated
        code = getattr(term, "exit_code", None)
        if code is None:
            code = getattr(term, "exitCode", None)
        return (
            ContainerState.TERMINATED.value,
            getattr(term, "reason", None),
            getattr(term, "message", None),
            int(code) if isinstance(code, int) else None,
        )
    if getattr(last, "waiting", None) is not None:
        return (
            ContainerState.WAITING.value,
            getattr(last.waiting, "reason", None),
            getattr(last.waiting, "message", None),
            None,
        )
    if getattr(last, "running", None) is not None:
        return ContainerState.RUNNING.value, None, None, None
    return None, None, None, None


def _exit_code(cstatus) -> int | None:
    """当前这一轮的退出码（仅 terminated 有）。"""
    state = getattr(cstatus, "state", None)
    term = getattr(state, "terminated", None) if state is not None else None
    if term is None:
        return None
    code = getattr(term, "exit_code", None)
    if code is None:
        code = getattr(term, "exitCode", None)
    return int(code) if isinstance(code, int) else None


def map_pod(pod_obj, *, cluster: str = "", now: datetime | None = None) -> Pod:
    """Map a single Pod. `now` is hoisted by callers doing batch maps."""
    # 字段缺席（apiserver 没给 / 精简快照 / SDK 不认）与「读到空列表」是两件事：
    # 前者是「读不到」，后者是「这个 Pod 没有容器状态」这个事实。塌成同一个
    # 空列表会让读不到状态的 Pod 落进 `ok` 桶（判定说「没话可说」）。
    raw_cs = getattr(pod_obj.status, "container_statuses", None)
    cs = raw_cs or []
    containers: list[Container] = []
    for c in cs:
        state_name, reason, msg = _container_state(c)
        # `startedAt` 在 running 与 terminated 两种状态上都有 —— 只读 running
        # 会把一个已完成的容器（Job 的 Pod、`kubectl logs --previous` 之前的
        # 那一轮）说成「没有开始时间」。真实集群上一轮 5 个容器里有 3 个是
        # terminated，全部落进了时间线的 `undated` —— 那是读漏了，不是没时间。
        started_at: str | None = None
        if c.state is not None:
            if c.state.running is not None:
                started_at = str(c.state.running.started_at)
            elif c.state.terminated is not None:
                raw = getattr(c.state.terminated, "started_at", None)
                started_at = str(raw) if raw else None
        last_state, last_reason, last_message, last_exit_code = _last_exit(c)
        containers.append(
            Container(
                name=c.name, image=c.image, ready=c.ready, state=state_name,
                restart_count=c.restart_count, reason=reason, message=msg,
                started_at=started_at,
                exit_code=_exit_code(c),
                last_state=last_state, last_reason=last_reason,
                last_message=last_message, last_exit_code=last_exit_code,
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
    # Pod 的 conditions 与 workload 的同一形状（type/status/reason/message），
    # 所以共用 `_workload_conditions`。字段缺席（老 apiserver / 精简的
    # informer 快照）时 `conditions_readable` 为 False —— 「读不到」不是
    # 「这个 Pod 没有条件」。
    raw_conditions = getattr(pod_obj.status, "conditions", None)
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
        conditions=_workload_conditions(pod_obj.status),
        conditions_readable=raw_conditions is not None,
        containers_readable=raw_cs is not None,
    )


def map_namespace(ns_obj, *, cluster: str = "", now: datetime | None = None) -> Namespace:
    return Namespace(
        name=ns_obj.metadata.name,
        status=ns_obj.status.phase or "Active",
        labels=dict(ns_obj.metadata.labels or {}),
        age_seconds=_age_seconds(ns_obj.metadata.creation_timestamp, now or datetime.now(timezone.utc)),
        cluster=cluster,
    )


def map_service(
    svc_obj,
    *,
    endpoint_count: int | None = None,
    not_ready_endpoint_count: int | None = None,
    endpoints_error: str | None = None,
    ready_endpoint_addresses: tuple[str, ...] = (),
    not_ready_endpoint_addresses: tuple[str, ...] = (),
    cluster: str = "",
    now: datetime | None = None,
) -> Service:
    """Map a Service.

    `endpoint_count` 默认是 `None` —— **没读到**，不是 0。调用方拿到 Endpoints
    之后才填。这个默认值是故意的：漏填时得到的是「不知道」，而不是一句
    关于集群的假话（「这个 Service 后面没有 Pod」）。
    """
    spec = svc_obj.spec
    ports: list[ServicePort] = []
    for p in (getattr(spec, "ports", None) or []):
        # `target_port` 在 SDK 里是 str（可以是端口号也可以是名字）。
        # 它可能是 None（没填就是 port 本身）。
        tp = getattr(p, "target_port", None)
        ports.append(ServicePort(
            name=getattr(p, "name", None) or None,
            port=p.port,
            target_port=str(tp) if tp is not None else None,
            protocol=(getattr(p, "protocol", None) or "TCP"),
            node_port=getattr(p, "node_port", None),
        ))
    ext = getattr(spec, "external_ips", None) or []
    cip = getattr(spec, "cluster_ip", None)
    if cip is not None and str(cip).strip().lower() == "none":
        cip = None
    cip = cip or None
    # `clusterIP: None` 是 headless Service —— 合法且常见。它没有可连的 VIP，
    # 但这个词本身不是问题；拿 None 表示「没有 cluster IP」就行。
    return Service(
        name=svc_obj.metadata.name,
        namespace=svc_obj.metadata.namespace,
        type=getattr(spec, "type", None) or "ClusterIP",
        cluster_ip=cip,
        external_ips=tuple(ext),
        ports=tuple(ports),
        selector=dict(getattr(spec, "selector", None) or {}),
        age_seconds=_age_seconds(svc_obj.metadata.creation_timestamp, now or datetime.now(timezone.utc)),
        created_at=(
            svc_obj.metadata.creation_timestamp.isoformat()
            if svc_obj.metadata.creation_timestamp else None
        ),
        labels=dict(svc_obj.metadata.labels or {}),
        cluster=cluster,
        endpoint_count=endpoint_count,
        not_ready_endpoint_count=not_ready_endpoint_count,
        endpoints_error=endpoints_error,
        ready_endpoint_addresses=ready_endpoint_addresses,
        not_ready_endpoint_addresses=not_ready_endpoint_addresses,
    )


def endpoint_addresses(endpoints_obj) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """一个 Endpoints 对象的**地址列表** → (就绪, 未就绪)。

    与 `endpoint_counts` 同一份口径，只是给的是地址本身。为什么需要它：
    「3 就绪 / 7 未就绪」能说「有没有冗余」，说不了「流量落到哪台机器上」；
    而 `kubectl get endpoints` 给的就是地址。模型要从「这个 Pod 的 IP 不在
    Service 的地址里」推出「没被这个 Service 选中」，得先看得见地址。

    没有 `ip` 的地址（只有 `targetRef`）不编一个出来 —— 空地址就跳过。
    """
    ready: list[str] = []
    not_ready: list[str] = []
    for s in (getattr(endpoints_obj, "subsets", None) or []):
        for addr in (getattr(s, "addresses", None) or []):
            ip = getattr(addr, "ip", None)
            if ip:
                ready.append(ip)
        for addr in (getattr(s, "not_ready_addresses", None) or []):
            ip = getattr(addr, "ip", None)
            if ip:
                not_ready.append(ip)
    return tuple(ready), tuple(not_ready)


def endpoint_counts(endpoints_obj) -> tuple[int, int]:
    """一个 Endpoints 对象的地址计数 → (就绪, 未就绪)。

    `subsets` 是列表，每个 subset 各有 `addresses` 与 `not_ready_addresses`。
    两个都为 None 是合法的（一个没有任何 Pod 匹配的 Service 就是那个形状）——
    那是真的 0，不是读不到。

    没有 Endpoints 对象（404）由调用方处理：那可能是「确实没有」也可能是
    「读不到」，而区分的依据在调用方拿到的异常上，不在这里编。
    """
    ready = 0
    not_ready = 0
    for s in (getattr(endpoints_obj, "subsets", None) or []):
        ready += len(getattr(s, "addresses", None) or [])
        not_ready += len(getattr(s, "not_ready_addresses", None) or [])
    return ready, not_ready


def map_services_batch(
    items,
    *,
    endpoint_counts_by_service: dict[tuple[str, str], tuple[int, int]] | None = None,
    endpoint_addresses_by_service: dict[tuple[str, str], tuple[tuple[str, ...], tuple[str, ...]]] | None = None,
    endpoints_errors_by_service: dict[tuple[str, str], str] | None = None,
    endpoints_unreadable: set[tuple[str, str]] | None = None,
    cluster: str = "",
) -> list:
    """批量 map —— hoist `now` 一次，并挂上 Endpoints 计数。

    三份字典的键都是 (namespace, name)：Service 与 Endpoints 同名同命名空间。
    """
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    counts = endpoint_counts_by_service or {}
    addrs = endpoint_addresses_by_service or {}
    errs = endpoints_errors_by_service or {}
    unreadable = endpoints_unreadable or set()
    out = []
    for svc in items:
        key = (svc.metadata.namespace, svc.metadata.name)
        ready, not_ready = counts.get(key, (0, 0))
        ready_addrs, not_ready_addrs = addrs.get(key, ((), ()))
        out.append(map_service(
            svc,
            endpoint_count=None if key in unreadable else ready,
            not_ready_endpoint_count=None if key in unreadable else not_ready,
            ready_endpoint_addresses=() if key in unreadable else ready_addrs,
            not_ready_endpoint_addresses=() if key in unreadable else not_ready_addrs,
            endpoints_error=errs.get(key),
            cluster=cluster,
            now=now,
        ))
    return out


def map_node(
    node_obj, *, pod_count: int | None = None,
    not_ready_pod_count: int | None = None,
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
        taints=_node_taints(node_obj),
    )


def _node_taints(node_obj) -> tuple:
    """`spec.taints[]` —— 空元组表示「没有 taint」，不是读不到。

    用 `getattr` 兜住缺 `spec` / 缺 `taints` 的对象：老 apiserver 或精简的
    列表响应可能不带这些，而一个缺失的调度字段不该让整个节点列表取不到。
    """
    from app.domain.entities.resources import NodeTaint

    spec = getattr(node_obj, "spec", None)
    raw = getattr(spec, "taints", None) if spec is not None else None
    out = []
    for taint in raw or ():
        key = getattr(taint, "key", None)
        if not key:
            # 没有 key 的 taint 不是 taint —— 跳过它，而不是造一条空记录。
            continue
        out.append(NodeTaint(
            key=str(key),
            effect=str(getattr(taint, "effect", "") or ""),
            value=str(getattr(taint, "value", "") or ""),
        ))
    return tuple(out)


def map_event(ev_obj) -> K8sEvent:
    involved = ev_obj.involved_object
    # New-style events (events.k8s.io/v1) carry no last_timestamp; the
    # observed time lives in series.lastObservedTime. Fall back so they
    # don't sort as "oldest".
    series = getattr(ev_obj, "series", None)
    last = ev_obj.last_timestamp
    if not last:
        last = getattr(series, "last_observed_time", None) if series else None
    # Same shape of gap for the count: an events.k8s.io/v1 event that has been
    # folded into a series reports its occurrences on `series.count` and leaves
    # the top-level `count` unset. Reading only the top-level field showed
    # such an event as "happened 0 times" — a fact we do not have. Prefer the
    # top-level count when the apiserver gave us one; fall back to the series,
    # and only then to 0 (which really means "not reported").
    count = ev_obj.count
    if not count:
        count = getattr(series, "count", None) if series else None
    return K8sEvent(
        name=ev_obj.metadata.name,
        namespace=ev_obj.metadata.namespace or "",
        type=ev_obj.type or "Normal",
        reason=ev_obj.reason or "",
        message=ev_obj.message or "",
        involved_kind=involved.kind if involved else "",
        involved_name=involved.name if involved else "",
        count=count or 0,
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
            # 读不到 Pod 列表时 `pod_count_by_node` 里**没有**这个节点 ——
            # `.get(name, 0)` 会把「没读到」说成「0 个 Pod」。
            pod_count=pod_count_by_node.get(n.metadata.name),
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

# ── 工作负载（Deployment / StatefulSet / DaemonSet / ReplicaSet）──────────
#
# 四个资源在「能不能用」上是同一个形状，所以 mapper 把它们**对齐到同一个
# 实体**（`domain.entities.resources.Workload`）—— 差异在这里吃掉，判定层
# 不需要分叉。字段名的差异：
#
#   Deployment     spec.replicas → status.readyReplicas / availableReplicas
#                  status.updatedReplicas
#   StatefulSet    spec.replicas → status.readyReplicas / currentReplicas
#                  status.updatedReplicas
#   DaemonSet      spec 里**没有** replicas → status.desiredNumberScheduled
#                  status.numberReady
#   ReplicaSet     spec.replicas → status.readyReplicas / availableReplicas
#
# 每个计数的 `None` 都是「读不到」而不是 0 —— 与 Pod / Node / Service 同
# 一条纪律。SDK 的这些字段在 controller 还没回填 status 时**就是 None**
# （不是 0），所以「不填默认值」这个动作本身就是在保住那条区分。


def _opt_int(v) -> int | None:
    """SDK 的 Optional[int] → 原样。**不要**把 None 变成 0。"""
    return None if v is None else int(v)


def _workload_condition(c):
    """一个 condition 对象 → `WorkloadCondition`。

    `status` 是原样的 str（"True" / "False" / "Unknown"）—— **不转
    bool**：转了就分不出「否」与「没读到」。
    """
    from app.domain.entities.resources import WorkloadCondition

    return WorkloadCondition(
        type=getattr(c, "type", None) or "",
        status=getattr(c, "status", None) or "",
        reason=getattr(c, "reason", None),
        message=getattr(c, "message", None),
    )


def _workload_conditions(status) -> tuple:
    return tuple(
        _workload_condition(c)
        for c in (getattr(status, "conditions", None) or [])
    )


def _workload_images(spec) -> tuple[str, ...]:
    """Pod 模板里的容器镜像（含 initContainers）。检查器要用镜像名。"""
    tpl = getattr(spec, "template", None)
    pspec = getattr(tpl, "spec", None) if tpl is not None else None
    if pspec is None:
        return ()
    out: list[str] = []
    for c in (getattr(pspec, "containers", None) or []):
        img = getattr(c, "image", None)
        if img:
            out.append(img)
    for c in (getattr(pspec, "init_containers", None) or []):
        img = getattr(c, "image", None)
        if img:
            out.append(img)
    return tuple(out)


def map_workload(
    obj, *, kind: str, cluster: str = "", now: datetime | None = None,
):
    """把一个工作负载对象映射成 `Workload`。

    `kind` 由调用方给（"Deployment" / "StatefulSet" / "DaemonSet" /
    "ReplicaSet"）—— SDK 的类型对象本身不带一个可靠的自述字段。

    **期望副本数与就绪副本数的来源因 kind 而异**，那张表就在这函数里；
    其余三个计数在四个 kind 上同名（`updatedReplicas` 那个 DaemonSet 没
    有 → 留 None，那是「没读到」不是 0）。
    """
    from app.domain.entities.resources import Workload

    spec = getattr(obj, "spec", None)
    status = getattr(obj, "status", None)
    meta = obj.metadata

    if kind == "DaemonSet":
        # DaemonSet 的「期望」是节点数。没有一个叫 replicas 的字段 ——
        # 混着用会得到一个永远读不到的 None。
        desired = _opt_int(getattr(status, "desired_number_scheduled", None)) if status else None
        ready = _opt_int(getattr(status, "number_ready", None)) if status else None
    else:
        desired = _opt_int(getattr(spec, "replicas", None)) if spec else None
        ready = _opt_int(getattr(status, "ready_replicas", None)) if status else None

    # `spec.progressDeadlineSeconds` —— 只有 Deployment 有。别的 kind 上
    # 没有这个字段 → None（不是 0）。
    progress_deadline = (
        _opt_int(getattr(spec, "progress_deadline_seconds", None))
        if spec else None
    )

    available = _opt_int(getattr(status, "available_replicas", None)) if status else None
    updated: int | None = None
    if status is not None:
        # DaemonSet 报的是 number_updated / number_available，不是
        # updatedReplicas。读不到就不填（None），不编一个。
        updated = _opt_int(
            getattr(status, "updated_replicas", None)
            if kind != "DaemonSet"
            else getattr(status, "updated_number_scheduled", None)
        )
        if kind == "DaemonSet" and available is None:
            available = _opt_int(getattr(status, "number_available", None))

    # ReplicaSet 的 revision 注解（Deployment 的第几版）。读不到就留 None ——
    # 不是 0：一条 rev 0 的「发布」在 Kubernetes 里不存在。
    revision: int | None = None
    if kind == "ReplicaSet":
        anns = getattr(meta, "annotations", None) or {}
        raw_rev = anns.get("deployment.kubernetes.io/revision")
        if raw_rev is not None and str(raw_rev).isdigit():
            revision = int(raw_rev)
    # 属主：时间线要把一条 RS 归到它的 Deployment 上。
    owner_kind: str | None = None
    owner_name: str | None = None
    # selector（`spec.selector.matchLabels`）—— 聚合日志靠它找出
    # 「这个工作负载的那些 Pod」。空 dict = 没读到 / 没写。
    selector_labels: dict[str, str] = {}
    spec = getattr(obj, "spec", None)
    sel = getattr(spec, "selector", None) if spec is not None else None
    match = getattr(sel, "match_labels", None) if sel is not None else None
    if isinstance(match, dict):
        selector_labels = dict(match)
    refs = getattr(meta, "owner_references", None) or []
    if refs:
        owner_kind = getattr(refs[0], "kind", None)
        owner_name = getattr(refs[0], "name", None)

    return Workload(
        kind=kind,
        name=meta.name,
        namespace=meta.namespace or "",
        desired_replicas=desired,
        ready_replicas=ready,
        available_replicas=available,
        updated_replicas=updated,
        conditions=_workload_conditions(status),
        progress_deadline_seconds=progress_deadline,
        images=_workload_images(spec),
        age_seconds=_age_seconds(
            meta.creation_timestamp, now or datetime.now(timezone.utc),
        ),
        created_at=str(meta.creation_timestamp) if meta.creation_timestamp else None,
        revision=revision,
        owner_kind=owner_kind,
        owner_name=owner_name,
        selector_labels=selector_labels,
        labels=dict(meta.labels or {}),
        cluster=cluster,
    )


def map_workloads_batch(items, *, kind: str, cluster: str = "") -> list:
    """批量 map —— hoist `now` 一次，与其它 batch mapper 同形。"""
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    return [map_workload(w, kind=kind, cluster=cluster, now=now) for w in items]


# ── Ingress / PVC / HPA ────────────────────────────────────────────────
#
# 这三个资源不共享判定（形状不同），但它们的 mapper 共用一条纪律：
# **没读到的字段不填默认值**。`None` 与「读到但是空的」是两件事。


def map_ingress(obj, *, cluster: str = "", now: datetime | None = None):
    """一个 Ingress。

    `load_balancer_ips` 来自 `status.loadBalancer.ingress[]` —— 那是
    「有没有 controller 接住它」的唯一事实来源。空 array 与 404（没有
    status）的区别：没有 status 也是空的，**都是真的空**（K8s 总会写
    status 对象，只是里面没入口）。
    """
    from app.domain.entities.resources import Ingress

    spec = getattr(obj, "spec", None)
    status = getattr(obj, "status", None)
    meta = obj.metadata

    # ingressClassName（新字段）优先；旧的 kubernetes.io/ingress.class
    # annotation 作为回退 —— 两者的含义一样。
    class_name = getattr(spec, "ingress_class_name", None) if spec else None
    if not class_name:
        anns = meta.annotations or {}
        class_name = anns.get("kubernetes.io/ingress.class")

    ips: list[str] = []
    lb = getattr(status, "load_balancer", None) if status else None
    for entry in (getattr(lb, "ingress", None) or []):
        # ip 与 hostname 二选一（看 controller：云厂商给 hostname，裸金属给 ip）。
        val = getattr(entry, "ip", None) or getattr(entry, "hostname", None)
        if val:
            ips.append(val)

    hosts: list[str] = []
    backends: list[str] = []
    for rule in (getattr(spec, "rules", None) or []) if spec else []:
        h = getattr(rule, "host", None)
        if h:
            hosts.append(h)
        http = getattr(rule, "http", None)
        for p in (getattr(http, "paths", None) or []) if http else []:
            svc = getattr(getattr(p, "backend", None), "service", None)
            name = getattr(svc, "name", None) if svc else None
            if name and name not in backends:
                backends.append(name)
    # default backend（没有 host 规则时唯一的那一个）。
    default_backend = getattr(spec, "default_backend", None) if spec else None
    if default_backend is not None:
        svc = getattr(default_backend, "service", None)
        name = getattr(svc, "name", None) if svc else None
        if name and name not in backends:
            backends.append(name)

    tls = getattr(spec, "tls", None) or []

    return Ingress(
        name=meta.name,
        namespace=meta.namespace or "",
        class_name=class_name or None,
        load_balancer_ips=tuple(ips),
        hosts=tuple(hosts),
        tls_count=len(tls),
        backend_services=tuple(backends),
        # `status` 对象本身是否读到了（它没读到与它读到但是空的是两件事）。
        load_balancer_readable=status is not None,
        age_seconds=_age_seconds(
            meta.creation_timestamp, now or datetime.now(timezone.utc),
        ),
        created_at=str(meta.creation_timestamp) if meta.creation_timestamp else None,
        labels=dict(meta.labels or {}),
        cluster=cluster,
    )


def map_ingresses_batch(items, *, cluster: str = "") -> list:
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    return [map_ingress(i, cluster=cluster, now=now) for i in items]


def map_pvc(obj, *, cluster: str = "", now: datetime | None = None):
    """一个 PVC。

    `capacity` 优先取 `status.capacity.storage`（已绑定后分配到的容量）；
    未绑定时取 `spec.resources.requests.storage`（请求的容量）—— 两者含义
    不同，但列上都是「这个卷多大」。带上 phase，读者能自己看出是哪一种。
    """
    from app.domain.entities.resources import PersistentVolumeClaim

    spec = getattr(obj, "spec", None)
    status = getattr(obj, "status", None)
    meta = obj.metadata

    capacity = None
    sc = getattr(status, "capacity", None) if status else None
    if sc:
        capacity = sc.get("storage") if isinstance(sc, dict) else getattr(sc, "storage", None)
    if not capacity:
        reqs = getattr(getattr(spec, "resources", None), "requests", None) if spec else None
        if reqs:
            capacity = reqs.get("storage") if isinstance(reqs, dict) else getattr(reqs, "storage", None)

    return PersistentVolumeClaim(
        name=meta.name,
        namespace=meta.namespace or "",
        # phase 是 K8s 的原文。取不到就给空串（不是「Bound」也不是「Pending」）
        # —— 那是一个明确的「没读到」。
        phase=(getattr(status, "phase", None) or "") if status else "",
        capacity=capacity,
        access_modes=tuple(getattr(spec, "access_modes", None) or []) if spec else (),
        storage_class_name=getattr(spec, "storage_class_name", None) if spec else None,
        volume_name=getattr(spec, "volume_name", None) if spec else None,
        age_seconds=_age_seconds(
            meta.creation_timestamp, now or datetime.now(timezone.utc),
        ),
        created_at=str(meta.creation_timestamp) if meta.creation_timestamp else None,
        labels=dict(meta.labels or {}),
        cluster=cluster,
    )


def map_pvcs_batch(items, *, cluster: str = "") -> list:
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    return [map_pvc(p, cluster=cluster, now=now) for p in items]


def map_hpa(obj, *, cluster: str = "", now: datetime | None = None):
    """一个 HPA（autoscaling/v2）。

    `metrics_unavailable` 看的是 `status.currentMetrics`：**没有条**就是
    一个指标都读不到。但「没这条字段」与「读了确实是空」又不同 ——
    `current_metrics is None` 时留 `None`（没读到），空数组时是 `True`。
    """
    from app.domain.entities.resources import HorizontalPodAutoscaler

    spec = getattr(obj, "spec", None)
    status = getattr(obj, "status", None)
    meta = obj.metadata

    ref = getattr(spec, "scale_target_ref", None) if spec else None

    metrics_unavailable: bool | None = None
    if status is not None:
        cm = getattr(status, "current_metrics", None)
        if cm is not None:
            metrics_unavailable = len(cm) == 0

    conds = []
    if status is not None:
        for c in (getattr(status, "conditions", None) or []):
            conds.append(_workload_condition(c))

    return HorizontalPodAutoscaler(
        name=meta.name,
        namespace=meta.namespace or "",
        target_kind=getattr(ref, "kind", None) if ref else "",
        target_name=getattr(ref, "name", None) if ref else "",
        min_replicas=_opt_int(getattr(spec, "min_replicas", None)) if spec else None,
        max_replicas=_opt_int(getattr(spec, "max_replicas", None)) if spec else None,
        current_replicas=_opt_int(getattr(status, "current_replicas", None)) if status else None,
        desired_replicas=_opt_int(getattr(status, "desired_replicas", None)) if status else None,
        metrics_unavailable=metrics_unavailable,
        conditions=tuple(conds),
        age_seconds=_age_seconds(
            meta.creation_timestamp, now or datetime.now(timezone.utc),
        ),
        created_at=str(meta.creation_timestamp) if meta.creation_timestamp else None,
        labels=dict(meta.labels or {}),
        cluster=cluster,
    )


def map_hpas_batch(items, *, cluster: str = "") -> list:
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    return [map_hpa(h, cluster=cluster, now=now) for h in items]
