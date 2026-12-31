"""把疑似凭据从要发出去的文本里抹掉。

## 为什么这件事必须发生在服务端

日志片段是浏览器读出来再 POST 上来的 —— 客户端能改。如果遮蔽只在界面上
做，那么任何绕过界面的人（curl、另一个客户端、改过的前端）都能把明文凭据
发给模型，而服务端会照单全收。所以遮蔽在**离开这台机器前的最后一道门**：
`AIUseCases` 组请求的那一刻，规则只有这一份。

## 为什么规则是「窄」的

假阳性会毁掉分析：整行替换成 `***` 之后模型什么也推不出来。所以只遮蔽那
些**看起来就是凭据**的值 —— 已知前缀（`AKIA…`、`ghp_…`）、JWT、URL 里
带的口令、`password=` / `token=` 这类明确的键值对。不猜「这串可能就是」。

而且只换**值**，保留键：`password=***` 告诉模型这里原本有个口令，这本身
就是根因线索；而 `***` 不会。

## 为什么遮蔽次数要能报出来

读者问的从来不是「你有没有遮蔽」，而是「你遮蔽了什么」。所以每遮蔽一处都
计数，这个数随答案一起回到界面 —— 「本次遮蔽了 3 处疑似凭据」是一句可以
当场核对的话，而「我们会遮蔽凭据」不是。

## 幂等

遮蔽过的文本再遮蔽一次不产生新的遮蔽（`***` 太短，也不是凭据的前缀）。
所以「客户端先遮蔽、服务端再遮蔽一遍」不会把计数翻倍 —— 见
`tests/unit/domain/test_log_redact.py::test_redacting_twice_does_not_double_count`。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# 遮蔽标记。用 ASCII：日志是机器写的，往里面插一个非 ASCII 括号会让读者
# 以为是控制字符。`***` 和 API key 的遮蔽标记（`sk-a***b3cd`）是同一个词。
MASK = "***"


@dataclass(frozen=True, slots=True)
class Redaction:
    """遮蔽的结果。

    `text` 是发得出去的文本，`count` 是遮蔽了几处 —— 计数是给读者看的
    （「本次遮蔽了 3 处」），不是给日志看的。
    """

    text: str
    count: int

    @property
    def changed(self) -> bool:
        return self.count > 0


# ── 已知前缀的凭据 ─────────────────────────────────────────────────────
#
# 这些前缀是厂商自己分配的，认出来就没有假阳性可言。长度下限取得宽一点：
# 前缀本身已经足够特异（`AKIA` 后面跟 16 位大写字母数字）。
_PREFIXED = re.compile(
    r"\b(?:"
    r"AKIA[0-9A-Z]{16}"                    # AWS access key id
    r"|ASIA[0-9A-Z]{16}"                   # AWS 临时凭证
    r"|gh[pousr]_[A-Za-z0-9]{20,}"         # GitHub token
    r"|github_pat_[A-Za-z0-9_]{20,}"       # GitHub fine-grained PAT
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"       # Slack
    r"|sk-[A-Za-z0-9_-]{16,}"              # OpenAI 风格
    r"|AIza[0-9A-Za-z_-]{30,}"             # Google API key
    r")"
)

# JWT：三段 base64url，头两段以 `eyJ` 开头（那是 `{"` 的 base64）。
_JWT = re.compile(
    r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
)

# `Authorization: Basic <base64>` / `Bearer <token>`.
#
# The whole non-space token (not a narrow charset) so a punctuation tail in an
# opaque token cannot survive — `Bearer abcdefgh!tail` used to leak `!tail`.
# 8+ chars also keeps `***` (post-redaction) from matching again.
_AUTH_SCHEME = re.compile(
    r"\b(?P<scheme>Bearer|Basic)(?P<gap>\s+)(?P<value>[^\s,;'\"]{8,})",
    re.IGNORECASE,
)

# URL 里带的口令：`postgres://user:hunter2@db:5432/app`。
#
# 用户名留着（它是线索），口令换掉。
_URL_CRED = re.compile(
    r"(?P<head>\b[a-zA-Z][a-zA-Z0-9+.-]*://[^:/\s@]+:)(?P<value>[^\s@]+)(?P<at>@)"
)

# 明确的键值对。键名是**白名单**：只有这些名字后面跟的值才当成凭据 ——
# 泛化成「任何长得像随机串的值」就是假阳性地狱（UUID、trace id、sha 全中）。
#
# Key names cover snake_case, kebab-case and camelCase variants (OAuth tokens,
# session tokens, apiKey/clientSecret). Lookarounds replace `\b` so a key that
# is part of a longer identifier (`httpRequestId`, `traceId`) never matches.
_KV_KEY = (
    r"(?<![A-Za-z0-9_])(?:"
    r"pass(?:word|wd)?|pwd|secret|token|api[_-]?key|apikey|apiKey"
    r"|access[_-]?key|secret[_-]?key|private[_-]?key|client[_-]?secret|clientSecret"
    r"|auth[_-]?token|session[_-]?id|credentials?"
    r"|access[_-]?token|refresh[_-]?token|id[_-]?token|session[_-]?token"
    r"|accessToken|refreshToken|idToken|sessionToken"
    r")(?![A-Za-z0-9_])"
)

# Quoted values may contain spaces: `password='abc def ghi'`.
_KV_QUOTED = re.compile(
    r"(?P<key>" + _KV_KEY + r")"
    r"(?P<quote>['\"]?)(?P<sep>\s*[=:]\s*)"
    r"(?P<vq>['\"])(?P<value>[^'\"\r\n]{4,})(?P=vq)",
    re.IGNORECASE,
)

# Unquoted values: 4+ chars, no whitespace/quotes/brackets; `token=` with nothing
# after it and the `***` mask itself do not match.
_KV = re.compile(
    r"(?P<key>" + _KV_KEY + r")"
    r"(?P<quote>['\"]?)(?P<sep>\s*[=:]\s*)"
    r"(?P<vq>['\"]?)(?P<value>[^\s'\",;&}\]]{4,})",
    re.IGNORECASE,
)

# Whole Cookie header value: `Cookie: session=abc...; csrf=...`.
_COOKIE_HEADER = re.compile(
    r"\b(?P<key>(?:set-)?cookie)(?P<sep>\s*:\s*)(?P<value>[^\r\n]+)",
    re.IGNORECASE,
)

# 这些值不是凭据：布尔、空、以及遮蔽标记本身。
_NOT_SECRET_VALUES = frozenset({
    "true", "false", "null", "none", "nil", "yes", "no", "unknown", "missing",
    "****", "***",
})

# PEM 私钥块：`-----BEGIN RSA PRIVATE KEY-----` 到 `-----END ...`。
#
# 它跨行，所以整块都要抹 —— 只抹 BEGIN 那一行，下面的 base64 正文照样出去。
_PEM_BEGIN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
_PEM_END = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY-----")
_PEM_BLOCK = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.DOTALL,
)
_PEM_ORPHAN = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*\Z",
    re.DOTALL,
)


def _mask_kv(m: re.Match[str]) -> str:
    value = m.group("value")
    # 注意：session_id / sessionId 一律按凭据处理，即使值长得像 UUID ——
    # 不少系统用 UUID 作会话令牌，外发给模型就是凭据泄漏。做 trace 请用
    # trace_id / traceId（不在凭据键名单里，值不会被抹）。
    if value.lower() in _NOT_SECRET_VALUES or set(value) == {"*"}:
        return m.group(0)
    return (
        m.group("key") + m.group("quote") + m.group("sep")
        + m.group("vq") + MASK
    )


def _mask_kv_quoted(m: re.Match[str]) -> str:
    value = m.group("value")
    if value.lower() in _NOT_SECRET_VALUES or set(value) == {"*"}:
        return m.group(0)
    vq = m.group("vq")
    return m.group("key") + m.group("quote") + m.group("sep") + vq + MASK + vq


def _mask_cookie(m: re.Match[str]) -> str:
    value = m.group("value").strip()
    if not value or set(value) == {"*"}:
        return m.group(0)
    return m.group("key") + m.group("sep") + MASK


def _mask_pem(m: re.Match[str]) -> str:
    return MASK


def _mask_prefixed(m: re.Match[str]) -> str:
    return MASK


def _mask_jwt(m: re.Match[str]) -> str:
    return MASK


def _mask_auth(m: re.Match[str]) -> str:
    return m.group("scheme") + m.group("gap") + MASK


def _mask_url_cred(m: re.Match[str]) -> str:
    return m.group("head") + MASK + m.group("at")


# 顺序有意义：先抹**结构化的**（私钥块、Cookie 头、URL 里的口令、Authorization
# 头），再抹裸的前缀与 JWT，最后才是键值对 —— 否则 `Authorization: Bearer eyJ…`
# 会先被 JWT 规则拆开，`Bearer` 后面的长度门槛就没得判了。
_PASSES: tuple[tuple[re.Pattern[str], object], ...] = (
    (_PEM_BLOCK, _mask_pem),
    (_PEM_ORPHAN, _mask_pem),
    (_COOKIE_HEADER, _mask_cookie),
    (_URL_CRED, _mask_url_cred),
    (_AUTH_SCHEME, _mask_auth),
    (_PREFIXED, _mask_prefixed),
    (_JWT, _mask_jwt),
    (_KV_QUOTED, _mask_kv_quoted),
    (_KV, _mask_kv),
)

# Single-scan cheap gate before the nine redaction passes: a clean line (most of
# a 10k/100k-line log) matches none of these substrings. Must cover every pattern
# in `_PASSES`; a false positive only costs the regex passes, a false negative
# would leak a credential.
_SECRET_HINT = re.compile(
    r"(?:"
    r"pass|pwd|secret|token|key|credential|session|auth|cookie"
    r"|bearer|basic|eyJ|://|-----BEGIN"
    r"|AKIA|ASIA|gh[pousr]_|github_pat_|xox|sk-|AIza"
    r")",
    re.IGNORECASE,
)


def _apply(pattern: re.Pattern[str], fn, text: str) -> tuple[str, int]:
    """按一条规则替换，**只数真的改过的**。

    `subn` 把「匹配上但回调原样返回」（`password=true` 这种不是凭据的值）
    也算一次替换 —— 那样报给读者的数就是假的。
    """
    hits = 0

    def _repl(m: re.Match[str]) -> str:
        nonlocal hits
        before = m.group(0)
        after = fn(m)
        if after != before:
            hits += 1
        return after

    return pattern.sub(_repl, text), hits


def redact_text(text: str) -> Redaction:
    """遮蔽一段文本里的疑似凭据，返回新文本与遮蔽处数。"""
    if not text:
        return Redaction(text=text, count=0)
    if not _SECRET_HINT.search(text):
        return Redaction(text=text, count=0)
    count = 0
    out = text
    for pattern, repl in _PASSES:
        out, n = _apply(pattern, repl, out)
        count += n
    return Redaction(text=out, count=count)


def redact_lines(lines: list[str]) -> tuple[list[str], int]:
    """遮蔽一组日志行，返回 (行, 遮蔽处数)。

    **行数不变** —— 行号是引用角标的坐标系（`aiCitations.ts` 认的是「发出去
    的第 N 行」），少一行会让读者点到的位置整体错位。所以遮蔽只在行内发生。

    私钥块跨行，单独处理：从 BEGIN 那一行起，到 END 那一行止，中间每一行都
    整行替换成 `***`。读者自己贴进来的 context 里也可能有这种块。

    **一个私钥块算一处遮蔽**，与 `redact_text` 的 `_PEM_BLOCK` / `_PEM_ORPHAN`
    同口径：读者问的是「遮蔽了几处凭据」，一块私钥就是一处。此前逐行 +1，
    于是一块 30 行的私钥被报成「遮蔽了 30 处」；孤儿块（只有 BEGIN、没有
    END）更糟 —— 它一直开到输入末尾，把后面每一行都遮成 `***` 并各计 1，
    一个被截断的日志尾部能把计数撑到几百。

    `count` 只数真的改过的行：已经是 `***` 的行不再计（幂等）。
    """
    out: list[str] = []
    count = 0
    in_pem = False
    for line in lines:
        if in_pem:
            if _PEM_END.search(line):
                in_pem = False
            out.append(MASK)
            continue
        if _PEM_BEGIN.search(line):
            in_pem = not _PEM_END.search(line)
            out.append(MASK)
            # 整块（含孤儿块：BEGIN 没有 END）算一处 —— 与 redact_text 同口径。
            count += 1
            continue
        r = redact_text(line)
        out.append(r.text)
        count += r.count
    return out, count


@dataclass(frozen=True, slots=True)
class PreparedEvidence:
    """要发出去的那份证据 —— 已遮蔽、已降噪，并带着两个可核对的数。

    `redacted_count` 是给读者的一个数（「本次遮蔽了 3 处」），不是给日志
    看的：读者问的从来不是「有没有遮蔽」，而是「遮蔽了什么」。

    `denoise_source` 让「发出去的第 i 行」能映回**原始**下标 —— 降噪把重复
    行折掉之后，行号不再等于原行号。没有这张表，引用角标会整体错位：
    模型引用的第 3 行在原文里可能是第 14 行。

    `collapsed` 是 `(原下标, 次数)` 的列表：折叠住的那几行，前端靠它把
    自己那份片段重现成模型看到的样子（模型引用的那句带 `(xN)` 标记）。
    """

    log_lines: list[str]
    context: str
    redacted_count: int
    #: `log_lines[i]` 在**原始**列表里的下标（已含截断偏移【调用方处理））。
    denoise_source: list[int] = field(default_factory=list)
    #: 被折叠的 `(原下标, 连续次数)`。
    collapsed: tuple[tuple[int, int], ...] = ()
    #: 降噪前有多少行（被折掉的行数 = 它 - `len(log_lines)`）。
    lines_before: int = 0

    @property
    def denoised_count(self) -> int:
        """降噪折掉了多少行。"""
        return max(0, self.lines_before - len(self.log_lines))


def prepare_evidence(
    log_lines: list[str], context: str = "", *,
    denoise: bool = False,
) -> PreparedEvidence:
    """遮蔽证据的两份：日志行与 context。

    **两份都要蔽**：context 里可能是事件原文（镜像名、内部对象名），也可能
    是读者粘贴的一段配置 —— 后者带密码是最常见的情形。

    `denoise=True` 的下一步是把相邻的重复行折成一行 + 次数（见
    `log_denoise.py`）—— 遮蔽**先**做，所以折叠判定是在模型看得到的那份
    上做的。

    幂等，所以「先算一次出计数、发送时再算一次」不会翻倍（见
    `test_redacting_twice_does_not_double_count`）。
    """
    lines, n_lines = redact_lines(log_lines)
    ctx = redact_text(context)
    if denoise:
        from app.domain.services.log_denoise import denoise_lines

        d = denoise_lines(lines)
        lines = d.lines
        source = list(d.source)
        collapsed = d.collapsed
    else:
        source = list(range(len(lines)))
        collapsed = ()
    return PreparedEvidence(
        log_lines=lines,
        context=ctx.text,
        redacted_count=n_lines + ctx.count,
        denoise_source=source,
        collapsed=collapsed,
        lines_before=len(log_lines),
    )
