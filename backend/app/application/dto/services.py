"""Service DTOs."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

_ENTITY = ConfigDict(from_attributes=True)


class ServicePortOut(BaseModel):
    model_config = _ENTITY
    name: Optional[str] = None
    port: int
    target_port: Optional[str] = None
    protocol: str = "TCP"
    node_port: Optional[int] = None


class ServiceOut(BaseModel):
    model_config = _ENTITY
    name: str
    namespace: str
    type: str
    # `clusterIP: None` 是 headless Service（合法且常见），所以这里允许 None。
    cluster_ip: Optional[str] = None
    external_ips: list[str] = Field(default_factory=list)
    ports: list[ServicePortOut] = Field(default_factory=list)
    selector: dict[str, str] = Field(default_factory=dict)
    age: Optional[str] = None
    # 排序键用的原值。`age` 是给人看的（`3d` / `1m`），同一档内的顺序分不开 ——
    # 排序要的是秒。与 `NodeOut` 用 `age` 的区别：Service 页有排序列。
    age_seconds: Optional[int] = None
    labels: dict[str, str] = Field(default_factory=dict)
    # ── Endpoints ─────────────────────────────────────────────────────
    #
    # **None = 读不到，不是 0。** 「这个 Service 后面没有就绪的地址」是关于
    # 集群的事实；「我们没读到 Endpoints」是关于权限的事实。混成一个，就会
    # 说出「它后面没有 Pod」这种假话，而真相是「我们没读到」。
    #
    # `verdict_issue` 是 `endpoints_unreadable` 时，这个值是 None。
    endpoint_count: Optional[int] = None
    not_ready_endpoint_count: Optional[int] = None
    # 地址本身（就绪 / 未就绪）。`kubectl get endpoints` 给的就是这个 ——
    # 「这个 Pod 的 IP 不在地址里」才能推出「它没被这个 Service 选中」。
    ready_endpoint_addresses: list[str] = Field(default_factory=list)
    not_ready_endpoint_addresses: list[str] = Field(default_factory=list)
    # 读 Endpoints 失败时的原因（若有）。带上它才能说清「为什么没读到」。
    endpoints_error: Optional[str] = None
    # ── 判定（后端算，前端读字段）─────────────────────────────────────
    #
    # 与 pod / node 判定同一个理由：判定必须只有一份。前端不再自己算。
    #
    # verdict_tone: success | warning | error
    # verdict_issue: no_endpoints | no_ports | endpoints_unreadable |
    #                single_endpoint | None（None = 没事可说）
    verdict_tone: str = "success"
    verdict_issue: Optional[str] = None
    # **读不到的维度**（不是「健康的维度」）。
    verdict_unknown_dimensions: list[str] = Field(default_factory=list)


class ServiceListOut(BaseModel):
    """一页 Service + 分面计数。

    total 是**筛选后、分页前**的条数；scope_total 是范围（集群 + 命名空间 +
    搜索词）内的总数 —— 两者并排才能说清「筛后 N / 共 M」。
    """

    total: int
    items: list[ServiceOut]
    facets: dict[str, int] = Field(default_factory=dict)
    scope_total: int
