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

#: trace id 的形态 —— 三种，缺一不可。
#:
#: 1. **带连字符的标准 UUID**（前端 `useLogFilters.ts` 的 `TRACE_ID_RE`）；
#: 2. **32 位无连字符 hex** —— W3C `traceparent` / OpenTelemetry 的 trace id，
#:    也是 Tempo / Jaeger UI 里复制出来的那一串；
#: 3. **16 位无连字符 hex** —— Jaeger 的 span/trace id。
#:
#: 此前只有 (1)，而 `log_query._TRACE_RE` 放行 `[0-9a-f-]{8,}` —— 于是 (2)(3)
#: 被解析成 `TermField.TRACE` 却**永远 0 命中**：读者从 Tempo 复制一个标准 trace
#: ID 去搜，屏幕与取证都返回空，模型据此答「未观察到该 trace」。
#:
#: **只认这三种明确的形态**，不认任意 hex 串 —— 认定不了就别当 trace（认错了会
#: 把无关的行拉进来）。`status=deadbeefcafe`（12 位）不是任何一种 trace 形态。
_TRACE_UUID_RE = re.compile(
    r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b",
    re.IGNORECASE,
)
#: W3C / OpenTelemetry 的 32 位 hex 与 Jaeger 的 16 位 hex。
#:
#: `` 边界让 `trace_id=<id>` 与 `"traceId":"<id>"` 都能命中，同时挡住把它
#: 从一个更长的 hex 串里切出来（那不是这个 trace id）。
_TRACE_HEX_RE = re.compile(r"\b([0-9a-f]{32}|[0-9a-f]{16})\b", re.IGNORECASE)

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


def json_field_names(contents: list[str]) -> frozenset[str]:
    """这批日志行里出现过的 JSON 顶层字段名（小写）。

    与前端 `useLogFilters` 的 `jsonFieldNames` 同一口径：语法层看到 `a=b`
    无从判断那是 JSON 字段还是 base64 的一段，语义层知道这批行有哪些字段。
    非 JSON 行、嵌套字段不贡献名字（前端 `lineJsonFieldNames` 同样只取顶层）。
    """
    names: set[str] = set()
    for content in contents:
        fields = parse_json_fields(content)
        if fields:
            names.update(k.lower() for k in fields)
    return frozenset(names)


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

    **字段名不区分大小写**（逐段）—— 与前端 `readJsonField` 同一口径，也是
    `log_query.ts` 的语法文档写的：`key=value` 的字段名与值都不区分大小写。
    此前这里用 `part not in cur` 精确查，于是 `{"Result":"Success"}` 对
    `result=SUCCESS` 读成「字段读不出来」（unknown，保留）而前端读成命中
    —— 同一个查询两边给出不同的行集。

    **先看顶层字面量键，再走点号路径**（与前端 `readJsonField` 同一顺序）：
    结构化日志常把带点的名字放在顶层（`{"http.request.method":"GET"}`）
    —— 那是**一个**键，不是嵌套。此前这里直接按 `.` 切开，于是那种行对
    `http.request.method=POST` 读成 unknown（保留），而前端读成 miss（排除）
    —— 同一个查询两边行数不同。

    **读不出来与「值是空」是两件事**：字段不存在 → None；字段的值是
    `null` → 空串。前端 `fieldValueToString` 把 `null` 转成空串，这里同款。
    """
    cur: object = fields
    # 顶层字面量键优先（`"http.request.method"` 是**一个**键，不是嵌套）——
    # 与前端 `readJsonField` 同一顺序：顶层命中就不再看嵌套，找不到才
    # 按点号拆开逐层下降。
    parts = key.split(".")
    if len(parts) > 1:
        for name in cur:
            if isinstance(name, str) and name.lower() == key.lower():
                cur = cur[name]
                parts = []
                break
    for part in parts:
        if not isinstance(cur, dict):
            return None
        found = False
        hit: object = None
        for name in cur:
            if isinstance(name, str) and name.lower() == part.lower():
                hit = cur[name]
                found = True
                break
        if not found:
            return None
        cur = hit
    if cur is None:
        return ""
    if isinstance(cur, bool):
        return "true" if cur else "false"
    return str(cur)


def _trace_ids_in(content: str) -> list[str]:
    """一行里出现的所有 trace id（按出现顺序，可能有重复）。

    与前端 `lib/logTrace.ts` 的 `extractUuids` 同一份口径：**UUID 优先**（一行
    里两者都有时 UUID 更具体），两种形态分别扫而不是合成一个交替分支 ——
    交替会按位置而不是按具体度挑。
    """
    text = strip_ansi(content)
    out: list[str] = []
    seen: set[str] = set()
    for pattern in (_TRACE_UUID_RE, _TRACE_HEX_RE):
        for m in pattern.finditer(text):
            tid = m.group(1).lower()
            if tid not in seen:
                seen.add(tid)
                out.append(tid)
    return out


def build_trace_id_map(contents: list[str]) -> dict[str, str | None]:
    """整批行 → 「这一行属于哪条 trace」。

    ## 为什么需要它

    一行 JSON 里常有**多个** UUID：`httpRequestId`（每请求唯一）与
    `applicationSessionId`（跨行共享）。「哪几行属于同一次请求」要看**跨行
    共享**的那一个。

    规则与前端 `buildTraceIdMap` 逐条对齐：**出现次数最多的胜出**；并列时
    取行内**最靠前**的那一个；一行里没有可识别的 trace id 时映射为 `None`。

    没有这张映射时，`extract_trace_id` 取**行内第一个** UUID —— 于是同一个
    `trace:` 查询在屏幕与取证里筛出不同的行。
    """
    per_line: dict[str, list[str]] = {}
    freq: dict[str, int] = {}
    for c in contents:
        ids = _trace_ids_in(c)
        per_line[c] = ids
        for tid in ids:
            freq[tid] = freq.get(tid, 0) + 1

    out: dict[str, str | None] = {}
    for c, ids in per_line.items():
        if not ids:
            out[c] = None
            continue
        chosen: str | None = None
        chosen_freq = 0
        for tid in ids:
            f = freq.get(tid, 1)
            # 严格大于：并列时保留行内更靠前的那一个。
            if f > chosen_freq:
                chosen = tid
                chosen_freq = f
        out[c] = chosen
    return out


def extract_trace_id(content: str) -> str | None:
    """从一行里找出 trace id。找不到 → None。

    前端 `useLogFilters.ts` 的 `cachedTraceId` 用行内**第一个** UUID；这里
    同款。区别只在「按共享频次选」那一步（前端 `logTrace.ts` 的
    `buildTraceIdMap`）—— 那是展示层的事，筛选层一个 UUID 足矣。

    **三种形态都认**（UUID / 32 位 W3C hex / 16 位 Jaeger hex），且 UUID 优先：
    一行里两者都有时，UUID 是更具体的那个标识。
    """
    text = strip_ansi(content)
    m = _TRACE_UUID_RE.search(text)
    if m:
        return m.group(1).lower()
    m = _TRACE_HEX_RE.search(text)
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

    __slots__ = (
        "_terms", "_legacy", "_exclude_terms", "_include_terms", "_classifier",
        "_json_keys", "_trace_ids", "_case_sensitive", "_regex",
    )

    def __init__(
        self,
        query: ParsedQuery,
        json_keys: frozenset[str] | None = None,
        *,
        case_sensitive: bool = False,
        regex: bool = False,
    ):
        self._terms = query.terms
        self._legacy = query.legacy
        self._classifier = get_classifier()
        # 前端有两个开关（区分大小写 / 正则）—— 后端这门语言此前没有它们，
        # 于是带这两个开关的查询在聚合页上**不能下推**（前端自己筛，而前端
        # 只能筛已经读回来的那段窗口）。这里补上同一份开关，让两条路同一条。
        self._case_sensitive = bool(case_sensitive)
        self._regex = bool(regex)
        # 排除项与正条件分开算：排除项是「这一行**不该**被选中」，正条件是
        # 「这一行**该**被选中」。一个排除项不匹配 → 立刻出局；正条件全不
        # 匹配 → 也要出局。
        self._exclude_terms = tuple(t for t in self._terms if t.exclude)
        self._include_terms = tuple(t for t in self._terms if not t.exclude)
        # 这批日志里真实存在的 JSON 字段名（小写）。`None` = 不知道
        # （逐行匹配时没有整批上下文）。
        self._json_keys = json_keys
        # 「这一行属于哪条 trace」的整批映射（行内容 → trace id）。`None` = 没有
        # 整批上下文，于是退回「行内第一个 UUID」。
        self._trace_ids: dict[str, str | None] | None = None

    @classmethod
    def parse(
        cls,
        query: str,
        json_keys: frozenset[str] | None = None,
        *,
        case_sensitive: bool = False,
        regex: bool = False,
    ) -> "LogQueryMatcher":
        return cls(
            parse_log_query(query), json_keys,
            case_sensitive=case_sensitive, regex=regex,
        )

    def with_json_keys(self, json_keys: frozenset[str]) -> "LogQueryMatcher":
        """给这批日志的 JSON 字段名集合，返回**另一个** matcher。

        为什么不是一个 setter：`LogQueryMatcher` 是**无状态**的（可并发用），
        改一个共享实例的状态会让并发的两批行互相干扰。

        为什么需要它：`key=value` 的判定要知道「这个 key 是不是这批日志的
        字段名」—— 不是的话要回落成子串（`a=b` 可能是 base64 的一段）。
        那是**整批行**的上下文，逐行匹配时看不到。
        """
        m = LogQueryMatcher(
            ParsedQuery(terms=self._terms, legacy=self._legacy),
            json_keys=json_keys,
            case_sensitive=self._case_sensitive,
            regex=self._regex,
        )
        m._trace_ids = self._trace_ids
        return m

    def has_json_term(self) -> bool:
        """这条查询里有没有 `key=value` 字段条件。

        没有的话不必为整批算字段名集合 —— 那要扫一遍每行。
        """
        return any(t.field is TermField.JSON for t in self._terms)

    def has_trace_term(self) -> bool:
        """这条查询里有没有 `trace:` 条件。

        跨行 trace 映射要整批扫一遍正则，只有真有 trace 条件时才值得算。
        """
        return any(t.field is TermField.TRACE for t in self._terms)

    def with_trace_ids_from(self, contents: list[str]) -> "LogQueryMatcher":
        """按**整批**行算出「这一行属于哪条 trace」，返回另一个 matcher。

        与 `with_json_keys` 同一形状、同一理由：`LogQueryMatcher` 是无状态的
        （可并发用），整批上下文不能塞进共享实例。

        ## 为什么必须是整批，不能逐行

        一行 JSON 里常有**多个** UUID：`httpRequestId`（每请求唯一）与
        `applicationSessionId`（跨行共享）。「哪几行属于同一次请求」要看**跨行
        共享**的那一个 —— 前端 `lib/logTrace.ts` 的 `buildTraceIdMap` 就是这么
        选的（频次最高优先，并列取行内最靠前）。

        而 `extract_trace_id` 取**行内第一个** UUID。于是同一个 `trace:` 查询在
        屏幕与取证里筛出**不同的行**：读者点了 trace 竖条看到 5 行，拿去问
        AI 时模型只拿到 1 行（或者反过来，把不相干的行拼成一条假链路）。

        规则逐条对齐前端：出现次数最多的胜出；并列时取行内最靠前的那一个；
        一行里没有可识别的 trace id 时该行映射为 `None`。
        """
        trace_of = build_trace_id_map(contents)
        m = LogQueryMatcher(
            ParsedQuery(terms=self._terms, legacy=self._legacy),
            json_keys=self._json_keys,
            case_sensitive=self._case_sensitive,
            regex=self._regex,
        )
        m._trace_ids = trace_of
        return m

    def classify(self, line: MatchableLine) -> str:
        """这一行与查询的关系，三态。

        - `match` —— 每一项正条件都**真的成立**（JSON 字段读得出来且值相等）；
        - `kept_unknown` —— 被保留了，但**理由是读不出 JSON 字段**（这一行不是
          JSON，或没有那个字段）。它不是命中；
        - `miss` —— 不满足条件，不该被选中。

        `matches()` 是它的二值投影（`!= "miss"`），语义一个字都不改：读不出字段
        的行照旧保留（不藏证据）。多出来的那一态只给**计数**用 —— 把「因读不出
        字段而保留」报成「命中」是一句关于证据的假事实。
        """
        if self._legacy is not None:
            haystack = f"{line.content} {line.container} {line.severity}"
            return "match" if self._text_hit(self._legacy, haystack) else "miss"
        if self._include_terms:
            states = [self._include_state(t, line) for t in self._include_terms]
            if any(s == "miss" for s in states):
                return "miss"
            # **排除项先于「读不出字段」判定。** 顺序反了会让一行该被 `-healthz`
            # 排除的行因为「status 字段读不出来」而回到 kept_unknown —— 排除条件
            # 比正条件的未知态更硬：它命中就是不要这一行，与别的条件读不读得出
            # 无关。
            if any(self._exclude_matches(t, line) for t in self._exclude_terms):
                return "miss"
            # 全部正条件成立才算命中；只要有一项是「读不出字段」而保留，就不是。
            if any(s == "unknown" for s in states):
                return "kept_unknown"
            return "match"
        # 没有正条件：只有排除项。
        if any(self._exclude_matches(t, line) for t in self._exclude_terms):
            return "miss"
        return "match"

    def matches(self, line: MatchableLine) -> bool:
        """这一行命中吗？

        **语义**（与前端 `useLogFilters.ts` 逐条对齐）：
        - 悬空引号（整串不是语法）→ 整串按子串匹配（与前端同一条线）；
        - 没有条件 → 命中（空查询不筛任何东西）；
        - 有条件 → 全部**正条件**命中，且全部**排除条件**不命中。

        **裸词与 legacy 都匹配三个字段**（content / container / severity），
        不是只匹配 content —— 前端 `makeTextMatcher` 是这么做的。少一个
        字段，同一个查询在两个页面给出的行数就不同。

        需要区分「命中」与「因读不出字段而保留」时用 `classify()`。
        """
        return self.classify(line) != "miss"

    def _include_state(self, term: LogTerm, line: MatchableLine) -> str:
        """这个**正条件**在这一行上的三态：`match` / `unknown` / `miss`。"""
        if term.field is TermField.JSON:
            return self._json_state(term, line)
        return "match" if self._positive_match(term, line) else "miss"

    def _exclude_matches(self, term: LogTerm, line: MatchableLine) -> bool:
        """这个**排除条件**在这一行上成立吗（成立就该被排除）。

        与正条件的差别只在 JSON 字段条件上：
        - 正条件：`unknown`（读不出字段）→ **保留**这一行；
        - 排除条件：`unknown` → **也保留**这一行。

        两者都保留，所以 `unknown` 这一态对两个方向都是「不构成理由」。
        """
        if term.field is TermField.JSON:
            return self._json_state(term, line) == "match"
        return self._positive_match(term, line)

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
            if self._trace_ids is not None:
                # 有整批上下文 —— 用「跨行共享」的那一个（与前端同一口径）。
                chosen = self._trace_ids.get(line.content)
                return chosen == term.value.lower()
            return extract_trace_id(line.content) == term.value.lower()
        if term.field is TermField.JSON:
            # JSON 字段条件走**三态**那条路（`_include_state` /
            # `_exclude_matches`）—— 正条件与排除条件对「读不出字段」这一
            # 态的处理不同，所以不能在这里落回布尔判定。
            #
            # 这一行**到不了**：两个调用方都先拦下 JSON 字段。留着它是
            # 一颗雷（`_json_match` 已经不存在），所以明写出来而不是
            # 悄悄删掉分支。
            raise AssertionError("JSON 字段条件走 _json_state，不走这里")
        # 裸词：匹配 **content / container / severity** 三个字段
        # （前端 `makeTextMatcher` 同一口径）。
        #
        # 两个开关与前端一致：`case_sensitive` 决定是否区分大小写；`regex`
        # 把裸词/短语当正则编译。**非法正则回落成字面量**（前端也是这么做的：
        # 读者打到一半的半个括号不该让整个面板筛不出行）。
        return (
            self._text_hit(term.value, line.content)
            or self._text_hit(term.value, line.container)
            or self._text_hit(term.value, line.severity)
        )

    def _text_hit(self, value: str, haystack: str) -> bool:
        """一个文本条件在这一段文本上成不成立。

        没有开关（默认）时就是「忽略大小写的子串」—— 与改动前逐字相同。
        """
        if self._regex:
            try:
                return re.search(value, haystack, self._regex_flags) is not None
            except re.error:
                pass  # 非法正则 → 回落字面量，与前端 `compileText` 同一条
        if self._case_sensitive:
            return value in haystack
        return value.lower() in haystack.lower()

    @property
    def _regex_flags(self) -> int:
        return 0 if self._case_sensitive else re.IGNORECASE

    def _json_state(self, term: LogTerm, line: MatchableLine) -> str:
        """`key=value` —— JSON 字段的**值**精确匹配。返回三态。

        - `match` → 字段的值等于条件的值；
        - `miss` → 字段读得出来，但值不等；
        - `unknown` → 这一行不是 JSON，或没有这个字段。

        **三态对两个方向都是「不构成理由」**：正条件（`result=success`）对
        `unknown` **保留**这一行 —— 读者写它时心里是「这条的结果是成功」，
        而一行纯文本根本不是结构化日志，它的「result」是什么没人知道。
        把它留下等于把「不知道」说成「匹配」；把它丢掉等于**藏证据** ——
        而藏证据比说错更坏。

        排除条件（`-result=success`）对 `unknown` **也保留** —— 不因为
        读不懂字段就把纯文本行一起藏掉（前端 `jsonFieldMatchForLine`
        的 `!== 'miss'` 同一口径）。

        **key 不是合法字段名** → 回落成子串 `key=value`（前端
        `makeContentMatcher` 同一口径）：`a=b` 可能是 base64 的一段。

        **key 合法但不是这批日志的字段名** → 也回落成子串。这需要整批行的
        上下文（这批日志里有哪些字段名），所以由调用方通过
        `with_json_keys` 交给 matcher（前端 `jsonKeyIsField` 是同一件事）。
        没给字段名集合时（服务端取证的逐行场景）→ 按「字段读不出来」处理。
        """
        if not _JSON_KEY_RE.match(term.key):
            # 不是合法字段名 → 回落成子串。
            return (
                "match"
                if f"{term.key}={term.value}".lower() in line.content.lower()
                else "miss"
            )
        # **批次字段名的判定必须在逐行判定之前** —— 与前端的顺序一致
        # （`useLogFilters.ts:210-213` 先问 `jsonKeyIsField`，再决定用
        # 字段条件还是子串回落）。
        #
        # 顺序反过来会出错：若先看「这一行是不是 JSON」，那么一个**不是**
        # 字段名的 key（如 `a=b` 里的 `a`）在纯文本行上会走到 unknown →
        # 保留 —— 而前端会把它当子串找，不匹配就排除。两边给的行数不同。
        if self._json_keys is not None:
            lower_key = term.key.lower()
            top = lower_key.split(".")[0]
            if lower_key not in self._json_keys and top not in self._json_keys:
                # 这个 key 不是这批日志的字段名 → 回落成子串（`a=b` 可能是
                # base64 的一段）。
                return (
                    "match"
                    if f"{term.key}={term.value}".lower() in line.content.lower()
                    else "miss"
                )
        fields = parse_json_fields(line.content)
        if fields is None:
            # 这一行不是 JSON → unknown。
            return "unknown"
        value = json_field_value(fields, term.key)
        if value is None:
            # 这个字段读不出来 → unknown（key 是这批日志的字段名，这一行
            # 确实没有它）。
            return "unknown"
        return "match" if value.lower() == term.value.lower() else "miss"


def filter_lines(
    lines: list[MatchableLine], matcher: LogQueryMatcher,
) -> list[MatchableLine]:
    """按查询筛行。返回命中的行（保持原顺序）。"""
    return [line for line in lines if matcher.matches(line)]
