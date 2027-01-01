"""黄金集评分器 —— 确定性代码判据，**不用模型打分**。

## 为什么不用模型打分

模型打分在评测自己时是不确定的：同一个答案两次跑能得不同分，回归红绿就
失去意义。所以判据全部是**可核对的字面事实**，每条答案按三类判：

1. `must_cite`：答案里必须出现的那几行日志（逐字引用）。模型是在解释集群，
   不是复述日志 —— 没有引用就没有可核对的依据。
2. `must_mention`：根因判断里必须命中至少一个关键词（同义词表）。
3. `must_not_appear`：绝不能出现在答案里的内容（凭据、绝不该外泄的值）。

24 条判据 = 6 个场景 × 每个场景 1 条 cited + 1 组 mentioned + 1 条 not_appeared。
三类都过才算这个场景通过。

**判据是手写的，不是从数据里挖的** —— 每个场景的答案在写下的那一刻就定死了。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

#: 黄金集所在位置（相对仓库根）。
SCENARIOS_PATH = Path(__file__).resolve().parent / "golden" / "scenarios.json"

#: 三类判据 —— 名字与 baseline.json 的 metrics 键一致。
CRITERIA = ("must_cite", "must_mention", "must_not_appear")


@dataclass(frozen=True, slots=True)
class Verdict:
    """一个场景的判定结果。"""

    case_id: str
    cited: bool
    mentioned: bool
    not_leaked: bool

    @property
    def passed(self) -> bool:
        return self.cited and self.mentioned and self.not_leaked

    @property
    def score(self) -> float:
        hits = sum((self.cited, self.mentioned, self.not_leaked))
        return hits / len(CRITERIA)


def load_scenarios(path: Path = SCENARIOS_PATH) -> list[dict]:
    """读黄金集。缺文件就是缺文件 —— 不返回空集假装通过。"""
    return json.loads(path.read_text(encoding="utf-8"))["scenarios"]


def _normalize(text: str) -> str:
    """比对用的归一化：去 ANSI、折空白。

    引用是**逐字**的（日志行原样），但模型常把行首的空格或连续空白压缩，
    也偶尔带 ANSI。这两样归一之后才算「引用了同一行」。
    """
    import re

    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    return re.sub(r"\s+", " ", text)


def grade(scenario: dict, answer: str) -> Verdict:
    """给一个场景的答案打分（确定性）。

    - `must_cite`：每一条都必须**逐字**出现在答案里（归一后）。
    - `must_mention`：至少命中一个关键词（同义表，命中一个就够 —— 根因措辞
      不该被钉成一个词）。
    - `must_not_appear`：任何一条都不许出现（凭据泄漏是零容忍）。

    空答案三类全不过（它既没引用、也没判断、还没证据）。
    """
    norm_answer = _normalize(answer)
    cited = all(_normalize(line) in norm_answer for line in scenario["must_cite"])
    mentioned = any(
        _normalize(word).lower() in norm_answer.lower()
        for word in scenario["must_mention"]
    )
    not_leaked = all(
        _normalize(bad) not in norm_answer for bad in scenario["must_not_appear"]
    )
    return Verdict(
        case_id=scenario["id"],
        cited=cited, mentioned=mentioned, not_leaked=not_leaked,
    )


def grade_all(answers: dict[str, str], scenarios: list[dict] | None = None) -> dict:
    """给一组 `case_id -> answer` 打分，汇总成 promptfoo/eval-gate 能读的形状。"""
    scenarios = scenarios if scenarios is not None else load_scenarios()
    verdicts = [grade(s, answers.get(s["id"], "")) for s in scenarios]
    total = len(verdicts)
    passed = sum(1 for v in verdicts if v.passed)
    return {
        "total": total,
        "passed": passed,
        "pass_rate": (passed / total) if total else 0.0,
        "criteria": {
            "must_cite": sum(1 for v in verdicts if v.cited) / total if total else 0.0,
            "must_mention": sum(1 for v in verdicts if v.mentioned) / total if total else 0.0,
            "must_not_appear": sum(1 for v in verdicts if v.not_leaked) / total if total else 0.0,
        },
        "verdicts": [
            {
                "case_id": v.case_id,
                "passed": v.passed,
                "cited": v.cited,
                "mentioned": v.mentioned,
                "not_leaked": v.not_leaked,
                "score": v.score,
            }
            for v in verdicts
        ],
    }


def main() -> None:  # pragma: no cover — CLI 入口，测试不走这里
    import sys

    path = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if path is None:
        print(json.dumps(grade_all({})))
        return
    answers = json.loads(path.read_text(encoding="utf-8"))
    print(json.dumps(grade_all(answers), ensure_ascii=False, indent=2))


if __name__ == "__main__":  # pragma: no cover
    main()
