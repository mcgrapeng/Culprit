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
    #: 这一行来自哪个 Pod。历史检索（跨 Pod）填它 —— 否则搜到一行错误，
    #: 读者无从知道是哪个副本打的。apiserver 那条路是 `None`：那次读本来就
    #: 只有一个 Pod（名字在 URL 里），再重复一遍只会让人以为它是别的来源。
    pod: str | None = None


class LogHistoryOut(BaseModel):
    total: int
    items: list[LogStreamParams]


class HistoryBucketOut(BaseModel):
    """一个时间桶的计数（毫秒 epoch 的 `[start, end)`）。

    `errors` 只由后端认得的级别字段算出 —— 读不到就是 0，不编。
    """

    start: int
    end: int
    count: int
    errors: int = 0


class HistoryHitsOut(BaseModel):
    """整个范围的日志量分布 —— 不是一页的。

    `available=False` 的含义与 `HistorySearchOut` **逐字相同**：它说的是
    「这条链路此刻通不通」，与「查到了多少行」是两件事。界面拿到它就画
    一张空图，会被读成「这段时间没有日志」—— 所以它必须带原因。

    `buckets` 按时间升序、等宽（`step_ms`）。空桶保留：空桶说的是「这段
    时间没有日志」这个事实，丢掉它会让两次尖峰看起来挨在一起。
    """

    backend: str = ""
    available: bool = True
    unavailable_reason: str = ""
    #: 时间窗被收窄时带上的原始起点（与 `HistorySearchOut` 同一口径）。
    narrowed_from: str = ""
    #: 桶宽（毫秒）。0 = 没有桶（没有数据，或后端没给）。
    step_ms: int = 0
    #: 读者没给起点时统计用到的窗口下限（ISO）。空串 = 读者给了起点。
    #:
    #: 后端不给起点会从「库里最早一条日志」开始分桶 —— 一个跑了很久的后端
    #: 就是无界统计。我们按 30 天取，并把这件事说出去。
    window_floor: str = ""
    #: 整个范围的命中总数（后端给的真数，不是把桶加起来的估计）。
    total: int = 0
    buckets: list[HistoryBucketOut] = []
    #: 这次统计带了级别条件吗？带了就是**近似**口径。
    #:
    #: 分布是后端在对齐到等宽时间桶时数出来的 —— 要用 Culprit 的分类器
    #: 精确判定就得把整个范围读回来逐行分类，那正是「廉价统计整个范围」
    #: 要避免的。所以带级别条件时这张图按**后端近似**口径统计（多候选级别
    #: 字段 OR + 正文级别词 + OTel 数值区间），与列表的精确判定**可能不
    #: 一致**。这件事必须说出来 —— 否则读者会拿图上的峰与列表里的行数对
    #: 账，对不上却不知道差在哪。
    #:
    #: 与 `HistorySearchOut.level_exact` 同名同义：这里永远是 False
    #: （分布不做后置精筛），但「有没有带级别条件」这件事由
    #: `level_approximate` 单独说。
    level_exact: bool = False
    #: 这次统计带了级别条件（芯片点出来的 `level` 参数，或 `query` 里手写
    #: 的 `level:` / `severity:`）。带了就说明这张图是近似口径。
    level_approximate: bool = False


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
    #: **本页**的行数 —— 不是总数。后端（LogsQL）不给总数，我们也不编一个：
    #: 「总数为 N」会让读者以为翻完这一页就翻完了。要判断「后面还有没有」，
    #: 看 `has_more`。
    total: int = 0
    #: 本页之外还有没有行。这是事实而不是猜测：适配器向后端多要一行，
    #: 拿到就说明确实还有。
    has_more: bool = False
    #: `trace:` 条件实际走的是哪条路：`"field"`（后端把 trace id 存在独立
    #: 字段里，精确匹配那个字段）、`"message"`（没配字段，回落在正文里做
    #: 子串匹配）、`""`（这次查询没有 `trace:` 条件）。回落不是等价语义 ——
    #: OTel 集群把 trace 放在独立字段里，正文里根本没有 —— 所以如实报出去。
    trace_match: str = ""
    #: 本页跳过了多少行 —— 指**返回的行集**里跳过的行数。
    #:
    #: 它与「交给历史后端的 offset」不总是同一个数：带级别条件时后端那边
    #: 从 0 读（级别要精筛，精筛会改变行的位置），而这一页在精筛后的行集里
    #: 确实跳过了这么多行。
    offset: int = 0
    #: 这次检索有没有**级别条件**，以及那个条件是粗筛还是精筛。
    #:
    #: 级别是 Culprit 的分类器算出来的，VictoriaLogs 侧只能做近似（多字段
    #: OR + 正文级别词 + OTel 数值区间）—— 所以带级别条件时后端会在读回
    #: 来之后用分类器**再筛一遍**。让这件事显式：界面要能说「这个条件的
    #: 级别是精确判定过的」。
    level_exact: bool = False
    #: 后端一共返回了多少行给这次精筛（粗筛的命中数）。
    level_read: int = 0
    #: 其中被分类器筛掉了几行 —— 粗筛是近似，这才是有多少行**不**符合。
    #: 「读了 40 行、筛掉 37 行」是读者能当场核对的事；静默筛掉不是。
    level_dropped: int = 0
    #: 读者要的时间窗太宽、被收窄了 —— 这是提到的原始起点（ISO）。
    #: 空串 = 没有收窄。收窄时不播报，读者会以为「这个范围里没有」。
    narrowed_from: str = ""
    items: list[LogStreamParams] = []
