"""检查器看到的集群事实 —— 一份只读快照。

## 为什么这些实体与 Resource 里的分开

`Pod` / `Workload` / `Service` 这些实体是为了「在界面上列出来」而设计的：
它们是列表行的形状。检查器要问的是另一组问题 ——「这个容器有没有
readinessProbe」「这个镜像的 tag 是不是 latest」「这个 namespace 有没有
NetworkPolicy」—— 那些字段列表页不需要，也不该因为列表页而膨胀。

所以检查器有自己的快照：一次读齐，喂给一组纯函数规则。规则不碰
Kubernetes SDK，规则也不调模型（`domain/services/checks/` 全是纯函数）。

## 「读不到」仍然是「读不到」

`deprecated_api_served` 是 `None` 表示没读到 discovery，不是「没有废弃
API」；容器字段不写 securityContext 在 Kubernetes 里的默认值就是
false，这是 Kubernetes 的默认，不是「我们没读到」。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.entities.resources import (
    HorizontalPodAutoscaler,
    Ingress,
    Namespace,
    Node,
    PersistentVolumeClaim,
    Pod,
    Service,
)


@dataclass(frozen=True, slots=True)
class ContainerFacts:
    """容器规格里检查器会看的那几项。

    这些是 **spec** 上的声明（不是运行状态）。Kubernetes 的默认值因此
    在这里是布尔值：`has_readiness_probe=False` 的意思是「spec 里没写」，
    不是「我们没读到」。读不到整个 spec 时，容器列表为空 —— 规则会跳过，
    不会把所有容器都说成没探针。
    """

    name: str
    image: str
    has_readiness_probe: bool = False
    has_liveness_probe: bool = False
    has_startup_probe: bool = False
    cpu_request: str | None = None
    memory_request: str | None = None
    cpu_limit: str | None = None
    memory_limit: str | None = None
    privileged: bool = False
    allow_privilege_escalation: bool = False
    read_only_root_fs: bool = False
    run_as_root: bool = False
    is_init: bool = False


@dataclass(frozen=True, slots=True)
class WorkloadFacts:
    """一个工作负载的 pod template 事实。

    `desired_replicas` / `ready_replicas` 沿用 `Workload` 的语义：
    `None` = 读不到，不是 0。`selector_labels` 是 workload 用来选 Pod 的
    selector，`Pods` 的 labels 才决定它选中谁 —— 「单副本无 PDB」和
    「PDB 匹配不到任何 Pod」两条规则都要用这一对。
    """

    kind: str
    name: str
    namespace: str
    desired_replicas: int | None = None
    ready_replicas: int | None = None
    selector_labels: dict[str, str] = field(default_factory=dict)
    pod_labels: dict[str, str] = field(default_factory=dict)
    containers: tuple[ContainerFacts, ...] = ()
    host_network: bool = False
    host_pid: bool = False
    host_ipc: bool = False
    automount_sa_token: bool = True
    service_account_name: str | None = None


@dataclass(frozen=True, slots=True)
class PodDisruptionBudgetFacts:
    """一条 PDB。`selector_labels` 空 = 选了整个 namespace（K8s 语义）。"""

    name: str
    namespace: str
    selector_labels: dict[str, str] = field(default_factory=dict)
    min_available: str | None = None
    max_unavailable: str | None = None
    current_healthy: int | None = None
    desired_healthy: int | None = None
    expected_pods: int | None = None


@dataclass(frozen=True, slots=True)
class NetworkPolicyFacts:
    """一条 NetworkPolicy。`pod_selector_labels` 空 = 选中 namespace 全部 Pod。"""

    name: str
    namespace: str
    pod_selector_labels: dict[str, str] = field(default_factory=dict)
    policy_types: tuple[str, ...] = ()
    ingress_rule_count: int = 0
    egress_rule_count: int = 0


@dataclass(frozen=True, slots=True)
class ClusterSnapshot:
    """一次检查要用的全部事实。

    每个集合默认空 —— 这代表「这个资源类型没有对象」，不是「读不到」。
    真正的「读不到」只在 `deprecated_api_served` 上出现（discovery 调用
    可以失败，而那正是「有没有在用废弃 API」的答案本身）。
    """

    workloads: tuple[WorkloadFacts, ...] = ()
    pods: tuple[Pod, ...] = ()
    services: tuple[Service, ...] = ()
    ingresses: tuple[Ingress, ...] = ()
    pvcs: tuple[PersistentVolumeClaim, ...] = ()
    hpas: tuple[HorizontalPodAutoscaler, ...] = ()
    pdbs: tuple[PodDisruptionBudgetFacts, ...] = ()
    network_policies: tuple[NetworkPolicyFacts, ...] = ()
    # PDB / NetworkPolicy 列表本身读到了吗。`False` = 没读到（如集群装的是
    # 不兼容的 policy API、或没权限）—— 那与「集群里没有 PDB」不同：
    # 后者对 `single_replica_no_pdb` 是一个真实的回答，前者是「不知道」。
    # 与 `Ingress.load_balancer_readable` 同一个形状。
    pdbs_readable: bool = True
    netpols_readable: bool = True
    namespaces: tuple[Namespace, ...] = ()
    nodes: tuple[Node, ...] = ()
    # 集群仍在 serve 的已废弃 API 组版本（如 "extensions/v1beta1"）。
    # None = 没读到 discovery，不是「没有废弃 API」。
    deprecated_api_served: tuple[str, ...] | None = None
