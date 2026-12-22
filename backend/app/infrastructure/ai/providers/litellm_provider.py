"""LiteLLM-backed adapter implementing AIRepositoryPort.

LiteLLM is imported lazily to avoid pulling its pydantic v1 type surface
at app startup (it transitively defines ReadOnly[Literal[...]] that our
pydantic v2 settings cannot introspect).
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING, AsyncIterator

from app.application.ports.outbound import AIRepositoryPort
from app.domain.entities.ai import AIAnalysisRequest, AIAnalysisResult, AIProviderConfig
from app.infrastructure.ai.prompts.templates import (
    ASK_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
    build_context_prompt,
    build_user_prompt,
)
from app.infrastructure.ai.providers.sql_provider import SQLAIProviderRepository
from app.infrastructure.logging import get_logger

if TYPE_CHECKING:
    pass  # litellm is never imported here at type-check time

log = get_logger("ai.litellm")

# The browser gives up on the request at 90s (/ai/analyze and the
# streaming panel). Without an explicit timeout litellm keeps its own
# default of 600s, so the server would keep calling (and paying) for ten
# minutes after the user has already walked away. 45s leaves the browser
# time to receive the error.
LLM_CALL_TIMEOUT_SECONDS = 45


class LLMTimeoutError(RuntimeError):
    """The model did not answer within the call timeout.

    The timeout is an expected outcome now, so it needs a name the HTTP
    layer can turn into a 504 — litellm's own exception escapes the route
    handlers as an opaque 500, and the browser then blames the server
    instead of saying "the model was too slow".
    """


def _is_timeout_error(e: Exception, litellm_module) -> bool:
    """Whether the model call gave up because it timed out.

    litellm's own Timeout class is only reachable once litellm is imported
    (a heavy import), and the stub the tests use has no `exceptions`
    attribute at all — so the class NAME is what decides.
    """
    if type(e).__name__ in ("Timeout", "TimeoutError", "APITimeoutError", "ReadTimeout"):
        return True
    timeout_cls = getattr(getattr(litellm_module, "exceptions", None), "Timeout", None)
    return timeout_cls is not None and isinstance(e, timeout_cls)


class LiteLLMAIRepository(AIRepositoryPort):
    def __init__(self, providers: SQLAIProviderRepository):
        self._providers = providers

    async def list_providers(self) -> list[AIProviderConfig]:
        return await self._providers.list()

    async def get_provider(self, provider_id: int) -> AIProviderConfig | None:
        return await self._providers.get(provider_id)

    async def add_provider(self, cfg: AIProviderConfig) -> AIProviderConfig:
        return await self._providers.add(cfg)

    async def update_provider(self, cfg: AIProviderConfig) -> AIProviderConfig:
        return await self._providers.update(cfg)

    async def remove_provider(self, provider_id: int) -> bool:
        return await self._providers.remove(provider_id)

    async def set_default(self, provider_id: int) -> AIProviderConfig:
        return await self._providers.set_default(provider_id)

    # ponytail: 这两个转发**不能省**。
    #
    # `AIRepositoryPort` 是 Protocol，方法体是 `...` —— 而这个类**继承**了
    # 它（`class LiteLLMAIRepository(AIRepositoryPort)`）。所以少了转发，
    # `self._providers` 那一层就不会被调用，而是落到 Protocol 的空壳上：
    # `disable_provider()` 返回 None，而调用方当它成功 —— 「停用旧的」变成
    # 静默的空操作，于是同时出现了两个启用的模型。
    #
    # 那个 bug 的症状是「新增启用的模型返回 201，但旧的那个还在启用」：
    # 一路都成功，只是那个动作什么都没做。
    async def enable_provider(self, provider_id: int) -> AIProviderConfig:
        return await self._providers.enable_provider(provider_id)

    async def disable_provider(self, provider_id: int) -> AIProviderConfig:
        return await self._providers.disable_provider(provider_id)

    async def analyze(self, cfg: AIProviderConfig, req: AIAnalysisRequest) -> AIAnalysisResult:
        # Lazy import — litellm module surface is heavy and not pydantic-v2-clean.
        import litellm  # type: ignore

        messages = self._build_messages(req)
        kwargs = self._build_call_kwargs(cfg, messages)
        # After the extra dict, so a stored passthrough cannot widen the
        # guard.
        kwargs["timeout"] = LLM_CALL_TIMEOUT_SECONDS
        started = time.perf_counter()
        try:
            response = await litellm.acompletion(**kwargs)
        except Exception as e:
            log.error("ai.call.failed", error=str(e), provider=cfg.provider, model=cfg.model)
            if _is_timeout_error(e, litellm):
                raise LLMTimeoutError(
                    f"模型响应超时（{LLM_CALL_TIMEOUT_SECONDS}s）"
                ) from e
            raise
        latency_ms = int((time.perf_counter() - started) * 1000)
        choices = getattr(response, "choices", None) or []
        answer = ""
        if choices:
            msg = getattr(choices[0], "message", None)
            if msg is not None:
                answer = getattr(msg, "content", "") or ""
        usage = getattr(response, "usage", None) or {}
        return AIAnalysisResult(
            answer=answer,
            model=getattr(response, "model", None) or cfg.model,
            input_tokens=getattr(usage, "prompt_tokens", None),
            output_tokens=getattr(usage, "completion_tokens", None),
            latency_ms=latency_ms,
            raw={"id": getattr(response, "id", "") or ""},
        )

    async def stream_analyze(
        self, cfg: AIProviderConfig, req: AIAnalysisRequest,
    ) -> AsyncIterator[str]:
        """Yield the answer's text as the model produces it.

        Same call as `analyze`, with `stream=True`. The provider-neutral
        bit: every provider LiteLLM fronts normalises the streaming shape
        to chunks with `choices[0].delta.content`, and the role-only first
        chunk carries no text.
        """
        import litellm  # type: ignore

        messages = self._build_messages(req)
        kwargs = self._build_call_kwargs(cfg, messages)
        kwargs["stream"] = True
        # After the extra dict, so a stored passthrough cannot widen the
        # guard. On the streaming path the timeout is the READ timeout: the
        # model has to produce something within it. Without it a provider
        # that never answers holds the request — and the operator's money —
        # open indefinitely; the browser giving up does not cancel the
        # provider's work.
        kwargs["timeout"] = LLM_CALL_TIMEOUT_SECONDS
        try:
            stream = await litellm.acompletion(**kwargs)
            async for chunk in stream:
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                text = getattr(delta, "content", None) if delta is not None else None
                if text:
                    yield text
        except Exception as e:
            log.error("ai.stream.failed", error=str(e), provider=cfg.provider, model=cfg.model)
            if _is_timeout_error(e, litellm):
                raise LLMTimeoutError(
                    f"模型响应超时（{LLM_CALL_TIMEOUT_SECONDS}s）"
                ) from e
            raise

    @staticmethod
    def _build_messages(req: AIAnalysisRequest) -> list[dict]:
        if req.context:
            # 证据是**另一种形态**（事件原文、节点快照），不是日志行。
            #
            # 用它自己的系统规则：日志分析要的是「根因 + 引用行 + 下一步」，
            # 而对着事件原文问「为什么这个 Pod 坏了」要的是「这些事件说了
            # 什么」。两套规则，两套回答结构。
            #
            # 两份证据都在时（行 + context）：context 是**补充**，日志行才是
            # 主体 —— 所以主体规则用日志那套，context 作为附加段落附在后面。
            if req.log_lines:
                body = build_user_prompt(
                    req.question, req.pod_ref, req.log_lines, req.scope,
                )
                # 用显式参数而非 `.split('\n\n', 1)`：问题里含空行时按字符串切
                # 会把问题后半段切进证据块，还会产生两个 `# Scope:`。
                body += "\n\n## Supplemental evidence\n" + build_context_prompt(
                    "", req.context, req.context_is_user_supplied, req.scope,
                    include_question=False,
                )
                return [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": body},
                ]
            return [
                {"role": "system", "content": ASK_SYSTEM_PROMPT},
                {"role": "user", "content": build_context_prompt(
                    req.question, req.context, req.context_is_user_supplied, req.scope,
                )},
            ]
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(req.question, req.pod_ref, req.log_lines, req.scope)},
        ]

    @staticmethod
    def _build_call_kwargs(cfg: AIProviderConfig, messages: list[dict]) -> dict:
        # 自定义 OpenAI 兼容网关（provider='openai' + api_base）：模型名若含
        # `deepseek/...` 这样的 `/`，LiteLLM 会优先按 model 前缀选厂商公网 API，
        # 忽略 api_base，把 key 与日志发去未披露的外网。强制 `openai/` 前缀锁定
        # 走 OpenAI 兼容协议到配置的 api_base。
        if cfg.provider == "openai" and cfg.api_base:
            model = f"openai/{cfg.model}"
        else:
            model = (
                f"{cfg.provider}/{cfg.model}"
                if cfg.provider not in ("ollama", "openai") or "/" not in cfg.model
                else cfg.model
            )
        kwargs: dict = {
            "model": model,
            "messages": messages,
            "temperature": cfg.temperature,
            "max_tokens": cfg.max_tokens,
        }
        # **ollama 不发 api_key。**
        #
        # 它不需要 key，但库里可能存着一把 —— 比如读者把一个远端 provider
        # 改成 ollama（见 AIUseCases.upsert_provider：key 被保留，但不发给
        # 新端点）。之前的写法是「cfg.api_key 非空就带上」，于是那把远端
        # 的 key 被送到了本地 ollama 的端口上。
        #
        # 本地模型通常没有认证，但这把 key 是**厂商的**凭证：它落到一个
        # 本地端口（或者一个被换掉的本地服务）上，就是凭证外泄。
        if cfg.api_key and cfg.provider != "ollama":
            kwargs["api_key"] = cfg.api_key
        if cfg.api_base:
            kwargs["api_base"] = cfg.api_base
        if cfg.extra:
            kwargs.update(cfg.extra)
        return kwargs
