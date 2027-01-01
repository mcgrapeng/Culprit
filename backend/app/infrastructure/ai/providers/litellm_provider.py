"""LiteLLM-backed adapter implementing AIRepositoryPort.

LiteLLM is imported lazily to avoid pulling its pydantic v1 type surface
at app startup (it transitively defines ReadOnly[Literal[...]] that our
pydantic v2 settings cannot introspect).
"""
from __future__ import annotations

import asyncio
import os
import re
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
from app.domain.services.log_redact import redact_text
from app.infrastructure.logging import get_logger

if TYPE_CHECKING:
    pass  # litellm is never imported here at type-check time

log = get_logger("ai.litellm")


def import_litellm():
    """Import litellm with Culprit's environment pinned before the import.

    Two settings have to be in place before litellm's package ``__init__`` runs:

    - ``LITELLM_LOCAL_MODEL_COST_MAP``: without it litellm fetches its price
      table from GitHub on import and, when that fetch fails, spawns a retry
      thread that re-enters its own half-initialised import.
    - ``LITELLM_MODE``: litellm defaults this to ``DEV``, and in DEV mode its
      import calls ``dotenv.load_dotenv()`` — which walks up from the package
      and loads ANY ``.env`` it finds (a developer's home ``~/.env`` included)
      into the process environment. Culprit owns its own settings file; an
      unrelated unreadable file must not break the model path, and an
      unrelated readable one must not inject settings behind its back.

    ``setdefault`` keeps an operator's explicit choice authoritative.
    """
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    os.environ.setdefault("LITELLM_MODE", "PRODUCTION")
    import litellm  # type: ignore

    return litellm

# The browser gives up on the request at 90s (/ai/analyze and the
# streaming panel). Without an explicit timeout litellm keeps its own
# default of 600s, so the server would keep calling (and paying) for ten
# minutes after the user has already walked away. 45s leaves the browser
# time to receive the error.
LLM_CALL_TIMEOUT_SECONDS = 45

# 推理型模型的 `reasoning_content` 分片到达得极密（成百上千个）。它只用来当
# 「模型还在想」的进展信号，所以每个秒级窗口发一帧空文本 delta 就够了 ——
# 不必一帧一个地往浏览器推。
_REASONING_PROGRESS_INTERVAL_S = 1.0


def _call_timeout() -> int:
    """Per-call model timeout: a deployment setting with a safe default.

    Slow reasoning models (long first-token latency) need a longer budget
    than the 45s default; this is read lazily so an operator override takes
    effect without a restart, and a broken/absent settings layer falls back
    to the constant.
    """
    try:
        from app.infrastructure.config.settings import get_settings

        value = int(get_settings().ai_llm_timeout_seconds)
        return value if value > 0 else LLM_CALL_TIMEOUT_SECONDS
    except Exception:  # noqa: BLE001 — settings must never break the model path
        return LLM_CALL_TIMEOUT_SECONDS


class LLMTimeoutError(RuntimeError):
    """The model did not answer within the call timeout.

    The timeout is an expected outcome now, so it needs a name the HTTP
    layer can turn into a 504 — litellm's own exception escapes the route
    handlers as an opaque 500, and the browser then blames the server
    instead of saying "the model was too slow".
    """


class LLMProviderError(RuntimeError):
    """A categorized provider failure with a user-safe actionable message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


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


def _safe_error_text(e: Exception, cfg: AIProviderConfig) -> str:
    """Redact the API key and credential-shaped text before logging an error."""
    text = str(e)
    if cfg.api_key:
        text = text.replace(cfg.api_key, "***")
    return redact_text(text).text[:500]


def _classify_provider_error(
    e: Exception, extra_keys: "tuple[str, ...] | set[str]" = (),
) -> LLMProviderError | None:
    """Map a provider SDK exception to an actionable, user-safe error.

    `extra_keys` are the passthrough parameters the operator configured. They
    matter for the message: Culprit **never** drops one of those on its own, so
    saying "we removed it and it still failed" about them would be false.
    """
    name = type(e).__name__
    status = getattr(e, "status_code", None)
    low = str(e).lower()
    if (
        "context_length" in low or "context length" in low
        or "maximum context" in low or "too many tokens" in low
        or "context window" in low
    ):
        return LLMProviderError(
            "context_length",
            "输入超出模型上下文上限，请减小日志片段（降低摘录行数）后重试",
        )
    if name in ("AuthenticationError", "PermissionDeniedError") or status in (401, 403):
        return LLMProviderError("auth", "模型鉴权失败：请检查 API Key 与模型地址")
    if name in ("RateLimitError",) or status == 429:
        return LLMProviderError("rate_limit", "模型限流或额度不足，请稍后重试或检查账户额度")
    if name in ("NotFoundError",) or status == 404:
        return LLMProviderError("not_found", "模型或接口不存在：请检查模型名与模型地址")
    if name in ("BadRequestError",) or status == 400:
        # 一个**点名某个参数**的拒绝比「模型拒绝了请求」能多告诉读者一件事：
        # 问题在参数上，不在模型名、key 或上下文长度上。旧文案把推理型模型拒
        # `temperature` 归到 `bad_request`，读者去查的是模型名。
        #
        # **只认点名**。`_rejects_stream_options` 还认「unknown parameter」这类
        # 通用措辞（重发路径需要它），但这里不能用：那种措辞不点名任何参数，
        # 拿它去说「某某参数被拒」就是编的。
        #
        # **先看读者自己配的 `extra`**：Culprit 不会替他去掉那个（去掉等于让一个
        # 显式配置悄悄失效，而界面上还显示着它），所以不能说「去掉后重发」。
        # `temperature` / `max_tokens` 在 `_RESERVED_EXTRA_KEYS` 里，不会与这里
        # 撞名。
        #
        # **按词边界匹配**：`n` / `p` / `top` 这类短键是子串的话，会命中几乎任何
        # 一句 400（「unknown parameter: not_supported」里有 `n`），然后把一句
        # 无关的拒绝说成「你的 `n` 被拒」—— 读者会去改一个根本没问题的参数。
        configured = next(
            (k for k in extra_keys if re.search(rf"\b{re.escape(k.lower())}\b", low)),
            None,
        )
        if configured is not None:
            return LLMProviderError(
                "param_shape",
                f"模型不接受你配置的参数 {configured}：Culprit 不会自动去掉它，"
                "请按该模型的写法修改，或从「高级参数」里删掉它",
            )
        # 同样按词边界：`_OPTIONAL_CALL_PARAMS` 里的名字够长，子串匹配在这里
        # 侥幸不出错，但用同一种判据才不会在以后加一个短名字时静默变松。
        named = next(
            (
                p for p in (*_OPTIONAL_CALL_PARAMS, "stream_options")
                if re.search(rf"\b{re.escape(p)}\b", low)
            ),
            None,
        )
        if named is not None:
            return LLMProviderError(
                "param_shape",
                f"模型不接受参数 {named}：去掉它重发后仍然失败，"
                "请检查模型名与模型地址",
            )
        return LLMProviderError("bad_request", "模型拒绝了请求：请检查模型名、参数与上下文长度")
    if name in ("APIConnectionError", "ConnectTimeout", "APIConnectionTimeoutError"):
        return LLMProviderError("connection", "连不上模型服务：请检查模型地址与网络")
    return None


#: provider 拒掉 `stream_options` 时会说的话。它是 OpenAI 兼容网关的通用
#: 措辞（`unknown parameter` / `unrecognized request argument` / `extra fields
#: not permitted`），不是我们发明的。
_STREAM_OPTIONS_REJECTED = (
    "stream_options",
    "unknown parameter",
    "unrecognized request argument",
    "unrecognised request argument",
    "extra fields not permitted",
    "unexpected keyword argument",
)


def _rejects_stream_options(e: Exception) -> bool:
    """Whether the provider refused the request because of `stream_options`.

    Deliberately narrow: only a **request-shape** rejection that names the
    parameter. A timeout, an auth failure or a rate limit must NOT be retried
    — retrying those would call (and bill) the model twice.
    """
    status = getattr(e, "status_code", None)
    if status is not None and status != 400:
        return False
    low = str(e).lower()
    if "stream_options" in low:
        return True
    return status == 400 and any(hint in low for hint in _STREAM_OPTIONS_REJECTED)


#: Culprit 无条件发给**每个**模型的参数。推理型模型与老网关会拒掉它们，而
#: 「配了就能存、存了就调不通」正是这条约束的形状 —— 读者看到的是一句「模型
#: 拒绝了请求」，查的是模型名和 key，不是参数。
_OPTIONAL_CALL_PARAMS = ("temperature", "max_tokens")

#: 一次调用里最多去掉几个参数。三样各一次：`temperature`、`max_tokens`、
#: `stream_options`（仅流式路径）。有上限是因为「拒一个参数」的重发必须收敛
#: —— 一个永远报 400 的端点不能被无限重试。
_MAX_PARAM_DROPS = 3


def _rejected_optional_param(e: Exception) -> str | None:
    """Which of our unconditional params the provider refused, if any.

    Same narrowness as `_rejects_stream_options`, and for the same reason: a
    timeout, an auth failure or a rate limit must NOT be retried — retrying
    those would call (and bill) the model twice. Only a **request-shape**
    rejection that names one of these two parameters qualifies.

    Never returns a parameter from `extra`: the operator asked for those by
    name, and dropping one silently would make a configured setting not take
    effect while the interface still shows it. Those rejections surface as a
    `param_shape` error instead (see `_classify_provider_error`).
    """
    status = getattr(e, "status_code", None)
    if status is not None and status != 400:
        return None
    low = str(e).lower()
    for name in _OPTIONAL_CALL_PARAMS:
        # Word boundary, same as `_classify_provider_error`: a substring match
        # would read "unknown parameter: max_tokens_per_minute" as a rejection
        # of `max_tokens` and drop a parameter that was never the problem.
        if re.search(rf"\b{re.escape(name)}\b", low):
            return name
    return None


async def _acompletion_dropping_rejected(litellm, kwargs: dict, *, provider: str, model: str):
    """`acompletion`, dropping a parameter the provider refused **by name**.

    Returns whatever `acompletion` returns (a response, or a stream when
    `stream=True`).

    **为什么重发不会重复计费**：这些拒绝发生在 LiteLLM 的**参数映射**阶段，
    在任何 HTTP 请求之前 —— 实测 `openai/o1` + `temperature=0.2` 抛
    `UnsupportedParamsError`，而 `api_base` 指向一个没人监听的端口时**没有**连接
    尝试（去掉 `temperature` 后同一个调用才走到 `Connection error`）。所以「去掉
    再发」压根没跑到模型那里。这与 `_rejects_stream_options` 依赖的是同一个前提，
    不是一条新的假设。
    """
    dropped: set[str] = set()
    while True:
        try:
            return await litellm.acompletion(**kwargs)
        except Exception as e:
            # A parameter is only a candidate if this call actually sent it —
            # dropping one we never sent would burn a retry on a no-op and
            # then re-raise the same error.
            #
            # **顺序要紧**：先按**名字**判，再退到 `stream_options` 那组通用措辞
            # （`unknown parameter` / `extra fields not permitted`）。反过来会让
            # 一个「unknown parameter: temperature」被当成 `stream_options` 被拒
            # —— 去掉一个错的参数，再抛同一个错。
            named = _rejected_optional_param(e)
            if named is not None and named in kwargs:
                name: str | None = named
            elif "stream_options" in kwargs and _rejects_stream_options(e):
                name = "stream_options"
            else:
                name = None
            if name is None or name in dropped or len(dropped) >= _MAX_PARAM_DROPS:
                raise
            dropped.add(name)
            kwargs.pop(name, None)
            log.info(
                "ai.call.param_unsupported", param=name,
                provider=provider, model=model, error_type=type(e).__name__,
            )


def _chunk_usage(chunk) -> tuple[int | None, int | None] | None:
    """`(input, output)` from a streaming chunk, or None when it carries none.

    OpenAI's `include_usage` adds a final chunk with an empty `choices` list
    and a populated `usage`; some gateways put `usage` on the last text chunk
    instead. Both shapes are read the same way, and a chunk without usage is
    never mistaken for a zero.
    """
    usage = getattr(chunk, "usage", None)
    if usage is None:
        return None
    prompt = getattr(usage, "prompt_tokens", None)
    completion = getattr(usage, "completion_tokens", None)
    if prompt is None and completion is None:
        return None
    return (prompt, completion)


class LiteLLMAIRepository(AIRepositoryPort):
    def __init__(self, providers: SQLAIProviderRepository):
        self._providers = providers
        #: `(input_tokens, output_tokens)` of the last finished stream, or
        #: None when the provider reported no usage. The port yields text
        #: only, so the use case reads the usage from here after the stream
        #: ends (see `AIUseCases.analyze_stream`).
        self.last_stream_usage: tuple[int | None, int | None] | None = None
        #: The streaming finish reason of the last call ("stop" / "length" /
        #: …), or "" when the provider reported none. `length` means the
        #: answer was cut off at `max_tokens`.
        self.last_stream_finish_reason: str = ""
        #: 上一次为 `reasoning_content` 发进展帧的时刻（`time.monotonic()`），
        #: 用来按 `_REASONING_PROGRESS_INTERVAL_S` 节流。
        self._last_reasoning_progress: float = 0.0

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
        litellm = import_litellm()

        messages = self._build_messages(req)
        kwargs = self._build_call_kwargs(cfg, messages)
        # After the extra dict, so a stored passthrough cannot widen the
        # guard.
        kwargs["timeout"] = _call_timeout()
        started = time.perf_counter()
        try:
            response = await _acompletion_dropping_rejected(
                litellm, kwargs, provider=cfg.provider, model=cfg.model,
            )
        except Exception as e:
            log.error(
                "ai.call.failed", error=_safe_error_text(e, cfg),
                error_type=type(e).__name__, provider=cfg.provider, model=cfg.model,
            )
            if _is_timeout_error(e, litellm):
                raise LLMTimeoutError(
                    f"模型响应超时（{_call_timeout()}s）"
                ) from e
            classified = _classify_provider_error(e, cfg.extra.keys())
            if classified is not None:
                raise classified from e
            raise
        latency_ms = int((time.perf_counter() - started) * 1000)
        choices = getattr(response, "choices", None) or []
        answer = ""
        finish_reason = ""
        if choices:
            msg = getattr(choices[0], "message", None)
            if msg is not None:
                answer = getattr(msg, "content", "") or ""
            finish_reason = str(getattr(choices[0], "finish_reason", "") or "")
        usage = getattr(response, "usage", None) or {}
        return AIAnalysisResult(
            answer=answer,
            model=getattr(response, "model", None) or cfg.model,
            input_tokens=getattr(usage, "prompt_tokens", None),
            output_tokens=getattr(usage, "completion_tokens", None),
            latency_ms=latency_ms,
            raw={"id": getattr(response, "id", "") or ""},
            finish_reason=finish_reason,
        )

    async def stream_analyze(
        self, cfg: AIProviderConfig, req: AIAnalysisRequest,
    ) -> AsyncIterator[str]:
        """Yield the answer's text as the model produces it.

        Same call as `analyze`, with `stream=True`. The provider-neutral
        bit: every provider LiteLLM fronts normalises the streaming shape
        to chunks with `choices[0].delta.content`, and the role-only first
        chunk carries no text.

        **用量**：`stream_options={"include_usage": True}` 让 OpenAI 兼容的
        provider 在流末尾多发一个只带 `usage` 的块。端口契约只产出文本
        （`AIRepositoryPort.stream_analyze`），所以用量记在
        `self.last_stream_usage` 上，由用例读出来 —— 一个 `(input, output)`
        元组，没有就是 `None`（provider 不报）。

        **不认这个参数的 provider 不能让整条流挂掉**：有些自建网关 / 老版本
        会把它当未知参数拒掉（400）。只在**请求形状**被拒时去掉它重发一次
        —— 超时、鉴权、限流都不重试（那会重复计费）。
        """
        litellm = import_litellm()

        messages = self._build_messages(req)
        kwargs = self._build_call_kwargs(cfg, messages)
        kwargs["stream"] = True
        # After the extra dict, so a stored passthrough cannot widen the
        # guard. On the streaming path the timeout is the READ timeout: the
        # model has to produce something within it. Without it a provider
        # that never answers holds the request — and the operator's money —
        # open indefinitely; the browser giving up does not cancel the
        # provider's work.
        kwargs["timeout"] = _call_timeout()
        # 同样在 extra 之后：存进来的透传项不能把「要 usage」改成不要。
        kwargs["stream_options"] = {"include_usage": True}
        self.last_stream_usage = None
        self.last_stream_finish_reason = ""
        self._last_reasoning_progress = 0.0
        stream = None
        try:
            stream = await _acompletion_dropping_rejected(
                litellm, kwargs, provider=cfg.provider, model=cfg.model,
            )
            async for chunk in stream:
                usage = _chunk_usage(chunk)
                if usage is not None:
                    self.last_stream_usage = usage
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    # `include_usage` 的最后一块就是「没有 choices、只有
                    # usage」—— 它不是答案的一部分。
                    continue
                reason = getattr(choices[0], "finish_reason", None)
                if reason:
                    self.last_stream_finish_reason = str(reason)
                delta = getattr(choices[0], "delta", None)
                text = getattr(delta, "content", None) if delta is not None else None
                if text:
                    yield text
                    continue
                # 推理型模型先吐 `reasoning_content`（思考过程，不是答案）。
                # 这些分片会让上游的**读**超时不断重置 —— 所以「连接活着、
                # 模型在想、一个答案字都还没有」是一种正常的长时间静默，前端的
                # 产出看门狗必须能把它和「真卡住」区分开。用空字符串当进展
                # 信号（见 `AIRepositoryPort.stream_analyze` 与
                # `endpoints.consumeAnalyzeStream`）：它不是答案文本，前端不会
                # 渲染它，但它是一帧，会重置产出计时。
                # 按秒节流：推理分片可能成百上千，没必要每个都发一帧。
                if delta is not None and getattr(delta, "reasoning_content", None):
                    now = time.monotonic()
                    if now - self._last_reasoning_progress >= _REASONING_PROGRESS_INTERVAL_S:
                        self._last_reasoning_progress = now
                        yield ""
        except asyncio.CancelledError:
            # Client disconnected (or the task was cancelled): stop the upstream
            # provider request in `finally` without logging it as a model error.
            raise
        except Exception as e:
            log.error(
                "ai.stream.failed", error=_safe_error_text(e, cfg),
                error_type=type(e).__name__, provider=cfg.provider, model=cfg.model,
            )
            if _is_timeout_error(e, litellm):
                raise LLMTimeoutError(
                    f"模型响应超时（{_call_timeout()}s）"
                ) from e
            classified = _classify_provider_error(e, cfg.extra.keys())
            if classified is not None:
                raise classified from e
            raise
        finally:
            if stream is not None:
                aclose = getattr(stream, "aclose", None)
                try:
                    if aclose is not None:
                        await aclose()
                    else:
                        close = getattr(stream, "close", None)
                        if close is not None:
                            close()
                except Exception:  # noqa: BLE001 — cleanup must not mask the real error
                    pass

    @staticmethod
    def _history_messages(req: AIAnalysisRequest) -> list[dict]:
        """Earlier turns as conversation messages before the current prompt."""
        messages: list[dict] = []
        for question, answer in req.history:
            messages.append({
                "role": "user",
                "content": "Earlier question (conversation context only, not evidence):\n"
                           + question,
            })
            messages.append({"role": "assistant", "content": answer})
        return messages

    @staticmethod
    def _build_messages(req: AIAnalysisRequest) -> list[dict]:
        history = LiteLLMAIRepository._history_messages(req)
        # 取证的那段**附在后面**，独立成段 —— 它与浏览器那份行不在同一个
        # 坐标系里，混排会让引用角标指向错的行。
        #
        # 三条路径（纯日志 / 日志+context / 纯 context）都要附上它：取证
        # 与「有没有 context」是两件事。
        #
        # `getattr` 而不是直接取属性：调用方可能传一个**旧的**请求对象
        # （测试里的替身、还没升级的调用点）—— 缺这个字段就当没取证，
        # 而不是让整条分析抛 AttributeError。
        retrieval_prompt = getattr(req, "retrieval_prompt", "") or ""
        retrieval = f"\n\n{retrieval_prompt}" if retrieval_prompt else ""
        # 整轮被历史预算丢掉的披露。
        #
        # 读者在界面上展开的是**全部**轮次（UI 不按预算裁），模型收到的
        # 只有装得下的那些。不说，模型会把「我只看到 2 轮」当成「对话就
        # 这两轮」—— 读者问「第 3 轮那个建议」时它答「我没看到」，读者
        # 以为它撒谎。与 `HISTORY_TRUNCATION_MARK`（单条被截）是同一条纪律。
        dropped_turns = getattr(req, "history_dropped_turns", 0) or 0
        history_note = (
            f"# Note: {dropped_turns} earlier conversation turn(s) were omitted "
            f"by Culprit's history budget (the reader can still see them). "
            f"They are NOT included here — say so rather than assuming the "
            f"conversation started at the first turn shown.\n\n"
            if dropped_turns > 0
            else ""
        )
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
                    evidence_window=req.evidence_window,
                    denoised_count=req.denoised_count,
                    server_omitted_lines=req.server_omitted_lines,
                    budget_dropped_lines=req.budget_dropped_lines,
                )
                # 用显式参数而非 `.split('\n\n', 1)`：问题里含空行时按字符串切
                # 会把问题后半段切进证据块，还会产生两个 `# Scope:`。
                body += "\n\n## Supplemental evidence\n" + build_context_prompt(
                    "", req.context, req.context_is_user_supplied, req.scope,
                    include_question=False,
                )
                return [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    *history,
                    {"role": "user", "content": history_note + body + retrieval},
                ]
            return [
                {"role": "system", "content": ASK_SYSTEM_PROMPT},
                *history,
                {"role": "user", "content": history_note + build_context_prompt(
                    req.question, req.context, req.context_is_user_supplied, req.scope,
                ) + retrieval},
            ]
        body = build_user_prompt(
            req.question, req.pod_ref, req.log_lines, req.scope,
            evidence_window=req.evidence_window,
            denoised_count=req.denoised_count,
            server_omitted_lines=req.server_omitted_lines,
            budget_dropped_lines=req.budget_dropped_lines,
        )
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            *history,
            {"role": "user", "content": history_note + body + retrieval},
        ]

    @staticmethod
    def _qualified_model(provider: str, model: str) -> str:
        """Ensure exactly one configured-provider prefix.

        Without a prefix (or with a slash inside an unprefixed model name),
        LiteLLM routes by the first path segment — `provider=openai` +
        `model=deepseek/deepseek-chat` would send the OpenAI key and logs to
        DeepSeek's public endpoint. A model already carrying the configured
        prefix is left alone so `anthropic/claude-*` does not double-prefix.
        """
        prefix = f"{provider}/"
        if model.startswith(prefix):
            return model
        return f"{prefix}{model}"

    @staticmethod
    def _build_call_kwargs(cfg: AIProviderConfig, messages: list[dict]) -> dict:
        # Custom OpenAI-compatible gateways (provider='openai' + api_base) and
        # plain OpenAI providers both pin the openai protocol; every provider
        # is qualified once so a slash in the model name cannot pick another
        # vendor route behind the disclosed endpoint's back.
        model = LiteLLMAIRepository._qualified_model(cfg.provider, cfg.model)
        kwargs: dict = {
            "model": model,
            "messages": messages,
            "temperature": cfg.temperature,
            "max_tokens": cfg.max_tokens,
            # **一次读者请求 = 一次模型调用。**
            #
            # 不传的话，LiteLLM 的 OpenAI 路径会用 `max_retries=2`
            # （`litellm/llms/openai/openai.py:711`），而 OpenAI SDK 的重试
            # 条件是 408 / 409 / 429 / **5xx**（`openai/_base_client.py:841-864`）
            # —— 5xx 意味着**模型可能已经跑完并计了费**。于是读者问一次，
            # 实际可能被调用三次。
            #
            # 那是关于钱的事实：一次提问的费用不是一次模型调用，而可能是三次。
            # 而重试本来也救不了这个产品 —— 读者要的是「模型超时了」这句话，
            # 他自己会按重试；服务器替他重试，只是让同一次等待长三倍。
            #
            # 与之相对，本文件里**显式**的那次重发（`stream_options` 被 400
            # 拒掉后去掉该参数再发）是安全的：未知参数的拒绝发生在请求参数
            # 校验阶段，压根没跑到模型那里，不重复计费。
            "max_retries": 0,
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
