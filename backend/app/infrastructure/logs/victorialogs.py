"""VictoriaLogs 历史日志适配器。

## 为什么选它

候选核实见 `docs/`。**核实过的事实**（2026-12，GitHub API + 官方文档）：

| 项目 | 值 |
|---|---|
| 仓库 | `VictoriaMetrics/VictoriaLogs` |
| star | ~2.6k（**不满足「高星」** —— 这条不藏着） |
| 许可 | Apache-2.0 |
| 最近提交 | 活跃（未归档） |

Loki 是 ~29.6k star 但 **AGPL-3.0**；OpenSearch 是 Apache-2.0 但是一整个
搜索引擎（部署与资源成本另一个量级）。选它的实际理由是**最少的依赖**：

- 查询就是一个 HTTP POST（`/select/logsql/query`），**不需要客户端库** ——
  `httpx` 已经是默认依赖。
- k8s 日志摄取路径现成（Fluentbit / Promtail / Vector），字段名有官方约定：
  `kubernetes.namespace` / `kubernetes.pod.name` / `kubernetes.container.name`。

## 只读立场

这个适配器**只发 GET/POST 查询**。它不写、不删、不改集群里的任何东西 ——
它甚至不需要 kubeconfig：日志是日志后端里的数据，集群那边只提供「有
哪些 Pod」的视角。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import httpx

from app.application.ports.historical_logs import (
    HistoricalLogPort,
    HistoryBackendUnavailable,
    HistoryHitBucket,
    HistoryHits,
    HistoryPage,
    HistoryQuery,
    MAX_HISTORY_LINES,
)
from app.domain.entities.resources import LogEntry
from app.domain.services.log_parser import split_log_lines
from app.domain.services.log_query import (
    LogTerm,
    ParsedQuery,
    TermField,
    parse_log_query,
)
from app.domain.services.log_window import (
    MAX_QUERY_WINDOW_SECONDS,  # noqa: F401 — re-exported for compatibility
    exclusive_end,
    narrow_window,
)

#: 单次 HTTP 请求的超时。
QUERY_TIMEOUT_SECONDS = 15.0

#: 字段名的默认值 —— VictoriaLogs 官方文档里 Kubernetes 摄取路径的约定。
#:
#: 可配（`HISTORY_LOG_*_FIELD`）：不同集群的摄取配置可能用别的标签名。
DEFAULT_NAMESPACE_FIELD = "kubernetes.namespace"
DEFAULT_POD_FIELD = "kubernetes.pod.name"
DEFAULT_CONTAINER_FIELD = "kubernetes.container.name"

#: `VL-Partial-Response` 响应头。`true` = 有 vlstorage 节点不可用，
#: 返回的只是**一部分**结果；`false` = 完整；`unknown` = 无法判定。
#: 官方文档与 `app/vlselect/logsql/logsql.go` 的 `writeResponseHeaders`。
PARTIAL_RESPONSE_HEADER = "VL-Partial-Response"


class VictoriaLogsAdapter(HistoricalLogPort):
    """通过 VictoriaLogs 的 LogsQL 查询历史日志。"""

    name = "victorialogs"

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = QUERY_TIMEOUT_SECONDS,
        client: httpx.AsyncClient | None = None,
        namespace_field: str = DEFAULT_NAMESPACE_FIELD,
        pod_field: str = DEFAULT_POD_FIELD,
        container_field: str = DEFAULT_CONTAINER_FIELD,
        message_field: str = "_msg",
        trace_field: str = "",
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client = client
        # 字段名**可配**。不同集群的摄取配置用的字段名不一样（官方约定
        # 是 kubernetes.*，但客户可能改了标签名）—— 把它们写死在适配器里
        # 就只能接「官方约定那一种」。
        self._namespace_field = namespace_field or DEFAULT_NAMESPACE_FIELD
        self._pod_field = pod_field or DEFAULT_POD_FIELD
        self._container_field = container_field or DEFAULT_CONTAINER_FIELD
        self._message_field = message_field or "_msg"
        # trace id 所在的字段。**默认空** —— 官方 k8s 摄取约定里没有它，
        # 我们不猜（猜错会让 `trace:` 静默查不到任何行）。配了走精确字段
        # 匹配，没配回落正文子串；走哪条路由 `trace_match` 如实报出。
        self._trace_field = trace_field or ""

    # ── availability ──────────────────────────────────────────────────

    async def available(self) -> bool:
        """后端此刻能不能用。

        问的是健康端点，不是「查询一下试试」：一次探测查询会在后端上留下
        一次真实的扫描，而健康检查应该是廉价的。
        """
        try:
            resp = await self._get("/health")
        except Exception:  # noqa: BLE001 — 任何失败都等于「不可用」
            return False
        return resp.status_code < 500

    # ── search ────────────────────────────────────────────────────────

    async def search(self, query: HistoryQuery) -> HistoryPage:
        """按 `query.sort` 的方向返回匹配的一页行。

        空页 = 查到了，确实没有。抛异常 = 不知道（连不上 / 超时 / 返回了
        看不懂的东西 / 只拿到一部分结果）。两者**不能**混。
        """
        limit = max(1, min(query.limit, MAX_HISTORY_LINES))
        # 多要一行来判断「本页之外还有没有」。这一行**不返回**：读者拿到的
        # 仍是至多 `limit` 行。LogsQL 不给总数，`has_more` 是我们唯一能如实
        # 给出的分页事实（见 `HistoryPage` 的文档）。
        window = self._check_window(query)
        logsql, trace_match = self._build_query(
            query, regex=query.regex, case_sensitive=query.case_sensitive,
        )
        desc = _is_desc(query.sort)
        params = {
            "query": logsql,
            "limit": str(limit + 1),
            "start": window["start"],
            "end": window["end"],
            # 方向交给后端做（`sort_direction` 只能与 `limit` 一起用，这里
            # 一直带 limit）。默认正序：最早在前 —— 与 apiserver 那条路同一
            # 个约定，前端不用为两种来源写两套反转逻辑。
            "sort_direction": "desc" if desc else "asc",
        }
        if query.offset > 0:
            params["offset"] = str(query.offset)

        try:
            resp = await self._post("/select/logsql/query", params)
        except httpx.HTTPError as exc:
            raise HistoryBackendUnavailable(
                f"查询 VictoriaLogs 失败：{exc}"
            ) from exc

        if resp.status_code >= 500:
            raise HistoryBackendUnavailable(
                f"VictoriaLogs 返回 {resp.status_code}"
            )
        if resp.status_code >= 400:
            # 4xx 是「查询本身有问题」（LogsQL 语法错、参数不认）。那是
            # 500 级别的服务端问题，不是「查不到」。
            raise HistoryBackendUnavailable(
                f"VictoriaLogs 拒绝了查询（{resp.status_code}）：{resp.text[:200]}"
            )

        # **部分响应不是完整答案。** 有 vlstorage 节点不可用时 VictoriaLogs
        # 回 200 + 一部分行 + `VL-Partial-Response: true`；把这一部分当成
        # 「查过了，只有这些」就是本模块文档反复警告的那句假事实。
        #
        # 只认 `true`：`unknown`（无缓冲流式查询时会出现）与 `false` 一样
        # 不构成本次查询的证据 —— 我们不是流式查询，完整时它就是 `false`。
        if (resp.headers.get(PARTIAL_RESPONSE_HEADER) or "").strip().lower() == "true":
            raise HistoryBackendUnavailable(
                "VictoriaLogs 只返回了部分结果（有存储节点不可用）—— "
                "这一页不完整，不能当成「查过了，只有这些」"
            )

        records = _parse_records(resp.text)
        # 后端已经按 `offset` 跳过、再按 `sort_direction` 排好，然后给了
        # `limit + 1` 行 —— 多出来的那一行是**翻页方向上的下一行**（asc 时在
        # 最后、desc 时也在最后），只用来回答「后面还有没有」。裁掉它必须是
        # 砍**返回顺序的尾部**：砍头部会把本页该留的那一行换成多要的那一行，
        # 页与页之间就漏了一行（`offset=100 limit=50` 会拿到 101..151）。
        entries = self._to_entries(records, desc=desc)
        has_more = len(entries) > limit
        if has_more:
            entries = entries[:limit]
        return HistoryPage(
            entries=tuple(entries), has_more=has_more, trace_match=trace_match,
        )

    async def hits(self, query: HistoryQuery, *, buckets: int = 40) -> HistoryHits:
        """整个范围的日志量分布 —— 走 `/select/logsql/hits`。

        ## 为什么不是「拿 search 的行自己数」

        `search` 一页最多 `MAX_HISTORY_LINES` 行，而历史后端的范围可能是
        几百万行。在那一页上数出来的分布是「这一页的」—— 真正的尖峰可能
        正好落在翻不到的那一页上。`/select/logsql/hits` 让后端把整个范围
        对齐到等宽时间桶里数，这才是读者问的那个问题。

        ## 桶边界是后端对齐的

        VictoriaLogs 把桶的起点对齐到 `step`（README 原文：「the returned
        timestamps are aligned to the `<step>` at the given timezone offset,
        so the first returned bucket can contain timestamp smaller than the
        `<start>`」）。所以我们**不能用返回的 timestamps 直接当桶边界** ——
        必须用 `step` 和回答里的实际桶数重建一条等宽栅格。否则第一个桶会
        比后面的宽，图上一个尖峰看起来落在「错误的位置」。

        ## 读不到就说读不到

        与 `search` 同一条纪律：500 或部分响应都是
        `HistoryBackendUnavailable`，不是一个空分布。
        """
        window = self._check_window(query)
        logsql, _ = self._build_query(
            query, regex=query.regex, case_sensitive=query.case_sensitive,
        )
        # **无起点时必须有界。** VL 的 `start` 缺省 = 取库里**最早一条日志**
        # 的时间 —— 一个跑了一年的后端于是会从一年前开始分桶，而我们的
        # `step` 只能按有界窗口算。所以没给起点就统计最近
        # `MAX_QUERY_WINDOW_SECONDS`（30 天），与「读者给了更宽的窗口」同一
        # 条上限。这件事由用例层如实报出去（`window_defaulted`），不静默。
        floor = "" if window["start"] else _window_floor(window["end"])
        start = window["start"] or floor
        step = _step_for_window(start, window["end"], buckets)
        params = {
            "query": logsql,
            "start": start,
            "end": window["end"],
            "step": step,
        }
        try:
            resp = await self._post("/select/logsql/hits", params)
        except httpx.HTTPError as exc:
            raise HistoryBackendUnavailable(
                f"查询 VictoriaLogs 失败：{exc}"
            ) from exc

        if resp.status_code >= 500:
            raise HistoryBackendUnavailable(
                f"VictoriaLogs 返回 {resp.status_code}"
            )
        if resp.status_code >= 400:
            raise HistoryBackendUnavailable(
                f"VictoriaLogs 拒绝了查询（{resp.status_code}）：{resp.text[:200]}"
            )
        if (resp.headers.get(PARTIAL_RESPONSE_HEADER) or "").strip().lower() == "true":
            raise HistoryBackendUnavailable(
                "VictoriaLogs 只返回了部分结果（有存储节点不可用）—— "
                "这份分布不完整，不能当成「这段时间就是这个量」"
            )
        hits = _parse_hits(resp.text, step)
        return HistoryHits(
            buckets=hits.buckets, step_ms=hits.step_ms, total=hits.total,
            window_floor=floor,
        )

    # ── time window ───────────────────────────────────────────────────

    def _check_window(self, query: HistoryQuery) -> dict[str, str]:
        """把时间窗**收窄**到我们能承受的范围。

        收窄的逻辑在 `domain/services/log_window.py`（用例也用它报
        `narrowed_from`），这里只负责送后端。
        """
        win = narrow_window(query.since, query.until)
        # Culprit 的 until 是**含**的，VL 的 end 是 `[start, end)` —— 差一个
        # 端点。不转的话同一段 `[since, until]` 在历史页比单 Pod 面板少一行
        # （恰好落在上界那一毫秒的行）。
        return {"start": win["start"], "end": exclusive_end(win["end"])}

    # ── query building ────────────────────────────────────────────────

    def _build_query(
        self, query: HistoryQuery, *, regex: bool = False,
        case_sensitive: bool = False,
    ) -> tuple[str, str]:
        """把 `HistoryQuery` 翻成 LogsQL，返回 `(logsql, trace_match)`。

        `trace_match` 说明 `trace:` 走的是哪条路（见 `_term_to_logsql`），
        由响应如实报出去。

        字段名带点（`kubernetes.pod.name`）要**加引号**；精确等值过滤是
        `field:="value"`（`field="value"` 会被解析成别的东西或语法错误）。

        `query`（与前端同一门语法）里的条件逐条翻译：

        - `level:err` → 级别字段名没有统一约定，翻成候选字段的 OR
          （`level` / `log.level` / `severity` / `lvl` / `loglevel` / OTel 的
          `severity_text`）+ 正文级别词 + OTel `severity_number` 数值区间。
          这是**近似**，但它就是最终条件 —— 用例层**不再**按分类器二次过滤
          （那会改变 limit/分页语义：后端只给了 limit 行，再筛一遍只会把一页
          筛薄，读者以为「只有这些」）。`unknown` 没有对应表达，用「所有级别
          字段都没值」近似。
        - `container:` / `pod:` / `key=value` → 精确字段过滤
        - `trace:` → 配了 trace 字段就精确匹配它，没配回落正文子串
        - `text` → 大小写不敏感的子串匹配（与 keyword 一致）
        - `-` → `NOT (...)`

        **JSON 条件要一条管道**：`key=value` 指的是 JSON 行**里面**的字段，
        而 k8s 应用常把整行 JSON 写进 `_msg`。那种字段在后端**不存在** ——
        过滤一个不存在的字段只会得到零行。所以 JSON 条件走
        `| unpack_json from _msg` 解包，再用 `| filter` 过滤。
        """
        parts: list[str] = []
        if query.namespace:
            parts.append(_exact_filter(self._namespace_field, query.namespace))
        if query.pod:
            parts.append(_exact_filter(self._pod_field, query.pod))
        if query.container:
            parts.append(_exact_filter(self._container_field, query.container))
        if query.keyword:
            # 子串匹配：LogsQL 的裸词是「整词匹配」，而读者搜的是 trace id
            # 片段、错误码片段 —— 整词匹配会漏掉。大小写不敏感的理由见
            # `_ci_substring`（`*foo*` 敏感，`i()` 是整词）。
            parts.append(_ci_substring(self._message_field, query.keyword))
        trace_match = ""
        json_parts: list[str] = []
        if query.query:
            terms, json_terms, trace_match = self._query_terms(
                query.query, regex=regex, case_sensitive=case_sensitive,
            )
            for t in terms:
                parts.append(t)
            json_parts.extend(json_terms)
        if query.level:
            # 级别下限（读者点的芯片 → `level` 参数）。
            #
            # 走**同一条**翻译路径（`_query_terms`），所以芯片点出来的 `err`
            # 与手写的 `level:err` 在 LogsQL 里是**同一个东西**。另开一条
            # 翻译路径的话，两边迟早会漂 —— 而漂掉的正是读者最常用的那个
            # 条件。
            level_terms, _, _ = self._query_terms(
                f"level:{query.level}", regex=regex, case_sensitive=case_sensitive,
            )
            for t in level_terms:
                parts.append(t)
        # 没有条件时 `*` 匹配全部 —— limit 必须真的兜住（上面已经夹过）。
        logsql = " ".join(parts) if parts else "*"
        if json_parts:
            logsql = _with_unpack_json(logsql, json_parts, self._message_field)
        return logsql, trace_match

    def _query_terms(
        self, raw_query: str, *, regex: bool = False,
        case_sensitive: bool = False,
    ) -> tuple[list[str], list[str], str]:
        """把查询语法拆成若干个条件，并翻译成 LogsQL。

        返回 `(前置条件, JSON 条件, trace_match)`。

        级别条件翻译为对常见级别字段名的 OR（`level` / `log.level` /
        `severity` / `lvl` / `loglevel` / OTel `severity_text`）+ 大小写
        不敏感的值 + 正文里的级别词 + OTel `severity_number` 数值区间。
        `unknown`（未识别级别）在 LogsQL 里没有对应表达 —— 用「所有级别字段
        都为空、正文里也没有级别词」近似。**没有二次过滤**：上面这些条件
        就是最终条件。

        **JSON 条件被摘出来单独返回**：它们指的是 JSON 行**里面**的字段，
        而 k8s 应用常把整行 JSON 写进 `_msg` —— 那种字段在后端**不存在**，
        过滤它只会得到零行。所以 JSON 条件要等 `| unpack_json` 把 `_msg`
        解成字段之后，用 `| filter` 再过滤（见 `_build_query`）。
        """
        parsed: ParsedQuery = parse_log_query(raw_query)
        if parsed.legacy is not None:
            # 整串不构成语法：按子串匹配 —— 与前端 legacy 语义一致（含大小写
            # 不敏感，前端默认如此）。
            return [_text_filter(
                self._message_field, parsed.legacy, regex=regex,
                case_sensitive=case_sensitive,
            )], [], ""
        out: list[str] = []
        json_out: list[str] = []
        trace_match = ""
        for term in parsed.terms:
            expr = self._term_to_logsql(
                term, regex=regex, case_sensitive=case_sensitive,
            )
            if not expr:
                continue
            if term.field is TermField.TRACE:
                trace_match = self._trace_match_kind()
            rendered = f"NOT ({expr})" if term.exclude else expr
            if term.field is TermField.JSON:
                json_out.append(rendered)
            else:
                out.append(rendered)
        return out, json_out, trace_match

    def _trace_match_kind(self) -> str:
        """`trace:` 条件实际走的是哪条路 —— 如实报出去，不静默变语义。"""
        return "field" if self._trace_field else "message"

    def _term_to_logsql(
        self, term: LogTerm, *, regex: bool = False,
        case_sensitive: bool = False,
    ) -> str:
        if term.field is TermField.LEVEL:
            if term.unknown_only:
                # 没有常见级别字段、正文里也没有级别词 —— 粗略近似「未识别」。
                return _neg_any_field(_LEVEL_TEXT_FIELDS, _LEVEL_WORDS_BY_RANK[1],
                                      self._message_field)
            names = _level_names_for_rank(term.rank)
            if not names:
                return ""
            return _any_value_field(
                _LEVEL_TEXT_FIELDS, names,
                self._message_field,  # k8s 日志的级别常只在正文里
                min_otel_number=_otel_min_severity_number(term.rank),
            )
        if term.field is TermField.CONTAINER:
            return _exact_filter(self._container_field, term.value)
        if term.field is TermField.POD:
            return _exact_filter(self._pod_field, term.value)
        if term.field is TermField.TRACE:
            # 配了 trace 字段 → 精确匹配它（OTel 集群把 trace id 放在独立
            # 字段里，正文里根本没有，扫正文等于永远查不到）。没配 → 回落
            # 正文子串，**并且**由 `trace_match` 把「回落」这件事报出去。
            if self._trace_field:
                return _exact_filter(self._trace_field, term.value)
            return _ci_substring(self._message_field, term.value)
        if term.field is TermField.JSON:
            return _exact_filter(term.key, term.value)
        return _text_filter(
            self._message_field, term.value, regex=regex,
            case_sensitive=case_sensitive,
        )

    # ── response parsing ──────────────────────────────────────────────

    def _to_entries(self, records: list[dict], *, desc: bool = False) -> list[LogEntry]:
        """把解析后的 VictoriaLogs 记录翻成 `LogEntry`。

        真实响应是 NDJSON，一行一个扁平对象：`_time` 是时间，`_msg` 是正文，
        其余字段（如 `kubernetes.container.name`）在顶层。也兼容旧的
        `fields` 嵌套形状（历史 mock / 旧适配器），但顶层优先。

        容器名与 **Pod 名**都从**可配的**字段名读 —— 与查询那边用同一个字段
        名，否则会出现「筛得出但显示不出」（查询按一个字段名筛，解析按另一个
        名字找）。

        Pod 归属是这条路的**全部意义**：跨 Pod 搜到一行错误，读者必须知道是
        哪个副本打的（`pod` 查询参数只能精确等值，读者通常不指定它）。
        """
        container_field = self._container_field
        pod_field = self._pod_field
        entries: list[LogEntry] = []
        for record in records:
            if not isinstance(record, dict):
                continue
            fields = record.get("fields")
            if not isinstance(fields, dict):
                fields = None
            # 不认识的形状不能当成「零条」：真正的日志记录至少有这几样之一。
            if not ({"_time", "_msg", "message", "fields"} & record.keys()):
                raise HistoryBackendUnavailable(
                    "VictoriaLogs 的响应不是已知的日志记录"
                )
            message = record.get("_msg")
            if message is None and fields is not None:
                message = fields.get("_msg") or fields.get("message")
            if message is None:
                message = record.get("message")
            container = record.get(container_field)
            if not container and fields is not None:
                container = fields.get(container_field)
            pod = record.get(pod_field)
            if not pod and fields is not None:
                pod = fields.get(pod_field)
            timestamp = record.get("_time")
            if timestamp is None and fields is not None:
                timestamp = fields.get("_time")
            entries.append(
                LogEntry(
                    timestamp=_normalize_time(str(timestamp or "")),
                    content=str(message or ""),
                    container=str(container or ""),
                    # 读不到就留 None（未知），不编一个空串 Pod 名。
                    pod=str(pod) if pod else None,
                )
            )
        # 后端按 `sort_direction` 排过了，但**不假设**它真的照做了 —— 方向是
        # 契约的一部分（前端按 `sort` 渲染），自己再排一次。
        entries.sort(key=lambda e: e.timestamp, reverse=desc)
        return entries

    # ── http ──────────────────────────────────────────────────────────

    async def _get(self, path: str) -> httpx.Response:
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        try:
            return await client.get(f"{self._base_url}{path}")
        finally:
            if self._client is None:
                await client.aclose()

    async def _post(self, path: str, params: dict[str, str]) -> httpx.Response:
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        try:
            # 走 POST + form body：LogsQL 查询可能很长，URL 放不下。
            return await client.post(
                f"{self._base_url}{path}", data=params,
            )
        finally:
            if self._client is None:
                await client.aclose()


def _quote(value: str) -> str:
    """LogsQL 字符串字面量（Go 风格双引号字符串）。

    反斜杠、双引号和换行必须转义：原始换行不是合法的字符串字面量，
    带引号的值不转义会把查询拼坏。
    """
    return json.dumps(str(value), ensure_ascii=False)


def _exact_filter(field: str, value: str) -> str:
    """LogsQL 字段精确等值过滤：`"field":="value"`。"""
    return f"{_quote(field)}:={_quote(value)}"


def _text_filter(
    field: str, value: str, *, regex: bool = False, case_sensitive: bool = False,
) -> str:
    """裸词 / 短语 → LogsQL 文本过滤。

    三个形态：
    - **正则**（`regex=True`）：`field:~"(?i)<pattern>"` —— RE2 方言。
    - **区分大小写**（`case_sensitive=True`）：不带 `(?i)`。
    - 默认：大小写不敏感的**字面子串**（`*foo*` 敏感，`i()` 是整词，
      所以这里用 `(?i)` 正则）。
    """
    if regex:
        # `(?i)` 作用于**整个表达式**（Go 的 regexp 实测：顶层交替的两支
        # 都受影响），所以不需要额外包括号。
        pattern = value if case_sensitive else f"(?i){value}"
        # 编不过的正则按**字面量**处理 —— 与实时面板的回落一致。让它一路
        # 传到后端会变成 400，读者看到的是「历史检索不可用」。
        if not _re2_compiles(pattern):
            pattern = re.escape(value)
            if not case_sensitive:
                pattern = f"(?i){pattern}"
        return f"{_quote(field)}:~{_quote(pattern)}"
    if case_sensitive:
        return f"{_quote(field)}:~{_quote(re.escape(value))}"
    return _ci_substring(field, value)


#: RE2 不支持的语法（Python 的 `re` 支持，Go 的 `regexp` 不支持）。
#:
#: 读者写的是 JS 正则，而 VictoriaLogs 用的是 RE2（Go 标准库 `regexp`）。
#: 两者不一样的地方 —— **反向引用**（`\\1`）与**环视**（`(?=)` / `(?<=)`）——
#: 在 JS 里能用，在 RE2 里编不过。
#:
#: 我们不把正则发给后端去碰运气（那会变成 400），而是自己先判一次：
#: 编不过就按**字面量**处理，与实时面板的回落一致。
_RE2_UNSUPPORTED = re.compile(r"\\[1-9]|\(\?[=!<]")


def _re2_compiles(pattern: str) -> bool:
    """这个正则在 RE2 下能不能编过。

    判两件事：RE2 不支持的语法（反向引用、环视），以及**任何**编译错误 ——
    Python 的 `re` 与 RE2 的语法有交集但不完全相同，能编过 Python 的
    不一定能编过 RE2，所以这个判断是**必要条件**，不是充分条件。
    """
    if _RE2_UNSUPPORTED.search(pattern):
        return False
    try:
        re.compile(pattern)
    except re.error:
        return False
    return True


def _with_unpack_json(logsql: str, json_parts: list[str], message_field: str) -> str:
    """给带 JSON 条件的查询加上解包管道。

    `key=value` 指的是 JSON 行**里面**的字段，而 k8s 应用常把整行 JSON
    写进 `_msg`。那种字段在后端**不存在** —— 直接过滤它只会得到零行，
    而零行会被读成「这个条件没匹配到任何东西」。

    所以顺序是：**先解包，再过滤**（LogsQL 的管道从左到右依次执行）：

        <前置条件> | unpack_json from _msg | filter <JSON 条件>

    `unpack_json` 对**非 JSON 行是安全的**：它把不是 JSON 的行原样留下
    （不报错、不丢弃），所以纯文本日志不会被这一条管道吃掉。

    `fields (...)` 不给：我们要的是「这一个字段」，但字段名是读者写的
    自由文本 —— 把它拼进 `fields (...)` 就要转义与校验，而 LogsQL 的
    `filter` 直接就能按解包后的字段过滤，不需要先声明字段名。
    """
    return (
        f"{logsql} | unpack_json from {_quote(message_field)}"
        f" | filter {' '.join(json_parts)}"
    )


def _ci_substring(field: str, value: str) -> str:
    """字段上的**大小写不敏感**子串过滤。

    LogsQL 的 `*sub*` 子串过滤是**敏感**的（官方文档：`*"ampl"*` 不匹配
    `EXAMPLE`），而实时面板默认不敏感。历史面以前敏感，于是同一个词在两个
    面板里命中不同 —— 读者只会以为日志有问题。

    走 `~"(?i)…"` 正则而不是 `i(...)`：`i()` 包的是**整词/短语/前缀**过滤，
    `i("err")` 不匹配 `errors`、也不匹配 `someerror`，而读者搜的是片段。

    正则元字符必须转义：关键词来自读者输入，`a.b` 里的 `.` 不转义就成通配。
    官方文档也直说正则过滤比子串慢 —— 这条换的是与实时面一致的口径。
    """
    return f"{_quote(field)}:~{_quote('(?i)' + re.escape(str(value)))}"


def _is_desc(sort: str | None) -> bool:
    """`sort` 是不是倒序。认不出的值按正序 —— 不猜读者的意图。"""
    return (sort or "").strip().lower() == "desc"


#: 级别可能落在的**文本**字段。摄取配置没有统一约定，所以是一串候选：
#: 官方 k8s 约定与常见应用自定义（`level` / `log.level` / `severity` /
#: `lvl` / `loglevel`），加上 OpenTelemetry 的 `severity_text` —— OTel
#: 集群的级别只在这两个字段里（`severity_text` / `severity_number`），
#: 不认它们等于 OTel 集群上 `level:err` 永远查不到。
_LEVEL_TEXT_FIELDS: tuple[str, ...] = (
    "level", "log.level", "severity", "lvl", "loglevel", "severity_text",
)

#: OpenTelemetry 的 `severity_number`（数值级别）字段。
_OTEL_SEVERITY_NUMBER_FIELD = "severity_number"

#: 档位 → OTel `severity_number` 的下界（含）。`severity_number` 是数字，
#: 没有「err」这种同义词、也没有大小写问题，所以用范围过滤而不是正则。
#:
#: 取值来自 OpenTelemetry 规范（TRACE=1..4、DEBUG=5..8、INFO=9..12、
#: WARN=13..16、ERROR=17..20、FATAL=21..24），与 `log_classifier.py` 的
#: 档位（1=trace/debug/info/notice、2=warn、3=error、4=critical/fatal）
#: 对齐：档位 1 的下界是 1（任何有级别的行）。
_OTEL_MIN_NUMBER_BY_RANK: dict[int, int] = {1: 1, 2: 13, 3: 17, 4: 21}


def _otel_min_severity_number(rank: int) -> int | None:
    """`rank` 档对应的 OTel `severity_number` 下界；未知档位 → None。"""
    if rank <= 1:
        return _OTEL_MIN_NUMBER_BY_RANK[1]
    return _OTEL_MIN_NUMBER_BY_RANK.get(rank)


#: 档位 → 该档及以上可接受的级别词（大小写不敏感）。与前端 `SEVERITY_RANK`
#: 的语义对齐：`level:err` 是「error 及以上」。
#:
#: 词表与 `log_classifier.py` 的 `_LEADING_LEVEL` / `_KV_LEVEL` 对齐：
#: `erro`（log4j 的缩写）与 `information` 都在那边认，漏掉它们会让同一个
#: 级别词在实时面有级别、在历史面查不到。
_LEVEL_WORDS_BY_RANK: dict[int, tuple[str, ...]] = {
    1: ("trace", "debug", "info", "information", "notice", "warn", "warning",
        "error", "err", "erro", "critical", "fatal", "panic", "alert",
        "emergency"),
    2: ("warn", "warning", "error", "err", "erro", "critical", "fatal",
        "panic", "alert", "emergency"),
    3: ("error", "err", "erro", "critical", "fatal", "panic", "alert",
        "emergency"),
    4: ("critical", "fatal", "panic", "alert", "emergency"),
}


def _level_names_for_rank(rank: int) -> tuple[str, ...]:
    """`rank` 档及以上的级别名。未知档位 → 空（不生成条件）。"""
    if rank <= 1:
        return _LEVEL_WORDS_BY_RANK[1]
    if rank == 2:
        return _LEVEL_WORDS_BY_RANK[2]
    if rank == 3:
        return _LEVEL_WORDS_BY_RANK[3]
    return _LEVEL_WORDS_BY_RANK[4]


def _any_value_field(
    fields: tuple[str, ...], names: tuple[str, ...], message_field: str = "_msg",
    *, min_otel_number: int | None = None,
) -> str:
    """级别字段命中，或消息正文含级别词（大小写不敏感）。

    `field:in("a", "b")` 是精确匹配且大小写敏感，级别词大小写混杂（`ERROR` /
    `Error` / `error`），所以用 `~"(?i)^(a|b)$"` 正则对每个候选字段做 OR。
    k8s 摄取常常没有级别字段（级别只在正文里），所以再 OR 一条对消息的
    词边界正则 —— 漏掉正文里的 `ERROR` 是这一条最大的假阴性来源。

    `min_otel_number` 给定时再 OR 一条 OTel `severity_number` 的范围过滤：
    OTel 集群的级别**只**在 `severity_text` / `severity_number` 里，两个都
    认才能覆盖。
    """
    # names 都是固定的级别词（纯字母），不需要转义。
    alternation = "|".join(names)
    pattern = f"(?i)^(?:{alternation})$"
    clauses = [f"{_quote(f)}:~{_quote(pattern)}" for f in fields]
    msg_pattern = f"(?i)\\b(?:{alternation})\\b"
    clauses.append(f"{_quote(message_field)}:~{_quote(msg_pattern)}")
    if min_otel_number is not None:
        clauses.append(f"{_quote(_OTEL_SEVERITY_NUMBER_FIELD)}:>={min_otel_number}")
    return "(" + " OR ".join(clauses) + ")"


def _neg_any_field(
    fields: tuple[str, ...], names: tuple[str, ...], message_field: str = "_msg",
) -> str:
    """所有这些字段都没有值、消息里也没有级别词（「未识别级别」的近似）。"""
    clauses = [f"{_quote(f)}:*" for f in fields]
    alternation = "|".join(names)
    msg_pattern = f"(?i)\\b(?:{alternation})\\b"
    clauses.append(f"{_quote(message_field)}:~{_quote(msg_pattern)}")
    return "NOT (" + " OR ".join(clauses) + ")"


def _parse_records(text: str) -> list[dict]:
    """解析 `/select/logsql/query` 的响应。

    官方返回的是 JSON Lines（NDJSON）：每行一个扁平记录。空响应体 = 查到了
    但确实没有（空列表）。也兼容旧的 `{"hits": [...]}` 整文档形状 —— 但
    任何一行不是 JSON 对象都是「读不到」，不能静默吞掉。
    """
    stripped = text.strip()
    if not stripped:
        return []
    try:
        whole = json.loads(stripped)
    except ValueError:
        whole = None
    else:
        if isinstance(whole, dict) and "hits" in whole:
            hits = whole["hits"]
            if not isinstance(hits, list):
                raise HistoryBackendUnavailable("VictoriaLogs 的 hits 不是数组")
            return hits
        if isinstance(whole, dict):
            return [whole]
        if isinstance(whole, list):
            if all(isinstance(item, dict) for item in whole):
                return whole
            raise HistoryBackendUnavailable("VictoriaLogs 的响应不是对象数组")
        raise HistoryBackendUnavailable("VictoriaLogs 的响应不是 JSON 对象")

    records: list[dict] = []
    # 只按 `\n` 切（见 `split_log_lines`）：JSON 字符串里允许出现 `\x85` /
    # `\u2028` 这类非控制字符，`splitlines()` 会在那里把一条合法记录切成两半
    # —— 然后两半都解析失败，整次检索被报成「读不到」。
    for lineno, line in enumerate(split_log_lines(stripped), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError as exc:
            raise HistoryBackendUnavailable(
                f"VictoriaLogs 的响应不是 JSON/NDJSON（第 {lineno} 行）"
            ) from exc
        if not isinstance(record, dict):
            raise HistoryBackendUnavailable(
                f"VictoriaLogs 的响应第 {lineno} 行不是对象"
            )
        records.append(record)
    return records


def _step_for_window(start: str, end: str, buckets: int) -> str:
    """把「时间窗 + 想要的桶数」算成 VictoriaLogs 认的 `step` 字符串。

    VL 的 `step` 是**时长**（`30s` / `1h` / `1d`），不是一个数。所以桶数
    只能通过 step 间接表达 —— 我们算 `(end - start) / buckets` 再夹到至少
    1 秒（低于 1 秒的桶只会在图上变成一条没有意义的锯齿）。

    `start` 可能是空串（读者没给下界，VL 自己取最早一条日志的时间）。
    那时我们不能算 —— 回落到一个固定桶宽，由 `_parse_hits` 用响应里的
    时间戳重建栅格（VL 会把时间戳对齐到 step，所以重建是准的）。
    """
    start_dt = _parse_ts(start)
    end_dt = _parse_ts(end)
    n = max(1, buckets)
    if start_dt is None or end_dt is None:
        # 没有可算的窗口：给一个 1 小时的步长。这是**步长**不是结论 ——
        # 桶边界由 `_parse_hits` 按响应里的时间戳重建。
        return "1h"
    span = (end_dt - start_dt).total_seconds()
    if span <= 0:
        return "1s"
    seconds = max(1, int(round(span / n)))
    return f"{seconds}s"


def _window_floor(end: str) -> str:
    """没给起点时的窗口下限（`end - 30 天`）。

    与 `domain/services/log_window.MAX_QUERY_WINDOW_SECONDS` 同一条上限
    —— 不另定一个数。`end` 认不出时退成「现在」。
    """
    end_dt = _parse_ts(end) or datetime.now(timezone.utc)
    floor = end_dt - timedelta(seconds=MAX_QUERY_WINDOW_SECONDS)
    return floor.isoformat().replace("+00:00", "Z")


def _parse_ts(raw: str) -> datetime | None:
    """解析 ISO 时间戳；认不出返回 None。"""
    if not raw:
        return None
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _parse_hits(text: str, step: str) -> HistoryHits:
    """解析 `/select/logsql/hits` 的响应，重建一条**等宽栅格**。

    ## 为什么要重建

    VictoriaLogs 把桶起点对齐到 `step`，**并且可能不返回空桶**。直接把
    响应里的 `(timestamps, values)` 两两配对当成柱状图，会得到一张
    「两个尖峰挨在一起」的图 —— 而中间那段时间其实一行都没有。

    所以：解析出 `step_ms`，把每个返回的桶放到它自己的格子里，格子之间
    的空隙补 0。格子的起点由**响应里第一个时间戳**决定（它已经被 VL 对齐
    过），所以栅格与后端是同一套对齐，不会差半格。

    `total` 用响应给的 `total`（后端的真数），不是把 `values` 加起来的
    估计 —— 后者在后端截断桶数时会小。
    """
    try:
        whole = json.loads(text) if text.strip() else {}
    except json.JSONDecodeError as exc:
        raise HistoryBackendUnavailable(
            f"VictoriaLogs 的响应不是 JSON：{text[:120]}"
        ) from exc

    hits = whole.get("hits") if isinstance(whole, dict) else None
    if not isinstance(hits, list):
        raise HistoryBackendUnavailable("VictoriaLogs 的 hits 响应缺少 hits 数组")
    if not hits:
        return HistoryHits()

    step_ms = _step_to_ms(step)
    if step_ms is None:
        raise HistoryBackendUnavailable(f"无法解析 step：{step!r}")

    # 不分组时是唯一一条；分组了就不是我们要的形状（我们从不传 field=）。
    series = hits[0]
    if not isinstance(series, dict):
        raise HistoryBackendUnavailable("VictoriaLogs 的 hits 条目不是对象")
    stamps = series.get("timestamps")
    values = series.get("values")
    if not isinstance(stamps, list) or not isinstance(values, list):
        raise HistoryBackendUnavailable("VictoriaLogs 的 hits 缺少 timestamps / values")
    if len(stamps) != len(values):
        raise HistoryBackendUnavailable(
            "VictoriaLogs 的 hits 里 timestamps 与 values 长度不一致"
        )

    points: list[tuple[int, int]] = []
    for raw_ts, raw_val in zip(stamps, values):
        moment = _parse_ts(str(raw_ts))
        if moment is None:
            continue
        try:
            count = int(raw_val)
        except (TypeError, ValueError):
            continue
        points.append((int(moment.timestamp() * 1000), max(0, count)))
    if not points:
        return HistoryHits()
    points.sort()

    origin = points[0][0]
    by_index: dict[int, int] = {}
    for ts_ms, count in points:
        idx = (ts_ms - origin) // step_ms
        by_index[idx] = by_index.get(idx, 0) + count

    last_index = max(by_index)
    buckets = tuple(
        HistoryHitBucket(
            start=origin + i * step_ms,
            end=origin + (i + 1) * step_ms,
            count=by_index.get(i, 0),
            errors=0,
        )
        for i in range(last_index + 1)
    )
    total_raw = series.get("total")
    try:
        total = int(total_raw) if total_raw is not None else sum(b.count for b in buckets)
    except (TypeError, ValueError):
        total = sum(b.count for b in buckets)
    return HistoryHits(buckets=buckets, step_ms=step_ms, total=max(0, total))


def _step_to_ms(step: str) -> int | None:
    """VictoriaLogs 的时长写法 → 毫秒。认不出返回 None。

    支持文档里的后缀：`ns` / `ms` / `s` / `m` / `h` / `d` / `w` / `y`。
    """
    text = (step or "").strip()
    if not text:
        return None
    units = {
        "ns": 1e-6, "us": 1e-3, "ms": 1, "s": 1000, "m": 60_000,
        "h": 3_600_000, "d": 86_400_000, "w": 604_800_000, "y": 31_536_000_000,
    }
    for suffix in ("ns", "us", "ms", "s", "m", "h", "d", "w", "y"):
        if text.endswith(suffix):
            head = text[: -len(suffix)]
            try:
                value = float(head)
            except ValueError:
                return None
            ms = value * units[suffix]
            return max(1, int(round(ms)))
    return None


def _normalize_time(raw: str) -> str:
    """把 VictoriaLogs 的时间戳翻成 Culprit 用的 ISO 形状。

    VictoriaLogs 给的是 RFC3339 带纳秒（`2026-12-12T10:00:00.123456789Z`），
    而前端与 `LogEntry` 约定的是**毫秒**（`2026-12-12T10:00:00.000Z`）——
    `Date.parse` 认前者，但两处形状不一致会让字符串比较（排序、按时间
    过滤）出错。
    """
    if not raw:
        return ""
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        # 不认识就原样返回 —— 比伪造一个时间好。
        return raw
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z",
    )
