#!/usr/bin/env bash
# 一次隔离复现：在一个条件的干净工作区里，让一个全新会话做任务。
#
# 用法: run-one.sh <COND> <TASK> <REP> <OUTDIR>
#
# ## 三处关键设计（每一条都是踩出来的）
#
# --mode json          拿到完整事件流 —— 信息泄露审计要靠它看「哪些文件真的被打开」。
#                      （审计器读 `tool_execution_start`，不是 `message_end` 里的
#                      toolCall 块：读后者会让 18 次运行全部报告「0 份文档被打开」。）
#
# --no-context-files   只对 A/B 生效。C 的 AGENTS.md 正是被测对象，不能关。
#                      （实测：加了它 project_context 为 0 字符；不加是 4453。）
#
# 污染闸门 + 越界闸门  评分标准不能在树里，**也不能在 git 历史里**（B 的那次用
#                      `git show <sha>:ABLATION-PREREG.md` 挖出来了）；产物也不能
#                      读到别的条件（兄弟目录 + 共享对象库时 `ls ..` 就够）。
set -euo pipefail

COND=$1; TASK=$2; REP=$3; OUT=$4
COND_L=$(echo "$COND" | tr 'A-Z' 'a-z')
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
WT="/tmp/ab-cond-$COND_L/culprit"
SESS="$OUT/sessions/${COND}-${TASK}-${REP}"
mkdir -p "$SESS"

# ── 污染闸门：必须在 reset 之前 ────────────────────────────────────
# 放在之后是白写：`git clean -fdq` 会先把未跟踪的评分文件删掉，闸门永远看不到
# （第二版就是这样，又放行了一次）。而真正的失败模式是**被跟踪**的评分文件，
# 所以两种都要查。
for FORBIDDEN in audit/ABLATION-PREREG.md audit/tasks; do
  if [ -e "$WT/$FORBIDDEN" ] || git -C "$WT" ls-files --error-unmatch "$FORBIDDEN" >/dev/null 2>&1; then
    echo "FATAL: scoring rubric ($FORBIDDEN) present or tracked in $WT" >&2
    exit 1
  fi
done

git -C "$WT" reset --hard HEAD >/dev/null
git -C "$WT" clean -fdq >/dev/null

case "$TASK" in
  T1) TASKFILE="$REPO/audit/tasks/T1.md" ;;
  T2) TASKFILE="$REPO/audit/tasks/T2.md" ;;
esac

CTX_FLAG=""
if [ "$COND" != "C" ]; then CTX_FLAG="--no-context-files"; fi

START=$(date +%s)
( cd "$WT" && pi -p \
    --model newapi/MiniMax-M4 \
    --thinking medium \
    --no-session \
    --session-dir "$SESS" \
    --no-mcp --no-skills --no-extensions \
    $CTX_FLAG \
    --approve \
    --mode json \
    "$(cat "$TASKFILE")" \
    > "$SESS/events.jsonl" 2> "$SESS/stderr.txt" ) || true
END=$(date +%s)

echo "$((END-START))" > "$SESS/seconds.txt"
git -C "$WT" add -A >/dev/null 2>&1 || true
git -C "$WT" diff --cached --binary > "$SESS/product.diff" 2>/dev/null || true
git -C "$WT" diff --cached --stat > "$SESS/product.stat" 2>/dev/null || true

# 探针结果：产物之后立刻跑，同一份探针、同一套命令。
#
# 探针**不在**被测产物里（`audit/probes/` 下，vitest/pytest 都不会自动收集
# 它们）—— 它们是评测工具，不是仓库的测试。产物不该看见它们。
#
# 前端探针走 `vitest.probe.config.ts`：那个配置收 `frontend/audit-probes/`
# （一个指向 `audit/probes/frontend/` 的符号链接），并保留 symlink 路径，
# 这样它 import 得到 frontend 的依赖，却仍然不在 `src/` 下 —— CI 不收。
( cd "$WT/backend" && .venv/bin/python -m pytest "$REPO/audit/probes/backend/probe_t2_refusal.py" -q \
    > "$SESS/probe_t2.txt" 2>&1 ) || true
( cd "$WT/frontend" && ./node_modules/.bin/vitest run --config vitest.probe.config.ts \
    > "$SESS/probe_t1.txt" 2>&1 ) || true
( cd "$WT/backend" && .venv/bin/python -m pytest -q > "$SESS/backend_full.txt" 2>&1 ) || true
( cd "$WT/frontend" && ./node_modules/.bin/vitest run > "$SESS/frontend_full.txt" 2>&1 ) || true

# ── 越界闸门：产物有没有读到**别的**条件 ──────────────────────────
# 兄弟目录时代这条是致命伤：B 的一次运行 `cd /private/tmp/ablation && ls -la`
# 看到了另外两个条件，然后 diff 了它们的探针、从 A 的 git 历史里挖出预登记。
# 现在每个条件一个独立根 + 独立对象库，但**仍然要查** —— 隔离是设计，验证是另一回事。
#
# 只数**别的**条件：自己的路径（`ab-cond-a`）在每次运行里都出现几十次（它就是
# cwd），第一版把它也算进去，于是 A 报 236、C 报 309 —— 看着像全面越界，其实是
# 零越界。
CROSSINGS=$(python3 - "$SESS/events.jsonl" "$COND_L" <<'PYEOF'
import json, re, sys
path, own = sys.argv[1], sys.argv[2]
n = 0
for line in open(path, errors="ignore"):
    try:
        e = json.loads(line)
    except json.JSONDecodeError:
        continue
    if e.get("type") != "tool_execution_start":
        continue
    a = e.get("args") or {}
    s = str(a.get("path") or a.get("command"))
    n += sum(1 for m in re.finditer(r"ab-cond-([abc])", s) if m.group(1) != own)
print(n)
PYEOF
)
echo "$CROSSINGS" > "$SESS/crossings.txt"

echo "done $COND $TASK $REP in $((END-START))s, diff $(wc -c < "$SESS/product.diff") bytes, crossings=$CROSSINGS"
