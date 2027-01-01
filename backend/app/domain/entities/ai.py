from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlparse

from app.domain.value_objects.target_address import (
    TargetPolicy,
    UnsafeTargetError,
    check_literal,
)
from app.domain.services.model_window import (
    MAX_CONTEXT_WINDOW,
    MIN_CONTEXT_WINDOW,
    valid_window,
)

ResourceType = Literal["pod", "node", "namespace"]

# The one place plain HTTP is legitimate: a model server on this machine.
# Everything else has to be https://, because api_base decides where the
# provider's API key — and the cluster's log content — is posted.
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# Ceiling for a single completion. Long enough for a log analysis, short
# enough that a typo cannot ask for a 1M-token bill.
MAX_TOKENS_CEILING = 8192

# LiteLLM 路由前缀名（openai / anthropic / ollama / openrouter / groq …），
# 只允许字母、数字、下划线、连字符且以字母开头：拼进 `f"{provider}/{model}"` 时
# 不能带斜杠、冒号或空格改写目的地。
import re as _re

_PROVIDER_NAME_RE = _re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{0,39}$")


@dataclass(frozen=True, slots=True)
class Favorite:
    id: int | None
    resource_type: ResourceType
    name: str
    namespace: str
    cluster: str
    note: str
    #: The username that owns this favorite. Without it every user's
    #: favorites are everybody's — and anybody's can be deleted by id.
    owner: str = ""
    created_at: datetime | None = None

    def validate(self) -> None:
        if self.resource_type not in ("pod", "node", "namespace"):
            raise ValueError(f"invalid resource_type: {self.resource_type}")
        if not self.name:
            raise ValueError("name required")
        if self.resource_type == "pod" and not self.namespace:
            raise ValueError(f"namespace required for {self.resource_type}")


@dataclass(frozen=True, slots=True)
class AIProviderConfig:
    """Provider-agnostic LLM config; serialized into LiteLLM at runtime."""

    id: int | None
    name: str  # display name
    provider: str  # "openai" | "anthropic" | "azure" | "ollama" | "gemini" | ...
    model: str  # "gpt-4o-mini" | "claude-3-5-sonnet" | ...
    api_key: str  # stored as plaintext for now; rotate to secret store later
    api_base: str | None = None
    #: 推理型模型（o1/o3/gpt-5 系）拒绝 `temperature != 1`，而默认值 0.2 正好
    #: 落在那个区间里。这类拒绝由 `litellm_provider._acompletion_dropping_rejected`
    #: 在收到 `UnsupportedParamsError` 时**去掉该参数重发一次**处理，不在这里存
    #: 一个「不发」的状态 —— 那种状态要改 schema，而重发不需要。
    #:
    #: `max_tokens` 同理：LiteLLM 1.105.1 已经把它映射成 `max_completion_tokens`
    #: （`llms/openai/chat/o_series_transformation.py:99`），老网关拒它时走的
    #: 也是同一条重发路径。
    temperature: float = 0.2
    max_tokens: int = 1024
    #: 这个模型的上下文窗口（token）。**0 = 不填，交给自动探测**（见
    #: `domain/services/model_window.py`）。填了就永远以填的为准 ——
    #: 探测只是没填时的一个方便，不是权威。
    context_window: int = 0
    is_default: bool = False
    enabled: bool = True
    #: 透传给 LiteLLM 的 provider 参数。
    #:
    #: 值不限于字符串：`top_p` / `seed` / `num_ctx`（Ollama）/ `thinking`
    #: （Anthropic 扩展思考）/ `stop`（数组）都不是字符串。只能传字符串的话
    #: 这些参数要么被类型报错拒掉、要么被静默忽略 —— 读者以为配上了，实际
    #: 没生效。**目的地相关的键仍然禁**（见 `_RESERVED_EXTRA_KEYS`）。
    extra: dict[str, Any] = field(default_factory=dict)

    def validate(
        self, *,
        allow_insecure_api_base: bool = False,
        allow_keyless: bool = False,
    ) -> None:
        if not self.name:
            raise ValueError("name required")
        if not self.provider:
            raise ValueError("provider required")
        if not _PROVIDER_NAME_RE.match(self.provider):
            raise ValueError(
                "provider must be a LiteLLM provider name (letters, digits, '_' or '-', "
                "e.g. openai, anthropic, ollama, openrouter)"
            )
        if not self.model:
            raise ValueError("model required")
        if not _keyless_ok(self.provider, allow_keyless, self.api_base) and not self.api_key:
            raise ValueError(
                "api_key required for this provider "
                "(an unauthenticated gateway needs both the keyless opt-in "
                "and its own Base URL; a provider without a key concept "
                "needs neither)"
            )
        # 区间照旧校验。参数被模型拒掉（推理型模型拒 temperature ≠ 1）由
        # litellm_provider 的重发路径处理，不在这里存「不发」的状态。
        if not 0 <= self.temperature <= 2:
            raise ValueError("temperature must be in [0,2]")
        if self.max_tokens <= 0:
            raise ValueError("max_tokens must be positive")
        if self.max_tokens > MAX_TOKENS_CEILING:
            raise ValueError(f"max_tokens must be at most {MAX_TOKENS_CEILING}")
        if self.context_window != 0 and not valid_window(self.context_window):
            raise ValueError(
                "context_window must be 0 (auto) or between "
                f"{MIN_CONTEXT_WINDOW} and {MAX_CONTEXT_WINDOW}"
            )
        if self.api_base:
            _validate_api_base(self.api_base, allow_insecure=allow_insecure_api_base)
        if self.extra:
            _validate_extra(self.extra)


@dataclass(frozen=True, slots=True)
class AIAnalysisRequest:
    provider_id: int
    pod_ref: "ResourceRef"
    log_lines: list[str]
    question: str = "请分析这些日志的根因、异常点和建议"
    # 范围声明（level>=error · container=app · trace=…）：告诉模型这些行是
    # 怎么筛出来的，它的根因判断不能建立在「日志只有这些」的错前提上。
    scope: str = ""
    # Set for a non-log evidence block rather than a log excerpt: raw pod
    # events, or a node's facts list. The provider picks a different prompt
    # for it: the pod prompt asks for a root cause, the evidence prompt asks
    # a question about the evidence.
    context: str = ""
    # True when `context` is text the CALLER brought (raw event text, pasted
    # claims) rather than state the backend read from the cluster. The two
    # have different standing in the prompt: backend-read state is verified,
    # a caller's text is data to analyse. Without the flag the model treats
    # a reader's sentence as a fact about the cluster.
    context_is_user_supplied: bool = False
    evidence_window: str = ""
    # Adjacent duplicate lines folded by server-side denoise (0 = none); the
    # prompt says so instead of contradicting its own line counts.
    denoised_count: int = 0
    # 服务端**自己**截掉的行数（超 500 行上限时从前面丢掉的）。
    #
    # 与 scope 里的 `window=last:N/M` 是两件事：后者是**调用方**的声明（自由
    # 文本，可以伪造），这个数是服务端数的。prompt 只对后者做断言 —— 此前它
    # 按客户端 token 断言「M-N 行被省略了」，读者写 `window=last:1/999` 而只发
    # 3 行，服务端就替他说「998 行被省略了」。
    server_omitted_lines: int = 0
    #: 服务端**自己**因 token 预算裁掉的行数（各不相同，不是重复行）。
    budget_dropped_lines: int = 0
    # Earlier turns ((question, answer), oldest first), already redacted and
    # bounded by the use case. Sent as messages before the current prompt.
    history: tuple[tuple[str, str], ...] = ()
    #: 因 `HISTORY_MAX_TOTAL_CHARS` 被整轮丢掉的旧轮数（服务端自己数的）。
    #:
    #: 读者在界面上展开历史看到的是全部轮次（UI 不按预算裁），而模型收到的
    #: 是砍过的。不说，模型会把「我只看到 2 轮」当成「对话就这 2 轮」——
    #: 读者问「第 3 轮说的那个建议」时它答「我没看到」，读者以为它撒谎。
    history_dropped_turns: int = 0
    # 服务端取证取到的那段证据（**独立的一段**，不与 `log_lines` 混排 ——
    # 两者的行号不在同一个坐标系里，混排会让引用角标指向错的行）。
    #
    # 空 = 没取证，prompt 与以前逐字不变。
    retrieval_prompt: str = ""


@dataclass(frozen=True, slots=True)
class AIAnalysisResult:
    answer: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    raw: dict = field(default_factory=dict)
    #: The provider's finish reason ("stop" | "length" | …). Empty when the
    #: provider did not report one. `length` means the answer was cut off at
    #: `max_tokens` — the caller must say so instead of presenting a truncated
    #: root cause as a complete conclusion.
    finish_reason: str = ""


# Avoid circular import at module load
from app.domain.value_objects.primitives import ResourceRef  # noqa: E402


def _validate_api_base(api_base: str, *, allow_insecure: bool = False) -> None:
    """Reject an api_base that would ship the API key over plain HTTP.

    The api_base is the address the provider's key and the cluster's log
    content are posted to. Plain HTTP to a remote host hands both to
    whoever is on the wire, so only a loopback address may skip TLS —
    that is how a local Ollama is reached.

    `allow_insecure` is an operator's explicit opt-in for a model that has
    no TLS listener at all (a vLLM on a lab IP). It is deliberately not the
    default: the key and the log content then travel in cleartext.

    **And the address itself is gated.** An api_base that points at a cloud
    metadata endpoint is the same attack as one that points at a public
    host: the server posts the API key and the cluster's log excerpts to
    whatever address it is given. The shared address gate
    (`app.domain.value_objects.target_address`) refuses metadata and
    link-local targets unconditionally.

    **Private address ranges stay allowed here on purpose.** The model
    server is normally on the operator's own network — that is the whole
    point of a self-hosted console. Unlike the credential plugin's API
    server address (which arrives on an unauthenticated login form), this
    one is set by someone who already holds `ai.manage`.
    """
    parsed = urlparse(api_base)
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError("api_base must be an absolute https:// URL")
    if parsed.scheme == "https":
        pass
    elif parsed.scheme == "http" and host in _LOOPBACK_HOSTS:
        pass
    elif parsed.scheme == "http" and allow_insecure:
        pass
    else:
        raise ValueError(
            "api_base must use https:// (http:// is allowed only for "
            "127.0.0.1, localhost or ::1)"
        )
    # The address gate: metadata and link-local are never a model server.
    try:
        check_literal(api_base, policy=TargetPolicy(allow_private=True, label="api_base"))
    except UnsafeTargetError as e:
        raise ValueError(str(e)) from None


# `extra` is merged into the call kwargs LAST, so a key here can override
# the validated fields above — `api_base` most of all: that is the address
# the API key and the cluster's log content go to. These keys are the
# provider's own settings, not passthrough.
_RESERVED_EXTRA_KEYS = (
    "api_base",
    "base_url",
    "api_key",
    "max_tokens",
    "temperature",
    "messages",
    "stream",
    # `model` 同样是目的地的一部分。LiteLLM 用 model 的 provider 前缀
    # 决定往哪儿发（"openai/gpt-4o" → 厂商的公开 API），所以一个
    # extra={"model": "openai/gpt-4o"} 就能绕过已校验的 api_base，
    # 把本该发到内网模型的内容发到厂商那边去 —— 而界面上那个地址
    # 仍然显示着内网地址。model 是 provider 自己的设置，不是透传项。
    "model",
    # `custom_llm_provider` 同样决定目的地，而且比 `model` 更彻底。
    #
    # LiteLLM 用它选**哪个后端**（"openai" / "bedrock" / "vertex_ai" …），
    # 而不同后端自己算端点：bedrock 的 URL 是
    # `https://bedrock.<region>.amazonaws.com`，**根本不看 api_base**。
    #
    # 所以 extra={"custom_llm_provider": "bedrock"} 能把本该发到内网模型
    # 的内容（连同 API key 和日志原文）发到 AWS 去 —— 而界面上那个地址
    # 仍然显示着内网地址。它和 `model` 是同一类东西：目的地的一部分。
    "custom_llm_provider",
    # `mock_response` 让 litellm 直接返回一个假答案，不发请求。
    # 它不是「provider 的设置」，是一条**测试用的旁路**：把它放进 extra，
    # 面板上就会显示一个模型编出来的答案，而读者以为是模型说的。
    "mock_response",
    # `model_list` 是 litellm 的 router 配置——一整串端点的列表，等于
    # 另一个 api_base。
    "model_list",
    # The timeout is the guard that stops the server calling (and paying for)
    # a model long after the browser gave up. A passthrough may not set it
    # or widen it.
    "timeout",
)


def _validate_extra(extra: dict[str, Any]) -> None:
    """Reject passthrough keys that would bypass a validated field.

    The **value** may be any JSON shape (`top_p` is a float, `stop` a list,
    `thinking` a dict) — what may not change is the **destination**: the
    reserved keys above are where the API key and the cluster's log content
    go, and `extra` is merged into the call kwargs.
    """
    for key, value in extra.items():
        if key in _RESERVED_EXTRA_KEYS:
            raise ValueError(f"extra must not contain '{key}'")
        # `extra` lands in `kwargs.update()` — a callable there would be
        # arbitrary code inside a provider call, and a JSON round-trip through
        # the database would not preserve it anyway (it would read back as a
        # string and silently stop being that object).
        if callable(value):
            raise ValueError(f"extra['{key}'] must be a JSON value, not a callable")


#: provider 名 → 它**本来就不需要** API Key。
#:
#: - `ollama`：本地模型服务通常没有认证（这是既有行为，见
#:   `test_a_moved_local_ollama_endpoint_needs_no_key`）。
#: - `bedrock` / `vertex_ai` / `sagemaker`：走 SDK 自己的凭证链（AWS 凭证、
#:   ADC、IAM）—— 它们没有「API Key」这种东西可填，逼读者填一把假的，他
#:   报错时查的是 key，而不是凭证链。
_KEYLESS_PROVIDERS = frozenset({"ollama", "bedrock", "vertex_ai", "sagemaker"})


def _keyless_ok(provider: str, allow_keyless: bool, api_base: str | None) -> bool:
    """Whether this provider may be saved without an API key.

    Two independent reasons, and they are not the same decision:

    - The provider **has no key concept** (ollama / Bedrock / Vertex /
      SageMaker). An empty key is the only correct configuration for them, so
      this needs no opt-in — asking for a key there is asking for something
      that does not exist.
    - The deployment runs **without authentication** (an internal vLLM /
      LiteLLM proxy / one-api with auth off). That is a property of *this*
      deployment, not of the provider, so it stays an explicit operator
      opt-in.

    The opt-in also requires an `api_base`, because an unauthenticated service
    is by definition **the operator's own endpoint**. Without that condition
    the flag would also let a vendor provider be saved with a blank key — a
    configuration that can only ever 401, while the interface shows it as
    configured. That is worse than refusing to save it.
    """
    if provider in _KEYLESS_PROVIDERS:
        return True
    return allow_keyless and bool(api_base)
