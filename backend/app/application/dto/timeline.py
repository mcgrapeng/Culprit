"""时间线的 DTO。"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class TimelineFactOut(BaseModel):
    """一条带时间的事实。

    `kind` 是 `event` / `rollout` / `container_start` 之一 —— 前端按它选
    图标与颜色，不靠猜标题。
    """

    model_config = ConfigDict(from_attributes=True)
    kind: str
    at: str
    title: str
    subject_kind: str = ""
    subject_name: str = ""
    namespace: str = ""
    severity: Optional[str] = None
    count: Optional[int] = None
    revision: Optional[int] = None
    detail: str = ""


class TimelineOut(BaseModel):
    """`GET /timeline` 的响应。

    ## 三个数字必须一起看

    - `total`：截断**前**的条数。`len(items) < total` 就是被截了。
    - `truncated`：被截了没有。它与 `total` 是同一件事的两种说法，但
      前端只读这一个布尔值（判「200 条就是全部」是个很容易犯的错）。
    - `undated`：有实体但没时间戳、因此进不了轴的条数。它不是 0 的时候
      读者应该知道 —— 一份在缺失 3 条时间点的轴上做出的「就是那一刻」
      推论，在那 3 条上不成立。

    ## `unreadable` 不是空数组

    读不到的那个来源（`events` / `workloads`）会出现在这里。空数组 = 都
    读到了。把「没权限读事件」显示成「没有事件」是关于集群的假话，而这一页
    的存在前提就是那些话不能出现。
    """

    total: int
    truncated: bool = False
    undated: int = 0
    unreadable: list[str] = Field(default_factory=list)
    items: list[TimelineFactOut] = Field(default_factory=list)
