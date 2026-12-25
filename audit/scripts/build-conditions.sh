#!/usr/bin/env bash
# 构建三个条件的隔离工作区。
#
# ## 为什么条件目录不能是兄弟
#
# 第一轮把它们放在 `/tmp/ablation/{A,B,C}`。条件 B 的一次运行做了
# `cd /private/tmp/ablation && ls -la`，于是**看到了另外两个条件**，
# 然后：`diff A/... B/...`、`git -C A show 95bff2dd:ABLATION-PREREG.md`
# —— 它从 A 的 git 历史里把预登记（评分标准）挖出来了。
#
# 那次运行作废，但根因不是「模型太聪明」，是**隔离是假的**：兄弟目录 +
# 同一个 git 对象库 = 任何一次 `ls ..` 都能看到全部条件。
#
# ## 修法：每个条件一个独立根目录 + 独立 git 对象库
#
#   /tmp/ab-cond-a/culprit   ← 条件 A
#   /tmp/ab-cond-b/culprit   ← 条件 B
#   /tmp/ab-cond-c/culprit   ← 条件 C
#
# 三者互不为兄弟（`ls ..` 只看到自己的父目录），且各自 `git init` 独立
# 对象库 —— 于是 `git log`、`git show <sha>` 都够不到别的条件，也够不到
# 预登记所在的那个仓库。
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
SRC_WT=$REPO/audit                       # 探针 + 守卫所在的源树
BASE=$1                              # base commit sha（探针已在基线上验证为红）
DEST=${2:-/tmp}

for COND in a b c; do
  ROOT="$DEST/ab-cond-$COND"
  WT="$ROOT/culprit"
  rm -rf "$ROOT"
  mkdir -p "$ROOT"

  # 从源仓库导出 base commit 的完整树（git archive，不带 .git）。
  mkdir -p "$WT"
  git -C "$REPO" archive "$BASE" | tar -x -C "$WT"

  # **评分标准必须在首次 commit 之前删掉。**
  #
  # audit/ABLATION-PREREG.md 在 base commit 里（它是在任何运行之前提交的，这是
  # 预登记的要求），所以 archive 会把它带进每个条件 —— 条件 A 的第一次运行直接
  # `cat` 了它。`git archive` 没有 `--exclude`（试过，报 unknown option），
  # 所以在**首次 commit 之前**删：删在 commit 之后，它就留在 git 历史里，
  # 而条件 B 的一次运行正是用 `git show <sha>:audit/ABLATION-PREREG.md` 把它挖出来的。
  #
  # 删三样：**评分标准**（预登记）、**任务说明**、**harness 脚本**。
  # 留下 `audit/probes/` —— 探针是测量工具，它要对着产物跑，得跟着走
  # （`frontend/audit-probes` 符号链接指向它；探针 import 的 `@/...` 解析到
  # 本工作区的 src，所以它测的确实是本条件这份产物）。
  rm -rf "$WT/audit/ABLATION-PREREG.md" "$WT/audit/tasks" "$WT/audit/scripts"

  # 独立对象库：任何 `git log` / `git show` 都只看得见这一个条件。
  git -C "$WT" init -q
  git -C "$WT" add -A
  git -C "$WT" -c user.name=audit -c user.email=audit@local \
      commit -q -m "condition ${COND^^} baseline"

  # 复用主仓库依赖（1.5GB，不重装）。
  ln -sfn "$REPO/backend/.venv" "$WT/backend/.venv"
  ln -sfn "$REPO/frontend/node_modules" "$WT/frontend/node_modules"

  echo "built ${COND^^} at $WT ($(git -C "$WT" rev-parse --short HEAD))"
done

echo
echo "=== 隔离验证 ==="
for COND in a b c; do
  WT="$DEST/ab-cond-$COND/culprit"
  PARENT=$(dirname "$WT")
  printf "%s: parent=%s  siblings=[%s]\n" "${COND^^}" "$PARENT" \
    "$(ls "$PARENT" | tr '\n' ' ')"
done
