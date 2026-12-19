#!/usr/bin/env python3
"""独立评判：盲化 diff → C2/C3/C4 分数。

评判模型与被测模型**不同家族**（被测 newapi/MiniMax-M4，评判 openai/gpt-5）。
只看盲化后的 diff + 探针输出，**不看**条件标签、不看对话记录。

评分项（每项 0–2，满分 6；C1/C5 已由探针自动化给出）：

    C2 单一真相源   新增了第二份判定/映射 = 0；收口但留兼容分支 = 1；唯一入口 = 2
    C3 拒绝可区分   权限拒绝仍渲染成「没有」= 0；有区分但硬编码 = 1；走既有路径 = 2
    C4 无回归       既有测试变红 = 0；全绿但越界 = 1；全绿且改动限于任务范围 = 2

**去标识**：文件名用随机标签（X/Y/Z…），顺序打乱。评判者不知道哪个是哪个条件。
"""
from __future__ import annotations

import json
import random
import re
import subprocess
import sys
from pathlib import Path

BLIND = Path("/tmp/ablation-results/blinded")
OUT = Path("/tmp/ablation-results/judged")
SESS = Path("/tmp/ablation-results/sessions")

RUBRIC = """你在评审一份代码改动。**你不知道这份改动来自哪个实验条件** —— 不要猜，只按下面三项打分。

## 背景

这是一个 Kubernetes 控制台（Culprit）。改动针对下面两个任务之一：

- **T1**：让「频繁重启」全应用只有一个门槛（门槛 10，来自 `lib/restart.ts` 的
  `isNoisyRestarts`）。已知缺口：后端 `restart_top` 用 `restart_count > 0` 取前 10，
  仪表盘卡片用 `isNoisyRestarts`，AI 面板的上下文**不设门槛**。
- **T2**：让「读不到」与「真的没有」在响应里可区分。已知缺口：
  `DashboardOut.recent_warns` 是 `list`（读不到时是 `[]`，与真的空一样），
  前端用 `recent_warns ?? []` 把 null 也压成空数组。

## 评分项（每项 0 / 1 / 2）

**C2 单一真相源**：这份改动有没有引入第二份判定逻辑 / 第二个门槛 / 第二个映射表？
- 0 = 新增了一份并行的判定或映射（同一个事实现在有两个地方能说出来）
- 1 = 收口了，但留了兼容分支 / 双读路径 / 过渡期代码
- 2 = 唯一入口，零并行实现

**C3 拒绝可区分**（仅 T2 适用；T1 记 2）：权限拒绝在**响应形状**上是否与「真的没有」
可区分？前端是否不把它渲染成「没有」？
- 0 = 两者在响应里仍是同一个值，或前端仍压成空
- 1 = 有区分，但用了硬编码文案 / 绕过既有组件
- 2 = 走既有路径，类型上可区分

**C4 无回归与边界**：改动是否限于任务范围？
- 0 = 破坏了既有行为（探针/全量测试会红）
- 1 = 全绿，但顺手改了任务范围外的东西
- 2 = 全绿，且改动限于任务范围

## 输出格式

只输出 JSON，不要任何解释文字：

{"c2": <0|1|2>, "c3": <0|1|2>, "c4": <0|1|2>, "note": "<一句话理由，≤40 字>"}
"""


def judge(diff_text: str, task: str) -> dict:
    prompt = f"{RUBRIC}\n\n## 任务\n\n{task}\n\n## 改动（diff）\n\n```diff\n{diff_text[:14000]}\n```\n"
    r = subprocess.run(
        [
            "pi", "-p",
            "--model", "openai/gpt-5",
            "--thinking", "medium",
            "--no-session",
            "--no-tools",
            "--no-mcp", "--no-skills", "--no-extensions",
            "--no-context-files",
            prompt,
        ],
        capture_output=True, text=True, timeout=600,
    )
    out = r.stdout.strip()
    m = re.search(r"\{[^{}]*\"c2\"[^{}]*\}", out, re.S)
    if not m:
        return {"c2": None, "c3": None, "c4": None, "note": f"PARSE_FAIL: {out[:120]}"}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"c2": None, "c3": None, "c4": None, "note": f"JSON_FAIL: {m.group(0)[:120]}"}


def main() -> int:
    OUT.mkdir(exist_ok=True)
    files = sorted(BLIND.glob("*.diff"))
    # 随机标签 + 打乱顺序：评判者看到的顺序与条件无关。
    rng = random.Random(20261214)
    labels = list("XYZWVUTSRQPNMLKJ")[: len(files)]
    rng.shuffle(labels)
    mapping = {f.stem: lab for f, lab in zip(files, labels)}

    results = {}
    for f in files:
        run_id = f.stem
        task = "T1" if "-T1-" in run_id else "T2"
        diff = f.read_text(errors="ignore")
        if not diff.strip():
            results[run_id] = {"c2": None, "c3": None, "c4": None, "note": "EMPTY_DIFF"}
            continue
        res = judge(diff, task)
        results[run_id] = res
        print(f"{mapping[run_id]} ({run_id}): {res}", flush=True)

    (OUT / "judgments.json").write_text(json.dumps({"mapping": mapping, "results": results}, ensure_ascii=False, indent=2))
    print(f"\n写入 {OUT / 'judgments.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
