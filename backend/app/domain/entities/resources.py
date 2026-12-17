from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.services.duration import format_age


@dataclass(frozen=True, slots=True)
class Container:
    name: str
    image: str
    ready: bool
    state: str  # ContainerState value
    restart_count: int
    reason: str | None = None
    message: str | None = None
    started_at: str | None = None


@dataclass(frozen=True, slots=True)
class OwnerReference:
    kind: str
    name: str


@dataclass(frozen=True, slots=True)
class Pod:
    name: str
    namespace: str
    phase: str  # PodPhase value
    node: str | None
    pod_ip: str | None
    age_seconds: int | None
    created_at: str | None
    reason: str | None = None
    message: str | None = None
    labels: dict[str, str] = field(default_factory=dict)
    containers: list[Container] = field(default_factory=list)
    owner: OwnerReference | None = None
    cluster: str = ""

    @property
    def restart_count(self) -> int:
        return sum(c.restart_count for c in self.containers)

    @property
    def age(self) -> str | None:
        return format_age(self.age_seconds)

    @property
    def owner_kind(self) -> str | None:
        return self.owner.kind if self.owner else None

    @property
    def owner_name(self) -> str | None:
        return self.owner.name if self.owner else None

    @property
    def is_warning(self) -> bool:
        return self.restart_count > 0 or self.reason is not None


@dataclass(frozen=True, slots=True)
class Node:
    name: str
    status: str  # NodeStatus
    roles: tuple[str, ...]
    kubelet_version: str
    os_image: str
    cpu_capacity: str
    memory_capacity: str
    cpu_allocatable: str
    memory_allocatable: str
    pod_count: int
    age_seconds: int | None
    # kubelet --max-pods（allocatable.pods）；拿不到就留 None，判定见 mapper。
    allocatable_pods: int | None = None
    cluster: str = ""
    # ── 判定维度（2026-12：节点级 AI 通路） ──────────────────────────
    #
    # **每一个都是 `None` = 读不到，不是 0。** 「没就绪」与「读不到原因」
    # 是两件事：前者是关于节点的事实，后者是关于权限/版本的事实。混成一个
    # 就会让模型说「这个节点没有资源压力」—— 而真相是「没读到」。
    #
    # NotReady 的原因（kubelet 给的 reason）：`KubeletNotReady`、
    # `NetworkUnavailable` 等。没就绪但拿不到 reason 时是 None。
    not_ready_reason: str | None = None
    # NotReady 的详细说明（kubelet 的 message）。它通常是一整段有用的
    # 诊断文本 —— 「container runtime network not ready: …」。
    not_ready_message: str | None = None
    # 资源压力（kubelet 的 MemoryPressure / DiskPressure / PIDPressure
    # 条件）。None = 读不到这个条件；False = 确实没有压力。
    memory_pressure: bool | None = None
    disk_pressure: bool | None = None
    pid_pressure: bool | None = None
    # 节点网络是否可用（NetworkUnavailable 条件）。None = 读不到。
    network_unavailable: bool | None = None
    # 节点上非 Ready 的 Pod 数。None = 读不到（权限不足时）。
    not_ready_pod_count: int | None = None

    @property
    def is_ready(self) -> bool:
        return self.status == "Ready"

    @property
    def age(self) -> str | None:
        return format_age(self.age_seconds)


@dataclass(frozen=True, slots=True)
class ServicePort:
    """一个 Service 的端口声明（`spec.ports[]`）。

    `target_port` 是 Pod 侧的端口/名字；`node_port` 只在 NodePort /
    LoadBalancer 上有。`None` = 没种那个类型或读不到 —— 不是 0。
    """

    name: str | None
    port: int
    target_port: str | None
    protocol: str
    node_port: int | None = None


@dataclass(frozen=True, slots=True)
class Service:
    """一个 Service。

    ## 为什么 `selector` / `endpoint_count` 要在这里

    回「服务为什么不通」靠的不是 Service 自己的字段，而是下面的三件
    事：

    * `selector` 为空 → 这个 Service 不是选 Pod 的（ExternalName 或
      手写 Endpoints），判不是「匹配不上」；
    * `endpoint_count` = 0 → selector 选了，但没有任何就绪的 Pod 被它
      匹配上（最常见的是 selector 跟 Pod 的 labels 对不上，或 Pod 没就绪）；
    * `endpoint_count` 为 `None` → **没读到** Endpoints（权限/接口失败）。

    三者混成一个，就是关于集群的假事实 —— 这是这个仓库唯一不能犯的
    错（参 `pod_verdict.py` / `node_verdict.py` 里的同一段）。
    """

    name: str
    namespace: str
    type: str  # ClusterIP | NodePort | LoadBalancer | ExternalName
    cluster_ip: str | None
    external_ips: tuple[str, ...]
    ports: tuple[ServicePort, ...]
    selector: dict[str, str]
    age_seconds: int | None
    created_at: str | None = None
    labels: dict[str, str] = field(default_factory=dict)
    cluster: str = ""
    # 就绪的 endpoint 地址数。None = 读不到（权限 / 接口失败），不是 0。
    endpoint_count: int | None = None
    # 未就绪的地址数（`notReadyAddresses`）。也可是 None。
    not_ready_endpoint_count: int | None = None
    # 读 Endpoints 时拿到的错（若是失败）。None = 没出错。
    endpoints_error: str | None = None

    @property
    def age(self) -> str | None:
        return format_age(self.age_seconds)


@dataclass(frozen=True, slots=True)
class WorkloadCondition:
    """一个 workload 的 condition（`status.conditions[]`）。

    Deployment / StatefulSet / DaemonSet 都把「我到底好了没有」写在这里
    （`Available` / `Progressing` / `ReplicaFailure`）。它们是**结构化**的：
    `type` 是名字，`status` 是 True/False/Unknown，`reason` 是机器可读的原
    因。与 Event 不同——那是文本，这是字段。

    三个字段都保留原始形态：`status` 在 SDK 里是 str（"True"/"False"/
    "Unknown"），不是 bool。转成 bool 就把"没读到"与"否"混成一件事。
    """

    type: str
    status: str
    reason: str | None = None
    message: str | None = None


@dataclass(frozen=True, slots=True)
class Workload:
    """一个工作负载（Deployment / StatefulSet / DaemonSet / ReplicaSet）。

    ## 为什么四个资源共用一个实体

    它们在「能不能用」这件事上是**同一个形状**：期望几个副本、几个就绪、
    有没有一个说「我好了」的 condition。差异在字段名与可用性语义上
    （Deployment 用 `availableReplicas`，StatefulSet 用 `readyReplicas`，
    DaemonSet 用 `numberReady` 对 `desiredNumberScheduled`），而那些差异
    由 mapper 吃下去——带到这里的是已对齐的四个数。

    分四个实体会把同一份判定抄四遍，然后四份会漂 —— 就像 `podVerdict.ts`
    与 `pod_verdict.py` 曾经漂过那样。

    ## 每一个数字的 `None` 都是「读不到」

    与 Pod / Node / Service 同一条：

    - `ready_replicas = 0` —— 读了，确实没一个就绪。**事实。**
    - `ready_replicas = None` —— 没读到（或这个资源根本不报这个字段）。
      **不是事实。**

    混成一个会让读者去查一个不存在的故障。而 Deployment 在**还从未部署
    过**的时候，`status.replicas` 整个不存在——那不是 0 个副本，那是「还没
    开始」。
    """

    # Deployment | StatefulSet | DaemonSet | ReplicaSet
    kind: str
    name: str
    namespace: str
    # 期望副本数。None = 没读到这个字段（不是 0）。
    desired_replicas: int | None
    # 就绪副本数。None = 没读到。
    ready_replicas: int | None
    # 可用副本数（Deployment 的 availableReplicas）。None = 没读到。
    available_replicas: int | None = None
    # 已更新到当前版本模板的副本数（Deployment/StatefulSet）。None = 没读到。
    updated_replicas: int | None = None
    conditions: tuple[WorkloadCondition, ...] = ()
    # 容器镜像列表。检查器（不只 verdict）要用它 —— tag `latest` 那条规则
    # 只看镜像名，不看副本数。
    images: tuple[str, ...] = ()
    age_seconds: int | None = None
    created_at: str | None = None
    labels: dict[str, str] = field(default_factory=dict)
    cluster: str = ""

    @property
    def age(self) -> str | None:
        return format_age(self.age_seconds)


@dataclass(frozen=True, slots=True)
class Namespace:
    name: str
    status: str
    labels: dict[str, str]
    age_seconds: int | None
    cluster: str = ""

    @property
    def age(self) -> str | None:
        return format_age(self.age_seconds)


@dataclass(frozen=True, slots=True)
class K8sEvent:
    name: str
    namespace: str
    type: str  # Normal | Warning
    reason: str
    message: str
    involved_kind: str
    involved_name: str
    count: int
    first_seen: str | None
    last_seen: str | None

    @property
    def is_warning(self) -> bool:
        return self.type == "Warning"


@dataclass(frozen=True, slots=True)
class Cluster:
    name: str
    server: str
    user: str
    default_namespace: str
    is_current: bool = False
    cluster: str = ""  # k8s cluster name (kubeconfig context.cluster)

    @property
    def namespace(self) -> str:
        return self.default_namespace


@dataclass(frozen=True, slots=True)
class LogEntry:
    """A single log line, classified."""

    timestamp: str
    content: str
    container: str
    severity: str = "unknown"  # LogSeverity value
