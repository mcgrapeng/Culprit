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

- `search(...)` —— 一次历史检索，返回一页行（方向与「后面还有没有」都由
  `HistoryPage` 说清）。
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
#:
#: 适配器会向后再端**多要一行**（`limit + 1`）来如实回答「本页之外还有
#: 没有行」。那一行不返回给读者，所以读者拿到的仍然至多 `MAX_HISTORY_LINES`
#: 行；后端那一侧多扫一行，对一个被 limit 兜住的查询来说不是成本。
MAX_HISTORY_LINES = 5000


@dataclass(frozen=True, slots=True)
class HistoryQuery:
    """一次历史检索。

    字段的语义是「**收窄**」：全部留空 = 整个命名空间的全部日志。

    `since` 用 ISO 时间戳（`2026-12-12T10:00:00Z`）或相对形式
    （`5m` / `1h` / `7d`）—— 与 `GET /pods/{ns}/{name}/logs` 的 `since`
    参数同一种形状，读者学一次就够。

    `pod` / `container` 是**精确等值**（不是前缀、不是正则）：读者要的是
    「这个副本」，猜错一个字符就是另一个副本的日志。
    """

    namespace: str
    pod: str | None = None
    container: str | None = None
    #: 起始时刻（含）。`None` = 不限起点。
    since: str | None = None
    #: 结束时刻（**含**）。`None` = 到现在。
    #:
    #: 窗口是闭区间 `[since, until]`：上界那一瞬的行属于窗口 —— 与单 Pod
    #: 面板（adapter 的 apiserver 路径按 `moment > cutoff` 裁）和 stream
    #: 同口径。此前这里写「不含」，而两条实现都是含的，于是同一段
    #: `[since, until]` 在实时与历史两个面给出的行集差一行。需要开区间的
    #: 后端自己转（VictoriaLogs 走 `log_window.exclusive_end`）。
    until: str | None = None
    #: 全文关键词（子串匹配，**大小写不敏感** —— 与实时面板同一个口径；
    #: 实时面默认不敏感，历史面以前敏感，同一个词在两个面板里命中不同）。
    keyword: str | None = None
    #: 查询语法（`level:err container:app -healthz "connection refused"`）。
    #: 解析由 `domain/services/log_query.py` 负责；适配器按自己的能力翻译。
    query: str | None = None
    #: 级别下限（`level:err` 那条路的等价物）。
    #:
    #: 为什么单独一个字段而不是让读者自己写 `level:err`：实时页的级别芯片
    #: 是**点出来的**，读者不必记得级别词怎么拼。历史页若只有自由文本，
    #: 同一个能力就少了一大半 —— 而这一层「读者怎么表达级别条件」在两个
    #: 面板之间必须是同一件事。
    #:
    #: 取值与 `log_query.py` 的级别词表同源（`err` / `error` / `warn` /
    #: `warning` / `info` / `debug` …）。空 = 不限级别。
    level: str | None = None
    #: 裸词与短语按**正则**匹配（而不是字面子串）。
    #:
    #: 实时面板有这两枚开关（`.*` 与 `Aa`），历史面板原来没有 —— 于是
    #: 「同一个表达式在两个面板命中不同」，而读者只会以为日志有问题。
    #:
    #: 方言是 **RE2**（VictoriaLogs 的引擎），不是 JS 的 RegExp：反向引用
    #: 与环视**不支持**。读者写的正则若在 RE2 下编不过，当作字面量
    #: （与实时面板的回落一致）—— 而不是让后端返回 400。
    regex: bool = False
    #: 裸词与短语**区分大小写**。
    #:
    #: 默认不敏感（与实时面板一致）。历史面以前**是**敏感的，于是同一个
    #: 词在两个面板里命中不同。
    case_sensitive: bool = False
    #: 最多返回多少行。适配器必须**再收一刀**（硬上限），不能只信这个。
    limit: int = 500
    #: 跳过多少行（分页）。
    offset: int = 0
    #: 排序方向：`asc`（默认，最早在前 —— 与 apiserver 那条路同约定）或
    #: `desc`（最新在前）。值班时最想看的是「最近那段」，正序把它放在
    #: 最后一页。认不出的值按 `asc` 处理（不猜读者的意图）。
    sort: str = "asc"


@dataclass(frozen=True, slots=True)
class HistoryPage:
    """一次检索的一页结果。

    `entries` 至多 `query.limit` 行，按 `query.sort` 的方向排好。

    `has_more` 是**事实**，不是猜测：适配器向后端多要一行，拿到就说明本页
    之外确实还有行。响应里的 `total` 因此是**本页行数**，不是总数 ——
    LogsQL 的 `/select/logsql/query` 不给总数，把「不知道」说成「总数为 N」
    会让读者以为翻完这一页就翻完了。

    `trace_match` 说明 `trace:` 条件实际走的是哪条路：`"field"`（后端把
    trace id 存在独立字段里，精确匹配那个字段）、`"message"`（没配字段，
    回落在正文里做子串匹配）、`""`（这次查询没有 `trace:` 条件）。回落的
    语义与精确匹配不同（OTel 集群把 trace 放在独立字段，正文里根本没有），
    所以如实报出去，不静默变语义。
    """

    entries: tuple[LogEntry, ...] = ()
    has_more: bool = False
    trace_match: str = ""


class HistoryBackendUnavailable(Exception):
    """历史日志后端此刻用不了。

    与「查到了零条」严格分开 —— 后者是关于集群的事实，前者是关于**我们
    与后端之间那条链路**的事实。把它混成一个，读者就会拿「没查到」当
    「不存在」。
    """


@dataclass(frozen=True, slots=True)
class HistoryHitBucket:
    """一个时间桶的计数。

    `start` / `end` 是毫秒 epoch（与前端 `TimeBucket` 同形）。
    `errors` 是这一桶里**级别为错误及以上**的行数 —— 只统计后端认得的
    级别字段，读不到就是 0（不编）。
    """

    start: int
    end: int
    count: int
    errors: int


@dataclass(frozen=True, slots=True)
class HistoryHits:
    """整个范围的日志量分布（不是一页的）。

    `buckets` 按时间升序；`step_ms` 是桶宽（毫秒）；`total` 是这次查询在
    整个范围内的命中总数（后端给的真数，不是把桶加起来的估计）。

    空桶**必须保留**（与前端 `lib/logHistogram` 同一条口径）：空桶说的是
    「这段时间没有日志」，丢掉空桶会让两次尖峰看起来挨在一起。
    """

    buckets: tuple[HistoryHitBucket, ...] = ()
    step_ms: int = 0
    total: int = 0
    #: 读者没给起点时我们用的窗口下限（ISO）。空串 = 读者给了起点。
    #:
    #: 为什么必须报：VL 的 `start` 缺省是「库里最早一条日志」，一个跑了
    #: 一年的后端会从一年前开始分桶；我们按 30 天上限取，界面上要说清楚
    #: —— 否则读者以为图上是全部历史。
    window_floor: str = ""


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

    async def hits(self, query: HistoryQuery, *, buckets: int = 40) -> HistoryHits:
        """整个范围的日志量分布 —— 「尖峰在哪一段」。

        与 `search` 同一条查询条件（同一门语法、同一条权限闸），但**不
        分页**：它给的是「这段时间一共有多少行、怎么分布」。

        ## 为什么这一步必须由后端做

        历史检索一页 500 行，前端只有一页 —— 在那一页上算直方图得到的是
        「这一页怎么分布」，而读者问的是「这个范围怎么分布」。两个问题
        长得像，答案差得远：真正的尖峰可能正好落在你翻不到的第 7 页上。

        ## 读不到怎么说

        抛 `HistoryBackendUnavailable` 表示「没查到」；返回空 buckets 表示
        「查到了，这段时间确实没有行」。前者绝不能变成后者。
        """
        ...

    async def search(self, query: HistoryQuery) -> HistoryPage:
        """按 `query.sort` 的方向返回匹配的一页行。

        抛 `HistoryBackendUnavailable` 表示「没查到 / 连不上」；
        返回空页表示「查到了，确实没有」。

        方向是**契约**的一部分：适配器不能因为后端返回的顺序就改它 ——
        前端按 `sort` 渲染，方向翻了读者看到的时间轴就是反的。
        """
        ...
