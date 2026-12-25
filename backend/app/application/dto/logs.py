"""Log DTOs. `LogStreamParams` is the renamed `LogLineOut` so the domain
type no longer leaks "Line/Out" naming from the HTTP layer."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class LogStreamParams(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    timestamp: str
    content: str
    container: str
    severity: str = "unknown"


class LogHistoryOut(BaseModel):
    total: int
    items: list[LogStreamParams]


class HistorySearchOut(BaseModel):
    """历史检索的结果。

    `backend` 是「哪一个后端给出的答案」—— 读者可能同时有两条日志通路
    （apiserver 的当前实例 + 历史后端），说清楚是哪一条，读者才知道
    这批行是不是他预期的那个来源。

    `available` 是**能力**而不是「结果」：它说的是「历史检索这条路此刻
    通不通」，与查到几行无关。两者混在一起就会出现那种最糟的情况 ——
    后端挂了，接口返回 `total=0`，读者以为「这个 Pod 从来没出过错」。
    """

    #: 后端名（"victorialogs"）。空 = 没有配置历史后端。
    backend: str = ""
    #: 这个后端此刻能不能用。False 时 `items` 一定是空的，且原因在
    #: `unavailable_reason` 里。
    available: bool = True
    #: 用不了的原因（人话）。可用时为空串。
    unavailable_reason: str = ""
    #: 查到的行数（本页）。
    total: int = 0
    #: 本页跳过了多少行。
    offset: int = 0
    #: 读者要的时间窗太宽、被收窄了 —— 这是提到的原始起点（ISO）。
    #: 空串 = 没有收窄。收窄时不播报，读者会以为「这个范围里没有」。
    narrowed_from: str = ""
    items: list[LogStreamParams] = []
