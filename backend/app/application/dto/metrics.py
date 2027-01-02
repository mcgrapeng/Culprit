"""资源用量（metrics.k8s.io）的 DTO。

**每一个用量字段都可能是 None，含义是「没读到」。** 不是 0 —— 0 说的是
「这个容器用了 0 核」，那是关于容器的事实；None 说的是「没读到」。

`readable` 与 `reason` 是页面显示「读不到」的依据。原文的要求是：
metrics API 不可用时**必须显示明确的「读不到」状态，而不是空白页**。
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, model_validator

_ENTITY = ConfigDict(from_attributes=True)


class ResourceUsageOut(BaseModel):
    """一份用量。

    单位：CPU 是**核**（float），内存是**字节**（int）。metrics.k8s.io 原生
    就是这两个单位，不做换算。

    百分比在这里**算**，不从实体搬 —— 实体的百分比是 `@property`，而
    `model_validate` 只读字段不读 property（所以直接搬会永远是 None）。
    """

    model_config = _ENTITY
    cpu_cores: Optional[float] = None
    memory_bytes: Optional[int] = None
    #: CPU 限额（核）。节点上是**可分配量**，Pod 上是容器的 `limits.cpu`。
    cpu_limit_cores: Optional[float] = None
    #: 内存限额（字节）。
    memory_limit_bytes: Optional[int] = None
    #: CPU 用量占限额的百分比。读不到 → None。
    cpu_usage_pct: Optional[float] = None
    #: 内存用量占限额的百分比。读不到 → None。
    memory_usage_pct: Optional[float] = None

    @model_validator(mode="after")
    def _fill_pct(self) -> "ResourceUsageOut":
        """限额与用量都在时算出百分比；缺一个就是 None。

        「没有限额」与「限额是 0」要分开：前者百分比没有意义（不限），
        后者是限额为 0（容器被限死），两者都不是「0%」。
        """
        if self.cpu_usage_pct is None and self.cpu_cores is not None and self.cpu_limit_cores:
            self.cpu_usage_pct = round(self.cpu_cores / self.cpu_limit_cores * 100, 1)
        if self.memory_usage_pct is None and self.memory_bytes is not None and self.memory_limit_bytes:
            self.memory_usage_pct = round(
                self.memory_bytes / self.memory_limit_bytes * 100, 1,
            )
        return self


class ContainerMetricsOut(BaseModel):
    model_config = _ENTITY
    name: str
    usage: ResourceUsageOut


class PodMetricsOut(BaseModel):
    model_config = _ENTITY
    name: str
    namespace: str
    node_name: Optional[str] = None
    containers: list[ContainerMetricsOut] = []
    #: metrics API 这次读到了吗。False 时 `reason` 说明为什么。
    readable: bool = True
    reason: Optional[str] = None


class NodeMetricsOut(BaseModel):
    model_config = _ENTITY
    node_name: str
    usage: ResourceUsageOut
    readable: bool = True
    reason: Optional[str] = None


class ClusterMetricsSummaryOut(BaseModel):
    model_config = _ENTITY
    #: 有读数的节点数。None = 完全读不到。
    nodes_reporting: Optional[int] = None
    #: 节点总数（来自节点列表）。
    nodes_total: Optional[int] = None
    cpu_usage_cores: Optional[float] = None
    memory_usage_bytes: Optional[int] = None
    cpu_allocatable_cores: Optional[float] = None
    memory_allocatable_bytes: Optional[int] = None
    cpu_usage_pct: Optional[float] = None
    memory_usage_pct: Optional[float] = None
    readable: bool = True
    reason: Optional[str] = None

    @model_validator(mode="after")
    def _fill_pct(self) -> "ClusterMetricsSummaryOut":
        """汇总的百分比同样在这里算 —— 实体的 `@property` 搬不过来。"""
        if self.cpu_usage_pct is None and self.cpu_usage_cores is not None and self.cpu_allocatable_cores:
            self.cpu_usage_pct = round(
                self.cpu_usage_cores / self.cpu_allocatable_cores * 100, 1,
            )
        if self.memory_usage_pct is None and self.memory_usage_bytes is not None and self.memory_allocatable_bytes:
            self.memory_usage_pct = round(
                self.memory_usage_bytes / self.memory_allocatable_bytes * 100, 1,
            )
        return self


class ClusterMetricsOut(BaseModel):
    """集群级用量快照 —— Overview 与节点页共用。

    `readable=False` = metrics API 读不到。
    `readable=True` 但 `summary.readable=False` = API 读到了，但没有节点
    上报用量。这两件事页面要说不同的那句。
    """

    model_config = _ENTITY
    nodes: list[NodeMetricsOut] = []
    summary: Optional[ClusterMetricsSummaryOut] = None
    readable: bool = True
    reason: Optional[str] = None
