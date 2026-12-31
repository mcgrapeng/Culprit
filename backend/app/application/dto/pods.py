"""Pod and container DTOs."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

_ENTITY = ConfigDict(from_attributes=True)


class ContainerOut(BaseModel):
    model_config = _ENTITY
    name: str
    image: str
    ready: bool
    state: str
    restart_count: int
    reason: Optional[str] = None
    message: Optional[str] = None
    started_at: Optional[str] = None


class PodOut(BaseModel):
    model_config = _ENTITY
    name: str
    namespace: str
    node: Optional[str] = None
    pod_ip: Optional[str] = None
    phase: str
    reason: Optional[str] = None
    message: Optional[str] = None
    restart_count: int = 0
    age: Optional[str] = None
    labels: dict[str, str]
    containers: list[ContainerOut]
    owner_kind: Optional[str] = None
    owner_name: Optional[str] = None
    #: False = 没读到 `status.containerStatuses` 字段（不是「没有容器」）。
    #: `verdict` 已经跟着落到 warning / container；这个字段让界面能说清
    #: 「读不到」而不是渲染成 `0/0`。
    containers_readable: bool = True
    # 判定：后端是唯一源（app/domain/services/pod_verdict.py）。前端
    # podVerdict.ts 读这两个字段，自己不再算 —— 只在数据里没有它们时
    # （30 秒缓存里的旧快照）才回退到本地计算。
    #   verdict:      "error" | "warning" | None（None = 没话可说，不是读不到）
    #   verdict_kind: "container" | "restarts" | None（哪一条轴说了话）
    verdict: Optional[str] = None
    verdict_kind: Optional[str] = None


class PodFacetsOut(BaseModel):
    """分面计数：每个分面的数字都在**另一个分面**的约束下算。

    以前前端自己算（「正常 · 273」旁边写着「0 个结果」——两个数字隔 200px
    互相矛盾）。现在后端给一份，前端只读。

    status: 键是 status 值（all / error / warning / ok，以及传入的 phase 值），
            值是在 attention 约束下的条数 —— 「点了会看到几行」。
    attention: 在 status 约束下要人看一眼的条数。
    """

    status: dict[str, int]
    attention: int


class PodListOut(BaseModel):
    """一页 Pod。

    total 是**筛选后、分页前**的条数（翻页器用它算总页数），不是范围内总数
    —— 范围内总数是 `scope_total`，副标题的「筛后 N / 共 M」要的是这两个数
    并排。
    """

    total: int
    items: list[PodOut]
    facets: PodFacetsOut
    # 范围内（集群 + 命名空间 + 搜索词）的总数，不受 status / attention 约束。
    scope_total: int