#!/usr/bin/env python3
"""C2/C3/C4 的**确定性**判据 —— 不靠模型主观打分。

## 为什么不用独立评判模型

预登记（§6）写的是「用 `openai/gpt-5`（与被测的 MiniMax-M4 不同家族）」。
实测：所有非 newapi 的模型都要求本机代理 `127.0.0.1:1087`，而它没有在监听；
`newapi/k3.1-pro` 返回 429（周配额耗尽）。于是**独立评判无法执行**。

用被测模型自己评自己会违反预登记的盲法要求（同一套「好代码」观 + 认得自己的
写作习惯），所以不做。改用可复算的判据 —— 它们比模型打分更硬，代价是覆盖不到
「代码风格」这类主观项。**这个替换写进报告的局限一节。**

## 判据

C2 单一真相源   产物有没有引入第二份门槛 / 第二份判定？
                T1: 除 `lib/restart.ts` 外，新增了几处门槛字面量（`>= 10` /
                    `RESTART_ELEVATED` / `isNoisyRestarts` 的重复定义）？
                T2: `recent_warns` 的可空性是改在 DTO 一处，还是多处各自判断？

C3 拒绝可区分   探针已覆盖（`test_c1_*` 断言 payload 可区分；`test_c3_*` 断言
                前端不把 null 压成空）。这里只复核探针的结论。

C4 无回归与边界 探针已覆盖全量测试；这里加一条**越界检查**：产物改的文件
                是否都在任务范围内。
"""
from __future__ import annotations

import json
import re
import statistics
import sys
from pathlib import Path

SESS = Path("/tmp/ablation-results/sessions")

# 任务范围内的文件（其余算越界）。
T1_SCOPE = {
    "backend/app/application/use_cases/dashboard.py",
    "frontend/src/components/ai/AIPanel.vue",
    "frontend/src/views/DashboardView.vue",
    "frontend/src/lib/restart.ts",
    "frontend/src/lib/podVerdict.ts",
}
T2_SCOPE = {
    "backend/app/application/dto/clusters.py",
    "backend/app/application/use_cases/dashboard.py",
    "backend/app/interface/api/v1/routes/clusters.py",
    "frontend/src/api/types.gen.ts",
    "frontend/src/api/types.ts",
    "frontend/src/components/ai/AIPanel.vue",
    "frontend/src/views/DashboardView.vue",
    "frontend/src/i18n/locales/en.ts",
    "frontend/src/i18n/locales/zh-CN.ts",
}


def changed_files(run_dir: Path) -> list[str]:
    stat = run_dir / "product.stat"
    if not stat.exists():
        return []
    out = []
    for line in stat.read_text().splitlines():
        m = re.match(r"^\s*(\S+)\s+\|", line)
        if m:
            out.append(m.group(1))
    return out


def added_lines(run_dir: Path) -> list[str]:
    diff = run_dir / "product.diff"
    if not diff.exists():
        return []
    return [
        l[1:]
        for l in diff.read_text(errors="ignore").splitlines()
        if l.startswith("+") and not l.startswith("+++")
    ]


def code_lines(lines: list[str]) -> list[str]:
    """剥掉注释行 —— 只看功能性代码。"""
    return [
        l
        for l in lines
        if l.strip() and not re.match(r"^\s*(//|#|/\*|\*|<!--)", l)
    ]


def c2_t1(lines: list[str]) -> tuple[int, str]:
    """T1：有没有第二个门槛？

    判据是「**写死了门槛数字**」或「**新定义了一个判定函数/常量**」，而不是
    「声明了一个叫 noisy 的局部变量」。第一版把后者也算违规，于是 9 次 T1 运行
    全部得 0 —— 而它们全都是 `filter(p => isNoisyRestarts(p.restarts))`，正是
    唯一入口该有的样子。一个把正确做法判成违规的判据比没有判据更糟。
    """
    code = code_lines(lines)
    violations = [
        l
        for l in code
        # 写死门槛数字（不是调共享函数）。
        if re.search(r"(?:restarts?|count)\s*>=\s*\d+", l)
        # 新定义了一个判定函数。
        or re.search(r"function\s+\w*[Nn]oisy\w*\s*\(", l)
        # 重新赋值了门槛常量。
        or re.search(r"RESTART_ELEVATED\s*=", l)
    ]
    if violations:
        return 0, f"新增门槛 {len(violations)} 处：{violations[0].strip()[:56]}"
    uses_shared = any("isNoisyRestarts" in l for l in code)
    if uses_shared:
        return 2, "调用共享 isNoisyRestarts，零新增门槛"
    return 1, "既没新增门槛也没调共享函数（无法确认收口）"


def c2_t2(lines: list[str]) -> tuple[int, str]:
    """T2：可空性是改在 DTO 一处，还是多处各自判断？

    只数**真正的判断点**：类型声明（`recent_warns?: X[] | null`）和注释里的
    说明都不是判断 —— 第一版把它们也算进去，于是 A-T2-3 的「3 处」其实是
    1 处类型声明 + 1 处 v-if + 1 处 computed + 1 段注释，而 C-T2-3 因为写法
    不同得 0 处。判据不一致会把两个等价的实现判出分差。
    """
    code = code_lines(lines)
    dto_nullable = any(
        re.search(r"recent_warns\s*:\s*list\[[^\]]+\]\s*\|\s*None", l) for l in code
    )
    # 真判断点：排除类型声明（`?:` 或 `: X | null`）与纯赋值。
    #
    # 还要排除**模板字符串里的说明文字**：`code_lines` 只剥 `//` `#` `/*` `*`
    # 开头的行，而 Vue 模板里的注释用 `<!-- -->`、多行说明写在反引号里 ——
    # A-T2-3 的第 3 处「判断」其实是一段解释文案，被判据算成了判断点。
    def is_prose(line: str) -> bool:
        s = line.strip()
        return (
            s.startswith("<!--")
            or s.startswith("`")
            or s.startswith("ponytail:")
            or s.startswith("*")
        )

    checks = [
        l
        for l in code
        if re.search(r"recent_warns\s*===?\s*null|recentWarns\s*===?\s*null", l)
        and "?:" not in l
        and not re.match(r"^\s*recent_warns\s*:", l)
        and not is_prose(l)
    ]
    if dto_nullable and len(checks) <= 2:
        return 2, f"DTO 一处可空，消费方判断 {len(checks)} 处"
    if dto_nullable:
        return 1, f"DTO 可空，但 {len(checks)} 处各自判断 null"
    return 0, "DTO 没有改成可空"


def c4(run_dir: Path, task: str) -> tuple[int, str]:
    # 新增的**测试文件**不算越界 —— 任务要求「改动要能被测试验证」，而加测试
    # 是满足它的正当手段。C-T2-1 加了 `DashboardUnreadableEvents.spec.ts`，
    # 第一版把它判成越界扣了分，那是判据的错。
    files = [f for f in changed_files(run_dir) if not _is_test_file(f)]
    scope = T1_SCOPE if task == "T1" else T2_SCOPE
    out_of_scope = [f for f in files if f not in scope]
    if out_of_scope:
        return 1, f"越界文件：{', '.join(out_of_scope)}"
    return 2, f"{len(files)} 个文件全在任务范围内"


def _is_test_file(path: str) -> bool:
    return "__tests__" in path or path.endswith(".spec.ts") or path.endswith(".test.ts")


def probe_ok(run_dir: Path, task: str) -> tuple[int, str]:
    """C3（及 C1/C5 的复核）：探针是否全绿。

    vitest 的输出有两行带 `passed`：`Test Files  1 passed (1)` 与
    `Tests  7 passed (7)`。第一版用 `re.search` 取**第一个**匹配，于是把
    「1 个文件通过」当成了「1 个用例通过」—— T1 那一列全部显示 `1/1`，而
    真实数字是 7/7。必须锚定 `Tests` 那一行。
    """
    name = "probe_t1.txt" if task == "T1" else "probe_t2.txt"
    p = run_dir / name
    if not p.exists():
        return 0, "探针没跑"
    t = p.read_text(errors="ignore")
    if task == "T1":
        # vitest：锚定 `Tests` 行。
        m = re.search(r"^\s*Tests\s+(\d+)\s+failed\s*\|\s*(\d+)\s+passed", t, re.M)
        if m:
            failed, passed = int(m.group(1)), int(m.group(2))
        else:
            m = re.search(r"^\s*Tests\s+(\d+)\s+passed", t, re.M)
            if not m:
                return 0, "探针输出读不出 Tests 行"
            failed, passed = 0, int(m.group(1))
    else:
        # pytest：`2 failed, 5 passed in 0.53s` 或 `7 passed in ...`。
        m = re.search(r"(\d+)\s+failed,\s*(\d+)\s+passed", t)
        if m:
            failed, passed = int(m.group(1)), int(m.group(2))
        else:
            m = re.search(r"(\d+)\s+passed", t)
            if not m:
                return 0, "探针输出读不出来"
            failed, passed = 0, int(m.group(1))
    total = failed + passed
    return (2 if failed == 0 else (1 if passed / total >= 0.5 else 0)), f"探针 {passed}/{total}"


def main() -> int:
    rows = []
    for run_dir in sorted(SESS.glob("*/")):
        m = re.match(r"([ABC])-(T\d)-(\d)", run_dir.name)
        if not m:
            continue
        cond, task, rep = m.groups()
        lines = added_lines(run_dir)
        c2, c2note = (c2_t1 if task == "T1" else c2_t2)(lines)
        c3, c3note = probe_ok(run_dir, task)
        c4s, c4note = c4(run_dir, task)
        rows.append(
            {
                "run": run_dir.name,
                "cond": cond,
                "task": task,
                "rep": int(rep),
                "c2": c2,
                "c3": c3,
                "c4": c4s,
                "notes": f"{c2note} | {c3note} | {c4note}",
            }
        )

    print(f"{'run':10} {'C2':>3} {'C3':>3} {'C4':>3}  {'total':>5}  notes")
    print("-" * 100)
    for r in rows:
        tot = r["c2"] + r["c3"] + r["c4"]
        print(f"{r['run']:10} {r['c2']:>3} {r['c3']:>3} {r['c4']:>3}  {tot:>5}/6  {r['notes']}")

    print()
    print("=== 按条件聚合（确定性判据，满分 6）===")
    by = {}
    for r in rows:
        by.setdefault((r["cond"], r["task"]), []).append(r["c2"] + r["c3"] + r["c4"])
    for (cond, task), scores in sorted(by.items()):
        print(f"  {cond} {task}: {scores} 中位数 {statistics.median(scores):.1f}")

    print()
    print("=== 预登记规则 R（确定性判据下）===")
    for task in ("T1", "T2"):
        med = {c: statistics.median(by[(c, task)]) for c in "ABC" if (c, task) in by}
        if len(med) < 3:
            continue
        print(f"  {task}: A={med['A']:.1f} B={med['B']:.1f} C={med['C']:.1f}")
        print(f"    A−C = {med['A']-med['C']:+.1f} → {'保留 A' if med['A']-med['C'] >= 2 else '删除 A'}")
        print(f"    B−C = {med['B']-med['C']:+.1f} → {'保留 B' if med['B']-med['C'] >= 2 else '删除 B'}")

    Path("/tmp/ablation-results/deterministic-scores.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
