"""Ingress / PVC / HPA 的 DTO。"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

_ENTITY = ConfigDict(from_attributes=True)


class IngressOut(BaseModel):
    model_config = _ENTITY
    name: str
    namespace: str
    class_name: Optional[str] = None
    # `status.loadBalancer.ingress[]` —— 「有没有 controller 接住它」的
    # 事实来源。**空数组与没读到不同**：前者是真没有，后者看下面那个字段。
    load_balancer_ips: list[str] = Field(default_factory=list)
    load_balancer_readable: bool = True
    hosts: list[str] = Field(default_factory=list)
    tls_count: int = 0
    backend_services: list[str] = Field(default_factory=list)
    age: Optional[str] = None
    age_seconds: Optional[int] = None
    labels: dict[str, str] = Field(default_factory=dict)
    verdict_tone: str = "success"
    # no_load_balancer | no_class | no_hosts
    verdict_issue: Optional[str] = None
    verdict_unknown_dimensions: list[str] = Field(default_factory=list)


class PVCOut(BaseModel):
    model_config = _ENTITY
    name: str
    namespace: str
    # Pending | Bound | Lost。空串 = 没读到（不是 Pending）。
    phase: str
    capacity: Optional[str] = None
    access_modes: list[str] = Field(default_factory=list)
    storage_class_name: Optional[str] = None
    volume_name: Optional[str] = None
    age: Optional[str] = None
    age_seconds: Optional[int] = None
    labels: dict[str, str] = Field(default_factory=dict)
    verdict_tone: str = "success"
    # pending | lost | unknown_phase
    verdict_issue: Optional[str] = None
    verdict_unknown_dimensions: list[str] = Field(default_factory=list)


class HPAOut(BaseModel):
    model_config = _ENTITY
    name: str
    namespace: str
    target_kind: str = ""
    target_name: str = ""
    min_replicas: Optional[int] = None
    max_replicas: Optional[int] = None
    # **None = 读不到，不是 0。**
    current_replicas: Optional[int] = None
    desired_replicas: Optional[int] = None
    # `True` = 一个指标都读不到（HPA 什么也不做）；`None` = 没读到这个信息。
    metrics_unavailable: Optional[bool] = None
    age: Optional[str] = None
    age_seconds: Optional[int] = None
    labels: dict[str, str] = Field(default_factory=dict)
    verdict_tone: str = "success"
    # metrics_unavailable | at_max_replicas | no_target_replicas |
    # replicas_unreadable
    verdict_issue: Optional[str] = None
    verdict_unknown_dimensions: list[str] = Field(default_factory=list)


class _ListBase(BaseModel):
    total: int
    facets: dict[str, int] = Field(default_factory=dict)
    scope_total: int


class IngressListOut(_ListBase):
    items: list[IngressOut]


class PVCListOut(_ListBase):
    items: list[PVCOut]


class HPAListOut(_ListBase):
    items: list[HPAOut]
