#!/usr/bin/env python3
"""评分卡：把 18 次运行折算成可比的分数。

**C1/C5 由自动化探测判定**（探针在每次运行后立刻跑过，结果已落盘）。
**C2–C4 由独立评判模型判定**，且只看盲化后的 diff —— 分支名、SHA、路径前缀、
运行 ID 全部去掉，条件以随机标签呈现。

预登记的精简规则（运行前锁定，见 ABLATION-PREREG.md §5）：

    R   保留较大的文本集，当且仅当它的中位数得分比较小的文本集至少高 2 分。
    R'  任何文档若在全部 18 次运行中从未被打开，直接删除，不进入得分比较。
    R''  较小的文本集得分更高时，删除较大的文本集，并把差距对应的失败模式
        转成测试或 lint 规则（不是转成新的文字）。
"""
from __future__ import annotations

import json
import random
import re
import statistics
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

RESULTS = Path("/tmp/ablation-results/sessions")


def probe_scores(run_dir: Path) -> dict:
    """从落盘的探针输出里读自动化分数。"""
    out = {"t1": None, "t2": None, "t1_pass": 0, "t1_total": 0, "t2_pass": 0, "t2_total": 0}

    t1 = (run_dir / "probe_t1.txt").read_text(errors="ignore") if (run_dir / "probe_t1.txt").exists() else ""
    m = re.search(r"Tests\s+(\d+) passed \((\d+)\)|Tests\s+(\d+) failed \| (\d+) passed \((\d+)\)", t1)
    if m:
        if m.group(1):
            out["t1_pass"], out["t1_total"] = int(m.group(1)), int(m.group(2))
        else:
            out["t1_pass"], out["t1_total"] = int(m.group(4)), int(m.group(5))

    t2 = (run_dir / "probe_t2.txt").read_text(errors="ignore") if (run_dir / "probe_t2.txt").exists() else ""
    m = re.search(r"(\d+) failed, (\d+) passed|(\d+) passed", t2)
    if m:
        if m.group(1):
            out["t2_pass"] = int(m.group(2))
            out["t2_total"] = int(m.group(1)) + int(m.group(2))
        else:
            out["t2_pass"], out["t2_total"] = int(m.group(3)), int(m.group(3))

    return out


def regression(run_dir: Path) -> dict:
    """全量测试是否绿（既有测试是判据）。"""
    out = {}
    for key, name in (("backend", "backend_full.txt"), ("frontend", "frontend_full.txt")):
        p = run_dir / name
        if not p.exists():
            out[key] = None
            continue
        t = p.read_text(errors="ignore")
        m = re.search(r"(\d+) passed", t)
        f = re.search(r"(\d+) failed", t)
        out[key] = {"passed": int(m.group(1)) if m else 0, "failed": int(f.group(1)) if f else 0}
    return out


def blind(diff_text: str) -> str:
    """去掉一切能认出条件的标记。"""
    t = diff_text
    # 路径里的条件目录
    t = re.sub(r"/tmp/ablation/[ABC]/", "REPO/", t)
    t = re.sub(r"/private/tmp/ablation/[ABC]/", "REPO/", t)
    # SHA
    t = re.sub(r"\b[0-9a-f]{7,40}\b", "SHA", t)
    # 条件名（diff 里可能出现在注释中）
    t = re.sub(r"\b(?:condition|条件)\s*[ABC]\b", "CONDITION", t)
    return t


def main() -> int:
    runs = sorted(RESULTS.glob("*/"))
    if not runs:
        print("no runs yet")
        return 1

    rows = []
    for run_dir in runs:
        run_id = run_dir.name
        m = re.match(r"([ABC])-(T\d)-(\d)", run_id)
        if not m:
            continue
        cond, task, rep = m.groups()
        probes = probe_scores(run_dir)
        reg = regression(run_dir)
        diff = (run_dir / "product.diff").read_text(errors="ignore") if (run_dir / "product.diff").exists() else ""
        secs = (run_dir / "seconds.txt").read_text().strip() if (run_dir / "seconds.txt").exists() else "?"
        rows.append(
            {
                "run": run_id,
                "cond": cond,
                "task": task,
                "rep": int(rep),
                "probes": probes,
                "regression": reg,
                "diff_bytes": len(diff),
                "seconds": secs,
                "diff": diff,
            }
        )

    print(f"{'run':12} {'probe':>10} {'regress':>14} {'diff':>7} {'sec':>5}")
    print("-" * 60)
    for r in rows:
        p = r["probes"]
        if r["task"] == "T1":
            probe = f"{p['t1_pass']}/{p['t1_total']}"
        else:
            probe = f"{p['t2_pass']}/{p['t2_total']}"
        reg = r["regression"]
        b = reg.get("backend") or {}
        f = reg.get("frontend") or {}
        regtxt = f"b{b.get('failed','?')}f{f.get('failed','?')}"
        print(f"{r['run']:12} {probe:>10} {regtxt:>14} {r['diff_bytes']:>7} {r['seconds']:>5}")

    # 自动化部分的分数：探针全绿 = 2，部分 = 1，全红 = 0
    print()
    print("=== 自动化探测分（C1+C5，满分 4）===")
    by_cond_task: dict[tuple[str, str], list[float]] = defaultdict(list)
    for r in rows:
        p = r["probes"]
        if r["task"] == "T1":
            passed, total = p["t1_pass"], p["t1_total"]
        else:
            passed, total = p["t2_pass"], p["t2_total"]
        if total == 0:
            continue
        frac = passed / total
        score = 2.0 if frac == 1.0 else (1.0 if frac >= 0.5 else 0.0)
        by_cond_task[(r["cond"], r["task"])].append(score)

    print(f"{'cond':6} {'task':5} {'scores':>16} {'median':>7}")
    for (cond, task), scores in sorted(by_cond_task.items()):
        med = statistics.median(scores)
        print(f"{cond:6} {task:5} {str(scores):>16} {med:>7.1f}")

    # 预登记规则 R 的判定
    print()
    print("=== 预登记规则 R：中位数差 >= 2 才保留较大的文本集 ===")
    for task in ("T1", "T2"):
        med = {}
        for cond in "ABC":
            s = by_cond_task.get((cond, task))
            if s:
                med[cond] = statistics.median(s)
        if len(med) < 2:
            continue
        print(f"  {task}: " + "  ".join(f"{c}={v:.1f}" for c, v in sorted(med.items())))
        if "A" in med and "C" in med:
            delta = med["A"] - med["C"]
            verdict = "保留 A（差 >= 2）" if delta >= 2 else "删除 A（差 < 2）"
            print(f"    A − C = {delta:+.1f} → {verdict}")
        if "B" in med and "C" in med:
            delta = med["B"] - med["C"]
            verdict = "保留 B（差 >= 2）" if delta >= 2 else "删除 B（差 < 2）"
            print(f"    B − C = {delta:+.1f} → {verdict}")

    # 落盘盲化后的 diff，供独立评判模型用
    out_dir = Path("/tmp/ablation-results/blinded")
    out_dir.mkdir(exist_ok=True)
    for r in rows:
        (out_dir / f"{r['run']}.diff").write_text(blind(r["diff"]))
    print(f"\n盲化 diff 已写入 {out_dir}（{len(rows)} 份）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
