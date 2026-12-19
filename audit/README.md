# 面向智能体的文本审计（盲法消融评估）

这个目录是一次**已完成的**评估的产物与工具链。结论写在
[`AUDIT-REPORT.md`](AUDIT-REPORT.md) 里，实验设计与评分标准写死在
[`ABLATION-PREREG.md`](ABLATION-PREREG.md) 里（预登记 = 在任何一次运行之前
就提交并锁定，只允许「发现并记录」，不允许事后改阈值或评分标准）。

## 这次评估问的是什么

仓库根有约 140KB 面向智能体的 Markdown（`DESIGN.md`、`README` ×2、
`PRODUCT.md`、`CONTRIBUTING.md`、`SECURITY.md` 与包内 README）。**这些字节里有多少
真的改变了智能体的产出？**

三个条件 × 2 个任务 × 3 次 = 18 次隔离复现，用独立评判模型盲评（评判者与被测
模型不同家族，只看盲化后的 diff，不看条件标签）。

**结论：零。** 三个条件的产物得分完全相同。详见报告。

## 目录里有什么

| 路径 | 是什么 |
|---|---|
| `AUDIT-REPORT.md` | 报告 —— 结论、方法、18 次运行的数据、踩过的坑 |
| `ABLATION-PREREG.md` | 预登记 —— 评分卡与判定规则，运行前锁定 |
| `tasks/T1.md`、`tasks/T2.md` | 两个任务说明（真实缺陷的描述） |
| `probes/frontend/probe.t1.spec.ts` | T1 探针 —— 行为级，先在基线上验证为红 |
| `probes/backend/probe_t2_refusal.py` | T2 探针 —— 同上 |
| `scripts/` | harness：`build-conditions.sh` / `run-all.sh` / `run-one.sh` / `score.py` / `score-deterministic.py` / `judge.py` / `audit-leakage.py` |

## 为什么探针不在 `frontend/src/__tests__` 和 `backend/tests/`

**探针是评测工具，不是仓库的测试。** 它们先在基线上跑，确认对未修改的代码给出
「不合格」的分数（否则它什么也没测）—— 也就是说**它们在正常代码上是红的**。

放在自动收集的路径里，CI 会直接红。所以它们住在 `audit/probes/` 下：vitest 只收
`src/**`，pytest 只收 `tests/`，两者都不会碰这里。harness 用绝对路径显式调用。

## 怎么跑

```bash
# 1. 建三个隔离工作区（各自独立根目录 + 独立 git 对象库）
audit/scripts/build-conditions.sh <base-commit-sha>

# 2. 跑 18 次复现（三个条件并行，单次 13–21 分钟，全程约 2 小时）
audit/scripts/run-all.sh

# 3. 折算分数（C1/C5 探针自动判定，C2–C4 由独立评判模型判）
python3 audit/scripts/score.py
python3 audit/scripts/judge.py
```

结果落在 `/tmp/ablation-results/`（在仓库外）。

## 两个 T1/T2 缺陷现在的状态

两个任务描述的缺陷**都已经用别的办法解决了**：

- **T1**（「频繁重启」三处门槛不一）→ 收口到共享的 `isNoisyRestarts()`
  （`frontend/src/lib/restart.ts`，门槛 `RESTART_ELEVATED = 10`）。
- **T2**（`recent_warns` 把「读不到」压成「没有」）→ 后端 `dashboard.py` 改成
  只有 Pod 失败才抛整块失败，其余各自降级；`DashboardOut` 的计数字段用 `None`
  表示「读不到」。

所以**现在跑这两个探针会红** —— 红的不是「缺陷还在」，而是「被测的那段代码已经
不在了」：AI 的上下文早已不再携带集群范围的「Pods restarting most」列表。

任务说明与探针留在这里作为**记录**：它们记下了当时的缺口，也记下了判据应该怎么
写。��复现需要当时的 base commit（`build-conditions.sh` 的第一个参数）。
