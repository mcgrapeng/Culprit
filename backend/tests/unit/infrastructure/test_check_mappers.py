from kubernetes import client as c

from app.infrastructure.k8s.mapper.check_mappers import (
    deprecated_api_groups,
    filter_deprecated_served,
    map_netpol_facts,
    map_pdb_facts,
    map_workload_facts,
)


def _workload(*, kind="Deployment", containers=None, pod_sc=None, **pod_over):
    pod_spec = c.V1PodSpec(
        containers=containers or [c.V1Container(name="app", image="nginx:1.25")],
        security_context=pod_sc,
        **pod_over,
    )
    spec = c.V1DeploymentSpec(
        replicas=2,
        selector=c.V1LabelSelector(match_labels={"app": "web"}),
        template=c.V1PodTemplateSpec(
            metadata=c.V1ObjectMeta(labels={"app": "web"}),
            spec=pod_spec,
        ),
    )
    return c.V1Deployment(
        metadata=c.V1ObjectMeta(name="web", namespace="default"),
        spec=spec,
        status=c.V1DeploymentStatus(ready_replicas=1),
    )


def test_probes_and_resources_come_from_the_container_spec():
    cont = c.V1Container(
        name="app", image="nginx:1.25",
        readiness_probe=c.V1Probe(http_get=c.V1HTTPGetAction(path="/", port=80)),
        resources=c.V1ResourceRequirements(
            requests={"cpu": "100m", "memory": "128Mi"},
            limits={"cpu": "1", "memory": "1Gi"},
        ),
    )
    f = map_workload_facts(_workload(containers=[cont]), kind="Deployment")
    c0 = f.containers[0]
    assert c0.has_readiness_probe is True
    assert c0.has_liveness_probe is False
    assert (c0.cpu_request, c0.memory_request) == ("100m", "128Mi")
    assert (c0.cpu_limit, c0.memory_limit) == ("1", "1Gi")


def test_a_missing_probe_is_false_not_unknown():
    # 「spec 里没写」是 Kubernetes 的默认，不是「没读到」。
    f = map_workload_facts(_workload(), kind="Deployment")
    assert f.containers[0].has_readiness_probe is False


def test_pod_level_security_context_is_inherited():
    pod_sc = c.V1PodSecurityContext(run_as_user=0)
    f = map_workload_facts(_workload(pod_sc=pod_sc), kind="Deployment")
    assert f.containers[0].run_as_root is True


def test_container_level_security_context_overrides_pod_level():
    pod_sc = c.V1PodSecurityContext(run_as_user=0)
    cont = c.V1Container(
        name="app", image="nginx:1.25",
        security_context=c.V1SecurityContext(run_as_user=1000),
    )
    f = map_workload_facts(_workload(containers=[cont], pod_sc=pod_sc),
                           kind="Deployment")
    assert f.containers[0].run_as_root is False


def test_init_containers_are_mapped_and_marked():
    cont = c.V1Container(name="migrate", image="busybox:1")
    obj = _workload()
    obj.spec.template.spec.init_containers = [cont]
    f = map_workload_facts(obj, kind="Deployment")
    inits = [x for x in f.containers if x.is_init]
    assert len(inits) == 1 and inits[0].name == "migrate"


def test_automount_defaults_to_true_when_unset():
    f = map_workload_facts(_workload(), kind="Deployment")
    assert f.automount_sa_token is True


def test_automount_false_when_set():
    f = map_workload_facts(
        _workload(automount_service_account_token=False), kind="Deployment")
    assert f.automount_sa_token is False


def test_daemonset_reads_number_ready_not_ready_replicas():
    ds = c.V1DaemonSet(
        metadata=c.V1ObjectMeta(name="agent", namespace="kube-system"),
        spec=c.V1DaemonSetSpec(
            selector=c.V1LabelSelector(match_labels={"app": "agent"}),
            template=c.V1PodTemplateSpec(
                metadata=c.V1ObjectMeta(labels={"app": "agent"}),
                spec=c.V1PodSpec(containers=[c.V1Container(
                    name="a", image="busybox:1")]),
            ),
        ),
        status=c.V1DaemonSetStatus(
            desired_number_scheduled=5, number_ready=4,
            current_number_scheduled=5, number_misscheduled=0,
        ),
    )
    f = map_workload_facts(ds, kind="DaemonSet")
    assert (f.desired_replicas, f.ready_replicas) == (5, 4)


def test_a_workload_without_status_reports_none_not_zero():
    dep = c.V1Deployment(
        metadata=c.V1ObjectMeta(name="x", namespace="d"),
        spec=c.V1DeploymentSpec(
            replicas=2,
            selector=c.V1LabelSelector(match_labels={"a": "b"}),
            template=c.V1PodTemplateSpec(
                metadata=c.V1ObjectMeta(labels={"a": "b"}),
                spec=c.V1PodSpec(containers=[c.V1Container(
                    name="a", image="busybox:1")]),
            ),
        ),
    )
    f = map_workload_facts(dep, kind="Deployment")
    assert f.desired_replicas == 2
    assert f.ready_replicas is None


def test_selector_and_pod_labels_are_separate():
    f = map_workload_facts(_workload(), kind="Deployment")
    assert f.selector_labels == {"app": "web"}
    assert f.pod_labels == {"app": "web"}


def test_pdb_facts():
    pdb = c.V1PodDisruptionBudget(
        metadata=c.V1ObjectMeta(name="p", namespace="d"),
        spec=c.V1PodDisruptionBudgetSpec(
            min_available="2",
            selector=c.V1LabelSelector(match_labels={"app": "web"}),
        ),
        status=c.V1PodDisruptionBudgetStatus(
            current_healthy=2, desired_healthy=2, expected_pods=2),
    )
    f = map_pdb_facts(pdb)
    assert f.min_available == "2"
    assert f.current_healthy == 2
    assert f.expected_pods == 2
    assert f.selector_labels == {"app": "web"}


def test_netpol_facts():
    np = c.V1NetworkPolicy(
        metadata=c.V1ObjectMeta(name="n", namespace="d"),
        spec=c.V1NetworkPolicySpec(
            pod_selector=c.V1LabelSelector(match_labels={"app": "web"}),
            policy_types=["Ingress", "Egress"],
            ingress=[c.V1NetworkPolicyIngressRule()],
            egress=[],
        ),
    )
    f = map_netpol_facts(np)
    assert f.policy_types == ("Ingress", "Egress")
    assert f.ingress_rule_count == 1
    assert f.egress_rule_count == 0
    assert f.pod_selector_labels == {"app": "web"}


def test_unreadable_discovery_is_none_not_an_empty_list():
    assert filter_deprecated_served(None) is None
    assert filter_deprecated_served([]) == ()


def test_deprecated_filtering_keeps_only_known_deprecated_apis():
    served = ["extensions/v1beta1", "apps/v1", "v1", "networking.k8s.io/v1beta1"]
    got = filter_deprecated_served(served)
    assert got == ("extensions/v1beta1", "networking.k8s.io/v1beta1")
    assert "apps/v1" not in deprecated_api_groups()


def test_the_deprecated_list_is_not_empty():
    assert len(deprecated_api_groups()) >= 5
