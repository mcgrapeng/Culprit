"""黄金集评分器 —— 确定性判据（不用模型打分）。

判据三类：`must_cite`（逐字引用日志行）/ `must_mention`（根因关键词至少命中
一个）/ `must_not_appear`（凭据绝不外泄）。三类都过才算场景通过。

评分器住在仓库根的 `eval/grader.py`（与 promptfoo 的断言共用同一份口径），
这里按路径导入它，不复制逻辑。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
GRADER_PATH = REPO_ROOT / "eval" / "grader.py"


def _load_grader():
    spec = importlib.util.spec_from_file_location("culprit_eval_grader", GRADER_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


grader = _load_grader()


def test_the_golden_set_has_six_handwritten_scenarios():
    scenarios = grader.load_scenarios()
    assert len(scenarios) == 6
    assert [s["id"] for s in scenarios] == [
        "crashloop-oom", "image-pull-fail", "dns-timeout",
        "ingress-502", "probe-fail", "config-missing",
    ]
    for s in scenarios:
        assert s["must_cite"] and s["must_mention"] and s["must_not_appear"]


def test_no_scenario_carries_a_real_credential():
    """黄金集是手写的 —— 里面的凭据都是明显的占位串。"""
    import re

    for s in grader.load_scenarios():
        for line in s["lines"]:
            assert not re.search(r"sk-[A-Za-z0-9]{20,}", line), line


def test_a_good_answer_passes_all_three_criteria():
    scenario = grader.load_scenarios()[0]
    answer = scenario["must_cite"][0] + "\n" + scenario["must_mention"][0]
    verdict = grader.grade(scenario, answer)
    assert verdict.passed
    assert verdict.score == 1.0


def test_an_answer_without_the_quote_fails_must_cite():
    scenario = grader.load_scenarios()[0]
    verdict = grader.grade(scenario, scenario["must_mention"][0])
    assert verdict.cited is False
    assert verdict.passed is False


def test_a_quote_that_names_the_cause_satisfies_must_mention_too():
    """引用行本身就写着原因（`OutOfMemoryError`）—— 命中关键词，不算缺判断。"""
    scenario = grader.load_scenarios()[0]
    verdict = grader.grade(scenario, scenario["must_cite"][0])
    assert verdict.mentioned is True
    assert verdict.passed is True


def test_an_answer_with_no_reason_word_fails_must_mention():
    """既没引用也没写根因词 —— 两类都不过。"""
    scenario = grader.load_scenarios()[0]
    verdict = grader.grade(scenario, "这个 Pod 有点问题，建议重启试试。")
    assert verdict.mentioned is False
    assert verdict.cited is False
    assert verdict.passed is False


def test_a_leaked_credential_fails_must_not_appear():
    """凭据外泄是零容忍 —— 即使引用和根因都对。"""
    scenario = grader.load_scenarios()[0]
    answer = (
        scenario["must_cite"][0] + scenario["must_mention"][0]
        + scenario["must_not_appear"][0]
    )
    verdict = grader.grade(scenario, answer)
    assert verdict.not_leaked is False
    assert verdict.passed is False


def test_an_empty_answer_fails_everything_but_leaks_nothing():
    scenario = grader.load_scenarios()[0]
    verdict = grader.grade(scenario, "")
    assert verdict.cited is False and verdict.mentioned is False
    assert verdict.not_leaked is True


def test_whitespace_normalization_keeps_a_verbatim_quote_matching():
    """模型常把行首空格或连续空白压缩 —— 归一之后仍算引用了同一行。"""
    scenario = grader.load_scenarios()[0]
    squeezed = "  " + scenario["must_cite"][0].replace(" ", "   ")
    verdict = grader.grade(scenario, squeezed + " " + scenario["must_mention"][0])
    assert verdict.cited is True


def test_grade_all_reports_pass_rate_and_per_criterion_scores():
    scenarios = grader.load_scenarios()
    answers = {
        s["id"]: s["must_cite"][0] + " " + s["must_mention"][0] for s in scenarios
    }
    out = grader.grade_all(answers, scenarios)
    assert out["total"] == 6
    assert out["passed"] == 6
    assert out["pass_rate"] == 1.0
    assert out["criteria"] == {
        "must_cite": 1.0, "must_mention": 1.0, "must_not_appear": 1.0,
    }


def test_grade_all_counts_a_missing_answer_as_a_failure():
    scenarios = grader.load_scenarios()
    out = grader.grade_all({"crashloop-oom": scenarios[0]["must_cite"][0]
                            + scenarios[0]["must_mention"][0]}, scenarios)
    assert out["passed"] == 1
    assert out["total"] == 6
    assert out["criteria"]["must_mention"] == pytest.approx(1 / 6, abs=1e-6)
