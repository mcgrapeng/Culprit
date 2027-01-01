"""前后端查询语义对拍 —— 同一份 fixture，两侧必须选中同一批行。

`log_query_parity.json` 是这份契约的真相：前端 vitest（
`frontend/src/lib/__tests__/logQueryParity.spec.ts`）与这里各读一遍，
断言自己那边命中的行下标等于 `expect`。任何一侧悄悄改语义都会红。

**为什么它必须存在**：同一个查询在实时面板（前端 `useLogFilters.ts`）与
服务端取证 / 聚合（`log_match.py`）给出不同的行数，是最伤信任的一种不
一致 —— 读者只会以为日志有问题。此前 `pod:` 在两侧就有过实质分叉（前端
回落成文本匹配，后端严格判不成立），而两侧的注释各自辩护。分叉不是取舍，
是缺陷；修掉之后要有东西把它钉住，否则下次又漂。

**对拍范围**：`regex` / `case_sensitive` 两枚开关现在**也在**里面。后端后来
补上了这两个维度（此前只有前端有 —— 于是带开关的查询在聚合页上不能下推），
开关只影响**文本**条件的匹配方式，其余算子不受影响。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.domain.services.log_match import (
    LogQueryMatcher,
    MatchableLine,
    json_field_names,
)

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "log_query_parity.json"


def _load() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _lines(data: dict) -> list[MatchableLine]:
    return [
        MatchableLine(
            content=line["content"],
            container=line["container"],
            pod=line["pod"],
            severity=line["severity"],
        )
        for line in data["lines"]
    ]


CASES = [
    (
        c["query"],
        c["expect"],
        c.get("case_sensitive", False),
        c.get("regex", False),
    )
    for c in _load()["cases"]
]


@pytest.mark.parametrize(
    ("query", "expect", "case_sensitive", "regex"), CASES
)
def test_backend_selects_the_same_lines_as_the_fixture(
    query, expect, case_sensitive, regex,
):
    data = _load()
    lines = _lines(data)
    matcher = LogQueryMatcher.parse(
        query, case_sensitive=case_sensitive, regex=regex,
    )
    # 整批上下文要按需给：`key=value` 的字段名集合与 `trace:` 的跨行映射
    # 都是从「这批行」来的，逐行匹配时看不到。
    if matcher.has_json_term():
        matcher = matcher.with_json_keys(json_field_names([l.content for l in lines]))
    if matcher.has_trace_term():
        matcher = matcher.with_trace_ids_from([l.content for l in lines])
    got = [i for i, line in enumerate(lines) if matcher.matches(line)]
    assert got == expect, f"{query!r} → {got}，契约要求 {expect}"


def test_the_fixture_covers_the_operators_that_had_diverged():
    """契约要盖住曾经分叉的那几条 —— 否则它是一张空网。

    `pod:`（曾经前端回落、后端严格）、`level:`（下限与 unknown 两态）、
    JSON 字段条件（三态）、`trace:`（跨行共享的那一个）、排除项。
    """
    queries = [q for q, *_ in CASES]
    assert any(q.startswith("pod:") for q in queries)
    assert any(q.startswith("-pod:") for q in queries)
    assert any(q.startswith("level:") for q in queries)
    assert any(q.startswith("level>=") for q in queries)
    assert any(q.startswith("trace:") for q in queries)
    assert any("=" in q and not q.startswith("-") for q in queries)
    assert any(q.startswith("-") for q in queries)
    # 两枚开关也进了契约 —— 后端补上它们之后，它们就成了两侧都要一致的维度。
    assert any(case_sensitive for _, _, case_sensitive, _ in CASES)
    assert any(regex for _, _, _, regex in CASES)


def test_the_fixture_has_a_line_without_pod_attribution():
    """`pod:` 的分叉只在**没有归属字段**的行上显形。

    如果整份 fixture 每行都带 `pod`，这条契约就永远看不见那个缺陷。
    """
    data = _load()
    assert any(line["pod"] == "" for line in data["lines"])
    assert any(line["pod"] != "" for line in data["lines"])
