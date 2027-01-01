"""promptfoo 的 Python provider —— 把黄金集场景喂给 Culprit 的分析接口。

## 契约

promptfoo 的 Python provider 约定（见 promptfoo 文档）是模块级 `call_api`：

    def call_api(prompt, options, context) -> dict

返回 `{"output": "..."}`（或 `{"error": "..."}`）。promptfoo 从配置文件所在
目录启动，所以这里自己解析仓库根。

## 被测接口

`POST /api/v1/ai/analyze/default/golden`，body 里给 `log_lines`（黄金集的行）
与问题。需要后端已经在跑（`eval/README.md` 有起法），`CULPRIT_BASE_URL`
指定地址（默认 `http://127.0.0.1:18080`）。

**不把真实集群数据放进这里** —— 黄金集是手写的；真实脱敏片段只放
`eval/local/`（gitignore）。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BASE_URL = os.environ.get("CULPRIT_BASE_URL", "http://127.0.0.1:18080")
PROVIDER_ID = os.environ.get("CULPRIT_EVAL_PROVIDER_ID", "1")
TIMEOUT_SECONDS = int(os.environ.get("CULPRIT_EVAL_TIMEOUT", "120"))


def call_api(prompt, options, context) -> dict:
    """promptfoo 的入口。`context["vars"]["scenario"]` 是场景 id。"""
    scenario_id = (context or {}).get("vars", {}).get("scenario", "")
    scenario_path = (context or {}).get("vars", {}).get("scenarioPath", "")
    if not scenario_path:
        return {"error": "缺少 vars.scenarioPath"}
    scenarios = json.loads(
        Path(REPO_ROOT, scenario_path).read_text(encoding="utf-8")
    )["scenarios"]
    scenario = next((s for s in scenarios if s["id"] == scenario_id), None)
    if scenario is None:
        return {"error": f"黄金集里没有场景 {scenario_id}"}

    payload = {
        "provider_id": int(PROVIDER_ID),
        "question": scenario["question"],
        "log_lines": scenario["lines"],
    }
    url = f"{BASE_URL}/api/v1/ai/analyze/default/{scenario['id']}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}"}
    except Exception as e:  # noqa: BLE001 — promptfoo 要一个字符串，不是栈
        return {"error": f"{type(e).__name__}: {e}"}
    return {"output": body.get("answer", "")}
