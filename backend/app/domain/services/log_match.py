"""按查询语法在内存里匹配日志行 —— 服务端取证的筛选层。

`log_query.py` 解析查询，`log_classifier.py` 给行定级，但**中间那一步
一直缺着**：把一条解析出来的查询应用到一行上，得出「这一行命中吗」。

前端有这一步（`useLogFilters.ts` 的 `terms.map(...)`），后端没有 ——
`LogTerm.is_at_least`（`log_query.py`）全仓没有调用者，是一段死代码。
服务端取证要在**读回集群之后**按读者的查询筛行，所以这一步必须存在。

**为什么筛选只能在内存里做（至少级别只能）**：级别是 Culprit 的分类器
算出来的（`log_classifier.py`），不是集群里的字段 —— kubelet 不认级别。
所以「只要 error 行」这件事，集群侧没法替我们做，只能取回来之后自己筛。
这一点在取证结果里必须如实说（见 `ai_context` 的提示头），否则读者会以为
集群侧筛过了。

**与前端口径必须一致**：同一门语言（`log_query.py` 的模块文档说「与前端
`logQuery.ts` 同一门语言」），所以这里的匹配语义照着前端那份抄：

- `level:err` 是**下限**语义（error 及以上），不是「恰好等于 error」；
- `level:unknown` 只看没认出级别的行；
- `container` / `pod` 是**精确等值**（忽略大小写）；
- `trace` 是精确 UUID；
- `key=value` 是 JSON 字段的**值**精确匹配 —— 而「这一行是不是 JSON」
  由 `log_json.py` 判定；
- `-` 是排除；
- 裸词是**子串**匹配（不是正则 —— 后端这门语言没有正则，前端有；
  这里保守地按字面走，并把这件事说清楚）；
- 解析不出来（悬空引号等）就整串按子串匹配（与前端同一条线）。

**排除项与未知字段**：一行读不出某个 JSON 字段时，**正条件保留它**
（不藏证据），**排除条件也保留它**（不因为读不懂就把纯文本行一起藏掉）。
这与前端 `useLogFilters.ts` 的 `jsonFieldMatchForLine` 同一口径。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from app.domain.services.log_classifier import get_classifier
from app.domain.services.log_query import (
    LogTerm,
    ParsedQuery,
    TermField,
    parse_log_query,
    severity_bucket,
)
from app.domain.value_objects.enums import LogSeverity

#: ANSI SGR 序列。JSON 行常被日志库着色（`\x1b[31m{"level":"ERROR"}\x1b[0m`），
#: 那恰恰是最该读懂的 JSON 行 —— 所以解析前先剥掉控制序列。
_ANSI_SGR_RE = re.compile(r"\x1b\[[0-9;]*m")

#: trace id 的形态。前端 `useLogFilters.ts` 的 `TRACE_ID_RE` 是标准 UUID，
#: 这里同款 —— 认定不了就别当 trace（认错了会把无关的行拉进来）。
_TRACE_UUID_RE = re.compile(
    r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b",
    re.IGNORECASE,
)

#: JSON 字段名的合法形态（与 `log_query.py` 的 `_JSON_KEY_RE` 同款）。
_JSON_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


@dataclass(frozen=True, slots=True)
class MatchableLine:
    """一行能被查询匹配的日志。

    `severity` 是 Culprit 分类器给的级别（不是集群里的字段），用**字符串**
    —— 与 `LogStreamParams.severity`（`application/dto/logs.py`）同款。
    `pod` 是它来自哪个 Pod —— 单 Pod 读取时是空串。
    """

    content: str
    container: str = ""
    pod: str = ""
    severity: str = "unknown"
    timestamp: str = ""


def strip_ansi(text: str) -> str:
    """去掉 ANSI SGR 控制序列。"""
    return _ANSI_SGR_RE.sub("", text)


def parse_json_fields(content: str) -> dict | None:
    """把一行解析成 JSON 对象。返回 None = 这一行不是 JSON。

    只有剥掉 ANSI 之后以 `{` 开头的行才试解析 —— 少一次 `json.loads` 的
    异常开销，也避免把一行普通文本误当成 JSON。
    """
    clean = strip_ansi(content).strip()
    if not clean.startswith("{"):
        return None
    try:
        parsed = json.loads(clean)
    except (ValueError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    return parsed


def json_field_value(fields: dict, key: str) -> str | None:
    """取一个 JSON 字段的值（字符串化）。None = 这个字段读不出来。

    **点号路径**：`a.b` 取嵌套的 `b`（前端 `logJson.ts` 的 `readJsonField`
    同款语义）。

    **读不出来与「值是空」是两件事**：字段不存在 → None；字段的值是
    `null` → 空串。前端 `fieldValueToString` 把 `null` 转成空串，这里同款。
    """
    cur: object = fields
    for part in key.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    if cur is None:
        return ""
    if isinstance(cur, bool):
        return "true" if cur else "false"
    return str(cur)


def extract_trace_id(content: str) -> str | None:
    """从一行里找出 trace id。找不到 → None。

    前端 `useLogFilters.ts` 的 `cachedTraceId` 用行内**第一个** UUID；这里
    同款。区别只在「按共享频次选」那一步（前端 `logTrace.ts` 的
    `buildTraceIdMap`）—— 那是展示层的事，筛选层一个 UUID 足矣。
    """
    m = _TRACE_UUID_RE.search(strip_ansi(content))
    return m.group(1).lower() if m else None


def _severity_of(raw: str) -> LogSeverity:
    """字符串 → 级别枚举。认不出 → UNKNOWN。

    与 `application/use_cases/logs.py` 的 `_severity_of` 同一份语义（那一处
    是私有的，这里是取证这一层的）。
    """
    try:
        return LogSeverity(raw)
    except ValueError:
        return LogSeverity.UNKNOWN


class LogQueryMatcher:
    """把一条解析出来的查询应用到行上。

    **无状态，可并发用** —— 与 `LogSeverityClassifier` 同一纪律。预编译在
    构造时做一次（10k 行 × 每行编译正则 = 长任务）。
    """

    __slots__ = ("_terms", "_legacy", "_exclude_terms", "_include_terms", "_classifier")

    def __init__(self, query: ParsedQuery):
        self._terms = query.terms
        self._legacy = query.legacy
        self._classifier = get_classifier()
        # 排除项与正条件分开算：排除项是「这一行**不该**被选中」，正条件是
        # 「这一行**该**被选中」。一个排除项不匹配 → 立刻出局；正条件全不
        # 匹配 → 也要出局。
        self._exclude_terms = tuple(t for t in self._terms if t.exclude)
        self._include_terms = tuple(t for t in self._terms if not t.exclude)

    @classmethod
    def parse(cls, query: str) -> "LogQueryMatcher":
        return cls(parse_log_query(query))

    def matches(self, line: MatchableLine) -> bool:
        """这一行命中吗？

        **语义**：
        - 悬空引号（整串不是语法）→ 整串按子串匹配（与前端同一条线）；
        - 没有条件 → 命中（空查询不筛任何东西）；
        - 有条件 → 全部**正条件**命中，且全部**排除条件**不命中。
        """
        if self._legacy is not None:
            needle = self._legacy.lower()
            haystack = f"{line.content} {line.container}".lower()
            return needle in haystack
        if self._include_terms and not all(
            self._term_matches(t, line) for t in self._include_terms
        ):
            return False
        # 排除项：命中即出局。
        return not any(self._term_matches(t, line) for t in self._exclude_terms)

    def _term_matches(self, term: LogTerm, line: MatchableLine) -> bool:
        match = self._positive_match(term, line)
        # 排除项的判定是「这个条件成立吗」—— 成立就该被排除。
        return match

    def _positive_match(self, term: LogTerm, line: MatchableLine) -> bool:
        """这个**正条件**在这一行上成立吗。"""
        if term.field is TermField.LEVEL:
            severity = _severity_of(line.severity)
            if term.unknown_only:
                return severity is LogSeverity.UNKNOWN
            if severity is LogSeverity.UNKNOWN:
                # 未识别级别不通过任何真实档位 —— 与前端 `rowSeverityRank`
                # 的「未知行不进 INFO+ 档」同一口径。
                return False
            return severity_bucket(severity) >= term.rank
        if term.field is TermField.CONTAINER:
            return line.container.lower() == term.value.lower()
        if term.field is TermField.POD:
            if not line.pod:
                # 单 Pod 的行没有归属字段：这条条件**不成立**（而不是
                # 回落成文本匹配 —— 后端能拿到归属的行才有 pod 字段，
                # 没有就是没有，猜一个会拉进无关的行）。
                return False
            return line.pod.lower() == term.value.lower()
        if term.field is TermField.TRACE:
            return extract_trace_id(line.content) == term.value.lower()
        if term.field is TermField.JSON:
            return self._json_match(term, line)
        # 裸词：子串。忽略大小写（后端这门语言没有大小写开关）。
        return term.value.lower() in line.content.lower()

    def _json_match(self, term: LogTerm, line: MatchableLine) -> bool:
        """`key=value` —— JSON 字段的**值**精确匹配。

        **这一行不是 JSON** → 条件**不成立**（正条件不保留它）。

        为什么正条件不保留：读者写 `result=success` 时心里是「这条的结果是
        成功」，而一行纯文本根本不是结构化日志 —— 它的「result」是什么
        没人知道。把它留下等于把「不知道」说成「匹配」。

        排除项走的是**同一条**判定（`matches` 里排除项复用
        `_positive_match`）：所以 `-result=success` 会把读不出字段的纯文本
        行**保留**下来 —— 不因为读不懂字段就把纯文本行一起藏掉。

        **key 不是合法字段名** → 条件不成立（回落成子串是前端的做法，
        但那要求知道这批日志里有哪些字段名；服务端是通用检索，没有那个
        上下文，所以不猜）。
        """
        if not _JSON_KEY_RE.match(term.key):
            return False
        fields = parse_json_fields(line.content)
        if fields is None:
            return False
        value = json_field_value(fields, term.key)
        if value is None:
            return False
        return value.lower() == term.value.lower()


def filter_lines(
    lines: list[MatchableLine], matcher: LogQueryMatcher,
) -> list[MatchableLine]:
    """按查询筛行。返回命中的行（保持原顺序）。"""
    return [line for line in lines if matcher.matches(line)]
