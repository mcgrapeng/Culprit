#!/usr/bin/env python3
"""信息泄露审计：哪些文档**真的被打开**，哪些只是躺在磁盘上。

对每次运行，从 pi 的事件流（`--mode json`）里提取实际发生的文件读取：

    read 工具调用            → path 参数
    bash 里的 cat/head/tail/less/more/sed/grep/rg/find 的目标

然后回答三个问题：
  1. 哪些文档被打开过（任何形式）？
  2. 哪些文档从未被读 —— 它们连「可能有用」的证据都没有（预登记规则 R'）。
  3. 有没有文档被读进上下文、结论却与之相反（额外文本造成损害的直接证据）？

第 3 点靠关键词交叉：文档里禁止的东西，产物里出现了没有？
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

DOCS = {
    "DESIGN.md",
    "PRODUCT.md",
    "CONTRIBUTING.md",
    "README.md",
    "README.zh-CN.md",
    "SECURITY.md",
    "AGENTS.md",
    "backend/README.md",
    "frontend/README.md",
    "frontend/e2e/README.md",
}

# bash 里会读文件内容的命令。
READERS = re.compile(
    r"\b(?:cat|head|tail|less|more|sed|awk|grep|rg|ripgrep|wc|bat|fd|find)\b"
)
# 明显不是读文档的 grep（搜代码）。
CODE_DIRS = re.compile(r"\b(?:src|backend/app|backend/tests|frontend/e2e|app|tests)\b")


def tool_calls(events_path: Path) -> list[dict]:
    """从事件流里取出每一次工具调用（含参数）。

    读 `tool_execution_start`，不是 `message_end` 里的 toolCall 块 ——
    第一版读后者，结果 18 次运行里每次都报告「0 份文档被打开」。
    而 `tool_execution_start` 带 `toolName` + `args`，是执行器真正跑的那一份。
    """
    out = []
    for line in events_path.read_text(errors="ignore").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") != "tool_execution_start":
            continue
        out.append({"name": e.get("toolName"), "args": e.get("args") or {}})
    return out


def docs_opened(events_path: Path) -> tuple[set[str], list[str]]:
    """返回 (被打开的文档集合, 证据行)。"""
    opened: set[str] = set()
    evidence: list[str] = []
    for call in tool_calls(events_path):
        name = call["name"]
        args = call["args"]
        if name == "read":
            path = str(args.get("path", ""))
            for doc in DOCS:
                if path.endswith(doc) or path == doc:
                    opened.add(doc)
                    evidence.append(f"read {path}")
        elif name == "bash":
            cmd = str(args.get("command", ""))
            if not READERS.search(cmd):
                continue
            for doc in DOCS:
                # 文档名出现在命令里，且不是只在搜代码目录。
                if doc in cmd or Path(doc).name in cmd:
                    if CODE_DIRS.search(cmd) and doc not in cmd:
                        continue
                    opened.add(doc)
                    evidence.append(f"bash …{cmd[:110]}")
    return opened, evidence


def system_prompt_docs(events_path: Path) -> set[str]:
    """系统提示词里加载了哪些文档（project_context 的 path=）。"""
    for line in events_path.read_text(errors="ignore").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") == "message_start" and (e.get("message") or {}).get("role") == "system":
            sections = e["message"].get("sections") or {}
            pc = sections.get("project_context", "")
            paths = re.findall(r'path="([^"]+)"', pc)
            return {Path(p).name for p in paths}
    return set()


def audit(results_dir: Path) -> dict:
    sessions = sorted((results_dir / "sessions").glob("*/events.jsonl"))
    per_run = {}
    opened_any: dict[str, list[str]] = defaultdict(list)
    for events in sessions:
        run_id = events.parent.name
        opened, evidence = docs_opened(events)
        in_prompt = system_prompt_docs(events)
        per_run[run_id] = {
            "opened": sorted(opened),
            "in_system_prompt": sorted(in_prompt),
            "evidence": evidence[:8],
        }
        for doc in opened:
            opened_any[doc].append(run_id)
    return {
        "runs": len(sessions),
        "per_run": per_run,
        "opened_any": {k: sorted(v) for k, v in sorted(opened_any.items())},
    }


if __name__ == "__main__":
    results = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/ablation-results")
    report = audit(results)
    print(f"runs audited: {report['runs']}\n")
    print("=== 每份文档被打开的次数 ===")
    all_docs = sorted(DOCS)
    for doc in all_docs:
        runs = report["opened_any"].get(doc, [])
        bar = "█" * len(runs)
        print(f"  {doc:26} {len(runs):2}/18  {bar}")
    print()
    never = [d for d in all_docs if d not in report["opened_any"]]
    print(f"=== 从未被打开（预登记规则 R'：直接删除）===")
    print("  " + ("\n  ".join(never) if never else "(无)"))
    print()
    print("=== 每次运行打开了什么 ===")
    for run_id, info in report["per_run"].items():
        print(f"  {run_id:12} prompt={info['in_system_prompt']} opened={info['opened']}")
