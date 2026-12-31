"""Cluster, namespace, node, and aggregated dashboard DTOs."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.application.dto.events import EventOut

_ENTITY = ConfigDict(from_attributes=True)


class ClusterOut(BaseModel):
    model_config = _ENTITY
    name: str
    cluster: str
    user: str
    namespace: str
    is_current: bool = False


class NamespaceOut(BaseModel):
    model_config = _ENTITY
    name: str
    status: str
    labels: dict[str, str] = Field(default_factory=dict)
    age: Optional[str] = None


class NodeOut(BaseModel):
    model_config = _ENTITY
    name: str
    status: str
    roles: list[str]
    os_image: str
    kubelet_version: str
    cpu_capacity: str
    memory_capacity: str
    cpu_allocatable: str
    memory_allocatable: str
    # None = 没读到（Pod 列表读取失败/被裁），不是 0。与 `not_ready_pod_count`
    # 同一条线：0 会说「这个节点一个 Pod 都没有」。
    pod_count: Optional[int] = None
    # kubelet --max-pods（allocatable.pods）；拿不到就留 None，判定见 mapper。
    allocatable_pods: Optional[int] = None
    age: Optional[str] = None
    # ── 判定维度（2026-12：节点级 AI 通路） ──────────────────────────
    #
    # **None = 读不到，不是 0。** 「没有资源压力」是关于节点的事实；「读不到
    # 压力条件」是关于权限的事实。两者混成一个，模型就会说出「所有节点都
    # 没有资源压力」这种关于集群的假话。
    not_ready_reason: Optional[str] = None
    not_ready_message: Optional[str] = None
    memory_pressure: Optional[bool] = None
    disk_pressure: Optional[bool] = None
    pid_pressure: Optional[bool] = None
    network_unavailable: Optional[bool] = None
    not_ready_pod_count: Optional[int] = None
    # ── 判定（后端算，前端读字段） ──────────────────────────────────
    #
    # 与 pod_verdict.py 同一个理由：判定必须**只有一份**。前端原来自己判，
    # 现在退化成读字段 —— 读者在节点页看到的与模型看到的是同一件事。
    #
    # `verdict_tone`：success | warning | error。
    verdict_tone: str = "success"
    # 主要问题：not_ready | resource_pressure | network | pod_over_capacity。
    # 空 = 没话可说。
    verdict_issue: Optional[str] = None
    # **读不到的维度**（不是「健康的维度」）。
    verdict_unknown_dimensions: list[str] = []
    # allocatable / capacity 的百分比。None = 读不到。
    cpu_headroom_pct: Optional[int] = None
    memory_headroom_pct: Optional[int] = None
    # Pod 密度占上限的百分比。None = 上限读不到。
    pod_capacity_pct: Optional[int] = None


class RestartTopItem(BaseModel):
    pod: str
    restarts: int


class DashboardOut(BaseModel):
    total_pods: int
    running: int
    pending: int
    failed: int
    succeeded: int
    # None = 读不到，不是 0。这四份数据各自独立：节点被访问控制裁掉时，
    # Pod 数和告警数仍然是真的。把「读不到」写成 0，就是关于集群的假事实。
    warning_events: int | None = None
    nodes_total: int | None = None
    nodes_ready: int | None = None
    namespaces_count: int | None = None
    restart_top: list[RestartTopItem]
    # Inlined from /events?limit=500 — the dashboard's "recent activity"
    # list previously triggered a second K8s API call.
    # None = events could not be read (not "there were none"), mirroring
    # `warning_events` above. An empty list means the read succeeded and
    # nothing matched the window.
    recent_warns: list[EventOut] | None = None