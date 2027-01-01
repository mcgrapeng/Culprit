"""AI 服务端取证：让模型能自己取到日志证据。

## 解决的问题

AI 分析的日志证据**全部由浏览器传上来**（`routes/ai.py` 的 `log_lines`）。
模型只能分析「人已经筛出来放在屏幕上的那几行」—— 想让它看「某个 trace 在
另一个 Pod 的日志」或「三小时前那段」，人得先在 UI 里筛出来，而 UI 只能
筛当前这一个 Pod。

这不是「模型不够聪明」，是**证据通道太窄**。

## 为什么不做成「模型自己调工具」

让模型调 `read_pod_logs` 这类函数（LiteLLM 支持 `tools` / `tool_choice`）
是另一条路，但它与 Culprit 的产品前提冲突：

1. **provider 无保证。** Culprit 明确支持「任意 OpenAI 兼容端点」——
   内网自建网关、老版本 vLLM、某些代理**不支持 tools**。开着就是「配了
   模型但功能随机失效」。
2. **不可观测。** 现在每次模型调用都对应**一次**读者看得见的请求。
   工具循环里模型可能连调 5 次，而每一次都是一次打集群。
3. **循环无界。** 现有的守卫（`routes/ai.py` 的 `_limit_model_calls`
   20 次/分钟、`ai_llm_timeout_seconds` 45 秒）都是**按请求**计的。
4. **信任边界扩张。** 模型会拿到「能指定 namespace/pod/时间窗」的接口 ——
   一次幻觉出来的 Pod 名会变成一次真实的集群读取。

所以取证是**一次显式的检索请求**：条件由人给，执行由服务端做，模型只
**收到**一段说明「我按什么条件找过、找到多少、哪些没找到」的证据。

## 复用什么

- **单 Pod 读**：`LogUseCases.read_history`（`use_cases/logs.py`）——
  与 `EvidencePackUseCases.build` 同一个用法。
- **多 Pod 并发读**：`gather_pods`（`domain/services/aggregate_logs.py`）——
  并发上限 8、每 Pod 超时 10 秒、每 Pod 读失败不拖垮整批、归属标注、
  截断标记。**不重写这套**。
- **筛选**：`LogQueryMatcher`（`domain/services/log_match.py`）——
  按查询语法在内存里匹配行。后端此前**没有**这一步（`log_query.py` 只
  解析不匹配，`LogTerm.is_at_least` 全仓无调用者）。
- **净化**：`AIUseCases.prepare_evidence`（`use_cases/ai.py`）—— 遮蔽 →
  去噪 → 预算。与浏览器那份**同一条链路**。

## 净化为什么必须在服务端

日志片段是浏览器读出来 POST 上来的，**客户端能改**。所以遮蔽（凭据、
JWT、URL 口令、`password=` 键值对）必须在服务端做 —— 只在界面上做的话，
任何一个绕过界面的客户端都能把明文送给模型。

服务端自取的行同样要过这一条：**它们也是日志**。

## 哪些条件能真收窄回传量

**能下推到集群侧**：`namespace`、`pod`、`container`（apiserver 的
`container` 参数）、`since`（kubelet 的 `sinceSeconds`）、`tail_lines`。

**只能取回来之后在内存里筛**：`level`、`trace`、JSON 字段、裸词、排除项。

**级别为什么不能下推**：级别是 Culprit 的分类器算出来的
（`domain/services/log_classifier.py`），**不是集群里的字段** —— kubelet
不认级别。所以「只要 error 行」集群侧没法替我们做。这一点在结果里必须
如实说（见 `retrieval_summary`），否则读者会以为集群侧筛过了。

## 读不到的两档

- **命名空间读不到** → 往上抛，由 `k8s_call` 映射成 403/502。这时候连
  「有哪些 Pod」都不知道，回一个空结果就是在编。
- **某些 Pod 的日志读不到** → 进 `unreadable_pods`，其它 Pod 的行照常给。
  「读不到」与「没有日志」是两件事（PRODUCT.md 原则 2）。
"""
from __future__ import annotations

from dataclasses import dataclass

from app.application.ports.outbound import K8sRepositoryPort
from app.application.use_cases.logs import LogUseCases
from app.domain.services.aggregate_logs import (
    DEFAULT_POD_TIMEOUT,
    MAX_CONCURRENT_PODS,
    MAX_PODS,
    gather_pods,
)
from app.domain.services.log_match import (
    LogQueryMatcher,
    MatchableLine,
    json_field_names,
)
from app.domain.services.since import (
    normalize_until,
    since_to_seconds,
    until_to_datetime,
)
from app.domain.value_objects.primitives import LabelSelector, ResourceRef

#: 每个 Pod 读多少行。与 `/pods/{ns}/{name}/logs` 同一个区间，默认 200 ——
#: 取证要的是「够模型看清一段上下文」，不是「把整个 Pod 搬过来」。
DEFAULT_TAIL = 200
MIN_TAIL = 10
MAX_TAIL = 5000

#: 最多带回多少行。取证的行会与浏览器那份一起进 prompt，两份加起来要过
#: token 预算（`log_budget.py` 的 8,000）—— 所以这里给一个独立的界。
DEFAULT_LIMIT = 200
MIN_LIMIT = 10
MAX_LIMIT = 500

#: 一次取证最多读几个 Pod。与聚合日志同一个上限（`MAX_PODS`）——
#: 「这条轴还有没有可读性」是同一条理由。
MAX_RETRIEVAL_PODS = MAX_PODS

#: 一次取证**扫描**多少行上限（筛之前的）。
#:
#: 这是防爆内存的兜底，不是产品语义 —— 真正的裁剪是 `limit`（筛完之后按
#: 命中数裁）。给得比聚合那条路的 `MAX_LINES`（5000）大，因为取证要
#: **先筛后截**：先截到最近 5000 行再筛，一段三小时前的 ERROR（明明在
#: 扫描范围里）会被悄悄丢掉。
MAX_SCANNED_LINES = 50_000


@dataclass(frozen=True, slots=True)
class RetrievalRequest:
    """一次取证的请求。

    **条件由人给**：读者知道该查什么（哪个 Pod、什么级别、哪段时间），
    服务端负责执行。模型不参与决定检索什么 ——
    见模块文档「为什么不做成模型自己调工具」。
    """

    namespace: str
    query: str = ""
    since: str | None = None
    until: str | None = None
    container: str | None = None
    pod: str | None = None
    tail_lines: int = DEFAULT_TAIL
    limit: int = DEFAULT_LIMIT
    #: 读**上一轮**（`kubectl logs --previous` 那份）而不是当前实例。
    #:
    #: 重启过的容器，根因在上一轮：现在跑着的那一轮只带「进程起来了」，而
    #: 「为什么死」写在上一轮里。默认 False —— 开关关掉时行为与从前逐字相同。
    previous: bool = False


@dataclass(frozen=True, slots=True)
class RetrievedEvidence:
    """取证的结果 —— 一段带归属的行，外加「找过什么、找到多少」的事实。

    **那四个数字/列表是一起看的**（与 `AggregatedLogs` 同一纪律）：
    `pods_total`（找了多少个 Pod）、`pods_read`（真读到日志的）、
    `unreadable_pods`（读失败的，名字给出来）、`skipped_pods`（超过上限
    **没读**的 —— 与「读不到」是两件事）。

    `matched` 与 `total_scanned` 分开：前者是**命中查询的行数**，后者是
    **扫描过的行数**。「扫描 500 行命中 0 行」与「扫描 0 行」是两件事。
    """

    lines: tuple[str, ...] = ()
    pods_total: int = 0
    pods_read: int = 0
    unreadable_pods: tuple[str, ...] = ()
    #: **没有上一轮**的 Pod —— 读成功了，答案是「它从未重启过」。
    #: 与 `unreadable_pods` 分开：那会变成 prompt 里的「日志读不到」。
    no_previous_instance_pods: tuple[str, ...] = ()
    skipped_pods: tuple[str, ...] = ()
    total_scanned: int = 0
    matched: int = 0
    #: 被保留、但**理由是读不出 JSON 字段**的行数（这一行不是 JSON，或没有
    #: 那个字段）。
    #:
    #: 保留它们是**有意的**（不藏证据 —— `log_match._json_state`），但它们不是
    #: 命中。把它们算进 `matched` 会让 prompt 头写「3 matched the query」而真实
    #: 命中是 0 —— 一句关于证据的假事实，模型会据此说「有三行 status=500」。
    unreadable_field_kept: int = 0
    truncated: bool = False
    #: 扫描上限砍掉的行数 —— **我们根本没看过**的行，与「看过而没命中」
    #: 是两件事。
    scan_dropped: int = 0
    redacted_count: int = 0

    @property
    def empty(self) -> bool:
        return not self.lines


class AIRetrievalUseCases:
    """取证用例：条件 → 集群里的行。"""

    def __init__(self, repo: K8sRepositoryPort, logs: LogUseCases):
        self._repo = repo
        # 复用单 Pod 的读 —— 它已经做了容器展开、时间戳、严重度分类。
        self._logs = logs

    async def retrieve(
        self, cluster: str | None, req: RetrievalRequest,
    ) -> RetrievedEvidence:
        """按条件去集群取日志。

        **校验在读集群之前**：`gather_pods` 把每个 Pod 的异常都记成「读
        不到」，所以坏输入如果一路传到 adapter 去抛，端点会回 200 + 0 行 +
        全部 Pod 进 `unreadable_pods` —— 把「输入错了」说成「我们读不到
        日志」。
        """
        since = self._validate_since(req.since)
        until = self._validate_until(req.until, since)
        matcher = LogQueryMatcher.parse(req.query)

        # 找目标 Pod。给了 pod 名就只找它；没给就找整个命名空间。
        #
        # `LabelSelector()` 是空选择器 —— 适配器只在 `pairs` 非空时才下推
        # （`adapter.py:264-265`），所以这里等于「列出这个命名空间的
        # 全部 Pod」。
        pods = await self._repo.list_pods(
            cluster, req.namespace, LabelSelector(), req.pod or None, None,
        )
        if req.pod:
            # 指定了 Pod 名 —— 只认它，不认「名字包含它」的其它 Pod。
            pods = [p for p in pods if p.name == req.pod]
        # 名字排序 —— 与 `pods_for` 同一理由：结果要可重复。
        pods = sorted(pods, key=lambda p: p.name)

        async def _read_one(pod):
            ref = ResourceRef(
                cluster=cluster or "", namespace=pod.namespace,
                kind="Pod", name=pod.name,
            )
            entries = await self._logs.read_history(
                ref, req.container, req.tail_lines,
                since=since, until=until, previous=req.previous,
            )
            return [
                MatchableLine(
                    content=e.content, container=e.container, pod=pod.name,
                    severity=e.severity, timestamp=e.timestamp,
                )
                for e in entries
            ]

        # `gather_pods` 已经脱敏过一次（它按 Pod 分组做，跨行 PEM 块才不漏）。
        # 遮蔽是**保行数**且幂等的（`log_redact.py`），所以在这里按查询筛行
        # 不会让行号错位，也不会把凭据放出去。
        #
        # **先筛后截**：聚合那条路是「先合并成轴再截」，而取证要的是
        # 「命中查询的那些行」—— 若先截到最近 5000 行再筛，一段三小时前
        # 的 ERROR（明明在扫描范围里）会被悄悄丢掉，模型看到的就少了证据。
        # 所以这里给 `gather_pods` 一个**足够大的**上限（它只是防爆内存的
        # 兜底），真正的裁剪在筛完之后按 `limit` 做。
        gathered = await gather_pods(
            pods, read_one=_read_one,
            max_pods=MAX_RETRIEVAL_PODS, concurrency=MAX_CONCURRENT_PODS,
            max_lines=MAX_SCANNED_LINES, per_pod_timeout=DEFAULT_POD_TIMEOUT,
        )

        scanned = len(gathered.lines)
        candidates = [
            MatchableLine(
                content=line.content, container=line.container,
                pod=line.pod, severity=line.severity,
                timestamp=line.timestamp,
            )
            for line in gathered.lines
        ]
        # **跨行共享的 trace id** —— 与前端 `buildTraceIdMap` 同一口径。逐行取
        # 「行内第一个 UUID」会把每请求唯一的 `httpRequestId` 当成 trace，于是
        # 同一个 `trace:` 查询在屏幕（5 行）与取证（1 行）里筛出不同的行。
        #
        # 条件只在查询里真有 `trace:` 时才算 —— 整批扫一遍正则不是白做的。
        if matcher.has_trace_term():
            matcher = matcher.with_trace_ids_from([l.content for l in candidates])
        # **这批行有哪些 JSON 字段名** —— `a=b` 可能是 base64 的一段。前端
        # `useLogFilters` 的 `jsonFieldNames` 做的是同一件事；不传的话
        # `_json_keys` 恒为 None，于是 `a=b` 在纯文本行上按「字段读不出来」
        # 保留，而前端按子串判不匹配就丢掉 —— 同一个查询两边给的行数不同。
        if matcher.has_json_term():
            matcher = matcher.with_json_keys(
                json_field_names([l.content for l in candidates]),
            )
        # **保留**与**命中**是两件事（`LogQueryMatcher.classify`）：
        # 读不出 JSON 字段的行照旧保留（不藏证据），但不能算进 `matched` ——
        # 否则纯文本日志上跑 `status=500` 会报「3 matched」而真实命中是 0，
        # 模型据此说「有三行 status=500」。
        #
        # 一次分类，两种用途：`classify` 跑一次就够（逐行跑正则/JSON 解析，
        # 10k 行跑两遍是白花的）。
        kept: list[MatchableLine] = []
        true_matched = 0
        for line in candidates:
            state = matcher.classify(line)
            if state == "miss":
                continue
            kept.append(line)
            if state == "match":
                true_matched += 1
        kept_unknown = len(kept) - true_matched
        matched_lines = kept
        # 按时间正序 —— 模型读的日志是时间序的（「most recent last」是
        # prompt 头的约定）。
        matched_lines.sort(key=lambda l: (l.timestamp, l.pod, l.container))
        limited = matched_lines[-req.limit:] if req.limit else matched_lines

        # 扫描上限砍掉的行数。`gathered.total` 是截断前的条数 ——
        # 两者不等就说明**有些行我们根本没看过**，那与「看过而没命中」是
        # 两件事，必须分开报。
        scan_dropped = max(0, gathered.total - scanned)

        return RetrievedEvidence(
            lines=tuple(_attributed(l) for l in limited),
            pods_total=gathered.pods_total,
            pods_read=gathered.pods_read,
            unreadable_pods=gathered.unreadable_pods,
            no_previous_instance_pods=gathered.no_previous_instance_pods,
            skipped_pods=gathered.skipped_pods,
            total_scanned=scanned,
            matched=true_matched,
            unreadable_field_kept=kept_unknown,
            # 截断说的是**返回的行**与**保留的行**之间 —— 保留的行里既有命中
            # 也有「读不出字段」的，所以分母不能用 `matched`。
            truncated=len(limited) < len(matched_lines),
            scan_dropped=scan_dropped,
            redacted_count=gathered.redacted_count,
        )

    @staticmethod
    def _validate_since(since: str | None) -> str | None:
        if not since or not since.strip():
            return None
        try:
            since_to_seconds(since)
        except ValueError as e:
            raise ValueError(
                "since 无法解析，或用了一个不存在的窗口："
                "示例 5m / 2h / 24h / 2026-01-01T00:00:00Z"
            ) from e
        return since.strip()

    @staticmethod
    def _validate_until(
        until: str | None, since: str | None,
    ) -> str | None:
        if not until or not until.strip():
            return None
        normalized = normalize_until(until)
        try:
            hi = until_to_datetime(normalized)
        except ValueError as e:
            raise ValueError(
                "until 无法解析：示例 2026-01-01T00:00:00Z"
            ) from e
        if since:
            try:
                lo = until_to_datetime(normalize_until(since))
            except ValueError:
                lo = None
            if lo is not None and hi <= lo:
                raise ValueError("until 必须晚于 since")
        return normalized


def _attributed(line: MatchableLine) -> str:
    """一行加上归属前缀 —— 与浏览器那份**同一个形状**。

    前缀形状：`<ISO 时间戳> [<级别>] [<pod>/<container>] <正文>`
    （`frontend/src/domain/services/aiCitations.ts` 的 `attributedEvidenceLine`
    同款）。两份证据用同一个形状，模型读起来是一套。

    **没有时间戳就不写时间戳** —— 一个空的时间戳列会让模型以为那一刻
    发生过。
    """
    parts: list[str] = []
    if line.timestamp:
        parts.append(line.timestamp)
    if line.severity and line.severity != "unknown":
        parts.append(f"[{line.severity}]")
    attribution = f"{line.pod}/{line.container}" if line.pod else line.container
    if attribution:
        parts.append(f"[{attribution}]")
    if not parts:
        return line.content
    return f"{' '.join(parts)} {line.content}"
