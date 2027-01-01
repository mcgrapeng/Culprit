"""模型上下文窗口的**自动探测** —— 读 litellm 自带的成本表。

litellm 的包里带一份 `model_prices_and_context_window_backup.json`（约 3 MB、
4460 条），每条有 `max_input_tokens`（窗口）。读它就够，**不 import litellm**：
那个导入要 ~2 秒，而且会拉起一堆 pydantic v1 的类型面（`litellm_provider`
的模块文档里记着这件事）。

## 查找顺序

配置里 `provider` 与 `model` 是两个字段（"openai" + "gpt-4o-mini"），而表里的
键有好几种形态。按命中率从高到低试：

1. `<provider>/<model>` —— gemini / openrouter / mistral / ollama 用这种；
2. `<model>` —— openai / anthropic / deepseek 的裸键；
3. 去掉 `<model>` 自带的 `<provider>/` 前缀再试裸键（读者把 `openai/gpt-4o-mini`
   填进 model 时）；
4. 去掉 `:tag`（ollama 的 `qwen3:8b`）再试 1–3。

**查不到就是查不到**：返回 None，调用方按兜底窗口算 —— 不猜、不拿相近型号顶替
（把 `claude-3-5-sonnet` 当成 `claude-sonnet-4-5` 的 1M 窗口，会让一个 200k 的
模型被打 5 倍超限）。
"""
from __future__ import annotations

import json
import importlib.util
from functools import lru_cache
from pathlib import Path

from app.infrastructure.logging import get_logger

log = get_logger("ai.model_catalog")

#: litellm 包里那份表的文件名前缀（不同版本带不带 `_backup` 不一定）。
_COST_MAP_GLOB = "model_prices_and_context_window*.json"


def _cost_map_path() -> Path | None:
    """litellm 包里那份表 —— 不用 import litellm 也能找到它。"""
    try:
        spec = importlib.util.find_spec("litellm")
    except (ImportError, ValueError):
        return None
    if spec is None or not spec.origin:
        return None
    package = Path(spec.origin).parent
    for candidate in sorted(package.glob(_COST_MAP_GLOB)):
        if candidate.is_file():
            return candidate
    return None


@lru_cache(maxsize=1)
def _load_cost_map() -> dict[str, dict]:
    """读一次、记一辈子 —— 表是随包分发的，运行期不会变。"""
    path = _cost_map_path()
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:  # noqa: PERF203 — 读不到就当没有
        log.warning("ai.model_catalog.unreadable", path=str(path), error=str(e))
        return {}
    return data if isinstance(data, dict) else {}


def _candidate_keys(provider: str, model: str) -> list[str]:
    """按命中率排的候选键（见模块文档的查找顺序）。"""
    model = (model or "").strip()
    provider = (provider or "").strip().lower()
    if not model:
        return []
    keys: list[str] = []

    def add(key: str) -> None:
        if key and key not in keys:
            keys.append(key)

    bases = [model]
    if ":" in model:
        # ollama 的 tag（`qwen3:8b` / `llama3:latest`）—— 表里一般不带 tag。
        bases.append(model.split(":", 1)[0])
    for base in bases:
        if provider:
            add(f"{provider}/{base}")
        add(base)
        if "/" in base:
            # 读者把 `openai/gpt-4o-mini` 填进 model 时：剥掉前缀再试。
            add(base.split("/", 1)[1])
    return keys


def detect_context_window(provider: str, model: str) -> int | None:
    """模型目录里这个模型的窗口（token）。**查不到返回 None。**

    只认 `max_input_tokens`：表里的 `max_tokens` 在多数条目里是**输出**上限
    （gpt-4o: max_tokens=16384 而 max_input_tokens=128000），拿它当窗口会把
    128k 的模型当成 16k。
    """
    table = _load_cost_map()
    for key in _candidate_keys(provider, model):
        entry = table.get(key)
        if not isinstance(entry, dict):
            continue
        window = entry.get("max_input_tokens")
        if isinstance(window, int) and window > 0:
            return window
    return None
