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
    #: 当前这一轮退出时的退出码（仅 `state == "terminated"` 有值）。
    #:
    #: 137 = SIGKILL（最常见的是 OOM）；143 = SIGTERM；1 = 应用自己报错退出。
    #: 没有它，「terminated + reason=OOMKilled」与「terminated + reason=Error」
    #: 在模型眼里只是两个字符串，区分不出「被内核杀掉」与「启动失败」。
    exit_code: int | None = None
    #: **上一轮**（`lastState`）退出的事实 —— 重启过的容器，根因在上一轮。
    #:
    #: `None` 表示「从未重启过 / 没有上一轮」，**不是**「上一轮状态未知」——
    #: 那个区分靠 `last_state is None and restart_count > 0` 表达不了，所以这里
    #: 三个字段一起有值才算「有上一轮」。
    last_state: str | None = None
    last_reason: str | None = None
    last_message: str | None = None
    last_exit_code: int | None = None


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
    #: `status.conditions[]` —— Pod 自己的结构化判定（`Ready` /
    #: `ContainersReady` / `PodScheduled` / `Initialized`）。空元组 = 读到
    #: 但没有条件；`map_pod` 读不到时留 `None`（见 `conditions_readable`），
    #: 「没有条件」与「没读到」是两件事。
    conditions: tuple[WorkloadCondition, ...] = ()
    #: 是否读到了 conditions。False = apiserver 没给这个字段（或 SDK 版本
    #: 不认），**不是**「这个 Pod 没有条件」—— 后者是关于 Pod 的事实。
    conditions_readable: bool = True
    #: 是否读到了 `status.containerStatuses` 字段。False = apiserver 没给
    #: 这个字段（或 SDK 不认），**不是**「这个 Pod 没有容器」—— 后者是关于
    #: Pod 的事实（读到空列表）。`map_pod` 读不到时留 False。
    containers_readable: bool = True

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
class NodeTaint:
    """一个节点 taint（`spec.taints[]`）。

    回答「为什么我的 Pod 没调度到这个节点」靠的就是它：
    `node.kubernetes.io/unschedulable`（运维手动封锁）、
    `node.kubernetes.io/not-ready`、专用节点 taint（`dedicated=gpu:NoSchedule`）。

    `value` 可以是空（多数系统 taint 没有 value）—— 那不是「读不到」。
    """

    key: str
    effect: str
    value: str = ""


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
    #: 这个节点上的 Pod 数。**None = 没读到**（`list_pod_for_all_namespaces`
    #: 失败/被裁），不是 0。
    #:
    #: 此前是不可空的 int，adapter 在 Pod 列表读不到时编了 0 —— 于是每个节点
    #: 卡上写着「0 个 Pod」，判定绿，AI 提示里 `pods: count=0 max=110
    #: usage_pct=0`。同一条路径上的 `not_ready_pod_count` 早就做成了三态。
    pod_count: int | None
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
    #: `spec.taints[]`。空元组 = 这个节点没有 taint（事实），**不是**读不到。
    taints: tuple[NodeTaint, ...] = ()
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
    # **地址本身**（就绪 / 未就绪），不只是数量。`kubectl get endpoints`
    # 给的就是这个 —— 「这个 Pod 的 IP 不在 Service 的地址里」是「它没被
    # 选中」的直接证据，只有数量推不出来。
    # 空 tuple = 没读到 / 确实没有（由 `endpoint_count` 的 None 区分）。
    ready_endpoint_addresses: tuple[str, ...] = ()
    not_ready_endpoint_addresses: tuple[str, ...] = ()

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
    # `spec.progressDeadlineSeconds`（只有 Deployment 有）——「过了多久算失败」的
    # 那个阈值。`None` = 这个 kind 没有这个字段，或没读到（**不是 0**）。
    #
    # 判定不靠它（判定看的是 controller 自己写的 ProgressDeadlineExceeded），
    # 但**模型要看它**：`Progressing=False` 那条 condition 只说「超时了」，
    # 说「多久算超时」要靠这个数 —— 不说，模型没法判断「刚过 30 秒」与
    # 「已经超了 10 分钟」这两种完全不同的处境。
    progress_deadline_seconds: int | None = None
    # 容器镜像列表。检查器（不只 verdict）要用它 —— tag `latest` 那条规则
    # 只看镜像名，不看副本数。
    images: tuple[str, ...] = ()
    age_seconds: int | None = None
    created_at: str | None = None
    # ReplicaSet 的 `deployment.kubernetes.io/revision` 注解 —— Deployment
    # 的第几版。`None` = 没读到这个注解（手工建的 RS 没有它），不是 0：
    # 把读不到当成 rev 0 会让一条轴出现一个不存在的「第 0 版发布」。
    # 只有 ReplicaSet 有这一项，其它三个 kind 恒为 None。
    revision: int | None = None
    # 它的属主（ReplicaSet 的属主是 Deployment）。时间线要能说「这一版是
    # 哪个 Deployment 的」，判定不需要它，所以可选。
    owner_kind: str | None = None
    owner_name: str | None = None
    # 这个工作负载用哪个 selector 选 Pod（`spec.selector.matchLabels`）。
    # 聚合日志靠它找出「这个 Deployment 的那些 Pod」—— 不能靠 Pod 的
    # owner 链：Deployment 的 Pod 属主是 ReplicaSet，不是 Deployment。
    # 空 dict = 没读到或它真没写 —— 此时按它解析会一个 Pod 也匹配不上，
    # 调用方要把那一档说成「读不到选择器」，不能说「这个工作负载没有 Pod」。
    #
    # 注意 Kubernetes 的语义：空 selector 在 Deployment / StatefulSet /
    # DaemonSet 上是非法值（API 会拒绝），在 ReplicaSet 上等于「一个也不选」。
    selector_labels: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    cluster: str = ""

    @property
    def age(self) -> str | None:
        return format_age(self.age_seconds)


@dataclass(frozen=True, slots=True)
class Ingress:
    """一个 Ingress。

    ## 判定要看的是「它有没有被接住」

    Ingress 自己不处理流量 —— 它是一份声明，要有一个 controller（nginx
    / traefik / cilium）把它变成配置。所以判定要看的不是 `spec` 里写了什
    么，而是 **它有没有拿到一个地址**：

    - `load_balancer_ips` 为空 → 还没有 controller 认领它，或者还没分配地址。
      客户部署完 Ingress 说「域名打不开」，这是第一个要看的东西。
    - `class_name` 为空且没有 default class → 没有 controller 会处理它。

    `load_balancer_ips` 的 `None` 与空 tuple 不同：前者是没读到，后者是读
    到了确实是空的。
    """

    name: str
    namespace: str
    # ingressClassName（或旧的 annotation）。None = 没写（不等于「没有
    # controller」—— 集群可能配了 default class）。
    class_name: str | None = None
    # `status.loadBalancer.ingress[].ip` / `.hostname`。
    load_balancer_ips: tuple[str, ...] = ()
    # `spec.rules[].host`。空串表示没写 host（泛域名）。
    hosts: tuple[str, ...] = ()
    # `spec.tls` 的条数。0 = 没配 TLS（大仪上是没配）。
    tls_count: int = 0
    # 后端服务名（`spec.rules[].http.paths[].backend.service.name`）。
    # 判定要拿它去查「那个 Service 存不存在」，— 检查器要用。
    backend_services: tuple[str, ...] = ()
    # `status.loadBalancer` 本身是否读到。None = 没读到（那与「读到但是空的」
    # 是两件事）。
    load_balancer_readable: bool = True
    age_seconds: int | None = None
    created_at: str | None = None
    labels: dict[str, str] = field(default_factory=dict)
    cluster: str = ""

    @property
    def age(self) -> str | None:
        return format_age(self.age_seconds)


@dataclass(frozen=True, slots=True)
class PersistentVolumeClaim:
    """一个 PVC。

    ## 判定看的是「它到底绑上没有」

    PVC 的状态只有一个问题：**绑上了吗**。一个 Pending 的 PVC 会让所有
    挂它的 Pod 一直 Pending，而 `kubectl get pod` 只会说「未调度」——
    根因在这一层。

    `phase` 是 K8s 的原文（Pending / Bound / Lost）；判断看它，不猜。
    """

    name: str
    namespace: str
    # Pending | Bound | Lost
    phase: str
    # 请求的大小（如 "10Gi"）与访问模式（ReadWriteOnce…）。
    capacity: str | None = None
    access_modes: tuple[str, ...] = ()
    storage_class_name: str | None = None
    # 绑上的 PV 名。None = 还没绑。
    volume_name: str | None = None
    age_seconds: int | None = None
    created_at: str | None = None
    labels: dict[str, str] = field(default_factory=dict)
    cluster: str = ""

    @property
    def age(self) -> str | None:
        return format_age(self.age_seconds)


@dataclass(frozen=True, slots=True)
class HorizontalPodAutoscaler:
    """一个 HPA。

    ## 判定看的是「它能不能真的扩」

    HPA 不干活，它只是个 feedback loop。三件事能让它白装：

    - **一个指标都读不到**（`metrics` 里没有 current）：targets 不可用，
      它什么也不做。最常见的原因是 metrics-server 没装。
    - **贴在 0 个副本上**（`scale_target_ref` 指不到、或 scaleTarget 是 0）：
      没有东西可扩。
    - **已经顶到 maxReplicas**：扩不动了，这时该看的是它为什么这么忙。

    `current_replicas` 与 `desired_replicas` 都是 `None` 可为 —— 没读到
    就是没读到。
    """

    name: str
    namespace: str
    # scaleTargetRef 指向的那个对象。
    target_kind: str = ""
    target_name: str = ""
    min_replicas: int | None = None
    max_replicas: int | None = None
    current_replicas: int | None = None
    desired_replicas: int | None = None
    # 读不到任何指标 → true。`None` = 没读到这个信息。
    metrics_unavailable: bool | None = None
    # `status.conditions` 里 `AbleToScale=False` 之类。保留原文的 type/status。
    conditions: tuple[WorkloadCondition, ...] = ()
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
    """A single log line, classified.

    `pod` is the attribution: which Pod this line came from. It is `None` on
    the apiserver path (that read is scoped to one Pod by construction — the
    Pod is in the request), and filled by the historical backend, whose whole
    point is that a line can come from any replica, including one that no
    longer exists. Without it a cross-Pod search returns a wall of lines and
    no way to tell which replica printed the error.
    """

    timestamp: str
    content: str
    container: str
    severity: str = "unknown"  # LogSeverity value
    pod: str | None = None
