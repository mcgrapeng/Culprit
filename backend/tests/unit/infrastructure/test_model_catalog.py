"""模型窗口的自动探测 —— 读 litellm 自带的表，不导入 litellm。

这张表随包分发（`model_prices_and_context_window_backup.json`，4460 条），所以
「离线也能探测」是它的全部价值。这里钉住的是**查找顺序与不猜**：

- 同一个模型在表里有几种键形态（裸键、`<provider>/<model>`、带 `:tag`）——
  按命中率试，命中即返回；
- **查不到就是 None**，不拿相近型号顶替（把 200k 的模型当 1M 会 5 倍超限）。
"""
from __future__ import annotations

import pytest

from app.infrastructure.ai.model_catalog import (
    _candidate_keys,
    _cost_map_path,
    detect_context_window,
)


def test_the_bundled_table_ships_with_litellm_and_is_found_without_importing_it():
    """找得到那份表（约 3 MB），而且本模块不 import litellm。"""
    path = _cost_map_path()
    assert path is not None, "litellm 包里应有 model_prices_and_context_window*.json"
    assert path.stat().st_size > 0
    # 不 import litellm 是这个模块存在的理由（导入要 ~2 秒，还带一整套
    # pydantic v1 类型面）—— 用 AST 扫，别被注释/文档串骗（文档串里正写着
    # 这句话）。
    import ast
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[3]
        / "app" / "infrastructure" / "ai" / "model_catalog.py"
    ).read_text(encoding="utf-8")
    roots: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            roots.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    assert "litellm" not in roots


# 只钉**跨版本稳定**的条目：litellm 的表随版本更新，某个模型的窗口会变
# （`claude-sonnet-4-5` 在 1.105 是 1M、更新一版是 200k）。把版本相关的数字
# 写死会在 CI 上假红 —— 那测的是 litellm 的版本，不是我们的查找逻辑。
@pytest.mark.parametrize("provider,model,expected", [
    ("openai", "gpt-4o-mini", 128_000),
    ("openai", "gpt-4o", 128_000),
    ("deepseek", "deepseek-chat", 131_072),
    ("gemini", "gemini-2.5-pro", 1_048_576),
    ("ollama", "llama3", 8_192),
])
def test_known_models_resolve_to_their_window(provider, model, expected):
    assert detect_context_window(provider, model) == expected


def test_an_anthropic_model_resolves_to_whatever_the_bundled_table_says():
    """版本会变（1M → 200k），所以断言「等于表里的那个值」，而不是一个常数。"""
    from app.infrastructure.ai.model_catalog import _load_cost_map

    window = detect_context_window("anthropic", "claude-sonnet-4-5")
    assert window is not None and window > 0
    assert window == _load_cost_map()["claude-sonnet-4-5"]["max_input_tokens"]


def test_the_detected_window_always_matches_the_table_entry():
    """探测值必须**逐字等于**表里那个键的 `max_input_tokens` —— 不能是别的字段。"""
    from app.infrastructure.ai.model_catalog import _load_cost_map

    table = _load_cost_map()
    for provider, model in (
        ("openai", "gpt-4o-mini"),
        ("gemini", "gemini-2.5-pro"),
        ("ollama", "llama3"),
    ):
        entry = table[model if model in table else f"{provider}/{model}"]
        assert detect_context_window(provider, model) == entry["max_input_tokens"]


def test_a_provider_prefixed_model_name_is_unwrapped():
    """读者把 `openai/gpt-4o-mini` 填进 model 字段时也要命中。"""
    assert detect_context_window("openai", "openai/gpt-4o-mini") == 128_000


def test_an_ollama_tag_falls_back_to_the_untagged_entry():
    """ollama 的 `:tag` 在表里通常没有 —— 去掉 tag 再试一次。"""
    assert detect_context_window("ollama", "llama3:latest") == 8_192


def test_an_unknown_model_is_none_not_a_guess():
    """查不到就是查不到 —— 相近型号的窗口不是这个模型的窗口。"""
    assert detect_context_window("ollama", "qwen3:8b") is None
    assert detect_context_window("openai", "totally-made-up-model-xyz") is None
    assert detect_context_window("openai", "") is None


def test_candidate_keys_are_ordered_by_likelihood():
    keys = _candidate_keys("gemini", "gemini-2.5-pro")
    # `<provider>/<model>` 先试（gemini 的条目就是这个键），再试裸键，
    # 再试剥掉前缀的裸键。
    assert keys[0] == "gemini/gemini-2.5-pro"
    assert "gemini-2.5-pro" in keys
    assert len(keys) == len(set(keys))


def test_the_lookup_never_uses_max_tokens_as_the_window():
    """`max_tokens` 在多数条目里是**输出**上限 —— 拿它当窗口会把 128k 的
    模型当成 16k（gpt-4o: max_tokens=16384, max_input_tokens=128000）。"""
    assert detect_context_window("openai", "gpt-4o") == 128_000
    assert detect_context_window("openai", "gpt-4o") != 16_384
