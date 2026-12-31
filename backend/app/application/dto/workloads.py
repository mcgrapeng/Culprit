"""Workload DTOs（Deployment / StatefulSet / DaemonSet / ReplicaSet）。"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

_ENTITY = ConfigDict(from_attributes=True)


class WorkloadConditionOut(BaseModel):
    model_config = _ENTITY
    type: str
    # `status` 是原样的 "True" / "False" / "Unknown"，不是 bool —— 转 bool
    # 就分不出「否」与「没读到」。
    status: str
    reason: Optional[str] = None
    message: Optional[str] = None


class WorkloadOut(BaseModel):
    model_config = _ENTITY
    kind: str
    name: str
    namespace: str
    # ── 副本数。**None = 读不到，不是 0。** ───────────────────────────
    #
    # 「一个就绪的都没有」是关于集群的事实；「我们没读到」是关于这个资源
    # 报没报那个字段的事实。混成一个，就会说出「这个 Deployment 起不来」
    # 这种假话 —— 而它可能只是刚创建、controller 还没回填 status。
    desired_replicas: Optional[int] = None
    ready_replicas: Optional[int] = None
    available_replicas: Optional[int] = None
    updated_replicas: Optional[int] = None
    conditions: list[WorkloadConditionOut] = Field(default_factory=list)
    images: list[str] = Field(default_factory=list)
    age: Optional[str] = None
    # 排序键用的原值（`age` 是给人看的，同一档内分不开）。
    age_seconds: Optional[int] = None
    labels: dict[str, str] = Field(default_factory=dict)
    # ── 判定（后端算，前端读字段）─────────────────────────────────────
    #
    # verdict_tone: success | warning | error
    # verdict_issue: none_ready | partial_ready | update_stalled |
    #                progress_deadline_exceeded | replicas_unreadable |
    #                None（None = 没事可说）
    verdict_tone: str = "success"
    verdict_issue: Optional[str] = None
    # **读不到的维度**（不是「健康的维度」）。
    verdict_unknown_dimensions: list[str] = Field(default_factory=list)


class WorkloadListOut(BaseModel):
    """一页工作负载 + 分面计数。

    total 是**筛选后、分页前**的条数；scope_total 是范围（集群 + 命名空间
    + kind + 搜索词）内的总数 —— 两者并排才能说清「筛后 N / 共 M」。
    """

    total: int
    items: list[WorkloadOut]
    facets: dict[str, int] = Field(default_factory=dict)
    scope_total: int
