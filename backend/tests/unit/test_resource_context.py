"""资源级 AI 上下文（跨资源证据分析）的组装。

与 `node_context.py` / `ai_context.py` 盯同一条纪律，每一条都对应一个
会说的假话：

1. **读不到不是 0。** `endpoint_count=None` 在提示里是 `unreadable`；
   关联 Pod 读不到是 `related_pods: unreadable` 并进 `unavailable`。
   写成 0 就是「这个 Service 后面没有 Pod」这种关于集群的假话。
2. **判定与服务同源。** verdict 全部复用 `domain/services/*_verdict.py`，
   这里不自写判定 —— 否则又是一个会漂的第二实现。
3. **顶层读取失败要冒泡，关联证据失败要降级。** 顶层列表读不到时整条
   路都不该有结果（由路由层 `k8s_call` 映射成 403/404/502）；关联的
   Pod / 事件 / 后端 Service 读不到只降级那一段，不拖垮整次组装。
"""
from __future__ import annotations

import pytest
from kubernetes.client.exceptions import ApiException

from app.application.services.resource_context import (
    RESOURCE_KINDS,
    build_resource_context,
)
from app.domain.entities.resources import (
    Container,
    HorizontalPodAutoscaler,
    Ingress,
    K8sEvent,
    PersistentVolumeClaim,
    Pod,
    Service,
    ServicePort,
    Workload,
    WorkloadCondition,
)
from app.domain.value_objects.primitives import LabelSelector


# ── 实体工厂 ─────────────────────────────────────────────────────────────


def _service(name: str = "web", **overrides) -> Service:
    base = dict(
        name=name, namespace="web", type="ClusterIP",
        cluster_ip="10.0.0.1", external_ips=(),
        ports=(ServicePort(name=None, port=80, target_port="8080",
                           protocol="TCP", node_port=None),),
        selector={"app": "web"}, age_seconds=3600,
        endpoint_count=2, not_ready_endpoint_count=0, endpoints_error=None,
    )
    base.update(overrides)
    return Service(**base)


def _pod(name: str = "web-abc", **overrides) -> Pod:
    ready = overrides.pop("ready", True)
    state = overrides.pop("state", "running")
    reason = overrides.pop("reason", None)
    restarts = overrides.pop("restarts", 0)
    base = dict(
        name=name, namespace="web", phase="Running", node="worker-1",
        pod_ip="10.1.0.5", age_seconds=100, created_at=None,
        labels={"app": "web"},
        containers=[Container(
            name="app", image="nginx:1.27", ready=ready, state=state,
            restart_count=restarts, reason=reason,
        )],
    )
    base.update(overrides)
    return Pod(**base)


def _workload(kind: str = "Deployment", name: str = "web", **overrides) -> Workload:
    base = dict(
        kind=kind, name=name, namespace="web",
        desired_replicas=3, ready_replicas=3,
        available_replicas=3, updated_replicas=3,
        conditions=(WorkloadCondition(
            type="Available", status="True",
            reason="MinimumReplicasAvailable", message="ReplicaSet is available",
        ),),
        images=("nginx:1.27",), age_seconds=3600,
        selector_labels={"app": "web"},
    )
    base.update(overrides)
    return Workload(**base)


def _ingress(name: str = "web", **overrides) -> Ingress:
    base = dict(
        name=name, namespace="web", class_name="nginx",
        load_balancer_ips=("1.2.3.4",), hosts=("a.example.com",),
        tls_count=0, backend_services=("web",), load_balancer_readable=True,
    )
    base.update(overrides)
    return Ingress(**base)


def _pvc(name: str = "data-web-0", **overrides) -> PersistentVolumeClaim:
    base = dict(
        name=name, namespace="web", phase="Bound", capacity="10Gi",
        access_modes=("ReadWriteOnce",), storage_class_name="standard",
        volume_name="pvc-123",
    )
    base.update(overrides)
    return PersistentVolumeClaim(**base)


def _hpa(name: str = "web", **overrides) -> HorizontalPodAutoscaler:
    base = dict(
        name=name, namespace="web", target_kind="Deployment", target_name="web",
        min_replicas=2, max_replicas=10, current_replicas=3, desired_replicas=3,
        metrics_unavailable=False,
    )
    base.update(overrides)
    return HorizontalPodAutoscaler(**base)


def _event(**overrides) -> K8sEvent:
    base = dict(
        name="web.17abcdef", namespace="web", type="Warning",
        reason="FailedScheduling", message="0/3 nodes are available",
        involved_kind="Service", involved_name="web", count=3,
        first_seen="2026-01-01T00:00:00Z", last_seen="2026-01-01T00:05:00Z",
    )
    base.update(overrides)
    return K8sEvent(**base)


class _FakeRepo:
    """鸭子类型的 K8sRepositoryPort，只带本模块用到的方法。"""

    def __init__(self, services=(), workloads=(), ingresses=(), pvcs=(),
                 hpas=(), pods=(), events=(), errors=None):
        self.services = list(services)
        self.workloads = list(workloads)
        self.ingresses = list(ingresses)
        self.pvcs = list(pvcs)
        self.hpas = list(hpas)
        self.pods = list(pods)
        self.events = list(events)
        self.errors = dict(errors or {})
        self.pod_calls: list[tuple] = []
        self.event_calls: list[tuple] = []

    def _maybe_raise(self, key: str) -> None:
        if key in self.errors:
            raise self.errors[key]

    async def list_services(self, cluster, namespace):
        self._maybe_raise("services")
        return list(self.services)

    async def list_workloads(self, cluster, namespace, kind):
        self._maybe_raise("workloads")
        return list(self.workloads)

    async def list_ingresses(self, cluster, namespace):
        self._maybe_raise("ingresses")
        return list(self.ingresses)

    async def list_pvcs(self, cluster, namespace):
        self._maybe_raise("pvcs")
        return list(self.pvcs)

    async def list_hpas(self, cluster, namespace):
        self._maybe_raise("hpas")
        return list(self.hpas)

    async def list_pods(self, cluster, namespace, label_selector, search, status):
        self._maybe_raise("pods")
        self.pod_calls.append((cluster, namespace, label_selector, search, status))
        return list(self.pods)

    async def list_events(self, cluster, namespace, involved_name, limit):
        self._maybe_raise("events")
        self.event_calls.append((cluster, namespace, involved_name, limit))
        return list(self.events)


# ── Service ──────────────────────────────────────────────────────────────


async def test_service_no_endpoints_prompt_has_count_and_bad_pod():
    """`endpoint_count: 0` 是**读到的事实**，坏 Pod 的 reason 原样带出。"""
    svc = _service(endpoint_count=0, not_ready_endpoint_count=1)
    bad = _pod("web-abc12", ready=False, state="waiting",
               reason="CrashLoopBackOff", restarts=3)
    ok = _pod("web-def34")
    repo = _FakeRepo(services=[svc], pods=[ok, bad], events=[_event()])
    ctx = await build_resource_context(repo, "Service", "web", "web", cluster="prod")

    assert ctx.found is True
    assert ctx.verdict_tone == "error"
    assert ctx.verdict_issue == "no_endpoints"
    assert "endpoint_count: 0" in ctx.prompt
    assert "web-abc12" in ctx.prompt
    assert "CrashLoopBackOff" in ctx.prompt
    # 坏的排在健康的前面（pod_verdict_rank 排序）。
    assert ctx.prompt.index("web-abc12") < ctx.prompt.index("web-def34")
    assert "matched: 2" in ctx.prompt
    assert "unhealthy: 1" in ctx.prompt
    # 提示头三行。
    assert ctx.prompt.startswith("# Resource: Service web/web")
    assert "# Cluster: prod" in ctx.prompt
    assert "# Verdict: error / no_endpoints" in ctx.prompt
    # selector 原样传给 list_pods；事件按目标名查、取 10 条。
    assert repo.pod_calls[0] == ("prod", "web", LabelSelector(pairs={"app": "web"}), None, None)
    assert repo.event_calls[0] == ("prod", "web", "web", 10)


async def test_service_endpoint_count_none_is_unreadable_not_zero():
    """`endpoint_count=None` + 关联 Pod 读失败 → 全写 unreadable，绝不写 0。"""
    svc = _service(endpoint_count=None, not_ready_endpoint_count=None,
                   endpoints_error="Endpoints read forbidden")
    repo = _FakeRepo(services=[svc], errors={"pods": ApiException(status=403)})
    ctx = await build_resource_context(repo, "Service", "web", "web")

    assert ctx.verdict_tone == "warning"
    assert ctx.verdict_issue == "endpoints_unreadable"
    assert "endpoint_count: unreadable" in ctx.prompt
    assert "endpoint_count: 0" not in ctx.prompt
    assert "related_pods: unreadable" in ctx.prompt
    assert ctx.unavailable == ["related_pods"]
    assert "# Could not read: related_pods" in ctx.prompt
    assert "endpoints_error: Endpoints read forbidden" in ctx.prompt
    assert "verdict_unknown_dimensions: endpoints" in ctx.prompt


async def test_top_level_list_failure_propagates():
    """顶层列表读不到 **不吞** —— 冒泡给路由层 k8s_call 去映射。"""
    repo = _FakeRepo(errors={"services": ApiException(status=403)})
    with pytest.raises(ApiException):
        await build_resource_context(repo, "Service", "web", "web")


async def test_events_failure_degrades_not_fails():
    svc = _service()
    repo = _FakeRepo(services=[svc], errors={"events": ApiException(status=403)})
    ctx = await build_resource_context(repo, "Service", "web", "web")
    assert ctx.found is True
    assert "events: unreadable" in ctx.prompt
    assert "events" in ctx.unavailable


# ── Ingress ──────────────────────────────────────────────────────────────


async def test_ingress_load_balancer_unreadable_versus_empty():
    """读不到地址 ≠ 读到空地址。空地址才是 `no_load_balancer`。"""
    unreadable = _ingress(load_balancer_readable=False, load_balancer_ips=())
    ctx = await build_resource_context(_FakeRepo(ingresses=[unreadable]),
                                       "Ingress", "web", "web")
    assert "load_balancer_ips: unreadable" in ctx.prompt
    assert ctx.verdict_tone == "warning"

    empty = _ingress(load_balancer_ips=())
    ctx2 = await build_resource_context(_FakeRepo(ingresses=[empty]),
                                        "Ingress", "web", "web")
    assert ctx2.verdict_tone == "error"
    assert ctx2.verdict_issue == "no_load_balancer"


async def test_ingress_backend_services_evidence():
    """后端 Service 的证据：在列出的写 endpoint_count 与 verdict，不在的写 not found。"""
    ing = _ingress(backend_services=("web", "ghost"))
    svc = _service(endpoint_count=2)
    ctx = await build_resource_context(
        _FakeRepo(ingresses=[ing], services=[svc]), "Ingress", "web", "web",
    )
    assert "- web: endpoint_count=2" in ctx.prompt
    assert "verdict: success / none" in ctx.prompt
    assert "ghost: not found in namespace 'web'" in ctx.prompt


async def test_ingress_backend_services_failure_degrades():
    ing = _ingress(backend_services=("web",))
    repo = _FakeRepo(ingresses=[ing], errors={"services": ApiException(status=403)})
    ctx = await build_resource_context(repo, "Ingress", "web", "web")
    assert ctx.found is True
    assert "backend_services: unreadable" in ctx.prompt
    assert "backend_services" in ctx.unavailable


# ── Workload ─────────────────────────────────────────────────────────────


async def test_workload_partial_ready():
    w = _workload(desired_replicas=3, ready_replicas=2,
                  available_replicas=2, updated_replicas=2)
    ctx = await build_resource_context(_FakeRepo(workloads=[w]),
                                       "Deployment", "web", "web")
    assert ctx.verdict_tone == "warning"
    assert ctx.verdict_issue == "partial_ready"
    assert "desired_replicas: 3" in ctx.prompt
    assert "ready_replicas: 2" in ctx.prompt
    assert "conditions:" in ctx.prompt
    assert "Available status=True" in ctx.prompt


async def test_workload_scaled_to_zero_is_success():
    """缩容到 0 是有意的 —— 不是 none_ready，也不是把缺失的 ready 当 0。"""
    zero = _workload(desired_replicas=0, ready_replicas=None,
                     available_replicas=None, updated_replicas=None)
    ctx = await build_resource_context(_FakeRepo(workloads=[zero]),
                                       "Deployment", "web", "web")
    assert ctx.verdict_tone == "success"
    assert ctx.verdict_issue is None
    assert "desired_replicas: 0" in ctx.prompt
    assert "ready_replicas: unreadable" in ctx.prompt


async def test_workload_empty_selector_says_unavailable_not_zero_pods():
    """没有 selector 时不能装作「匹配到 0 个 Pod」，也不能去调 list_pods。"""
    w = _workload(selector_labels={})
    repo = _FakeRepo(workloads=[w], pods=[_pod()])
    ctx = await build_resource_context(repo, "StatefulSet", "web", "web")
    assert "selector unavailable (cannot match pods without selector)" in ctx.prompt
    assert repo.pod_calls == []
    assert ctx.unavailable == []


# ── 其它 kind / 通用 ─────────────────────────────────────────────────────


async def test_not_found_returns_found_false_with_note():
    ctx = await build_resource_context(_FakeRepo(services=[]),
                                       "Service", "web", "missing")
    assert ctx.found is False
    assert ctx.verdict_tone == ""
    assert ctx.verdict_issue is None
    assert ctx.unavailable == ["not found in namespace 'web'"]
    assert "not found in namespace 'web'" in ctx.prompt
    assert ctx.prompt.startswith("# Resource: Service web/missing")


async def test_pvc_and_hpa_sections():
    ctx = await build_resource_context(_FakeRepo(pvcs=[_pvc()]),
                                       "PVC", "web", "data-web-0")
    assert ctx.verdict_tone == "success"
    assert "phase: Bound" in ctx.prompt
    assert "storage_class_name: standard" in ctx.prompt

    hpa = _hpa(metrics_unavailable=True)
    ctx2 = await build_resource_context(_FakeRepo(hpas=[hpa]),
                                        "HPA", "web", "web")
    assert ctx2.verdict_tone == "error"
    assert ctx2.verdict_issue == "metrics_unavailable"
    assert "metrics_unavailable: true" in ctx2.prompt
    assert "target: Deployment/web" in ctx2.prompt
    assert "min_replicas: 2" in ctx2.prompt


async def test_unknown_kind_raises_value_error():
    with pytest.raises(ValueError):
        await build_resource_context(_FakeRepo(), "Pod", "web", "web")


def test_resource_kinds_whitelist_is_exact_case():
    assert RESOURCE_KINDS == (
        "Service", "Ingress", "Deployment", "StatefulSet",
        "DaemonSet", "ReplicaSet", "PVC", "HPA",
    )


@pytest.mark.asyncio
async def test_related_pods_are_filtered_by_selector_even_if_repo_returns_unfiltered():
    """纵深防御：即使 repo.list_pods 返回了不符合 selector 的 Pod，也必须本地过滤。"""
    from app.domain.entities.resources import Pod, Container

    bad_other_app = Pod(
        name="checkout-oom", namespace="prod", phase="Running", node="n1",
        pod_ip="10.0.0.9", age_seconds=60, created_at=None,
        labels={"app": "checkout"},
        containers=[Container(name="app", image="img", ready=False, state="waiting", restart_count=99, reason="OOMKilled")],
    )
    good_pod = Pod(
        name="api-ok", namespace="prod", phase="Running", node="n1",
        pod_ip="10.0.0.10", age_seconds=60, created_at=None,
        labels={"app": "api", "extra": "yes"},
        containers=[Container(name="app", image="img", ready=True, state="running", restart_count=0)],
    )
    wrong_ns_pod = Pod(
        name="api-other-ns", namespace="other", phase="Running", node="n1",
        pod_ip="10.0.0.11", age_seconds=60, created_at=None,
        labels={"app": "api"},
        containers=[],
    )

    class R:
        async def list_services(self, cluster, namespace):
            from app.domain.entities.resources import Service
            return [Service(
                name="api", namespace="prod", type="ClusterIP", cluster_ip="10.96.0.1",
                external_ips=(), ports=(), selector={"app": "api"}, age_seconds=10,
                endpoint_count=1,
            )]
        async def list_pods(self, cluster, namespace, label_selector, search, status):
            return [bad_other_app, good_pod, wrong_ns_pod]
        async def list_events(self, cluster, namespace, involved_name, limit):
            return []

    ctx = await build_resource_context(R(), "Service", "prod", "api", cluster="c1")
    assert "api-ok" in ctx.prompt
    assert "checkout-oom" not in ctx.prompt, "其它 app 的 OOM Pod 被当成目标 Service 的关联证据"
    assert "api-other-ns" not in ctx.prompt, "其它命名空间的同名 Pod 泄漏进证据"
    assert "matched: 1" in ctx.prompt


# ── 采样时刻与截断标记（08-P3-2 / 08-P3-3）───────────────────────────────


async def test_resource_context_states_when_it_was_read():
    repo = _FakeRepo(services=[_service()], pods=[_pod()], events=[_event()])
    ctx = await build_resource_context(
        repo, "Service", "web", "web", cluster="prod",
        as_of="2026-12-25T08:00:00.000Z",
    )
    assert "# As of: 2026-12-25T08:00:00.000Z" in ctx.prompt
    # 前两行仍是 Resource / Cluster，Verdict 还在第 3 行（集成测试按索引取）。
    lines = ctx.prompt.splitlines()
    assert lines[0].startswith("# Resource:")
    assert lines[2].startswith("# Verdict:")


async def test_related_pods_are_marked_when_truncated():
    from app.application.services.resource_context import MAX_RELATED_PODS

    pods = [_pod(f"web-{i:02d}") for i in range(MAX_RELATED_PODS + 3)]
    repo = _FakeRepo(services=[_service()], pods=pods, events=[])
    ctx = await build_resource_context(repo, "Service", "web", "web", cluster="prod")
    assert (
        f"## Related pods (selector match) (showing {MAX_RELATED_PODS} of {MAX_RELATED_PODS + 3})"
        in ctx.prompt
    )


async def test_events_capped_note_when_hit_the_limit():
    from app.application.services.resource_context import EVENT_LIMIT

    events = [_event(name=f"e{i}") for i in range(EVENT_LIMIT)]
    repo = _FakeRepo(services=[_service()], pods=[], events=events)
    ctx = await build_resource_context(repo, "Service", "web", "web", cluster="prod")
    assert f"- note: capped at the {EVENT_LIMIT} most recent events" in ctx.prompt
    # 不足上限时不多写一句关于截断的话。
    short = _FakeRepo(services=[_service()], pods=[], events=[_event()])
    assert "capped at" not in (
        await build_resource_context(short, "Service", "web", "web", cluster="prod")
    ).prompt


# ── Ingress 后端 Service：与 Service 自身诊断同一口径 ───────────────────
#
# `_service_section`（Service 自己的诊断）送 `endpoint_count` **与**
# `not_ready_endpoint_count`，而 `_backend_services`（Ingress 的后端）只送前者。
# 于是同一个 Service 在两条路上口径不同：一个「3 就绪 + 7 未就绪」的 Service，
# 走 Ingress 那条时模型只看到 `endpoint_count=3` 与 `verdict: success`，
# 会答「后端正常」—— 而一半 Pod 没就绪。


async def test_ingress_backend_reports_not_ready_endpoints():
    svc = _service(name="web", endpoint_count=3, not_ready_endpoint_count=7)
    ctx = await build_resource_context(
        _FakeRepo(ingresses=[_ingress(backend_services=("web",))], services=[svc]),
        kind="Ingress", cluster="prod", namespace="web", name="web",
    )
    assert "not_ready_endpoint_count=7" in ctx.prompt, (
        "Ingress 后端必须送未就绪端点数 —— 否则「3 就绪 + 7 未就绪」会被读成正常"
    )


async def test_ingress_backend_reports_an_unreadable_endpoint_count():
    """读不到是 `unreadable`，不是 0 —— 与 Service 自身那条同一条纪律。"""
    svc = _service(name="web", endpoint_count=None, not_ready_endpoint_count=None)
    ctx = await build_resource_context(
        _FakeRepo(ingresses=[_ingress(backend_services=("web",))], services=[svc]),
        kind="Ingress", cluster="prod", namespace="web", name="web",
    )
    assert "endpoint_count=unreadable" in ctx.prompt


async def test_ingress_backend_reports_a_missing_service():
    """后端 Service 不存在 —— 那是最常见的 Ingress 502 原因之一。"""
    ctx = await build_resource_context(
        _FakeRepo(ingresses=[_ingress(backend_services=("gone",))], services=[]),
        kind="Ingress", cluster="prod", namespace="web", name="web",
    )
    assert "not found" in ctx.prompt


async def test_service_prompt_names_the_endpoint_addresses():
    """地址本身，不只是数量。

    「3 就绪」能说「有没有冗余」，说不了「流量落到哪台机器上」—— 模型要从
    「这个 Pod 的 IP 不在 Service 的地址里」推出「它没被这个 Service 选中」，
    得先看得见地址。
    """
    svc = _service(
        endpoint_count=2, not_ready_endpoint_count=1,
        ready_endpoint_addresses=("10.0.0.7", "10.0.0.8"),
        not_ready_endpoint_addresses=("10.0.1.9",),
    )
    repo = _FakeRepo(services=[svc], pods=[_pod("web-abc12")], events=[])
    ctx = await build_resource_context(repo, "Service", "web", "web", cluster="prod")

    assert "ready_endpoint_addresses: 10.0.0.7, 10.0.0.8" in ctx.prompt
    assert "not_ready_endpoint_addresses: 10.0.1.9" in ctx.prompt


async def test_a_service_without_addresses_omits_the_line():
    """没有地址时不写一行空的 —— 一行空的不是事实。"""
    svc = _service(endpoint_count=0, not_ready_endpoint_count=0)
    repo = _FakeRepo(services=[svc], pods=[], events=[])
    ctx = await build_resource_context(repo, "Service", "web", "web", cluster="prod")

    assert "ready_endpoint_addresses" not in ctx.prompt
    assert "not_ready_endpoint_addresses" not in ctx.prompt
