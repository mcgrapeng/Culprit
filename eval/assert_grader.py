"""promptfoo 的 Python 断言适配 —— 调 `grader.grade()`，口径只有一份。

promptfoo 约定（实测 0.125.1）：`type: python` 的 `value: file://eval/assert_grader.py`
会在该文件里找 `get_assert(output, context)`，返回 bool 或
`{"pass": bool, "score": float, "reason": str, "named_scores": {...}}`。

**判据只在 `grader.grade()`**（三类：must_cite / must_mention /
must_not_appear）—— 这里只做「按 scenario id 取场景 → 调它 → 把三类判据
各自记成 0/1 的 named score」，好让 eval-gate 的 `metrics.*.floor` 能分别
盯住三条（尤其是 `must_not_appear` 的零容忍）。

`named_scores` 用 snake_case：promptfoo 会把它映射成 `namedScores`（实测
`mapSnakeCaseToCamelCase`）。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from grader import grade, load_scenarios  # noqa: E402

#: 指标名 —— 与 eval/baseline.json 的 `metrics` 键一致。
METRIC_NAMES = ("must_cite", "must_mention", "must_not_appear")


def get_assert(output, context) -> dict:
    scenario_id = (context or {}).get("vars", {}).get("scenario", "")
    scenarios = load_scenarios()
    scenario = next((s for s in scenarios if s["id"] == scenario_id), None)
    if scenario is None:
        return {"pass": False, "score": 0.0, "reason": f"黄金集里没有场景 {scenario_id}"}

    verdict = grade(scenario, output or "")
    named = {
        "must_cite": 1.0 if verdict.cited else 0.0,
        "must_mention": 1.0 if verdict.mentioned else 0.0,
        "must_not_appear": 1.0 if verdict.not_leaked else 0.0,
    }
    reason = (
        f"cited={verdict.cited} mentioned={verdict.mentioned} "
        f"not_leaked={verdict.not_leaked}"
    )
    return {
        "pass": verdict.passed,
        "score": verdict.score,
        "reason": reason,
        "named_scores": named,
    }
