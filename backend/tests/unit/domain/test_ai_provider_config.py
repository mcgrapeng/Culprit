"""Validation of the provider config that reaches the model call.

`api_base` decides where the provider's API key — and the cluster's log
content — is sent, so an unvalidated free-form URL is an exfiltration
hole: whoever can save a provider decides where the next AI call posts
the key. The rule is https:// everywhere, with http:// kept for a
loopback Ollama, which is the one legitimate plain-HTTP endpoint.
"""
from __future__ import annotations

import pytest

from app.domain.entities.ai import AIProviderConfig


def _cfg(**overrides) -> AIProviderConfig:
    base = dict(id=1, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k")
    base.update(overrides)
    return AIProviderConfig(**base)


@pytest.mark.parametrize("api_base", [
    "https://api.openai.com/v1",
    "https://llm.internal.example:8443/v1",
    "https://api.deepseek.com",
    "http://127.0.0.1:11434/v1",
    "http://localhost:11434/v1",
    "http://[::1]:11434/v1",
])
def test_api_base_accepts_https_and_loopback_http(api_base: str):
    _cfg(api_base=api_base).validate()


@pytest.mark.parametrize("api_base", [
    "http://api.openai.com/v1",       # plain HTTP to a remote host
    "http://10.0.0.5:8000/v1",        # plain HTTP to a LAN host
    "http://127.0.0.1.evil.com/v1",   # loopback as a prefix, not a host
    "ftp://api.openai.com/v1",
    "api.openai.com/v1",              # no scheme at all
    "https://",                       # no host
])
def test_api_base_rejects_everything_else(api_base: str):
    with pytest.raises(ValueError):
        _cfg(api_base=api_base).validate()


def test_a_provider_without_an_api_base_is_fine():
    _cfg(api_base=None).validate()
    _cfg(api_base="").validate()


def test_operator_opt_in_allows_plain_http_to_a_remote_host():
    """A vLLM on a lab IP with no TLS listener.

    The opt-in is explicit and per-deployment: without it the rule above
    still rejects the same address. It trades the key and the log content
    travelling in cleartext for being able to reach the model at all.
    """
    _cfg(api_base="http://203.0.113.10:7383/v1").validate(allow_insecure_api_base=True)
    with pytest.raises(ValueError):
        _cfg(api_base="http://203.0.113.10:7383/v1").validate()


def test_opt_in_does_not_weaken_the_other_rules():
    """The flag only relaxes the scheme check, nothing else."""
    with pytest.raises(ValueError):
        _cfg(api_base="ftp://api.openai.com/v1").validate(allow_insecure_api_base=True)
    with pytest.raises(ValueError):
        _cfg(api_base="api.openai.com/v1").validate(allow_insecure_api_base=True)
    with pytest.raises(ValueError):
        _cfg(extra={"api_base": "x"}).validate(allow_insecure_api_base=True)


def test_extra_may_not_override_the_validated_fields():
    # `extra` is merged into the call kwargs LAST, so a key here can
    # override the validated api_base — and with it the address the API
    # key and the cluster's log content are posted to. `timeout` is the
    # guard that stops the server calling (and paying for) a model long
    # after the browser gave up: a passthrough may not set it either.
    #
    # `model` is here for the same reason as api_base: LiteLLM reads the
    # provider prefix off the model string ("openai/gpt-4o" → the vendor's
    # public API), so extra={"model": "openai/gpt-4o"} would route an
    # Ollama-configured provider to the vendor while the interface still
    # showed the operator's own address.
    for key in ("api_base", "base_url", "api_key", "max_tokens",
                "temperature", "messages", "stream", "timeout", "model"):
        with pytest.raises(ValueError):
            _cfg(extra={key: "x"}).validate()


def test_extra_may_not_choose_a_different_backend():
    """`custom_llm_provider` 决定**哪个后端**，比 `model` 更彻底。

    LiteLLM 用它选后端（"openai" / "bedrock" / "vertex_ai" …），而不同后端
    自己算端点：bedrock 的 URL 是 `https://bedrock.<region>.amazonaws.com`，
    **根本不看 api_base**。

    所以 extra={"custom_llm_provider": "bedrock"} 能把本该发到内网模型的内容
    （连同 API key 和日志原文）发到 AWS 去 —— 而界面上那个地址仍然显示着
    内网地址。它和 `model` 是同一类东西：目的地的一部分。
    """
    for key in ("custom_llm_provider", "model_list", "mock_response"):
        with pytest.raises(ValueError):
            _cfg(extra={key: "x"}).validate()


def test_extra_may_carry_provider_specific_settings():
    # The passthrough is still a passthrough for everything else.
    #
    # `api_version` is allowed on purpose: Azure builds its URL as
    # api_base + "?api-version=…", so it changes a QUERY PARAMETER, not
    # the host. Blocking it would break every Azure deployment for no
    # security gain — the destination check is about where the request
    # goes, and this does not move it.
    _cfg(extra={"api_version": "2024-02-01"}).validate()


def test_max_tokens_has_a_ceiling():
    _cfg(max_tokens=2048).validate()
    with pytest.raises(ValueError):
        _cfg(max_tokens=100_000).validate()


def test_the_extra_guard_would_catch_a_real_violation():
    """把保留名单改短，确认它真的会拦。

    不靠「我读了一遍名单觉得它对」—— 让它面对一个已知的坏样本。
    """
    from app.domain import entities

    original = entities.ai._RESERVED_EXTRA_KEYS
    try:
        entities.ai._RESERVED_EXTRA_KEYS = tuple(
            k for k in original if k != "custom_llm_provider"
        )
        # 名字被放开了 → 不再报错。
        _cfg(extra={"custom_llm_provider": "bedrock"}).validate()
    finally:
        entities.ai._RESERVED_EXTRA_KEYS = original

    # 名单恢复后 → 又开始拦。
    with pytest.raises(ValueError):
        _cfg(extra={"custom_llm_provider": "bedrock"}).validate()


def test_custom_litellm_provider_name_allowed_but_route_injection_rejected():
    import pytest
    base = dict(id=None, name="corp", model="my-model", api_key="sk-test-key-12345678")  # gitleaks:allow
    # 合法的 LiteLLM provider 名允许
    for p in ("openai", "openrouter", "groq", "moonshot", "mistral", "vertex_ai"):
        AIProviderConfig(provider=p, **base).validate()
    # 带斜杠/空格/控制字符的 provider 不能拼进 litellm model 路由
    for bad in ("openai/gpt-4o", "openai:mock", "my provider", "../evil"):
        with pytest.raises(ValueError):
            AIProviderConfig(provider=bad, **base).validate()



# ── 「任何符合协议标准的模型」──────────────────────────────────────────
#
# 上面那些用例钉的是**目的地**（api_base 决定 key 和日志发去哪）。这一组钉的是
# **能不能配上**：一个合规的模型 / 网关不该因为 Culprit 的表单形状而配不上。


@pytest.mark.parametrize("provider", ["bedrock", "vertex_ai", "sagemaker"])
def test_a_keyless_provider_that_needs_no_key(provider: str):
    """Bedrock / Vertex / SageMaker 走 SDK 自己的凭证链（AWS 凭证、ADC）。

    它们根本不存在一把「API Key」可以填 —— 逼读者填一把假的，他报错时查的
    是 key，而不是凭证链。
    """
    _cfg(provider=provider, api_key="").validate()


def test_an_unauthenticated_openai_gateway_needs_no_key():
    """内网免鉴权的 OpenAI 兼容网关：provider=openai，但没有任何鉴权。

    自托管部署里最常见的形态之一（vLLM / LiteLLM proxy / one-api 不开鉴权）。
    这是**部署**的属性而不是 provider 的属性，所以要显式打开
    （`allow_keyless`）—— 与 `ai_allow_insecure_api_base` 同一类取舍。
    """
    _cfg(provider="openai", api_key="",
         api_base="https://llm.internal.example/v1").validate(allow_keyless=True)


def test_a_provider_that_uses_a_key_still_requires_one():
    """免 key 是**按部署**打开的（`allow_keyless`），不是「openai 就不要 key」。"""
    with pytest.raises(ValueError):
        _cfg(provider="openai", api_key="").validate()


def test_keyless_opt_in_does_not_weaken_the_other_rules():
    """放开「不填 key」不能连带放开地址闸与保留键。"""
    with pytest.raises(ValueError):
        _cfg(provider="openai", api_key="",
             api_base="http://203.0.113.10:8000/v1").validate(allow_keyless=True)
    with pytest.raises(ValueError):
        _cfg(provider="openai", api_key="", extra={"api_base": "x"}).validate(allow_keyless=True)
    with pytest.raises(ValueError):
        _cfg(provider="openai/gpt-4o", api_key="").validate(allow_keyless=True)


def test_extra_accepts_non_string_values():
    """`top_p` / `seed` / `num_ctx`（Ollama）/ `thinking`（Anthropic）不是字符串。

    只能传字符串的话，这些参数要么被 LiteLLM 类型报错拒掉、要么被静默忽略 ——
    读者以为配上了，实际没生效。
    """
    _cfg(extra={"top_p": 0.9, "seed": 42, "num_ctx": 8192}).validate()
    _cfg(extra={"logprobs": True}).validate()
    _cfg(extra={"stop": ["\n\n", "END"]}).validate()
    _cfg(extra={"thinking": {"type": "enabled", "budget_tokens": 2048}}).validate()


def test_extra_still_rejects_the_reserved_keys():
    """放宽**值**的类型没有放宽**目的地**保护 —— 这才是那条防线的意义。"""
    for key in ("api_base", "base_url", "api_key", "model",
                "custom_llm_provider", "timeout", "messages"):
        with pytest.raises(ValueError):
            _cfg(extra={key: {"nested": "x"}}).validate()
        with pytest.raises(ValueError):
            _cfg(extra={key: 1}).validate()


def test_extra_rejects_a_callable():
    """`extra` 会 `kwargs.update()` 进调用参数 —— 一把可调用对象就是任意代码。"""
    with pytest.raises(ValueError):
        _cfg(extra={"hook": lambda: None}).validate()
