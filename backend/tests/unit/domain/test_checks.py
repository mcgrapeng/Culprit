import pytest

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
from app.domain.services.checks.registry import ALL_RULES, run
from app.domain.services.checks.helpers import image_tag, selector_matches


# ── fixtures ─────────────────────────────────────────────────────────────


def container(**over) -> ContainerFacts:
    base = dict(
        name="app", image="nginx:1.25",
        has_readiness_probe=True, has_liveness_probe=True,
        cpu_request="100m", memory_request="128Mi",
        cpu_limit="500m", memory_limit="512Mi",
        read_only_root_fs=True,
    )
    base.update(over)
    return ContainerFacts(**base)


def workload(**over) -> WorkloadFacts:
    base = dict(
        kind="Deployment", name="web", namespace="default",
        desired_replicas=3, ready_replicas=3,
        selector_labels={"app": "web"},
        pod_labels={"app": "web"},
        containers=(container(),),
        automount_sa_token=False,
        service_account_name="web",
    )
    base.update(over)
    return WorkloadFacts(**base)


def pod(name="web-1", namespace="default", labels=None, **over) -> Pod:
    return Pod(
        name=name, namespace=namespace, phase="Running", node="n1",
        pod_ip="10.0.0.1", age_seconds=60, created_at=None,
        labels=labels if labels is not None else {"app": "web"},
        **over,
    )


def service(name="web", namespace="default", **over) -> Service:
    base = dict(
        type="ClusterIP", cluster_ip="10.96.0.10", external_ips=(),
        ports=(), selector={"app": "web"}, age_seconds=60,
        endpoint_count=1,
    )
    base.update(over)
    return Service(name=name, namespace=namespace, **base)


def ingress(name="web", namespace="default", **over) -> Ingress:
    base = dict(
        class_name="nginx", load_balancer_ips=("1.2.3.4",),
        hosts=("web.example.com",), tls_count=1,
        backend_services=("web",), load_balancer_readable=True,
    )
    base.update(over)
    return Ingress(name=name, namespace=namespace, **base)


def pvc(name="data", namespace="default", **over) -> PersistentVolumeClaim:
    base = dict(phase="Bound", capacity="10Gi",
                storage_class_name="standard")
    base.update(over)
    return PersistentVolumeClaim(name=name, namespace=namespace, **base)


def hpa(name="web", namespace="default", **over) -> HorizontalPodAutoscaler:
    base = dict(
        target_kind="Deployment", target_name="web",
        min_replicas=1, max_replicas=10,
        current_replicas=3, desired_replicas=3,
        metrics_unavailable=False,
    )
    base.update(over)
    return HorizontalPodAutoscaler(name=name, namespace=namespace, **base)


def pdb(name="web-pdb", namespace="default", **over) -> PodDisruptionBudgetFacts:
    base = dict(selector_labels={"app": "web"}, expected_pods=3,
                current_healthy=3, min_available="2")
    base.update(over)
    return PodDisruptionBudgetFacts(name=name, namespace=namespace, **base)


def netpol(name="web-np", namespace="default", **over) -> NetworkPolicyFacts:
    base = dict(pod_selector_labels={"app": "web"},
                policy_types=("Ingress",), ingress_rule_count=1,
                egress_rule_count=0)
    base.update(over)
    return NetworkPolicyFacts(name=name, namespace=namespace, **base)


def node(name="n1", **over) -> Node:
    base = dict(
        status="Ready", roles=("worker",), kubelet_version="v1.29.0",
        os_image="linux", cpu_capacity="8", memory_capacity="32Gi",
        cpu_allocatable="8", memory_allocatable="32Gi",
        pod_count=10, age_seconds=60,
    )
    base.update(over)
    return Node(name=name, **base)


# ── the meta-rule: every rule has both a positive and a negative fixture ─

# 每条规则的「正例快照」（必须报出发现）与「反例快照」（不得报出）。
# 缺任何一条 → test_every_rule_has_both_fixtures 红。这就是契约里
# 「每条至少 1 组 fixture 正反例」的强制执行处。
POSITIVE: dict[str, ClusterSnapshot] = {
    "workload.no_readiness_probe": ClusterSnapshot(
        workloads=(workload(containers=(container(has_readiness_probe=False),)),)),
    "workload.no_liveness_probe": ClusterSnapshot(
        workloads=(workload(containers=(container(has_liveness_probe=False),)),)),
    "workload.no_cpu_request": ClusterSnapshot(
        workloads=(workload(containers=(container(cpu_request=None),)),)),
    "workload.no_memory_request": ClusterSnapshot(
        workloads=(workload(containers=(container(memory_request=None),)),)),
    "workload.no_cpu_limit": ClusterSnapshot(
        workloads=(workload(containers=(container(cpu_limit=None),)),)),
    "workload.no_memory_limit": ClusterSnapshot(
        workloads=(workload(containers=(container(memory_limit=None),)),)),
    "workload.image_latest_tag": ClusterSnapshot(
        workloads=(workload(containers=(container(image="nginx:latest"),)),)),
    "workload.privileged_container": ClusterSnapshot(
        workloads=(workload(containers=(container(privileged=True),)),)),
    "workload.privilege_escalation_allowed": ClusterSnapshot(
        workloads=(workload(containers=(container(allow_privilege_escalation=True),)),)),
    "workload.root_user": ClusterSnapshot(
        workloads=(workload(containers=(container(run_as_root=True),)),)),
    "workload.writable_root_fs": ClusterSnapshot(
        workloads=(workload(containers=(container(read_only_root_fs=False),)),)),
    "workload.host_network": ClusterSnapshot(
        workloads=(workload(host_network=True),)),
    "workload.host_pid": ClusterSnapshot(
        workloads=(workload(host_pid=True),)),
    "workload.host_ipc": ClusterSnapshot(
        workloads=(workload(host_ipc=True),)),
    "workload.automount_sa_token": ClusterSnapshot(
        workloads=(workload(automount_sa_token=True,
                            service_account_name=None),)),
    "workload.single_replica_no_pdb": ClusterSnapshot(
        workloads=(workload(desired_replicas=1),)),
    "service.selector_empty": ClusterSnapshot(
        services=(service(selector={}, endpoint_count=0),)),
    "service.selector_matches_nothing": ClusterSnapshot(
        services=(service(selector={"app": "nope"}),),
        pods=(pod(),)),
    "service.no_ready_endpoints": ClusterSnapshot(
        services=(service(endpoint_count=0),)),
    "service.external_ips": ClusterSnapshot(
        services=(service(external_ips=("203.0.113.5",)),)),
    "ingress.no_load_balancer": ClusterSnapshot(
        ingresses=(ingress(load_balancer_ips=()),)),
    "ingress.no_class": ClusterSnapshot(ingresses=(ingress(class_name=None),)),
    "ingress.missing_backend": ClusterSnapshot(
        ingresses=(ingress(backend_services=("ghost",)),),
        services=(service(),)),
    "ingress.no_tls": ClusterSnapshot(ingresses=(ingress(tls_count=0),)),
    "pvc.pending": ClusterSnapshot(pvcs=(pvc(phase="Pending"),)),
    "pvc.lost": ClusterSnapshot(pvcs=(pvc(phase="Lost"),)),
    "pvc.no_storage_class": ClusterSnapshot(pvcs=(pvc(storage_class_name=None),)),
    "hpa.metrics_unavailable": ClusterSnapshot(
        hpas=(hpa(metrics_unavailable=True),)),
    "hpa.at_max_replicas": ClusterSnapshot(
        hpas=(hpa(current_replicas=10, max_replicas=10),)),
    "hpa.min_equals_max": ClusterSnapshot(
        hpas=(hpa(min_replicas=2, max_replicas=2),)),
    "cluster.namespace_without_netpol": ClusterSnapshot(
        pods=(pod(),), namespaces=(Namespace("default", "Active", {}, 60),)),
    "cluster.netpol_selects_nothing": ClusterSnapshot(
        pods=(pod(),), network_policies=(netpol(pod_selector_labels={"app": "nope"}),)),
    "cluster.netpol_deny_all": ClusterSnapshot(
        pods=(pod(),), network_policies=(netpol(ingress_rule_count=0),)),
    "cluster.pdb_selects_nothing": ClusterSnapshot(
        pdbs=(pdb(expected_pods=0),)),
    "cluster.pdb_blocks_eviction": ClusterSnapshot(
        pdbs=(pdb(current_healthy=2, min_available="2"),)),
    "cluster.deprecated_api_served": ClusterSnapshot(
        deprecated_api_served=("extensions/v1beta1",)),
    "node.not_ready": ClusterSnapshot(
        nodes=(node(status="NotReady", not_ready_reason="KubeletNotReady"),)),
    "node.pressure": ClusterSnapshot(nodes=(node(memory_pressure=True),)),
}

# 反例：与正例只差那一处，其余全同 —— 这样「反例通过」不是因为它空。
NEGATIVE: dict[str, ClusterSnapshot] = {
    "workload.no_readiness_probe": ClusterSnapshot(workloads=(workload(),)),
    "workload.no_liveness_probe": ClusterSnapshot(workloads=(workload(),)),
    "workload.no_cpu_request": ClusterSnapshot(workloads=(workload(),)),
    "workload.no_memory_request": ClusterSnapshot(workloads=(workload(),)),
    "workload.no_cpu_limit": ClusterSnapshot(workloads=(workload(),)),
    "workload.no_memory_limit": ClusterSnapshot(workloads=(workload(),)),
    "workload.image_latest_tag": ClusterSnapshot(workloads=(workload(),)),
    "workload.privileged_container": ClusterSnapshot(workloads=(workload(),)),
    "workload.privilege_escalation_allowed": ClusterSnapshot(workloads=(workload(),)),
    "workload.root_user": ClusterSnapshot(workloads=(workload(),)),
    "workload.writable_root_fs": ClusterSnapshot(workloads=(workload(),)),
    "workload.host_network": ClusterSnapshot(workloads=(workload(),)),
    "workload.host_pid": ClusterSnapshot(workloads=(workload(),)),
    "workload.host_ipc": ClusterSnapshot(workloads=(workload(),)),
    "workload.automount_sa_token": ClusterSnapshot(workloads=(workload(),)),
    "workload.single_replica_no_pdb": ClusterSnapshot(
        workloads=(workload(desired_replicas=1),), pdbs=(pdb(),)),
    "service.selector_empty": ClusterSnapshot(services=(service(),)),
    "service.selector_matches_nothing": ClusterSnapshot(
        services=(service(),), pods=(pod(),)),
    "service.no_ready_endpoints": ClusterSnapshot(services=(service(),)),
    "service.external_ips": ClusterSnapshot(services=(service(),)),
    "ingress.no_load_balancer": ClusterSnapshot(ingresses=(ingress(),)),
    "ingress.no_class": ClusterSnapshot(ingresses=(ingress(),)),
    "ingress.missing_backend": ClusterSnapshot(
        ingresses=(ingress(),), services=(service(),)),
    "ingress.no_tls": ClusterSnapshot(ingresses=(ingress(),)),
    "pvc.pending": ClusterSnapshot(pvcs=(pvc(),)),
    "pvc.lost": ClusterSnapshot(pvcs=(pvc(),)),
    "pvc.no_storage_class": ClusterSnapshot(pvcs=(pvc(),)),
    "hpa.metrics_unavailable": ClusterSnapshot(hpas=(hpa(),)),
    "hpa.at_max_replicas": ClusterSnapshot(hpas=(hpa(),)),
    "hpa.min_equals_max": ClusterSnapshot(hpas=(hpa(),)),
    "cluster.namespace_without_netpol": ClusterSnapshot(
        pods=(pod(),), network_policies=(netpol(),)),
    "cluster.netpol_selects_nothing": ClusterSnapshot(
        pods=(pod(),), network_policies=(netpol(),)),
    "cluster.netpol_deny_all": ClusterSnapshot(
        pods=(pod(),), network_policies=(netpol(),)),
    "cluster.pdb_selects_nothing": ClusterSnapshot(pdbs=(pdb(),)),
    "cluster.pdb_blocks_eviction": ClusterSnapshot(pdbs=(pdb(),)),
    "cluster.deprecated_api_served": ClusterSnapshot(deprecated_api_served=()),
    "node.not_ready": ClusterSnapshot(nodes=(node(),)),
    "node.pressure": ClusterSnapshot(nodes=(node(),)),
}


def ids_in(snap: ClusterSnapshot) -> set[str]:
    return {r.rule_id for r in run(snap)}


def test_the_rule_set_has_at_least_thirty_rules():
    assert len(ALL_RULES) >= 30, f"only {len(ALL_RULES)} rules"


def test_rule_ids_are_unique():
    ids = [r.id for r in ALL_RULES]
    assert len(set(ids)) == len(ids)


def test_every_rule_has_both_fixtures():
    """契约：「每条规则至少 1 组 fixture 正反例」。

    缺哪条就红，并且报出名字 —— 这一条比逐个规则写断言更能防「加了规则
    忘了测」。
    """
    ids = {r.id for r in ALL_RULES}
    missing_pos = sorted(ids - POSITIVE.keys())
    missing_neg = sorted(ids - NEGATIVE.keys())
    assert missing_pos == [], f"rules without a positive fixture: {missing_pos}"
    assert missing_neg == [], f"rules without a negative fixture: {missing_neg}"
    extra = sorted((POSITIVE.keys() | NEGATIVE.keys()) - ids)
    assert extra == [], f"fixtures for rules that do not exist: {extra}"


@pytest.mark.parametrize("rule_id", sorted(POSITIVE.keys()))
def test_rule_fires_on_its_positive_fixture(rule_id: str):
    assert rule_id in ids_in(POSITIVE[rule_id]), (
        f"{rule_id} did not fire on its positive fixture"
    )


@pytest.mark.parametrize("rule_id", sorted(NEGATIVE.keys()))
def test_rule_stays_quiet_on_its_negative_fixture(rule_id: str):
    assert rule_id not in ids_in(NEGATIVE[rule_id]), (
        f"{rule_id} fired on its negative fixture"
    )


def test_the_findings_are_ordered_most_severe_first():
    snap = ClusterSnapshot(
        workloads=(workload(containers=(container(privileged=True),)),),
        pvcs=(pvc(phase="Pending"),),
        nodes=(node(memory_pressure=True),),
    )
    sev = [r.severity for r in run(snap)]
    ranks = [s.rank for s in sev]
    assert ranks == sorted(ranks)


def test_an_empty_snapshot_produces_no_findings():
    assert run(ClusterSnapshot()) == []


# ── the rules that are easy to get wrong ────────────────────────────────


class TestImageTag:
    def test_a_registry_port_is_not_a_tag(self):
        # `registry:5000/nginx` 里的冒号是端口 —— 说成 latest 是假阳性。
        assert image_tag("registry:5000/nginx") is None
        assert image_tag("registry:5000/nginx:1.25") == "1.25"

    def test_explicit_latest_is_latest(self):
        assert image_tag("nginx:latest") == "latest"

    def test_a_digest_is_not_missing_a_tag(self):
        # "" 不是 None：钉了 digest 的镜像是这些写法里最稳的。
        assert image_tag("nginx@sha256:abc") == ""

    def test_digest_pinned_image_is_not_flagged(self):
        snap = ClusterSnapshot(workloads=(workload(
            containers=(container(image="nginx@sha256:abc"),)),))
        assert "workload.image_latest_tag" not in ids_in(snap)

    def test_missing_tag_is_flagged(self):
        snap = ClusterSnapshot(workloads=(workload(
            containers=(container(image="nginx"),)),))
        assert "workload.image_latest_tag" in ids_in(snap)


class TestEmptySelectorIsNotAlwaysAMatch:
    def test_an_empty_selector_with_no_endpoints_selects_nothing_on_a_service(self):
        # selector 为空且读到的地址数是 0 —— 这个 Service 后面确实什么都没有。
        snap = ClusterSnapshot(services=(service(selector={}, endpoint_count=0),))
        assert "service.selector_empty" in ids_in(snap)

    def test_a_selectorless_service_with_manual_endpoints_is_not_flagged(self):
        """手写 Endpoints 的 Service 不是缺陷（与 service_verdict 同口径）。"""
        snap = ClusterSnapshot(services=(service(selector={}, endpoint_count=2),))
        assert "service.selector_empty" not in ids_in(snap)

    def test_unreadable_endpoints_are_not_zero_endpoints(self):
        snap = ClusterSnapshot(services=(service(selector={}, endpoint_count=None),))
        assert "service.selector_empty" not in ids_in(snap)

    def test_externalname_is_exempt(self):
        snap = ClusterSnapshot(services=(
            service(type="ExternalName", selector={}, endpoint_count=0),))
        assert "service.selector_empty" not in ids_in(snap)

    def test_selector_must_match_every_key_value(self):
        assert selector_matches({"app": "web"}, {"app": "web", "tier": "fe"})
        assert not selector_matches({"app": "web"}, {"app": "api"})
        assert selector_matches({}, {"app": "web"})


class TestReadNotRead:
    def test_a_missing_service_list_is_not_every_backend_missing(self):
        # 快照里没有 Service 列表 → 「读不到」，不是「后端都不存在」。
        snap = ClusterSnapshot(ingresses=(ingress(backend_services=("ghost",)),))
        assert "ingress.missing_backend" not in ids_in(snap)

    def test_a_missing_pod_list_is_not_every_selector_empty(self):
        snap = ClusterSnapshot(services=(service(selector={"app": "nope"}),))
        assert "service.selector_matches_nothing" not in ids_in(snap)

    def test_unreadable_load_balancer_is_not_a_missing_one(self):
        snap = ClusterSnapshot(ingresses=(
            ingress(load_balancer_ips=(), load_balancer_readable=False),))
        assert "ingress.no_load_balancer" not in ids_in(snap)

    def test_unreadable_endpoint_count_is_not_zero(self):
        snap = ClusterSnapshot(services=(service(endpoint_count=None),))
        assert "service.no_ready_endpoints" not in ids_in(snap)

    def test_unknown_deprecated_apis_is_not_an_empty_list(self):
        # None = 没读到 discovery —— 不能当「没有废弃 API」。
        snap = ClusterSnapshot(deprecated_api_served=None)
        assert "cluster.deprecated_api_served" not in ids_in(snap)

    def test_desired_replicas_none_skips_the_single_replica_rule(self):
        snap = ClusterSnapshot(workloads=(workload(desired_replicas=None),))
        assert "workload.single_replica_no_pdb" not in ids_in(snap)

    def test_an_unreadable_pdb_list_is_not_no_pdb(self):
        """没读到 PDB 列表 ≠ 没有 PDB 保护。

        把这两件事混起来，每个单副本工作负载都会被说成「没有 PDB 保护」。
        """
        snap = ClusterSnapshot(
            workloads=(workload(desired_replicas=1),),
            pdbs_readable=False,
        )
        assert "workload.single_replica_no_pdb" not in ids_in(snap)

    def test_an_unreadable_netpol_list_is_not_no_netpol(self):
        snap = ClusterSnapshot(pods=(pod(),), netpols_readable=False)
        assert "cluster.namespace_without_netpol" not in ids_in(snap)


class TestInitContainers:
    def test_an_init_container_is_not_asked_for_probes(self):
        snap = ClusterSnapshot(workloads=(workload(containers=(
            container(name="migrate", has_readiness_probe=False,
                      has_liveness_probe=False, is_init=True),
        )),))
        ids = ids_in(snap)
        assert "workload.no_readiness_probe" not in ids
        assert "workload.no_liveness_probe" not in ids


class TestPdbAndNetpol:
    def test_empty_pdb_selector_covers_the_namespace(self):
        # 空 selector 在 PDB / NetworkPolicy 上是「整个 namespace」的合法写法。
        snap = ClusterSnapshot(
            workloads=(workload(desired_replicas=1),),
            pdbs=(pdb(selector_labels={}),),
        )
        assert "workload.single_replica_no_pdb" not in ids_in(snap)

    def test_a_pdb_in_another_namespace_does_not_protect_this_one(self):
        snap = ClusterSnapshot(
            workloads=(workload(desired_replicas=1, namespace="a"),),
            pdbs=(pdb(namespace="b"),),
        )
        assert "workload.single_replica_no_pdb" in ids_in(snap)

    def test_max_unavailable_zero_blocks_every_drain(self):
        """`maxUnavailable: 0` 等价于「一个都不许赶走」—— 规则此前只读 minAvailable。

        `kubectl drain` 会回 "Cannot evict pod as it would violate the pod's
        disruption budget"，而规则沉默：`min_available` 是 None，`isdigit()` 的
        分支根本进不去。
        """
        snap = ClusterSnapshot(pdbs=(pdb(
            min_available=None, max_unavailable="0",
            current_healthy=1, desired_healthy=3, expected_pods=3,
        ),))
        recs = [r for r in run(snap) if r.rule_id == "cluster.pdb_blocks_eviction"]
        assert len(recs) == 1, "maxUnavailable=0 的 PDB 挡住了所有 drain，规则必须报"

    def test_percentage_min_available_is_resolved_against_expected_pods(self):
        """`minAvailable: 50%` 不是数字 —— `isdigit()` 直接把它跳过了。"""
        # 4 个 Pod 的 50% = 2；currentHealthy 1 <= 2 → 挡住。
        snap = ClusterSnapshot(pdbs=(pdb(
            min_available="50%", current_healthy=1,
            desired_healthy=2, expected_pods=4,
        ),))
        recs = [r for r in run(snap) if r.rule_id == "cluster.pdb_blocks_eviction"]
        assert len(recs) == 1, "50% 的 minAvailable 应折算成 2，1 <= 2 → 挡住"

    def test_a_percentage_pdb_with_headroom_does_not_fire(self):
        """反例：50% 的 minAvailable，currentHealthy 3 > 2 —— 不该报。"""
        snap = ClusterSnapshot(pdbs=(pdb(
            min_available="50%", current_healthy=3,
            desired_healthy=2, expected_pods=4,
        ),))
        recs = [r for r in run(snap) if r.rule_id == "cluster.pdb_blocks_eviction"]
        assert recs == []

    def test_egress_deny_all(self):
        snap = ClusterSnapshot(
            pods=(pod(),),
            network_policies=(netpol(policy_types=("Ingress", "Egress"),
                                     ingress_rule_count=1,
                                     egress_rule_count=0),),
        )
        recs = [r for r in run(snap) if r.rule_id == "cluster.netpol_deny_all"]
        assert len(recs) == 1
        assert "egress" in recs[0].message.lower()
