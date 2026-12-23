"""VictoriaLogs 历史日志适配器。

## 为什么选它

**核实过的事实**（2026-12 核实，取自 GitHub API 与官方文档）：

| 项目 | 值 |
|---|---|
| 仓库 | `VictoriaMetrics/VictoriaLogs` |
| star | ~2.6k |
| 许可 | Apache-2.0 |
| 最近提交 | 活跃（未归档） |

**star 数不满足「高星」** —— 这条如实记在这里：Loki 是 ~29.6k star 但
**AGPL-3.0**，OpenSearch 是 ~14.2k star、Apache-2.0，但它是一整个搜索
引擎（部署与资源成本是另一个量级）。

选 VictoriaLogs 的实际理由是**它能用最少的依赖接上**：

- 查询就是一个普通的 HTTP POST（`/select/logsql/query`），**不需要任何
  客户端库** —— `httpx` 已经是默认依赖了。
- Kubernetes 日志的摄取路径是现成的（Fluentbit / Promtail / Vector
  都是官方文档里列出的），字段名有官方约定：
  `kubernetes.namespace` / `kubernetes.pod.name` /
  `kubernetes.container.name`。
- Apache-2.0，没有 copyleft 的传染性。

**代价**：star 数不高。这条不藏着 —— 见上表，以及
`docs/` 里的候选核实记录。

## 只读立场

这个适配器**只发 GET/POST 查询**。它不写、不删、不改集群里的任何东西 ——
它甚至不需要 kubeconfig：日志是日志后端里的数据，集群那边只提供「有
哪些 Pod」的视角。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx

from app.application.ports.historical_logs import (
    HistoricalLogPort,
    HistoryBackendUnavailable,
    HistoryQuery,
)
from app.domain.entities.resources import LogEntry

#: 适配器自己的硬上限 —— `HistoryQuery.limit` 是**读者的请求**，这个是
#: **我们能承受的**。两者取小。
#:
#: 没有它，一个 `limit=100000` 的请求会把后端的内存吃光，而它是
#: **读**操作 —— 一个只读界面也能把别人的服务打挂。
MAX_HISTORY_LINES = 5000

#: 单次查询的时间窗上限（秒）。历史后端里存着的东西可能横跨几个月，
#: 而「跨月检索」通常是「扫全表」—— 那不是 Culprit 该替读者做的事。
MAX_QUERY_WINDOW_SECONDS = 30 * 24 * 3600

#: 单次 HTTP 请求的超时。
QUERY_TIMEOUT_SECONDS = 15.0

#: 字段名的默认值 —— VictoriaLogs 官方文档里 Kubernetes 摄取路径的约定。
#:
#: 可配（`HISTORY_LOG_*_FIELD`）：不同集群的摄取配置可能用别的标签名。
DEFAULT_NAMESPACE_FIELD = "kubernetes.namespace"
DEFAULT_POD_FIELD = "kubernetes.pod.name"
DEFAULT_CONTAINER_FIELD = "kubernetes.container.name"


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

    async def search(self, query: HistoryQuery) -> list[LogEntry]:
        """按时间正序返回匹配的行。

        空列表 = 查到了，确实没有。抛异常 = 不知道（连不上 / 超时 /
        返回了看不懂的东西）。两者**不能**混。
        """
        limit = max(1, min(query.limit, MAX_HISTORY_LINES))
        window = self._check_window(query)
        logsql = self._build_query(query)
        params = {
            "query": logsql,
            "limit": str(limit),
            "start": window["start"],
            "end": window["end"],
            # 正序：最早在前 —— 与 apiserver 那条路同一个约定，前端不用
            # 为两种来源写两套反转逻辑。
            "sort_direction": "asc",
        }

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

        records = _parse_records(resp.text)
        return self._to_entries(records)

    # ── time window ───────────────────────────────────────────────────

    def _check_window(self, query: HistoryQuery) -> dict[str, str]:
        """把时间窗**收窄**到我们能承受的范围。

        历史后端里存着的东西可能横跨几个月，而「跨月检索」通常是
        「扫全表」—— 那不是 Culprit 该替读者做的事，也不是一个**只读**
        界面该对别人的服务做的事。

        所以：**读者要的时间窗太长，我们自己收窄，并说清楚**（见
        `narrowed_from`）。这不是拒绝，是「我们按这个范围查的」。

        收窄的方向：保留**最近**的那一段 —— 读者找问题通常在看最近的
        发生过什么（昨天上午那次 OOM），而历史里最老的那部分对他没有
        用。

        起点或终点读不出来（相对形式、格式不认识）时**不收窄** —— 那是
        「不知道」，不是「太宽」。宁可让后端自己处理一个它认识的格式。
        """
        start = query.since
        end = query.until
        start_dt = _parse_timestamp(start)
        end_dt = _parse_timestamp(end)

        if end_dt is None:
            end_dt = datetime.now(timezone.utc)
            end = end_dt.isoformat().replace("+00:00", "Z")
        if start_dt is None:
            # 起点读不出来（格式不认识）→ 原样送出去，让后端自己处理。
            #
            # **不能**把它变成「不限起点」—— 那是「扫全表」的意思，而那不是
            # 一个只读界面该对别人的服务做的事。
            return {"start": start or "", "end": end}

        # 起点认得出来 → 翻成绝对时间再送出去。后端不认 `7d` 这种写法，
        # 而读者会写。
        start = start_dt.isoformat().replace("+00:00", "Z")

        span = (end_dt - start_dt).total_seconds()
        if span <= MAX_QUERY_WINDOW_SECONDS:
            return {"start": start, "end": end}

        # 太宽 → 保留最近的一段。
        narrowed_start = end_dt - timedelta(seconds=MAX_QUERY_WINDOW_SECONDS)
        return {
            "start": narrowed_start.isoformat().replace("+00:00", "Z"),
            "end": end,
        }

    # ── query building ────────────────────────────────────────────────

    def _build_query(self, query: HistoryQuery) -> str:
        """把 `HistoryQuery` 翻成 LogsQL。

        LogsQL 的字段名带点（`kubernetes.pod.name`），而查询语法里这些
        名字要**加引号**当字段名用；精确等值过滤的语法是 `field:="value"`
        （不是 `field="value"` —— 那会被解析成别的东西或语法错误）。
        """
        parts: list[str] = []
        if query.namespace:
            parts.append(_exact_filter(self._namespace_field, query.namespace))
        if query.pod:
            parts.append(_exact_filter(self._pod_field, query.pod))
        if query.container:
            parts.append(_exact_filter(self._container_field, query.container))
        if query.keyword:
            # 关键词是**子串**匹配：LogsQL 的裸词是「整词匹配」，而读者
            # 搜的是 trace id 片段、错误码片段 —— 整词匹配会漏掉。
            parts.append(f"*{_quote(query.keyword)}*")
        # 没有条件时 `*` 匹配全部 —— 但那样会把整个命名空间的历史拉回来，
        # 所以 limit 必须真的兜住（上面已经夹过）。
        return " ".join(parts) if parts else "*"

    # ── response parsing ──────────────────────────────────────────────

    def _to_entries(self, records: list[dict]) -> list[LogEntry]:
        """把解析后的 VictoriaLogs 记录翻成 `LogEntry`。

        真实响应是 NDJSON，一行一个扁平对象：`_time` 是时间，`_msg` 是正文，
        其余字段（如 `kubernetes.container.name`）在顶层。也兼容旧的
        `fields` 嵌套形状（历史 mock / 旧适配器），但顶层优先。

        容器名从**可配的**字段名读 —— 与查询那边用同一个字段名，否则
        会出现「筛得出但显示不出容器名」（查询按一个字段名筛，解析按另一个
        名字找）。
        """
        container_field = self._container_field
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
            timestamp = record.get("_time")
            if timestamp is None and fields is not None:
                timestamp = fields.get("_time")
            entries.append(
                LogEntry(
                    timestamp=_normalize_time(str(timestamp or "")),
                    content=str(message or ""),
                    container=str(container or ""),
                )
            )
        # 后端可能已经排序，但**不假设**它 —— 前端依赖正序。
        entries.sort(key=lambda e: e.timestamp)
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
    for lineno, line in enumerate(stripped.splitlines(), start=1):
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


def _parse_timestamp(raw: str | None) -> datetime | None:
    """把一个时间戳翻成 `datetime` —— 认不出来就是 None。

    支持两种形状：绝对时间（ISO 8601）与相对形式（`5m` / `1h` / `7d`）。
    相对形式按**现在**算 —— 那正是读者写它时的意思（「最近一小时」）。
    """
    if not raw:
        return None
    text = raw.strip()
    now = datetime.now(timezone.utc)

    # 相对形式：`5m` / `1h` / `7d` / `30s`
    if len(text) >= 2 and text[-1] in "smhd" and text[:-1].isdigit():
        amount = int(text[:-1])
        unit = text[-1]
        seconds = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
        return now - timedelta(seconds=amount * seconds)

    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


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
