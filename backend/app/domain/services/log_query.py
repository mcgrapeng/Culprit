"""日志查询语法解析 —— 与前端 `logQuery.ts` 同一门语言。

一条条件直达事故现场：`level:err container:app -healthz "connection refused"`。
多词是 AND；`-` 排除；引号给短语。解析不出语法（悬空引号等）就整串按
子串匹配 —— 与前端完全一致，读者在实时面板里写过的查询可以原样粘到
历史检索里。

只做解析，不碰 IO。翻译成各后端查询语言是适配器的事。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re

from app.domain.value_objects.enums import LogSeverity

#: 与前端 `SEVERITY_RANK` 对齐的档位名（用户写的词 → 领域级别）。
_LEVEL_BY_NAME: dict[str, LogSeverity] = {
    "trace": LogSeverity.TRACE,
    "debug": LogSeverity.DEBUG,
    "info": LogSeverity.INFO,
    "notice": LogSeverity.NOTICE,
    "warn": LogSeverity.WARN,
    "warning": LogSeverity.WARN,
    "error": LogSeverity.ERROR,
    "err": LogSeverity.ERROR,
    "critical": LogSeverity.CRITICAL,
    "fatal": LogSeverity.FATAL,
    "alert": LogSeverity.FATAL,
    "emergency": LogSeverity.FATAL,
}

_TRACE_RE = re.compile(r"^[0-9a-f-]{8,}$")
_JSON_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")


class TermField(str, Enum):
    LEVEL = "level"
    CONTAINER = "container"
    POD = "pod"
    TRACE = "trace"
    JSON = "json"
    TEXT = "text"


@dataclass(frozen=True, slots=True)
class LogTerm:
    """一个过滤条件。

    `rank` 是级别下限（`LogSeverity.rank()`）；`unknown_only` 只看未识别
    级别的行。`key` 只对 JSON 字段条件有意义。
    """

    field: TermField
    exclude: bool = False
    value: str = ""
    rank: int = 0
    unknown_only: bool = False
    key: str = ""

    def is_at_least(self, severity: LogSeverity) -> bool:
        """这一行是否满足这个级别条件（排除项不在这里判）。"""
        if self.unknown_only:
            return severity is LogSeverity.UNKNOWN
        if severity is LogSeverity.UNKNOWN:
            return False
        return severity_bucket(severity) >= self.rank


@dataclass(frozen=True, slots=True)
class ParsedQuery:
    terms: tuple[LogTerm, ...] = ()
    #: 非空 = 整串不构成语法，按旧的子串语义处理（保留原始大小写）。
    legacy: str | None = None


def _tokenize(text: str) -> list[str] | None:
    out: list[str] = []
    cur = ""
    in_quotes = False
    for ch in text:
        if ch == '"':
            in_quotes = not in_quotes
            cur += ch
            continue
        if ch.isspace() and not in_quotes:
            if cur:
                out.append(cur)
                cur = ""
            continue
        cur += ch
    if in_quotes:
        return None
    if cur:
        out.append(cur)
    return out


def _strip_payload_quotes(payload: str) -> str | None:
    if len(payload) >= 2 and payload.startswith('"') and payload.endswith('"'):
        inner = payload[1:-1]
        return inner or None
    return payload


def _map_level(name: str) -> LogSeverity | None:
    return _LEVEL_BY_NAME.get(name.lower())


#: `unknown` 不是 `LogSeverity` 的一个值 —— 它是**没有级别**（分类器认不
#: 出来）。它不进 `_LEVEL_BY_NAME`，但它是一等档位：查询语法认它
#: （`level:unknown` / `level>=unknown` / `severity:unknown` 三处入口都走
#: `unknown_only`），后端的级别下限判定也认它（`is_at_least`）。
#:
#: 它曾经只差这一处：校验用的 `is_known_level` 不认它，于是 `level=unknown`
#: 这个参数在读取之前就被判成「输入错误」扔回 400 —— 查询语法认得的一个
#: 档位，参数路径不认，两条路对同一件事给出不同的答案。
UNKNOWN_LEVEL_WORD = "unknown"


def is_known_level(name: str) -> bool:
    """这个级别词认不认得。

    给「读者填了一个级别词」的那条路用（实时页的芯片 → 历史检索的
    `level` 参数）。认不出的级别词是**输入错误**，要在任何读取之前就
    说清楚 —— 让它一路传到后端拿回 400，读者会以为「后端坏了」。

    词表与 `level:` 条件共用（`_LEVEL_BY_NAME`），所以芯片点出来的
    `err` 与手写的 `level:err` 永远是同一个意思。

    `unknown` 也在词表里：它是**没有级别**的那些行，与前两页的「未识别」
    芯片是同一件事，也是查询语法已经认的一档。
    """
    word = name.strip().lower()
    return word == UNKNOWN_LEVEL_WORD or _map_level(word) is not None


#: 领域级别 → 前端 `SEVERITY_RANK` 同款档位（1=info 档及以上，2=warn，
#: 3=error，4=critical+）。trace/debug 也记 1：它们是「有级别」的行。
def severity_bucket(severity: LogSeverity) -> int:
    if severity in (LogSeverity.TRACE, LogSeverity.DEBUG,
                    LogSeverity.INFO, LogSeverity.NOTICE):
        return 1
    if severity is LogSeverity.WARN:
        return 2
    if severity is LogSeverity.ERROR:
        return 3
    if severity in (LogSeverity.CRITICAL, LogSeverity.FATAL):
        return 4
    return 0


def _rank_of(sev: LogSeverity) -> int:
    return max(severity_bucket(sev), 1)


def parse_log_query(input: str) -> ParsedQuery:
    trimmed = (input or "").strip()
    if not trimmed:
        return ParsedQuery()
    raw_tokens = _tokenize(trimmed)
    if raw_tokens is None:
        return ParsedQuery(legacy=trimmed)

    terms: list[LogTerm] = []
    for raw in raw_tokens:
        exclude = False
        tok = raw
        if tok.startswith("-") and len(tok) > 1:
            exclude = True
            tok = tok[1:]
        wrapped = len(tok) >= 2 and tok.startswith('"') and tok.endswith('"')
        value = tok[1:-1] if wrapped else tok
        if not value:
            continue
        if wrapped:
            terms.append(LogTerm(TermField.TEXT, exclude=exclude, value=value))
            continue

        lower = value.lower()
        ge_prefix = ""
        if lower.startswith("level>="):
            ge_prefix = "level>="
        elif lower.startswith("severity>="):
            ge_prefix = "severity>="
        if ge_prefix:
            payload = lower[len(ge_prefix):]
            if payload:
                if payload == "unknown":
                    terms.append(LogTerm(
                        TermField.LEVEL, exclude=exclude, unknown_only=True,
                    ))
                    continue
                sev = _map_level(payload)
                if sev is not None:
                    terms.append(LogTerm(
                        TermField.LEVEL, exclude=exclude, rank=_rank_of(sev),
                    ))
                    continue

        colon = lower.find(":")
        key = lower[:colon] if colon > 0 else ""
        payload = lower[colon + 1:] if colon > 0 else ""
        if (key == "level" or key == "severity") and payload:
            if payload == "unknown":
                terms.append(LogTerm(
                    TermField.LEVEL, exclude=exclude, unknown_only=True,
                ))
                continue
            sev = _map_level(payload)
            if sev is not None:
                terms.append(LogTerm(
                    TermField.LEVEL, exclude=exclude, rank=_rank_of(sev),
                ))
                continue
        elif key == "container" and payload:
            v = _strip_payload_quotes(payload)
            if v:
                terms.append(LogTerm(TermField.CONTAINER, exclude=exclude, value=v))
                continue
        elif key == "pod" and payload:
            v = _strip_payload_quotes(payload)
            if v:
                terms.append(LogTerm(TermField.POD, exclude=exclude, value=v))
                continue
        elif key == "trace" and payload:
            v = _strip_payload_quotes(payload)
            if v and _TRACE_RE.match(v):
                terms.append(LogTerm(TermField.TRACE, exclude=exclude, value=v))
                continue

        eq = value.find("=")
        if eq > 0:
            scope_key = value[:eq].lower()
            scope_payload = value[eq + 1:]
            if scope_key == "container" and scope_payload:
                v = _strip_payload_quotes(scope_payload.lower())
                if v:
                    terms.append(LogTerm(TermField.CONTAINER, exclude=exclude, value=v))
                    continue
            elif scope_key == "pod" and scope_payload:
                v = _strip_payload_quotes(scope_payload.lower())
                if v:
                    terms.append(LogTerm(TermField.POD, exclude=exclude, value=v))
                    continue
            elif scope_key == "trace" and scope_payload:
                v = _strip_payload_quotes(scope_payload.lower())
                if v and _TRACE_RE.match(v):
                    terms.append(LogTerm(TermField.TRACE, exclude=exclude, value=v))
                    continue
            elif scope_key in ("level", "severity") and scope_payload.lower() == "unknown":
                terms.append(LogTerm(
                    TermField.LEVEL, exclude=exclude, unknown_only=True,
                ))
                continue
            k = value[:eq]
            v = value[eq + 1:]
            if _JSON_KEY_RE.match(k) and v:
                terms.append(LogTerm(
                    TermField.JSON, exclude=exclude, key=k, value=v,
                ))
                continue

        terms.append(LogTerm(TermField.TEXT, exclude=exclude, value=value))

    return ParsedQuery(terms=tuple(terms))
