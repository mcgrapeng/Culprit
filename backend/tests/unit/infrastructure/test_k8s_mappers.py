"""Unit tests for the k8s SDK → domain mappers.

Everything here is a pure function over duck-typed SDK-shaped objects, so the
tests build SimpleNamespace stand-ins: no kubernetes client, no network. The
crash-shield behaviour matters most — a mapper that throws turns a whole pod
list response into a 500.
"""
from __future__ import annotations

import random
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

from app.application.dto import NodeOut
from app.infrastructure.k8s.mapper.mappers import (
    _age_seconds,
    _container_state,
    _parse_dt,
    map_event,
    map_namespace,
    map_namespaces_batch,
    map_node,
    map_nodes_batch,
    map_pod,
    map_pods_batch,
)

_NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def _pod() -> NS:
    return NS(
        metadata=NS(
            name="p", namespace="ns",
            creation_timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
            labels={"app": "x"}, owner_references=None,
        ),
        spec=NS(node_name="node-1"),
        status=NS(
            container_statuses=[], phase="Running",
            reason=None, message=None, conditions=None, pod_ip="10.0.0.1",
        ),
    )


def _node() -> NS:
    return NS(
        metadata=NS(name="n1", creation_timestamp=None, labels={}),
        status=NS(
            conditions=[NS(type="Ready", status="True")],
            capacity={"cpu": "8", "memory": "32Gi"},
            allocatable={"cpu": "7", "memory": "30Gi"},
            node_info=NS(kubelet_version="v1.29.0", os_image="Ubuntu"),
        ),
    )


def _event() -> NS:
    return NS(
        metadata=NS(name="e1", namespace="ns"),
        type="Warning", reason="Failed", message="boom",
        involved_object=NS(kind="Pod", name="p"),
        count=3,
        first_timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
        last_timestamp=datetime(2026, 1, 2, tzinfo=timezone.utc),
        series=None,
    )


# ── container state ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "state,expected",
    [
        (None, ("unknown", None, None)),
        (NS(waiting=NS(reason="CrashLoopBackOff", message="boom"), terminated=None, running=None),
         ("waiting", "CrashLoopBackOff", "boom")),
        (NS(waiting=None, terminated=NS(reason="Error", message="exit 1"), running=None),
         ("terminated", "Error", "exit 1")),
        (NS(waiting=None, terminated=None,
            running=NS(started_at=datetime(2026, 1, 1, tzinfo=timezone.utc))),
         ("running", None, None)),
        (NS(waiting=None, terminated=None, running=None), ("unknown", None, None)),
        (NS(waiting=NS(reason="W", message="w"), terminated=NS(reason="T", message="t"), running=None),
         ("waiting", "W", "w")),
    ],
    ids=["unset", "waiting", "terminated", "running", "empty", "waiting-wins"],
)
def test_container_state_reads_the_filling_state_in_order(state, expected):
    # "unset" is real during admission races and must never crash a pod list.
    assert _container_state(NS(state=state)) == expected


# ── timestamps ──────────────────────────────────────────────────────────


def test_parse_dt_accepts_the_k8s_z_suffix_and_passes_datetimes_through():
    assert _parse_dt("2026-01-01T00:00:00Z") == datetime(2026, 1, 1, tzinfo=timezone.utc)
    dt = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert _parse_dt(dt) is dt
    assert _parse_dt("not a date") is None
    assert _parse_dt(None) is None


def test_age_seconds_clamps_the_future_to_zero_and_treats_naive_as_utc():
    now = datetime(2026, 1, 1, 1, 0, 0, tzinfo=timezone.utc)
    assert _age_seconds("2026-01-01T00:00:00Z", now) == 3600
    assert _age_seconds("2026-01-01T00:30:00", now) == 1800
    assert _age_seconds("2026-01-02T00:00:00Z", now) == 0  # future clamps at zero
    assert _age_seconds("garbage", now) is None
    assert _age_seconds(None, now) is None


# ── pods ────────────────────────────────────────────────────────────────


def test_map_pod_maps_the_fields_the_pod_list_screen_shows():
    pod = _pod()
    started = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    pod.status.container_statuses = [
        NS(name="app", image="img:1", ready=True, restart_count=2,
           state=NS(waiting=None, terminated=None, running=NS(started_at=started))),
    ]
    pod.metadata.owner_references = [NS(kind="ReplicaSet", name="rs-1")]

    mapped = map_pod(pod, cluster="prod", now=datetime(2026, 1, 1, 0, 10, tzinfo=timezone.utc))

    assert (mapped.name, mapped.namespace, mapped.cluster) == ("p", "ns", "prod")
    assert mapped.phase == "Running"
    assert mapped.node == "node-1"
    assert mapped.pod_ip == "10.0.0.1"
    assert mapped.age_seconds == 600
    assert mapped.created_at == str(datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert mapped.labels == {"app": "x"}
    assert (mapped.owner.kind, mapped.owner.name) == ("ReplicaSet", "rs-1")
    c = mapped.containers[0]
    assert (c.name, c.image, c.ready, c.state, c.restart_count) == ("app", "img:1", True, "running", 2)
    assert c.started_at == str(started)


def test_map_pod_falls_back_to_the_not_ready_condition_for_reason():
    pod = _pod()
    pod.status.reason = None
    pod.status.conditions = [
        NS(type="PodScheduled", status="True", reason=None, message=None),
        NS(type="Ready", status="False", reason="ContainersNotReady", message="one is down"),
    ]
    mapped = map_pod(pod, now=_NOW)
    assert mapped.reason == "ContainersNotReady"
    assert mapped.message == "one is down"


def test_map_pod_keeps_the_status_reason_when_it_is_already_set():
    pod = _pod()
    pod.status.reason = "Evicted"
    pod.status.conditions = [NS(type="Ready", status="False", reason="X", message="y")]
    mapped = map_pod(pod, now=_NOW)
    # The condition fallback only fires when the status itself is silent.
    assert mapped.reason == "Evicted"
    assert mapped.message is None


def test_map_pod_survives_a_container_status_without_a_state():
    pod = _pod()
    pod.status.container_statuses = [
        NS(name="app", image="img:1", ready=False, restart_count=0, state=None),
    ]
    c = map_pod(pod, now=_NOW).containers[0]
    assert (c.state, c.reason, c.message, c.started_at) == ("unknown", None, None, None)


def test_map_pod_reads_started_at_from_a_terminated_container_too():
    """已结束的容器也有 `startedAt` —— 只读 running 会把它说成没有开始时间。

    真实集群上一轮 5 个容器里有 3 个是 terminated（Job 的 Pod、已完成的
    定时任务），它们全进了时间线的 `undated` —— 那是读漏了，不是没时间。
    """
    pod = _pod()
    started = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)
    pod.status.container_statuses = [
        NS(name="job", image="img:1", ready=False, restart_count=0,
           state=NS(waiting=None, running=None,
                    terminated=NS(started_at=started, finished_at=None,
                                 reason="Completed", message=None))),
    ]
    c = map_pod(pod, now=_NOW).containers[0]
    assert c.state == "terminated"
    assert c.started_at == str(started)


def test_map_pod_without_a_creation_timestamp_has_no_age():
    pod = _pod()
    pod.metadata.creation_timestamp = None
    mapped = map_pod(pod, now=_NOW)
    assert mapped.age_seconds is None
    assert mapped.created_at is None


def test_map_pod_with_no_owner_reference_maps_none():
    pod = _pod()
    pod.metadata.owner_references = []
    assert map_pod(pod, now=_NOW).owner is None


def test_map_pod_maps_an_unknown_phase_to_unknown():
    pod = _pod()
    pod.status.phase = "Weird"
    assert map_pod(pod, now=_NOW).phase == "Unknown"


def test_map_pod_distinguishes_missing_container_statuses_from_an_empty_list():
    """字段缺席（读不到）与读到空列表（真的没有容器状态）是两件事。"""
    pod = _pod()
    del pod.status.container_statuses
    unreadable = map_pod(pod, now=_NOW)
    assert unreadable.containers == []
    assert unreadable.containers_readable is False

    empty = _pod()  # container_statuses=[] —— 读了，确实是空
    mapped = map_pod(empty, now=_NOW)
    assert mapped.containers == []
    assert mapped.containers_readable is True


# ── namespaces and nodes ────────────────────────────────────────────────


def test_map_namespace_defaults_to_active_and_keeps_labels():
    ns = NS(metadata=NS(name="ns1", creation_timestamp=None, labels=None), status=NS(phase=None))
    mapped = map_namespace(ns, cluster="prod", now=_NOW)
    assert (mapped.name, mapped.status, mapped.labels, mapped.age_seconds, mapped.cluster) == (
        "ns1", "Active", {}, None, "prod",
    )


def test_map_node_reads_ready_conditions_and_node_roles():
    node = _node()
    node.metadata.labels = {"node-role.kubernetes.io/control-plane": "", "topology": "a"}
    mapped = map_node(node, pod_count=3, cluster="prod", now=_NOW)
    assert mapped.status == "Ready"
    assert mapped.roles == ("control-plane",)
    assert (mapped.cpu_capacity, mapped.memory_capacity) == ("8", "32Gi")
    assert (mapped.cpu_allocatable, mapped.memory_allocatable) == ("7", "30Gi")
    assert (mapped.pod_count, mapped.kubelet_version, mapped.os_image) == (3, "v1.29.0", "Ubuntu")


def test_map_node_marks_a_not_ready_node_and_defaults_to_the_worker_role():
    node = _node()
    node.status.conditions = [NS(type="Ready", status="False")]
    assert map_node(node, now=_NOW).status == "NotReady"
    assert map_node(node, now=_NOW).roles == ("worker",)


def test_map_node_reads_the_real_pod_cap_from_allocatable():
    # kubelet --max-pods 各集群不同（30/110/250）—— 上限是集群事实，从
    # allocatable.pods 读，不能在前端编一个常量当事实。
    node = _node()
    node.status.allocatable = {"cpu": "7", "memory": "30Gi", "pods": "110"}
    mapped = map_node(node, pod_count=3, cluster="prod", now=_NOW)
    assert mapped.allocatable_pods == 110
    assert NodeOut.model_validate(mapped).allocatable_pods == 110


def test_map_node_reads_the_not_ready_reason_and_message():
    """没就绪的**原因**是节点级 AI 通路最关键的一句。

    没有它，模型只能说「这个节点没就绪」—— 而读者真正想知道的是「为什么」。
    """
    node = _node()
    node.status.conditions = [NS(
        type="Ready", status="False",
        reason="KubeletNotReady",
        message="container runtime network not ready",
    )]
    mapped = map_node(node, now=_NOW)
    assert mapped.not_ready_reason == "KubeletNotReady"
    assert mapped.not_ready_message == "container runtime network not ready"


def test_map_node_without_a_reason_leaves_it_unreadable():
    """没给 reason 时是 None —— 不是空串。

    空串会被读成「节点没给出原因」，而真相可能是「这条 condition 里确实
    没有 reason 字段」。
    """
    node = _node()
    node.status.conditions = [NS(type="Ready", status="False")]
    mapped = map_node(node, now=_NOW)
    assert mapped.not_ready_reason is None
    assert mapped.not_ready_message is None


def test_map_node_reads_the_pressure_conditions():
    node = _node()
    node.status.conditions = [
        NS(type="Ready", status="True"),
        NS(type="MemoryPressure", status="True"),
        NS(type="DiskPressure", status="False"),
        NS(type="PIDPressure", status="False"),
        NS(type="NetworkUnavailable", status="False"),
    ]
    mapped = map_node(node, now=_NOW)
    assert mapped.memory_pressure is True
    assert mapped.disk_pressure is False
    assert mapped.pid_pressure is False
    assert mapped.network_unavailable is False


def test_map_node_without_pressure_conditions_leaves_them_unreadable():
    """**关键的一条。**

    条件不存在 = 没读到，**不是**「没有压力」。混成一个的话，模型会说
    「这个集群的节点都没有资源压力」—— 而真相是我们没读。
    """
    mapped = map_node(_node(), now=_NOW)
    assert mapped.memory_pressure is None
    assert mapped.disk_pressure is None
    assert mapped.pid_pressure is None
    assert mapped.network_unavailable is None


def test_map_node_carries_the_not_ready_pod_count():
    node = _node()
    mapped = map_node(node, pod_count=3, not_ready_pod_count=2, now=_NOW)
    assert mapped.not_ready_pod_count == 2


def test_map_node_without_a_not_ready_pod_count_leaves_it_unreadable():
    """读不到就是 None —— 不是 0。

    0 会说「这个节点上没有没就绪的 Pod」，而真相是我们没数。
    """
    assert map_node(_node(), pod_count=3, now=_NOW).not_ready_pod_count is None


def test_map_node_without_allocatable_pods_reports_no_cap():
    # 拿不到上限就不编一个 —— 界面不显示上限，而不是显示别的集群的数字。
    mapped = map_node(_node(), pod_count=3, cluster="prod", now=_NOW)
    assert mapped.allocatable_pods is None


def test_map_node_without_conditions_is_unknown():
    node = _node()
    node.status.conditions = []
    assert map_node(node, now=_NOW).status == "Unknown"


def test_map_node_with_missing_capacity_strings_defaults_to_empty():
    node = _node()
    node.status.capacity = None
    node.status.allocatable = {}
    mapped = map_node(node, now=_NOW)
    assert (mapped.cpu_capacity, mapped.memory_capacity,
            mapped.cpu_allocatable, mapped.memory_allocatable) == ("", "", "", "")


def test_map_node_survives_a_missing_node_info():
    # Found live: a minimal apiserver node without nodeInfo crashed the whole
    # node list with AttributeError. Missing optional status fields are not
    # an error.
    node = _node()
    node.status.node_info = None
    mapped = map_node(node, now=_NOW)
    assert (mapped.kubelet_version, mapped.os_image) == ("", "")


# ── events ──────────────────────────────────────────────────────────────


def test_map_event_maps_fields_and_stringifies_times():
    mapped = map_event(_event())
    assert (mapped.name, mapped.namespace, mapped.type, mapped.reason, mapped.message) == (
        "e1", "ns", "Warning", "Failed", "boom",
    )
    assert (mapped.involved_kind, mapped.involved_name, mapped.count) == ("Pod", "p", 3)
    assert mapped.first_seen == str(datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert mapped.last_seen == str(datetime(2026, 1, 2, tzinfo=timezone.utc))


def test_map_event_falls_back_to_the_series_observed_time_for_new_style_events():
    # events.k8s.io/v1 events carry no last_timestamp; sorting on "no time"
    # would bury fresh events at the bottom of the list.
    ev = _event()
    ev.last_timestamp = None
    ev.series = NS(last_observed_time=datetime(2026, 1, 3, tzinfo=timezone.utc))
    assert map_event(ev).last_seen == str(datetime(2026, 1, 3, tzinfo=timezone.utc))


def test_map_event_falls_back_to_the_series_count_when_the_top_level_is_unset():
    """events.k8s.io/v1 events fold repeats into `series.count`.

    The top-level `count` is unset on such an event; reading only that field
    showed a Warning that fired 42 times as "happened 0 times" — a fact we do
    not have. `count` is the apiserver's own number when it gives one.
    """
    ev = _event()
    ev.count = None
    ev.series = NS(count=42, last_observed_time=None)
    assert map_event(ev).count == 42


def test_map_event_prefers_the_top_level_count_over_the_series():
    """`count` is the apiserver's own number — the series is the fallback."""
    ev = _event()
    ev.count = 3
    ev.series = NS(count=42, last_observed_time=None)
    assert map_event(ev).count == 3


def test_map_event_with_no_times_or_object_maps_nulls_and_defaults():
    ev = _event()
    ev.last_timestamp = None
    ev.series = None
    ev.first_timestamp = None
    ev.involved_object = None
    ev.type = None
    ev.reason = None
    ev.message = None
    ev.metadata.namespace = None
    ev.count = None
    mapped = map_event(ev)
    assert mapped.last_seen is None
    assert mapped.first_seen is None
    assert (mapped.type, mapped.reason, mapped.message) == ("Normal", "", "")
    assert (mapped.namespace, mapped.involved_kind, mapped.involved_name, mapped.count) == ("", "", "", 0)


# ── batches ─────────────────────────────────────────────────────────────


def test_batch_mappers_stay_consistent_with_the_single_mappers():
    pods = map_pods_batch([_pod(), _pod()], cluster="prod")
    assert [p.cluster for p in pods] == ["prod", "prod"]

    n2 = _node()
    n2.metadata.name = "n2"
    nodes = map_nodes_batch([_node(), n2], pod_count_by_node={"n2": 5}, cluster="prod")
    # 没有这个节点的计数 = 没读到（None），不是 0 个 Pod。
    assert [n.pod_count for n in nodes] == [None, 5]

    ns = NS(metadata=NS(name="a", creation_timestamp=None, labels=None), status=NS(phase="Active"))
    assert map_namespaces_batch([ns], cluster="prod")[0].name == "a"


# ── invariants over unbounded input (seeded fuzz) ───────────────────────
# Hypothesis-free property checks: a fixed seed keeps them deterministic
# while still hammering the "never raise, never negative" contract that the
# crash shields depend on.


def test_parse_dt_and_age_never_raise_on_arbitrary_strings():
    rng = random.Random(20261102)
    alphabet = "0126-:TZ+., zZé\t\n{}[]\"'\\x1b"
    for _ in range(500):
        raw = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 24)))
        parsed = _parse_dt(raw)  # must never raise
        assert parsed is None or isinstance(parsed, datetime)
        age = _age_seconds(raw, _NOW)
        assert age is None or age >= 0


def test_age_seconds_is_monotone_for_ordered_timestamps():
    rng = random.Random(20261102)
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for seconds in rng.sample(range(0, 86_400 * 30), 100):
        older = base.timestamp() + seconds
        newer = older + 1
        assert _age_seconds(datetime.fromtimestamp(newer, tz=timezone.utc), _NOW) <= \
            _age_seconds(datetime.fromtimestamp(older, tz=timezone.utc), _NOW)


# ── Service / Endpoints mapper ──────────────────────────────────────────


def _service() -> NS:
    return NS(
        metadata=NS(
            name="web", namespace="default",
            creation_timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
            labels={"tier": "front"},
        ),
        spec=NS(
            type="ClusterIP", cluster_ip="10.96.0.10", external_ips=None,
            ports=[NS(name="http", port=80, target_port="8080",
                      protocol="TCP", node_port=None)],
            selector={"app": "web"},
        ),
    )


def _endpoints(addresses=None, not_ready=None) -> NS:
    """一个 Endpoints 对象的最小子集：一个 subset，带两种地址。"""
    subset = NS(
        addresses=[NS(ip=f"10.0.0.{i}") for i in range(addresses or 0)],
        not_ready_addresses=[NS(ip=f"10.0.1.{i}") for i in range(not_ready or 0)],
    )
    return NS(subsets=[subset] if (addresses or not_ready) else [])


def test_map_service_reads_ports_and_selector():
    from app.infrastructure.k8s.mapper.mappers import map_service

    svc = map_service(_service(), endpoint_count=2, cluster="prod")
    assert svc.name == "web"
    assert svc.namespace == "default"
    assert svc.type == "ClusterIP"
    assert svc.cluster_ip == "10.96.0.10"
    assert svc.selector == {"app": "web"}
    assert len(svc.ports) == 1
    assert svc.ports[0].port == 80
    # target_port 在 SDK 里可能是 int 或 str —— 我们统一成 str。
    assert svc.ports[0].target_port == "8080"
    assert svc.ports[0].protocol == "TCP"
    assert svc.endpoint_count == 2
    assert svc.cluster == "prod"


def test_map_service_defaults_the_endpoint_count_to_unreadable_not_zero():
    """不传 endpoint_count → None（没读到），**不是** 0。

    这是这个 mapper 最重要的一条：漏填时得到的是一句「不知道」，而不是
    「这个 Service 后面没有 Pod」这种假话。
    """
    from app.infrastructure.k8s.mapper.mappers import map_service

    svc = map_service(_service())
    assert svc.endpoint_count is None
    assert svc.not_ready_endpoint_count is None


def test_map_service_handles_a_headless_service_cluster_ip_none():
    """`clusterIP: None` 是 headless Service —— 合法且常见。"""
    from app.infrastructure.k8s.mapper.mappers import map_service

    raw = _service()
    raw.spec.cluster_ip = None
    svc = map_service(raw)
    assert svc.cluster_ip is None


def test_map_service_tolerates_a_missing_ports_list():
    """`spec.ports` 可以是 None（ExternalName 就是这样）—— 不能崩。"""
    from app.infrastructure.k8s.mapper.mappers import map_service

    raw = _service()
    raw.spec.ports = None
    raw.spec.selector = None
    svc = map_service(raw)
    assert svc.ports == ()
    assert svc.selector == {}


def test_endpoint_counts_counts_ready_and_not_ready_separately():
    from app.infrastructure.k8s.mapper.mappers import endpoint_counts

    assert endpoint_counts(_endpoints(addresses=3)) == (3, 0)
    assert endpoint_counts(_endpoints(addresses=2, not_ready=1)) == (2, 1)
    # subsets 为空 = 真的 0（读了，没有地址）—— 不是「读不到」。
    assert endpoint_counts(_endpoints()) == (0, 0)


def test_endpoint_counts_tolerates_missing_fields():
    from app.infrastructure.k8s.mapper.mappers import endpoint_counts

    # subsets 为 None、subset 里没有 addresses —— 都当 0，不崩。
    assert endpoint_counts(NS(subsets=None)) == (0, 0)
    assert endpoint_counts(NS(subsets=[NS(addresses=None, not_ready_addresses=None)])) == (0, 0)


def test_map_services_batch_attaches_counts_and_marks_unreadable():
    from app.infrastructure.k8s.mapper.mappers import map_services_batch

    a, b, c = _service(), _service(), _service()
    b.metadata.name = "api"
    c.metadata.name = "worker"

    out = map_services_batch(
        [a, b, c],
        endpoint_counts_by_service={("default", "web"): (3, 0), ("default", "api"): (0, 2)},
        endpoints_unreadable={("default", "worker")},
        endpoints_errors_by_service={("default", "worker"): "403 Forbidden"},
        cluster="prod",
    )
    by_name = {s.name: s for s in out}
    assert by_name["web"].endpoint_count == 3
    assert by_name["api"].endpoint_count == 0
    assert by_name["api"].not_ready_endpoint_count == 2
    # 读不到的那个：None + 原因带上。
    assert by_name["worker"].endpoint_count is None
    assert by_name["worker"].endpoints_error == "403 Forbidden"


# ── 工作负载 mapper ──────────────────────────────────────────────────────
#
# 四个 kind 在「能不能用」上是同一个形状 —— mapper 把字段名的差异（DaemonSet
# 用 desiredNumberScheduled 而不是 replicas）吃掉，判定层才不需要分叉。
# 这一组测试钉住两件事：字段对齐有没有错，以及 **None 会不会被变成 0**。


def _workload_obj(*, status: dict | None = None, replicas: int | None = 3,
                  images=("nginx:1.25",), conditions=None,
                  progress_deadline_seconds: int | None = None) -> NS:
    """一个工作负载对象的最小形状。`status=None` 表示 status 整个不存在
    —— 刚创建、controller 还没回填时就是这样。"""
    containers = [NS(image=i) for i in images] if images else []
    return NS(
        metadata=NS(
            name="web", namespace="default",
            creation_timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
            labels={"app": "web"},
        ),
        spec=NS(
            replicas=replicas,
            progress_deadline_seconds=progress_deadline_seconds,
            template=NS(spec=NS(containers=containers, init_containers=None)),
        ),
        status=status,
    )


def _status(**kw) -> NS:
    base = dict(
        ready_replicas=None, available_replicas=None, updated_replicas=None,
        conditions=[NS(type="Available", status="True", reason=None, message=None)],
    )
    base.update(kw)
    return NS(**base)


def test_map_workload_reads_a_deployment():
    from app.infrastructure.k8s.mapper.mappers import map_workload

    obj = _workload_obj(status=_status(
        ready_replicas=3, available_replicas=2, updated_replicas=1,
    ))
    w = map_workload(obj, kind="Deployment", cluster="prod", now=_NOW)
    assert w.kind == "Deployment"
    assert w.name == "web"
    assert w.namespace == "default"
    assert w.desired_replicas == 3
    assert w.ready_replicas == 3
    assert w.available_replicas == 2
    assert w.updated_replicas == 1
    assert w.images == ("nginx:1.25",)
    assert w.cluster == "prod"
    assert len(w.conditions) == 1
    assert w.conditions[0].type == "Available"


def test_map_workload_keeps_none_replicas_as_none_not_zero():
    """一个 controller 还没回填 status 的 Deployment：**没读到**，不是 0。

    这是这个 mapper 最重要的一条 —— 把 None 变成 0 就会说「这个 Deployment
    一个就绪的都没有」，而它其实只是刚创建。
    """
    from app.infrastructure.k8s.mapper.mappers import map_workload

    obj = _workload_obj(status=None)
    w = map_workload(obj, kind="Deployment", now=_NOW)
    assert w.desired_replicas == 3      # spec.replicas 是有的
    assert w.ready_replicas is None      # status 没有 → 没读到
    assert w.available_replicas is None
    assert w.updated_replicas is None


def test_map_workload_treats_an_explicit_zero_as_zero():
    """显式的 0 是**事实**（缩容到 0 了），不能被当成 None。"""
    from app.infrastructure.k8s.mapper.mappers import map_workload

    obj = _workload_obj(replicas=0, status=_status(
        ready_replicas=0, available_replicas=0, updated_replicas=0,
    ))
    w = map_workload(obj, kind="Deployment", now=_NOW)
    assert w.desired_replicas == 0
    assert w.ready_replicas == 0
    assert w.updated_replicas == 0


def test_map_workload_maps_a_daemonset_from_the_scheduled_counts():
    """DaemonSet 没有 `spec.replicas` —— 它的「期望」是节点数。

    混着用会得到一个永远读不到的 None（列表上就是「不知道」，不是「坏了」）。
    """
    from app.infrastructure.k8s.mapper.mappers import map_workload

    obj = _workload_obj(replicas=None, status=_status(
        desired_number_scheduled=5, number_ready=2, updated_number_scheduled=2,
        number_available=2,
    ))
    w = map_workload(obj, kind="DaemonSet", now=_NOW)
    assert w.desired_replicas == 5
    assert w.ready_replicas == 2
    assert w.updated_replicas == 2
    assert w.available_replicas == 2


def test_map_workload_collects_container_and_init_container_images():
    """检查器要看镜像名（tag `latest`、镜像仓库）—— init 容器也算。"""
    from app.infrastructure.k8s.mapper.mappers import map_workload

    obj = _workload_obj(status=_status(ready_replicas=3), images=("app:1.2",))
    obj.spec.template.spec.init_containers = [NS(image="busybox:latest")]
    w = map_workload(obj, kind="Deployment", now=_NOW)
    assert w.images == ("app:1.2", "busybox:latest")


def test_condition_status_stays_a_string_not_a_bool():
    """`status` 是 "True" / "False" / "Unknown" —— 转 bool 就分不出「否」
    与「没读到」。"""
    from app.infrastructure.k8s.mapper.mappers import map_workload

    obj = _workload_obj(status=_status(ready_replicas=3, conditions=[
        NS(type="Progressing", status="Unknown", reason="DeploymentPaused", message="paused"),
    ]))
    w = map_workload(obj, kind="Deployment", now=_NOW)
    assert w.conditions[0].status == "Unknown"
    assert w.conditions[0].reason == "DeploymentPaused"


def test_map_workloads_batch_is_one_now_for_all():
    from app.infrastructure.k8s.mapper.mappers import map_workloads_batch

    objs = [_workload_obj(status=_status(ready_replicas=3)) for _ in range(3)]
    out = map_workloads_batch(objs, kind="Deployment", cluster="prod")
    assert len(out) == 3
    assert all(w.age_seconds is not None and w.age_seconds >= 0 for w in out)


# ── Ingress / PVC / HPA mapper ───────────────────────────────────────────


def _ingress_obj(*, lb_ips=("1.2.3.4",), hosts=("web.example.com",),
                 class_name="nginx", ann=None) -> NS:
    entries = [NS(ip=ip, hostname=None) for ip in lb_ips]
    return NS(
        metadata=NS(name="web", namespace="default",
                    creation_timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    labels={}, annotations=ann),
        spec=NS(
            ingress_class_name=class_name,
            default_backend=None,
            tls=[NS(hosts=["web.example.com"])] if hosts else [],
            rules=[NS(host=h, http=NS(paths=[NS(
                path="/", backend=NS(service=NS(name="web", port=None)),
            )])) for h in hosts],
        ),
        status=NS(load_balancer=NS(ingress=entries)),
    )


def test_map_ingress_reads_ips_hosts_and_class():
    from app.infrastructure.k8s.mapper.mappers import map_ingress

    ing = map_ingress(_ingress_obj(), cluster="prod", now=_NOW)
    assert ing.name == "web"
    assert ing.class_name == "nginx"
    assert ing.load_balancer_ips == ("1.2.3.4",)
    assert ing.hosts == ("web.example.com",)
    assert ing.backend_services == ("web",)
    assert ing.tls_count == 1
    assert ing.cluster == "prod"


def test_map_ingress_falls_back_to_the_legacy_annotation():
    """`kubernetes.io/ingress.class` 是新字段出现前的老写法。"""
    from app.infrastructure.k8s.mapper.mappers import map_ingress

    ing = map_ingress(
        _ingress_obj(class_name=None, ann={"kubernetes.io/ingress.class": "traefik"}),
        now=_NOW,
    )
    assert ing.class_name == "traefik"


def test_map_ingress_with_no_status_marks_load_balancer_unreadable():
    """status 整个不存在 → `load_balancer_readable=False`，**不是**「读到空」。"""
    from app.infrastructure.k8s.mapper.mappers import map_ingress

    obj = _ingress_obj()
    obj.status = None
    ing = map_ingress(obj, now=_NOW)
    assert ing.load_balancer_readable is False
    assert ing.load_balancer_ips == ()


def test_map_ingress_uses_hostname_when_there_is_no_ip():
    """云厂商的 controller 给的是 hostname 而不是 ip。"""
    from app.infrastructure.k8s.mapper.mappers import map_ingress

    obj = _ingress_obj()
    obj.status = NS(load_balancer=NS(ingress=[NS(ip=None, hostname="abc.elb.amazonaws.com")]))
    ing = map_ingress(obj, now=_NOW)
    assert ing.load_balancer_ips == ("abc.elb.amazonaws.com",)


def _pvc_obj(*, phase="Bound", capacity="10Gi", request="10Gi",
             storage_class="standard", volume_name="pvc-abc") -> NS:
    return NS(
        metadata=NS(name="data", namespace="default",
                    creation_timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    labels={}),
        spec=NS(
            access_modes=["ReadWriteOnce"],
            storage_class_name=storage_class,
            volume_name=volume_name,
            resources=NS(requests={"storage": request}),
        ),
        status=NS(phase=phase, capacity={"storage": capacity}),
    )


def test_map_pvc_reads_phase_and_capacity():
    from app.infrastructure.k8s.mapper.mappers import map_pvc

    p = map_pvc(_pvc_obj(), cluster="prod", now=_NOW)
    assert p.phase == "Bound"
    assert p.capacity == "10Gi"
    assert p.storage_class_name == "standard"
    assert p.volume_name == "pvc-abc"
    assert p.access_modes == ("ReadWriteOnce",)


def test_map_pvc_falls_back_to_the_requested_capacity_when_unbound():
    """未绑定时 `status.capacity` 不存在 —— 取 `spec.resources.requests`。

    两者含义不同（请求 vs 分到），带上 phase 读者能看出是哪一种。
    """
    from app.infrastructure.k8s.mapper.mappers import map_pvc

    obj = _pvc_obj(phase="Pending", capacity=None, request="20Gi")
    obj.status.capacity = None
    p = map_pvc(obj, now=_NOW)
    assert p.phase == "Pending"
    assert p.capacity == "20Gi"


def test_map_pvc_missing_status_leaves_phase_empty_not_bound():
    """没 status 时 `phase` 是空串 —— **不是** Bound，也不是 Pending。"""
    from app.infrastructure.k8s.mapper.mappers import map_pvc

    obj = _pvc_obj()
    obj.status = None
    p = map_pvc(obj, now=_NOW)
    assert p.phase == ""
    assert p.capacity == "10Gi"  # 从 spec 的 requests 取


def _hpa_obj(*, current=3, desired=3, max_r=10, metrics=1,
             conditions=None) -> NS:
    return NS(
        metadata=NS(name="web", namespace="default",
                    creation_timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    labels={}),
        spec=NS(
            scale_target_ref=NS(kind="Deployment", name="web"),
            min_replicas=1, max_replicas=max_r,
        ),
        status=NS(
            current_replicas=current, desired_replicas=desired,
            current_metrics=None if metrics is None else [NS()] * metrics,
            conditions=conditions or [],
        ),
    )


def test_map_hpa_reads_target_and_replicas():
    from app.infrastructure.k8s.mapper.mappers import map_hpa

    h = map_hpa(_hpa_obj(), cluster="prod", now=_NOW)
    assert h.target_kind == "Deployment"
    assert h.target_name == "web"
    assert h.min_replicas == 1
    assert h.max_replicas == 10
    assert h.current_replicas == 3
    assert h.metrics_unavailable is False


def test_map_hpa_no_current_metrics_means_metrics_unavailable():
    from app.infrastructure.k8s.mapper.mappers import map_hpa

    h = map_hpa(_hpa_obj(metrics=0), now=_NOW)
    assert h.metrics_unavailable is True


def test_map_hpa_missing_current_metrics_field_is_none_not_true():
    """`currentMetrics` 字段不存在是「没读到」—— 不是「一个指标都读不到」。"""
    from app.infrastructure.k8s.mapper.mappers import map_hpa

    h = map_hpa(_hpa_obj(metrics=None), now=_NOW)
    assert h.metrics_unavailable is None


def test_map_hpa_missing_current_replicas_is_none_not_zero():
    from app.infrastructure.k8s.mapper.mappers import map_hpa

    h = map_hpa(_hpa_obj(current=None), now=_NOW)
    assert h.current_replicas is None


# ── 上一次退出：模型判断「为什么死」的唯一凭据 ──────────────────────────
#
# `lastState` 与 `exitCode` 此前整条链上都没有（mapper 不读、实体没有字段、
# AI 上下文不送）。于是 OOMKilled 的容器，模型看到的是
# 「terminated / reason=OOMKilled / restarts=7」——**看不到 137，也看不到上一轮
# 退出的原因**。读者问「为什么重启 7 次而现在还 terminated」，模型手里没有
# 任何能区分「启动失败」与「被内核杀掉」的字段。


def _terminated(reason="OOMKilled", exit_code=137, message="killed"):
    return NS(reason=reason, exit_code=exit_code, message=message,
              started_at=None, finished_at=None)


def test_map_pod_reads_the_exit_code_of_a_terminated_container():
    pod = _pod()
    pod.status.container_statuses = [
        NS(name="app", image="img:1", ready=False, restart_count=3,
           state=NS(running=None, waiting=None, terminated=_terminated()),
           last_state=None),
    ]
    c = map_pod(pod, now=_NOW).containers[0]
    assert c.exit_code == 137, "terminated 容器的退出码必须读出来"


def test_map_pod_reads_why_the_previous_instance_exited():
    """`lastState` 是「上一轮为什么死」—— 重启过的容器，根因在上一轮。"""
    pod = _pod()
    pod.status.container_statuses = [
        NS(name="app", image="img:1", ready=True, restart_count=2,
           state=NS(running=NS(started_at=datetime(2026, 1, 1, tzinfo=timezone.utc)),
                    waiting=None, terminated=None),
           last_state=NS(running=None, waiting=None,
                         terminated=_terminated("Error", 1, "config parse failed"))),
    ]
    c = map_pod(pod, now=_NOW).containers[0]
    assert c.last_state == "terminated"
    assert c.last_reason == "Error"
    assert c.last_exit_code == 1
    assert c.last_message == "config parse failed"


def test_a_container_that_never_ran_before_has_no_last_state():
    """从未重启过的容器**没有**上一轮 —— 那不是「上一轮状态未知」。"""
    pod = _pod()
    pod.status.container_statuses = [
        NS(name="app", image="img:1", ready=True, restart_count=0,
           state=NS(running=NS(started_at=datetime(2026, 1, 1, tzinfo=timezone.utc)),
                    waiting=None, terminated=None),
           last_state=NS(running=None, waiting=None, terminated=None)),
    ]
    c = map_pod(pod, now=_NOW).containers[0]
    assert c.last_state is None
    assert c.last_exit_code is None


def test_a_running_container_still_reports_the_previous_exit_code():
    """现在跑着、但重启过 —— 上一轮的退出码仍然要能读到。"""
    pod = _pod()
    pod.status.container_statuses = [
        NS(name="app", image="img:1", ready=True, restart_count=5,
           state=NS(running=NS(started_at=datetime(2026, 1, 1, tzinfo=timezone.utc)),
                    waiting=None, terminated=None),
           last_state=NS(running=None, waiting=None,
                         terminated=_terminated("OOMKilled", 137, "out of memory"))),
    ]
    c = map_pod(pod, now=_NOW).containers[0]
    assert c.last_exit_code == 137
    assert c.last_reason == "OOMKilled"


def test_a_missing_last_state_never_crashes_a_pod_list():
    """老 apiserver / 精简的 status 没有 `lastState` —— 不能让整个列表 500。"""
    pod = _pod()
    pod.status.container_statuses = [
        NS(name="app", image="img:1", ready=False, restart_count=0,
           state=NS(running=None, waiting=None, terminated=_terminated())),
    ]  # 注意：没有 last_state 这个属性
    c = map_pod(pod, now=_NOW).containers[0]
    assert c.last_state is None
    assert c.exit_code == 137


# ── 节点 taints：回答「为什么 Pod 没调度到这个节点」 ────────────────────
#
# 全仓 grep `taint` 零命中 —— 读者问「为什么我的 Pod 没调度到这个节点」，
# 答案（`node.kubernetes.io/unschedulable`、专用节点 taint、NoSchedule /
# NoExecute）模型一个字都看不到，只能靠 `pod_count` 猜。


def test_map_node_reads_taints():
    node = _node()
    node.spec = NS(taints=[
        NS(key="node.kubernetes.io/unschedulable", value=None, effect="NoSchedule"),
        NS(key="dedicated", value="gpu", effect="NoExecute"),
    ])
    mapped = map_node(node)
    assert len(mapped.taints) == 2
    assert mapped.taints[0].key == "node.kubernetes.io/unschedulable"
    assert mapped.taints[0].effect == "NoSchedule"
    assert mapped.taints[1].value == "gpu"


def test_map_node_without_taints_is_empty_not_unreadable():
    """没有 taint 是事实（普通节点就是这样），空元组。"""
    node = _node()
    node.spec = NS(taints=None)
    assert map_node(node).taints == ()


def test_map_node_survives_a_node_without_a_spec():
    """老 apiserver / 精简对象没有 `spec` —— 不能让整个节点列表 500。"""
    node = _node()
    assert map_node(node).taints == ()


def test_map_workload_reads_the_progress_deadline():
    """`progressDeadlineSeconds` —— 「多久算超时」的那个阈值。

    判定不靠它（判定看 controller 写的 ProgressDeadlineExceeded condition），
    但模型要靠它说出「超了多久」。
    """
    from app.infrastructure.k8s.mapper.mappers import map_workload

    obj = _workload_obj(progress_deadline_seconds=600, status=_status())
    w = map_workload(obj, kind="Deployment", now=_NOW)
    assert w.progress_deadline_seconds == 600


def test_a_kind_without_a_progress_deadline_keeps_none_not_zero():
    """StatefulSet / DaemonSet 没有这个字段 —— None，不是 0。"""
    from app.infrastructure.k8s.mapper.mappers import map_workload

    obj = _workload_obj(status=_status())
    w = map_workload(obj, kind="StatefulSet", now=_NOW)
    assert w.progress_deadline_seconds is None


def test_endpoint_addresses_are_read_not_just_counted():
    """地址列表，不只是地址数。

    「3 就绪 / 7 未就绪」能说「有没有冗余」，说不了「流量落到哪台机器上」——
    而 `kubectl get endpoints` 给的就是地址。模型要从「这个 Pod 的 IP 不在
    Service 的地址里」推出「它没被这个 Service 选中」。
    """
    from app.infrastructure.k8s.mapper.mappers import endpoint_addresses

    ready, not_ready = endpoint_addresses(_endpoints(addresses=2, not_ready=1))
    assert ready == ("10.0.0.0", "10.0.0.1")
    assert not_ready == ("10.0.1.0",)


def test_endpoint_addresses_tolerate_missing_fields():
    from app.infrastructure.k8s.mapper.mappers import endpoint_addresses

    assert endpoint_addresses(NS(subsets=None)) == ((), ())
    assert endpoint_addresses(
        NS(subsets=[NS(addresses=None, not_ready_addresses=None)]),
    ) == ((), ())
    # 没有 ip 的地址（只有 targetRef）不能编一个出来。
    assert endpoint_addresses(NS(subsets=[NS(addresses=[NS()], not_ready_addresses=None)])) == ((), ())
