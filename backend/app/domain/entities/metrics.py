from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ResourceUsage:
    """一份资源**用量**快照。

    数据源是 Kubernetes 标准的 `metrics.k8s.io` API（metrics-server 提供）。
    不引 Prometheus / TSDB —— 那是另一个量级的依赖，而这里的诉求是
    「现在这个 Pod 占了多少」，不是「三个月前那个峰值是多少」。

    **每一个用量字段都可能是 `None`，含义是「没读到」。** 不是一个 0：

    - `None` = metrics API 读不到（metrics-server 没装、被裁、权限不足）；
    - `0` = 读到了，而且确实是 0。

    两者混成一个，页面就会对着一个「读不到」的集群说「所有 Pod 的 CPU
    都是 0」—— 那是一句关于证据的假话。这个仓库的 `containers_readable`、
    `verdict_unknown_dimensions` 都是同一条线上的东西。

    单位：**核**（CPU）与**字节**（内存）。metrics.k8s.io 原生给的就是这两个
    单位（`cpu` 是核，`memory` 是字节），不做换算 —— 换算只会在某处
    偷偷把 MiB 当成 MiB。
    """

    #: CPU 用量（核）。None = 没读到。
    cpu_cores: float | None = None
    #: 内存用量（字节）。None = 没读到。
    memory_bytes: int | None = None
    #: 该 Pod/容器的 CPU **限额**（核）。None = 没读到或没设限额。
    cpu_limit_cores: float | None = None
    #: 该 Pod/容器的内存**限额**（字节）。None = 没读到或没设限额。
    memory_limit_bytes: int | None = None
    #: CPU 用量占限额的百分比。**读不到就是 None。**
    #:
    #: 没有限额（`cpu_limit_cores is None`）时百分比没有意义 —— 那不是
    #: 「0%」，是「不限」。
    cpu_usage_pct: float | None = None
    #: 内存用量占限额的百分比。**读不到就是 None。**
    memory_usage_pct: float | None = None


@dataclass(frozen=True, slots=True)
class ContainerMetrics:
    """一个容器当前的资源用量。

    `name` 与 `Pod.containers[].name` 对齐 —— 同一个名字才能把用量挂回
    那个容器上。
    """

    name: str
    usage: ResourceUsage


@dataclass(frozen=True, slots=True)
class PodMetrics:
    """一个 Pod 的容器用量。

    `containers` 只列**有读数的容器**。读不到某个容器的用量时它整个不在
    列表里 —— 但 `readable` 会是 False，页面据此说「读不到」而不是
    「这个 Pod 没有容器」。
    """

    name: str
    namespace: str
    node_name: str | None = None
    containers: tuple[ContainerMetrics, ...] = ()
    #: metrics API 这次读到了吗。False = 读不到（没装 metrics-server 等）。
    readable: bool = True
    #: 读不到时的原因。给页面一句人话，不是给日志看。
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class NodeMetrics:
    """一个节点当前的资源用量。

    `node_name` 是节点的 `metadata.name`。`readable` 与 `reason` 的含义
    同 `PodMetrics`。
    """

    node_name: str
    usage: ResourceUsage
    readable: bool = True
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class ClusterMetricsSnapshot:
    """一份集群级用量快照。

    `readable=False` = metrics API 读不到（`reason` 说明为什么）。
    `readable=True` 但 `summary.readable=False` = API 读到了，但**没有
    节点上报用量** —— 那两件事不一样，页面要说不同的那句。

    `nodes` 是各节点的用量明细（Overview 与节点页共用）。
    """

    nodes: tuple[NodeMetrics, ...] = ()
    summary: ClusterMetricsSummary | None = None
    readable: bool = True
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class ClusterMetricsSummary:
    """集群级的资源用量汇总 —— Overview 的那一页。

    **汇总不是「把所有 Pod 的用量加起来」**，而是从 metrics API 拿到的
    节点级用量之和。原因：metrics-server 给的节点用量是**节点上所有
    容器**的汇总（含系统组件与未归属到本命名空间的负载），而 Pod 用量
    只覆盖本命名空间。两者口径不同，相加会既漏又重。
    """

    #: 集群里**有读数的节点数**。None = 完全读不到。
    nodes_reporting: int | None = None
    #: 集群里节点总数（来自节点列表，不来自 metrics API）。
    nodes_total: int | None = None
    cpu_usage_cores: float | None = None
    memory_usage_bytes: int | None = None
    #: CPU 可分配量之和（核）。None = 没读到。
    cpu_allocatable_cores: float | None = None
    #: 内存可分配量之和（字节）。None = 没读到。
    memory_allocatable_bytes: int | None = None
    readable: bool = True
    reason: str | None = None

    @property
    def cpu_usage_pct(self) -> float | None:
        if self.cpu_usage_cores is None or not self.cpu_allocatable_cores:
            return None
        return round(self.cpu_usage_cores / self.cpu_allocatable_cores * 100, 1)

    @property
    def memory_usage_pct(self) -> float | None:
        if self.memory_usage_bytes is None or not self.memory_allocatable_bytes:
            return None
        return round(self.memory_usage_bytes / self.memory_allocatable_bytes * 100, 1)
