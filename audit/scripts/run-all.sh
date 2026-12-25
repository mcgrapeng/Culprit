#!/usr/bin/env bash
# 跑完 18 次复现。三个条件并行（各自独立工作区 + 独立 session 目录），
# 同一条件内串行（避免同一 worktree 被两个 writer 同时改）。
#
# 并行度 3：每个条件一条线。单次 ~13–21 分钟，6 次串行 = ~2 小时。
set -uo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
OUT=/tmp/ablation-results
mkdir -p "$OUT/logs"

run_line() {
  local COND=$1
  local COND_L=$(echo "$COND" | tr 'A-Z' 'a-z')
  for TASK in T1 T2; do
    for REP in 1 2 3; do
      local S="$OUT/sessions/${COND}-${TASK}-${REP}"
      if [ -f "$S/seconds.txt" ] && [ -s "$S/product.diff" ]; then
        echo "skip ${COND}-${TASK}-${REP} (already done)"
        continue
      fi
      echo "[$(date +%H:%M:%S)] start ${COND}-${TASK}-${REP}"
      "$REPO/audit/scripts/run-one.sh" "$COND" "$TASK" "$REP" "$OUT" \
        >> "$OUT/logs/${COND}.log" 2>&1
      echo "[$(date +%H:%M:%S)] end   ${COND}-${TASK}-${REP}"
    done
  done
}

for C in A B C; do
  run_line "$C" &
done
wait
echo "ALL DONE"
ls "$OUT/sessions" | wc -l
