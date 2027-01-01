"""AI 答案评测的**确定性评分器**。

## 为什么是确定性评分器，而不是第二个模型来判

引用校验的判据是「整行精确相等」（`aiCitations.ts` 的 `findCitation`），
那是一个**可以算出真假**的判据。让另一个模型来判断「这算不算引用到了」，
只是在同一个判据上叠一层不可复现的判断。

所以每条用例给出的是**可判定的标准**：

- `must_mention`：答案里必须出现的片段（大小写不敏感的**或** / **且** 语义按
  写法决定，见下）；
- `must_not_mention`：答案里出现这些就说明它诊断错了（比如把 OOMKilled
  说成 ImagePullBackOff）；
- `citations_must_hit`：答案引用的行必须是这批证据里**逐字存在**的一行、
  且长度 ≥ 8（与 `findCitation` 同一条最短长度规则）；
- `structure`：答案必须有的结构（例如「列出疑点行」「给出下一步」）——只查
  有没有那几节的**骨架**，不查文笔。

## 评分不通过的诊断要说人话

一个只有 0/1 的分数对修提示词没有用。所以每条失败都带 `detail`：缺了哪个
词、哪句引用不是证据里的原文、哪条错误诊断出现了。评测报告是拿来改题的，
不是拿来好看的。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

#: 引用最短长度 —— 与前端 `findCitation` 同一条（太短的串会指向所有行）。
MIN_CITATION_CHARS = 8

#: 答案里把日志行原样引出来的包围（Markdown 反引号 / 引号 / 纯文本）。
#: 评测只做一件确定性的事：把**可能是引用**的串收集起来，再问它在不在证据集里。
_QUOTE_RES = (
    re.compile(r"`([^`\n]{8,})`"),
    re.compile(r"\"([^\"\n]{8,})\""),
    re.compile(r"“([^”\n]{8,})”"),
)


@dataclass(slots=True)
class CaseExpect:
    """一条用例的判据。"""

    #: 必须出现的词 —— 外层列表是「或」，内层列表是「且」。
    #:
    #: `must_mention: [["OOMKilled", "内存"]]` 读作「OOMKilled 或 内存 至少出现
    #: 一个」；`must_mention: [["OOMKilled"], ["memory limit"]]` 读作「两个都要」。
    must_mention: list[list[str]] = field(default_factory=list)
    #: 出现即诊断错的说法。
    must_not_mention: list[str] = field(default_factory=list)
    #: 答案引用的行必须逐字出现在这批证据里。
    citations_must_hit: bool = True
    #: 答案要包含的骨架节（按「有任一关键词」匹配）。
    structure: list[list[str]] = field(default_factory=list)


@dataclass(slots=True)
class CheckResult:
    ok: bool
    name: str
    detail: str = ""


@dataclass(slots=True)
class CaseResult:
    case_id: str
    passed: bool
    checks: list[CheckResult] = field(default_factory=list)

    @property
    def failures(self) -> list[CheckResult]:
        return [c for c in self.checks if not c.ok]


def _norm(text: str) -> str:
    """比较用的规范化：NFKC + 小写 + 空白折叠。

    日志里的全角括号、不同宽度的空格在中文答案里很常见；不规范化会让
    「内存 限额」与「内存限额」判成两件事。
    """
    t = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"\s+", " ", t).strip()


def _quotes(answer: str) -> list[str]:
    out: list[str] = []
    for rx in _QUOTE_RES:
        for m in rx.finditer(answer):
            q = m.group(1).strip()
            if len(q) >= MIN_CITATION_CHARS:
                out.append(q)
    return out


def grade_answer(
    case_id: str, answer: str, evidence: list[str], expect: CaseExpect,
) -> CaseResult:
    """判一条答案。

    `evidence` 是**发给模型的那些行**（已遮蔽、已降噪后的文本），引用必须
    逐字对得上它们 —— 与前端角标的判据同一份数据。
    """
    checks: list[CheckResult] = []
    hay = _norm(answer)

    # 1) 必须说到的词（外层或／内层且）。
    for group in expect.must_mention:
        ok = any(_norm(w) in hay for w in group)
        checks.append(CheckResult(
            ok=ok,
            name="must_mention",
            detail="" if ok else f"缺：{' 或 '.join(group)!r}",
        ))

    # 2) 不能出现的错误诊断。
    for bad in expect.must_not_mention:
        hit = _norm(bad) in hay
        checks.append(CheckResult(
            ok=not hit,
            name="must_not_mention",
            detail=f"出现了错误诊断：{bad!r}" if hit else "",
        ))

    # 3) 引用逐字命中（与 aiCitations 同一判据）。
    if expect.citations_must_hit and evidence:
        evidence_norm = {_norm(e) for e in evidence}
        # 也允许证据行的「去前缀」形态：模型引用时有时省掉时间戳前缀。
        bare = {_norm(_strip_prefix(e)) for e in evidence}
        cited = _quotes(answer)
        if cited:
            missing = [
                q for q in cited
                if _norm(q) not in evidence_norm and _norm(q) not in bare
            ]
            checks.append(CheckResult(
                ok=not missing,
                name="citations_must_hit",
                detail="" if not missing else f"引用了证据里不存在的行：{missing[:3]!r}",
            ))
        else:
            # 系统提示要求列出可疑行。没引用任何一行 = 没做到这件事。
            checks.append(CheckResult(
                ok=False, name="citations_must_hit",
                detail="答案没有引用任何一行证据（提示词要求列出 ≤5 行原文）",
            ))

    # 4) 结构骨架。
    for group in expect.structure:
        ok = any(_norm(w) in hay for w in group)
        checks.append(CheckResult(
            ok=ok, name="structure",
            detail="" if ok else f"缺结构：{' / '.join(group)!r}",
        ))

    return CaseResult(case_id=case_id, checks=checks, passed=all(c.ok for c in checks))


_EVIDENCE_PREFIX = re.compile(
    r"^\s*\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?"
    r"(?:Z|[+-]\d{2}:?\d{2})?\s+\[[^\]\n]*\](?:\s+\[[^\]\n]*\])?[ \t]"
)


def _strip_prefix(line: str) -> str:
    """去掉发给模型的行前缀（与前端 `stripEvidencePrefix` 同一形状）。"""
    return _EVIDENCE_PREFIX.sub("", line, count=1)
