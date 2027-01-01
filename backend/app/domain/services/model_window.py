"""模型上下文窗口 —— 一个模型能装多少 token。

## 为什么需要它

证据预算是写死的字符数（`log_budget.DEFAULT_EVIDENCE_BUDGET_CHARS = 32_000`），
不知道模型能装 128k（gpt-4o）还是只有 8k（本地 ollama）—— 同一个 32k 字符对
前者是浪费，对后者直接撑爆（provider 回 `context_length` 400，读者只看到一句
「输入超出模型上下文上限」）。

窗口有三个来源，优先级从高到低：

1. **读者填的**（`AIProviderConfig.context_window > 0`）—— 手动覆盖永远算数；
2. **模型目录探测的**（`infrastructure/ai/model_catalog.py`，读 litellm 自带的
   成本表，不导入 litellm）；
3. **兜底 8k** —— 不知道能装多少，就按保守的量发。

这个模块只做纯计算：夹逼与解析，没有 I/O，可单测。
"""
from __future__ import annotations

from typing import Literal

#: 没有窗口信息时的兜底窗口（8k）—— **保守**。
FALLBACK_CONTEXT_WINDOW = 8_192

#: 单个模型的窗口下限 / 上限（手工覆盖时的校验范围）。
MIN_CONTEXT_WINDOW = 2_048
MAX_CONTEXT_WINDOW = 2_000_000

#: 窗口从哪来 —— 让界面能如实说清「这个是自动探测的还是你填的」。
WindowSource = Literal["manual", "auto", "fallback"]


def valid_window(value: int) -> bool:
    """读者填的窗口是否合法（0 = 不填，交给自动探测）。"""
    if value == 0:
        return True
    return MIN_CONTEXT_WINDOW <= value <= MAX_CONTEXT_WINDOW


def clamp_window(value: int | None) -> int:
    """把探测到的窗口夹进合法范围；没有值就按兜底。"""
    if not isinstance(value, int) or value <= 0:
        return FALLBACK_CONTEXT_WINDOW
    return max(MIN_CONTEXT_WINDOW, min(MAX_CONTEXT_WINDOW, value))


def resolve_window(
    configured: int, detected: int | None,
) -> tuple[int, WindowSource]:
    """这个模型实际按多大的窗口来算 —— 连同来源。

    `detected` 是模型目录给的原始值（可能是 None，也可能离谱）；夹逼在这里
    做一次，调用方不必再想。
    """
    if configured and valid_window(configured):
        return configured, "manual"
    if isinstance(detected, int) and detected > 0:
        return clamp_window(detected), "auto"
    return FALLBACK_CONTEXT_WINDOW, "fallback"


#: 提示词固定开销（系统提示 + 问题 + 格式说明）的预留 token。
PROMPT_OVERHEAD_TOKENS = 512

#: 保守的字符 / token 比率。中文约 1–1.5 字/token，英文约 4 字符/token ——
#: 取 **2**：中文超配一倍（由窗口余量与 provider 的 `context_length` 兜住），
#: 英文少用一半（那一半的余量比溢出便宜）。
CHARS_PER_TOKEN = 2

#: 证据字符预算的绝对下限 —— 窗口再小也要能塞进几行日志。
MIN_EVIDENCE_CHARS = 2_000


def budget_chars_for(window: int, max_tokens: int) -> int:
    """这个窗口给证据留多少字符（保守估计）。

    总窗口减去留给输出的 `max_tokens` 与提示词固定开销，剩下的按
    `CHARS_PER_TOKEN` 折成字符。下限 `MIN_EVIDENCE_CHARS`；上界由调用方
    用全局默认预算来压 —— 这里只管「这个模型装不下更多」。
    """
    usable_tokens = clamp_window(window) - max(1, max_tokens) - PROMPT_OVERHEAD_TOKENS
    return max(MIN_EVIDENCE_CHARS, usable_tokens * CHARS_PER_TOKEN)
