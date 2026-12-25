"""历史日志后端 —— 一个**可选**的出站端口。

## 为什么它是可选的

Culprit 的默认行为是「读当前实例的日志 + `--previous`」，那一条走
apiserver，不依赖任何外部组件。这条路**永远可用**，不许被任何配置改写。

历史日志后端（VictoriaLogs / Loki / …）是**加法**：装上它，读者才能
跨 Pod、跨时间窗检索早就不在容器里的那些行。它不在时，产品少一个功能，
不是坏掉 —— 所以它必须满足三件事：

1. **零必需依赖。** 端口与它的实现都不许出现在默认安装路径上。
2. **零必需配置。** 没配就等于没有，行为与现在逐字相同。
3. **不改变只读立场。** 历史日志是**读**，不是写；适配器不碰集群。

## 端口形状

一个历史日志后端要能被 Culprit 用，只须回答一个问题：

> 「这个命名空间（可选：某个 Pod、某个容器、某个时间窗、某个关键词）
>   里，有哪些日志行？」

所以端口只有两个方法：

- `search(...)` —— 一次历史检索，返回按时间正序的行。
- `available()` —— 这个后端此刻能不能用。

`available()` 是关键：后端配了但**连不上**（容器停了、网络断了、
凭证过期）时，接口必须说「历史检索不可用」，而**不能**说「没有匹配
的日志」。后者是关于集群的一句假事实 —— 读者会据此认定「这个 Pod 从来
没出过错」，而真相是「我们没查到」。

## 跨 Pod 全文检索

这是本端口存在的理由，也是当前 apiserver 路径给不了的：apiserver 只知道
**一个 Pod 的当前实例**（加上 `--previous` 的上一轮）。历史后端知道
**整个命名空间里所有 Pod 留下的所有行** —— 包括三天前被删掉的 Pod、
包括已经跑完的 Job、包括同一个 Pod 的第十七次重启。

因此 `search` 的 `pod` / `container` 都可以为空：空 = 整个命名空间。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from app.domain.entities.resources import LogEntry

#: 适配器自己的硬上限 —— `HistoryQuery.limit` 是**读者的请求**，这个是
#: **我们能承受的**。两者取小。
#:
#: 没有它，一个 `limit=100000` 的请求会把后端的内存吃光，而它是
#: **读**操作 —— 一个只读界面也能把别人的服务打挂。
MAX_HISTORY_LINES = 5000


@dataclass(frozen=True, slots=True)
class HistoryQuery:
    """一次历史检索。

    字段的语义是「**收窄**」：全部留空 = 整个命名空间的全部日志。

    `since` 用 ISO 时间戳（`2026-12-12T10:00:00Z`）或相对形式
    （`5m` / `1h` / `7d`）—— 与 `GET /pods/{ns}/{name}/logs` 的 `since`
    参数同一种形状，读者学一次就够。
    """

    namespace: str
    pod: str | None = None
    container: str | None = None
    #: 起始时刻（含）。`None` = 不限起点。
    since: str | None = None
    #: 结束时刻（不含）。`None` = 到现在。
    until: str | None = None
    #: 全文关键词（子串匹配，大小写不敏感）。
    keyword: str | None = None
    #: 查询语法（`level:err container:app -healthz "connection refused"`）。
    #: 解析由 `domain/services/log_query.py` 负责；适配器按自己的能力翻译。
    query: str | None = None
    #: 最多返回多少行。适配器必须**再收一刀**（硬上限），不能只信这个。
    limit: int = 500
    #: 跳过多少行（分页）。
    offset: int = 0


class HistoryBackendUnavailable(Exception):
    """历史日志后端此刻用不了。

    与「查到了零条」严格分开 —— 后者是关于集群的事实，前者是关于**我们
    与后端之间那条链路**的事实。把它混成一个，读者就会拿「没查到」当
    「不存在」。
    """


@runtime_checkable
class HistoricalLogPort(Protocol):
    """历史日志后端。

    实现方（`infrastructure/logs/` 下的适配器）负责翻译成各后端自己的
    查询语言，但**必须**守住两条：

    - 只读。不写、不删、不改集群里的任何东西。
    - 读不到就说读不到。异常不是「零条」。
    """

    #: 这个后端叫什么（出现在日志与「能力」列表里）。
    name: str

    async def available(self) -> bool:
        """此刻能不能用。

        返回 False 时，接口要说「历史检索不可用」，**不是**「没有匹配
        的日志」。
        """
        ...

    async def search(self, query: HistoryQuery) -> list[LogEntry]:
        """按时间**正序**返回匹配的行。

        抛 `HistoryBackendUnavailable` 表示「没查到 / 连不上」；
        返回空列表表示「查到了，确实没有」。
        """
        ...
