"""AI use cases: provider CRUD + log analysis.

Business rules (single source of truth):
- A provider can be `enabled` only if no other provider is currently `enabled`.
  At most one active provider at any time.
- `is_default` is independent of `enabled` (so the UI can show a "default" hint
  even before the user activates it). At most one default.
- analyze_logs() rejects disabled or unknown providers; uses the provider row as
  configured (no fallback).
"""
from __future__ import annotations
from dataclasses import replace
from typing import AsyncIterator, Callable

from app.application.dto import AIAnalyzeOut
from app.application.ports.outbound import AIRepositoryPort
from app.domain.entities.ai import AIAnalysisRequest, AIProviderConfig
from app.domain.services.log_redact import (
    PreparedEvidence,
    prepare_evidence,
    redact_text,
)
from app.domain.value_objects.primitives import ResourceRef


HISTORY_MAX_TURNS = 6
HISTORY_MAX_QUESTION_CHARS = 2000
HISTORY_MAX_ANSWER_CHARS = 4000
HISTORY_MAX_TOTAL_CHARS = 12000

#: 一条旧答案被 `HISTORY_MAX_ANSWER_CHARS` 截断时贴的可见标记。
#:
#: 模型看不见的是「这条历史是半截的」这件事 —— 它只会把送达的那段当成
#: 上一轮的完整结论。读者在界面上展开历史看到的是完整答案（UI 不截断），
#: 而模型收到的是砍过的，两边不一致却不披露，于是追问「继续刚才的建议」
#: 时模型从半句话接着编。标记让模型知道该去哪里续，也让截断成为可核对
#: 的事实而不是静默丢失。
HISTORY_TRUNCATION_MARK = " …[earlier answer truncated]"


class SingleActiveProviderError(ValueError):
    """Raised when an operation would result in >1 enabled providers."""


def _is_placeholder_key(key: str) -> bool:
    """Whether the key means "the caller did not type one".

    The API only ever hands out a masked key, so an edit round-trip carries
    `sk-a***b3cd` — a truthy string that is not a key. A real key never
    contains the mask.
    """
    return not key or "***" in key


def _any_line_truncated(lines: list[str]) -> bool:
    """有行被 token 预算单行截断吗（` …[truncated]`）？"""
    from app.domain.services.log_budget import TRUNCATION_MARK

    return any(line.endswith(TRUNCATION_MARK) for line in lines)


class AIUseCases:
    def __init__(
        self,
        repo: AIRepositoryPort,
        *,
        allow_insecure_api_base: bool = False,
        allow_keyless: bool = False,
        address_checker: Callable[[str], None] | None = None,
        evidence_budget_tokens: int = 8_000,
        detect_window: Callable[[str, str], int | None] | None = None,
    ):
        self._repo = repo
        # An operator's explicit opt-in for a model with no TLS listener. The
        # policy lives in the composition root, not here: the use case only
        # carries it to the entity, which owns the rule.
        self._allow_insecure_api_base = allow_insecure_api_base
        # Same shape, different rule: an operator's opt-in for a model service
        # that runs **without authentication** (an internal vLLM / LiteLLM
        # proxy / one-api with auth off). Providers that have no key concept at
        # all (ollama / bedrock / vertex_ai / sagemaker) do not need it — the
        # entity decides which is which.
        self._allow_keyless = allow_keyless
        # The DNS half of the address gate. The entity already refuses
        # metadata and link-local targets from the address alone; this one
        # catches a NAME that points at one ("internal.example" resolving to
        # 169.254.169.254). It is injected so the application layer does not
        # reach into the network — the composition root passes the
        # implementation that does the resolving.
        self._address_checker = address_checker
        self._evidence_budget_tokens = max(200, int(evidence_budget_tokens))
        # 模型窗口的自动探测（`provider, model -> tokens | None`）。注入，
        # 因为应用层不许 import 基础设施（litellm 的表在那儿）。没有注入
        # 就按兜底窗口算 —— 不是「猜一个 128k」，是「不知道就是 8k」。
        self._detect_window = detect_window
        #: `(input_tokens, output_tokens)` of the last finished stream, or
        #: None when the provider reported no usage. The streaming port
        #: yields text only, so the route reads the usage from here once the
        #: stream ends and puts it in the `usage` SSE frame. Reset at the
        #: start of every `analyze_stream` — a stale value from a previous
        #: request must never be reported as this one's usage.
        self.last_stream_usage: tuple[int | None, int | None] | None = None
        #: Whether the last finished stream hit the output limit
        #: (`finish_reason == "length"`). Reset at the start of every
        #: `analyze_stream` for the same reason as the usage tuple.
        self.last_stream_truncated: bool = False

    def _check_address(self, api_base: str | None) -> None:
        """Run the address gate on an api_base, when one is set."""
        if not api_base or self._address_checker is None:
            return
        self._address_checker(api_base)

    async def list_providers(self) -> list[AIProviderConfig]:
        """Return ALL providers (including disabled) so the UI can manage them."""
        return await self._repo.list_providers()

    async def list_enabled_providers(self) -> list[AIProviderConfig]:
        """Return only currently-active providers (used for log analysis)."""
        return [p for p in await self._repo.list_providers() if p.enabled]

    async def upsert_provider(self, cfg: AIProviderConfig) -> AIProviderConfig:
        if cfg.id is not None:
            # The API only ever hands out a MASKED key, so an edit round-trip
            # can never carry the plaintext one. An empty key in the payload
            # means "keep the stored key", not "erase it" — and the merge has
            # to happen before validate(), which would otherwise reject the
            # edit outright ("api_key required").
            stored = await self._repo.get_provider(cfg.id)
            if stored is None:
                # Verify the target exists BEFORE disabling the currently
                # active provider: otherwise a PUT against a stale/deleted id
                # answers 404 after silently switching every model off.
                raise LookupError(f"ai provider {cfg.id} not found")
            # "Keep the stored key" is an EMPTY key or the MASKED one the
            # API handed out (sk-a***b3cd) — a client that round-trips the
            # masked value would otherwise overwrite the secret with the
            # mask. The provider type has to match too: an OpenAI key
            # re-attached to another provider would be sent to it.
            #
            # And so does the DESTINATION: the stored key belongs to the
            # stored api_base. Re-attaching it to another endpoint would
            # ship the operator's key to whoever chose that endpoint, and
            # anyone who can edit a provider can choose one.
            if stored is not None and _is_placeholder_key(cfg.api_key):
                if (cfg.api_base or "") != (stored.api_base or ""):
                    if cfg.provider == "ollama":
                        # Ollama 不需要 key，所以这把 key **不会发给新端点** ——
                        # 但它也不该被抹掉。
                        #
                        # 之前的写法在这里就把 cfg.api_key 留成空串，于是保存时
                        # 库里的那把 key 被空串覆盖掉了：读者把一个远端 provider
                        # 改成 ollama（或者反过来），那把 API key 就没了 —— 而
                        # 他要改回来还得重新去厂商那儿拿一把。
                        #
                        # 留着它不产生任何暴露：新端点是 ollama，调用时不会带上
                        # api_key（见 litellm_provider._build_call_kwargs）。
                        cfg = replace(cfg, api_key=stored.api_key)
                    elif stored.api_key:
                        # 这条守卫存在的理由是：**存量的 key 属于存量的
                        # api_base**。把它接到另一个端点上，等于把运维的 key
                        # 送到「谁改了这个 provider 谁就选了」的地方去。
                        raise ValueError(
                            "api_base 已变更：请重新输入该端点的 API Key"
                        )
                    else:
                        # 库里**没有** key 时，没有东西可以误送 —— 这个守卫就管不着
                        # 这种情况了。能不能不填 key 保存，是 `validate()` 的事（免
                        # key 的 provider、或运维显式打开的免鉴权网关）。没有这一
                        # 支，一个免鉴权网关建好之后就连改端点都做不到。
                        #
                        # 但占位符必须在这里清掉：「保留库里的 key」而库里没有 key，
                        # 结果就是把**掩码本身**（`sk-a***b3cd`）当成一把真 key 存
                        # 进去 —— 调用时它会带着那串星号去请求。
                        cfg = replace(cfg, api_key="")
                elif stored.provider == cfg.provider:
                    cfg = replace(cfg, api_key=stored.api_key)
        cfg.validate(
            allow_insecure_api_base=self._allow_insecure_api_base,
            allow_keyless=self._allow_keyless,
        )
        # The DNS half of the address gate: a name that resolves to a
        # metadata endpoint is the same attack as writing the address out.
        self._check_address(cfg.api_base)
        # **启用是单选，配置不是。**
        #
        # 读者可以配好十个模型（远端一套、本地一套、便宜的一套贵的一套），
        # 需要时切一个。所以「保存一个启用的模型」不应该被拒 —— 它应该
        # **接管**：启用它、停用其它。
        #
        # 以前这里是 409「已有启用的 AI 模型，请先禁用后再切换」。那个约束
        # 逼读者在添加第二个模型前先想「要不要先停掉旧的」—— 而配置新模型
        # 的人显然是想用它。409 于是把一件平常事变成一道坎：读者看到的是
        # 「系统限制」，不知道自己其实可以先停再启。
        #
        # 编辑一个**本来就在用**的模型（改名字 / 参数）时，停用其它是无害的
        # —— 单选保证它们本来就都是禁用的。
        if cfg.enabled:
            for p in await self._repo.list_providers():
                if p.enabled and p.id != cfg.id:
                    await self._repo.disable_provider(p.id)
        if cfg.id is None:
            return await self._repo.add_provider(cfg)
        return await self._repo.update_provider(cfg)

    async def delete_provider(self, provider_id: int) -> bool:
        return await self._repo.remove_provider(provider_id)

    async def set_default(self, provider_id: int) -> AIProviderConfig:
        return await self._repo.set_default(provider_id)

    async def enable_provider(self, provider_id: int) -> AIProviderConfig:
        """启用它，并停用其它。

        **启用是单选，配置不是。** 读者可以配好多个模型，需要时切一个 ——
        这个动作就是「切换到它」。
        """
        return await self._repo.enable_provider(provider_id)

    async def disable_provider(self, provider_id: int) -> AIProviderConfig:
        """停用它。

        **停用最后一个启用的模型是允许的** —— 那样 AI 面板会说「还没配
        模型」，而那比「配了一个连不上的模型」诚实。
        """
        return await self._repo.disable_provider(provider_id)

    async def analyze_logs(
        self, provider_id: int, ref: ResourceRef,
        log_lines: list[str], question: str, scope: str = "",
        context: str = "", context_is_user_supplied: bool = False,
        evidence_window: str = "",
        history: list[tuple[str, str]] | None = None,
        retrieval_prompt: str = "",
        explicit_selection: bool = False,
    ) -> AIAnalyzeOut:
        cfg = await self._repo.get_provider(provider_id)
        if cfg is None:
            raise ValueError(f"ai provider {provider_id} not found")
        if not cfg.enabled:
            raise ValueError(f"ai provider {cfg.name} is disabled")

        # The UI lets the reader choose how much to send (100 / 200 / 500
        # lines). This bound used to be 200 while the panel advertised 500 —
        # picking 500 silently sent 200, contradicting the product promise
        # that the reader decides what leaves their machine. Keep the largest
        # preset; the DTO's 2000-line ceiling still guards the transport.
        bounded = self._bounded(log_lines, explicit_selection)
        scope = self._with_window_scope(
            log_lines, scope, explicit_selection=explicit_selection,
        )
        # 这两个数是**服务端自己数的**，与 scope 里客户端声明的窗口无关 ——
        # prompt 只对它们做断言。
        server_omitted = len(log_lines) - len(bounded)
        kept, budget_dropped = self.fit_budget(bounded, explicit_selection, cfg=cfg)
        scope = self.with_budget_scope(
            scope, len(kept), len(bounded), keep_head=explicit_selection,
        )
        evidence = self.prepare_evidence(kept, context)
        history_turns, history_dropped = self._prepare_history(history)
        req = AIAnalysisRequest(
            provider_id=provider_id, pod_ref=ref, log_lines=evidence.log_lines,
            question=question, scope=scope,
            context=evidence.context,
            context_is_user_supplied=context_is_user_supplied,
            evidence_window=evidence_window,
            denoised_count=evidence.denoised_count,
            server_omitted_lines=server_omitted,
            budget_dropped_lines=budget_dropped,
            history=history_turns,
            history_dropped_turns=history_dropped,
            retrieval_prompt=retrieval_prompt,
        )
        result = await self._repo.analyze(cfg, req)
        return AIAnalyzeOut(
            answer=result.answer,
            model=result.model,
            latency_ms=result.latency_ms or 0,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            redacted_count=evidence.redacted_count,
            denoised_count=evidence.denoised_count,
            budget_dropped=budget_dropped,
            line_truncated=_any_line_truncated(evidence.log_lines),
            truncated=result.finish_reason == "length",
        )

    async def test_provider(self, provider_id: int) -> AIAnalyzeOut:
        """Send one tiny probe through a saved provider, enabled or not.

        A wrong key / model name / base URL should be discovered at configuration
        time — not in the middle of an incident. Disabled providers stay testable
        so a reader can verify a model before switching the active one to it.
        """
        cfg = await self._repo.get_provider(provider_id)
        if cfg is None:
            raise LookupError(f"ai provider {provider_id} not found")
        evidence = self.prepare_evidence(["INFO connection probe"], "")
        req = AIAnalysisRequest(
            provider_id=provider_id,
            pod_ref=ResourceRef(
                cluster="", namespace="default", kind="Pod", name="connection-probe",
            ),
            log_lines=evidence.log_lines,
            question="Connectivity check: reply with OK.",
            scope="probe",
        )
        result = await self._repo.analyze(cfg, req)
        return AIAnalyzeOut(
            answer=(result.answer or "").strip()[:200],
            model=result.model,
            latency_ms=result.latency_ms or 0,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            redacted_count=evidence.redacted_count,
            denoised_count=evidence.denoised_count,
        )

    @staticmethod
    def _bounded(log_lines: list[str], explicit_selection: bool = False) -> list[str]:
        """行数闸：默认保**最近** 500 行。

        `explicit_selection=True` 时**不裁** —— 读者逐行选中的行，根因在前面：
        框选 800 行是为了让模型看从首次报错开始的那一段，保尾会把它丢掉、只留
        一串连锁症状的尾巴。DTO 的 2000 行上限仍然守着传输，token 预算也照旧
        （而预算裁剪会如实报出裁了多少行）。
        """
        if explicit_selection:
            return list(log_lines)
        return log_lines[-500:]

    def _budget_for_cfg(self, cfg: AIProviderConfig) -> int:
        """这个 provider 的证据 token 预算。

        = min(全局默认预算, 这个模型窗口能装的量)。窗口来源见
        `domain/services/model_window.py`：填的优先，其次探测，最后兜底 8k。
        窗口小（8k）时它把预算压低 —— 此前写死的 32k 字符对一个 8k 模型是
        直接撑爆（provider 回 `context_length` 400）。窗口大（128k）时不再
        往上涨：默认预算仍然是上限，一次请求的体量不该随模型无限膨胀。

        **单位是 token**：字符数在中文日志上会低估 token 数，换算由
        `log_budget.estimate_tokens` 按内容做。
        """
        from app.domain.services.model_window import (
            budget_tokens_for,
            resolve_window,
        )

        detected = (
            self._detect_window(cfg.provider, cfg.model)
            if self._detect_window is not None
            else None
        )
        window, _source = resolve_window(cfg.context_window, detected)
        return min(self._evidence_budget_tokens, budget_tokens_for(window, cfg.max_tokens))

    async def budget_for(self, provider_id: int) -> int:
        """按 provider id 取**token** 预算（路由要算坐标 / 取证额度时用）。

        provider 取不到时按默认预算 —— 真正的「provider 不存在 / 已停用」由
        用例层报 400，这里不抢它的错误。
        """
        cfg = await self._repo.get_provider(provider_id)
        if cfg is None:
            return self._evidence_budget_tokens
        return self._budget_for_cfg(cfg)

    def fit_budget(
        self, log_lines: list[str], explicit_selection: bool = False,
        *, cfg: AIProviderConfig | None = None, budget: int | None = None,
    ) -> tuple[list[str], int]:
        """把（已经限过行数的）日志裁到 token 预算内。

        返回 `(保留的行, 裁掉的行数)`。预算足够时原样返回。

        `explicit_selection=True` 时保**头部** —— 读者逐行选中的行根因在前面，
        保尾会把首次报错丢掉、只留一串连锁症状的尾巴（与 `_bounded` 同一理由）。

        预算来源：`budget`（显式给的 token 数）> `cfg`（按那个模型的窗口算）>
        全局默认。路由在拿到 cfg 前算坐标时可以直接传 `budget`。
        """
        from app.domain.services.log_budget import fit_lines_budget

        if budget is None:
            budget = self._budget_for_cfg(cfg) if cfg is not None else self._evidence_budget_tokens
        return fit_lines_budget(
            log_lines, budget, keep_head=explicit_selection,
        )

    def retrieval_budget_for(
        self, log_lines: list[str], context: str = "",
        *, cfg: AIProviderConfig | None = None, budget: int | None = None,
        explicit_selection: bool = False,
    ) -> int:
        """**取证段**能用多少 token —— 浏览器那份已经用掉的不算。

        两份证据进的是**同一个 prompt**，所以它们加起来要过同一个预算
        （`AIRetrievalIn.limit` 的注释就是这么写的）。给取证段一整份预算会让
        合计翻倍 —— 超出上下文时 provider 回 `context_length` 400，而界面上
        没有东西可减。

        **这里量的一定要是这一次真的发出去的那份**（`explicit_selection`
        必须传）：`_bounded` 在显式选中下**不按 500 行裁**，而上面那条
        `fit_budget` 也是保头。此前这两个参数都没传 —— 于是读者框选/粘贴
        2000 行短行时，实际发出去 10,000 字符，这里却按「最后 500 行」
        只算 2,500，给取证段留了 29,500 的额度，合计可以到 39,500 ——
        预算的 123%，provider 回 `context_length` 400，而界面上没有东西可减。

        留一个下限：浏览器那份把预算吃满时，取证段仍然要能带回一点东西 ——
        0 预算的取证段等于「没取证」，而读者明明开了它。
        """
        from app.domain.services.log_budget import estimate_tokens

        if budget is None:
            budget = self._budget_for_cfg(cfg) if cfg is not None else self._evidence_budget_tokens
        # `explicit_selection` 必须透传：`_bounded` 在显式选中下不按 500 行裁、
        # 且 `fit_budget` 是保头 —— 量错这一份，取证段就会拿到按「最后由 500 行」
        # 算出来的虚高额度，合计超预算。
        bounded = self._bounded(log_lines, explicit_selection)
        kept, _dropped = self.fit_budget(
            bounded, explicit_selection, budget=budget,
        )
        used = sum(estimate_tokens(line) + 1 for line in kept) + estimate_tokens(context)
        return max(500, budget - used)

    def fit_retrieval_budget(
        self, log_lines: list[str], max_tokens: int,
    ) -> tuple[list[str], int]:
        """按**给定的** token 数裁取证的行（见 `retrieval_budget_for`）。"""
        from app.domain.services.log_budget import fit_lines_budget

        return fit_lines_budget(log_lines, max(1, int(max_tokens)))

    @staticmethod
    def with_budget_scope(
        scope: str, kept: int, total: int, *, keep_head: bool = False,
    ) -> str:
        """把 token 预算裁掉的量写进范围声明 —— 不声明，模型会把截取后的
        尾部当成完整证据。

        `keep_head=True` 时被裁掉的是**尾部**（显式选中模式），token 必须说
        `budget=head:` —— 写 `budget=last:` 是把方向说反了。
        """
        prefix = "budget=head:" if keep_head else "budget=last:"
        if total <= kept or prefix in scope:
            return scope
        token = f"{prefix}{kept}/{total}"
        if not scope:
            return token
        budget = 500 - len(token) - 1
        if budget <= 0:
            return token
        trimmed = scope[:budget].rstrip()
        return f"{trimmed} {token}" if trimmed else token

    @staticmethod
    def _with_window_scope(
        log_lines: list[str], scope: str, *, explicit_selection: bool = False,
    ) -> str:
        """Declare server-side tail truncation even when the caller had no UI.

        The panel normally adds `window=last:N/M` itself, but an API caller (or
        any future client) may post more than the 500-line server bound with a
        plain scope. Silently sending only the tail makes the model mistake a
        truncated excerpt for the complete evidence — so add the disclosure
        token here, once, at the single choke point.

        **`explicit_selection` 一行都不裁**（`_bounded` 也这么选）：此时再说
        「这是 800 行里的最后 500 行，更早的匹配行已省略」是把没发生过的截断
        说成事实，还告诉模型「别假设最早根因可见」——而最早根因恰恰是读者
        选中这些行的理由。所以那个开关下不加这个 token。
        """
        if explicit_selection or len(log_lines) <= 500 or "window=last:" in scope:
            return scope
        token = f"window=last:500/{len(log_lines)}"
        if not scope:
            return token
        budget = 500 - len(token) - 1
        if budget <= 0:
            return token
        trimmed = scope[:budget].rstrip()
        return f"{trimmed} {token}" if trimmed else token

    def prepare_evidence(
        self, log_lines: list[str], context: str = "",
    ) -> PreparedEvidence:
        """遮蔽 + 降噪要发出去的那份证据。

        **这里是把关的那一道门。** 遮蔽必须在服务端发生：日志片段是浏览器
        读出来再 POST 上来的，客户端能改 —— 只在界面上做的话，任何一个绕过
        界面的客户端都能把明文凭据送给模型。

        降噪也在服务端：折叠重复行这个决定不该由浏览器说了算（它可以让服务
        端少发或者多大发），而且折叠后的坐标映射必须与遮蔽后的文本是同一份
        来源。遮蔽**先**做，所以折叠判定是在模型看得到的那份上做的。

        路由也调它一次，为的是在流开始前把「遮蔽了几处、折了几行、折了哪些」
        告诉读者（见 `routes/ai.py` 的 `evidence` 帧）—— 幂等，所以调两次不
        会翻倍。
        """
        return prepare_evidence(log_lines, context, denoise=True)

    def prepare_retrieval_evidence(
        self, log_lines: list[str],
    ) -> PreparedEvidence:
        """取证取回的行也要过净化 —— 与浏览器那份**同一条链路**。

        遮蔽必须在服务端：日志片段是浏览器读出来 POST 上来的，客户端能改；
        服务端自取的行同样是日志，同样可能带着凭据。

        `gather_pods` 已经遮蔽过一次（它按 Pod 分组做，跨行 PEM 块才不漏）。
        这里**再**走一遍 `prepare_evidence` —— 幂等，所以计数不会翻倍（见
        `log_redact.py` 的幂等测试）。
        """
        return prepare_evidence(log_lines, "", denoise=True)

    async def check_analyze(self, provider_id: int) -> AIProviderConfig:
        """Validate the provider BEFORE the stream starts.

        Same reason as the non-streaming path: a disabled or missing
        provider must fail before the stream opens, not halfway through it.
        """
        return await self._require_enabled_provider(provider_id)

    async def analyze_stream(
        self, provider_id: int, ref: ResourceRef,
        log_lines: list[str], question: str, scope: str = "",
        context: str = "", context_is_user_supplied: bool = False,
        evidence_window: str = "",
        history: list[tuple[str, str]] | None = None,
        retrieval_prompt: str = "",
        explicit_selection: bool = False,
    ) -> AsyncIterator[str]:
        """The same analysis as `analyze_logs`, yielding text as it arrives.

        Streaming is not for the looks: a 500-line analysis regularly runs
        past the provider's hard timeout, and a whole-JSON answer means a
        timeout loses everything the model already wrote. Streamed, the
        reader keeps the written part.

        `context` carries evidence that is not log lines — Pod event text, a
        node snapshot. It goes into the prompt as its own section, because
        event records are not log lines and reading them as such would make
        the model misread them (a `Warning` event is a statement about the
        cluster, not a line the app printed).

        **用量**：流结束后 `self.last_stream_usage` 是 provider 报的那一对
        `(input, output)`；provider 不报就是 `None`。路由把它放进 `usage` 帧
        —— 没有就是没有，不能填 0（那是关于这次调用的假事实）。

        每次开流**先清空**再校验 provider：一次被拒的调用（provider 停用 /
        不存在）压根没产生用量，而上一轮留下的那个数不能被当成这一次的。
        """
        self.last_stream_usage = None
        self.last_stream_truncated = False
        cfg = await self._require_enabled_provider(provider_id)
        bounded = self._bounded(log_lines, explicit_selection)
        scope = self._with_window_scope(
            log_lines, scope, explicit_selection=explicit_selection,
        )
        # 服务端自己数的两个截断量 —— prompt 只对它们做断言（与 `analyze_logs`
        # 同一条纪律；流式是前端实际走的那条路，漏了它等于没修）。
        server_omitted = len(log_lines) - len(bounded)
        kept, budget_dropped = self.fit_budget(bounded, explicit_selection, cfg=cfg)
        scope = self.with_budget_scope(
            scope, len(kept), len(bounded), keep_head=explicit_selection,
        )
        evidence = self.prepare_evidence(kept, context)
        history_turns, history_dropped = self._prepare_history(history)
        req = AIAnalysisRequest(
            provider_id=provider_id, pod_ref=ref, log_lines=evidence.log_lines,
            question=question, scope=scope,
            context=evidence.context,
            context_is_user_supplied=context_is_user_supplied,
            evidence_window=evidence_window,
            denoised_count=evidence.denoised_count,
            server_omitted_lines=server_omitted,
            budget_dropped_lines=budget_dropped,
            history=history_turns,
            history_dropped_turns=history_dropped,
            retrieval_prompt=retrieval_prompt,
        )
        async for text in self._repo.stream_analyze(cfg, req):
            yield text
        # The port yields text only; an adapter that tracks usage exposes it
        # on itself. Read it once the stream is done — never mid-stream, where
        # a partial value would be reported as the whole call's usage.
        self.last_stream_usage = getattr(self._repo, "last_stream_usage", None)
        self.last_stream_truncated = (
            getattr(self._repo, "last_stream_finish_reason", "") == "length"
        )

    async def _require_enabled_provider(self, provider_id: int) -> AIProviderConfig:
        cfg = await self._repo.get_provider(provider_id)
        if cfg is None:
            raise ValueError(f"ai provider {provider_id} not found")
        if not cfg.enabled:
            raise ValueError(f"ai provider {cfg.name} is disabled")
        return cfg

    async def _can_enable(self, exclude_id: int | None) -> bool:
        """True if enabling `exclude_id` (None for a new row) keeps active count ≤1."""
        for p in await self._repo.list_providers():
            if not p.enabled:
                continue
            if exclude_id is not None and p.id == exclude_id:
                continue
            return False
        return True

    @staticmethod
    def _prepare_history(
        history: list[tuple[str, str]] | None,
    ) -> tuple[tuple[tuple[str, str], ...], int]:
        """Redact, bound and keep the newest turns that fit the budget.

        Returns `(kept, dropped_turns)`. `dropped_turns` counts the whole
        turns that did not fit `HISTORY_MAX_TOTAL_CHARS` — the reader still
        sees them all in the UI, so the prompt has to say they were dropped
        (the same disclosure discipline as the per-answer cut marker).
        """
        if not history:
            return (), 0
        kept: list[tuple[str, str]] = []
        total = 0
        dropped = 0
        # `history[-HISTORY_MAX_TURNS:]` 之外的轮次同样是「丢掉了」，但那是
        # **轮数上限**丢的，不是总 token 预算；两者对模型是同一件事（你看不到
        # 更早的轮次），所以一起计入丢弃数。
        window = history[-HISTORY_MAX_TURNS:]
        dropped += len(history) - len(window)
        empty_turns = 0
        for raw_q, raw_a in reversed(window):
            q = redact_text(str(raw_q)).text.strip()[:HISTORY_MAX_QUESTION_CHARS]
            a = redact_text(str(raw_a)).text.strip()
            # 截断要**说出来**：模型只收到前 4000 字符，如果没有任何标记，
            # 它会把这半段当成上一轮的完整结论。标记算在同一个上限里
            # —— 加标记不能让这条历史超出预算。
            if len(a) > HISTORY_MAX_ANSWER_CHARS:
                room = HISTORY_MAX_ANSWER_CHARS - len(HISTORY_TRUNCATION_MARK)
                a = a[:room] + HISTORY_TRUNCATION_MARK
            if not q or not a:
                # 空轮次不是「被预算丢掉的」—— 它本来就没有内容。不计入
                # `dropped`（那会是一句关于预算的假事实）。
                empty_turns += 1
                continue
            cost = len(q) + len(a)
            if total + cost > HISTORY_MAX_TOTAL_CHARS:
                break
            kept.append((q, a))
            total += cost
        kept.reverse()
        dropped += len(window) - len(kept) - empty_turns
        return tuple(kept), dropped