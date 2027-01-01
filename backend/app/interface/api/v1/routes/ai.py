"""AI routes: provider CRUD + log analysis."""
from __future__ import annotations

import asyncio
import contextlib
import json
import time
from dataclasses import dataclass
from threading import Lock
from typing import AsyncIterator, Awaitable, Protocol, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from sse_starlette.sse import EventSourceResponse

from app.application.dto import (
    AIAnalyzeIn,
    AIAnalyzeOut,
    AIContextOut,
    AINodeContextOut,
    AIProviderIn,
    AIProviderOut,
    AIResourceContextOut,
    AIRetrievalIn,
    AISnippetIn,
)
from app.application.services.ai_context import (
    ClusterContextBuilder,
    build_pod_context,
)
from app.application.services.node_context import (
    build_node_context_for_ai,
    render_node_context,
)
from app.application.services.resource_context import (
    RESOURCE_KINDS,
    build_resource_context,
)
from app.application.use_cases.ai import AIUseCases, SingleActiveProviderError
from app.application.use_cases.ai_retrieval import (
    AIRetrievalUseCases,
    RetrievalRequest,
)
from app.application.use_cases.events import EventUseCases
from app.domain.entities.ai import AIProviderConfig
from app.domain.services.log_redact import prepare_evidence
from app.domain.value_objects.enums import WORKLOAD_KINDS
from app.domain.value_objects.primitives import ResourceRef
from app.infrastructure.ai.prompts.templates import build_retrieval_prompt
from app.infrastructure.ai.providers.litellm_provider import LLMProviderError, LLMTimeoutError
from app.infrastructure.logging import get_logger
from app.domain.services.model_window import resolve_window
from app.interface.api.v1.dependencies import (
    ai_retrieval_uc,
    ai_uc,
    current_session,
    event_uc,
    k8s_repo,
)
from app.interface.api.v1.k8s_errors import k8s_call
from app.infrastructure.k8s.adapter import KubernetesAdapter

router = APIRouter(tags=["ai"])
log = get_logger("ai.routes")


def _llm_failure(exc: Exception) -> HTTPException:
    """One place that turns provider exceptions into user-safe HTTP errors."""
    if isinstance(exc, LLMTimeoutError):
        return HTTPException(status_code=504, detail="模型响应超时，请稍后再试")
    if isinstance(exc, LLMProviderError):
        status_code = 400 if exc.code == "context_length" else 502
        return HTTPException(status_code=status_code, detail=exc.message)
    return HTTPException(
        status_code=502,
        detail="模型调用失败，请检查 API Key、模型名与模型地址（详情见服务端日志）",
    )

def _usage_payload(usage) -> dict:
    """The `usage` SSE frame's data.

    Shape: `{"input_tokens": int | null, "output_tokens": int | null}`.

    `null` means "the provider did not report it" — it is never 0. A zero
    would be a claim about this call that we cannot back up.
    """
    input_tokens, output_tokens = usage
    return {"input_tokens": input_tokens, "output_tokens": output_tokens}


def _usage_frame(uc) -> dict | None:
    """The optional `usage` frame to yield just before `done`.

    `None` when the provider reported no usage — a client that has not seen
    this frame must read "unknown", not "zero tokens".
    """
    usage = getattr(uc, "last_stream_usage", None)
    if usage is None:
        return None
    return {
        "event": "usage",
        "data": json.dumps(_usage_payload(usage), ensure_ascii=False),
    }


def _truncated_frame(uc) -> dict | None:
    """The optional `truncated` frame: the answer hit `max_tokens`.

    Emitted only when the provider reported `finish_reason == "length"` —
    a truncated root cause must not look like a complete conclusion.
    """
    if not getattr(uc, "last_stream_truncated", False):
        return None
    return {
        "event": "truncated",
        "data": json.dumps(
            {"truncated": True, "reason": "max_tokens"}, ensure_ascii=False,
        ),
    }


def _tail_frames(uc) -> list[dict]:
    """The frames every streaming route emits after the delta loop.

    One place so the three streaming routes cannot drift on what a client
    needs in order to know whether the answer is complete.
    """
    frames: list[dict] = []
    trunc = _truncated_frame(uc)
    if trunc is not None:
        frames.append(trunc)
    usage = _usage_frame(uc)
    if usage is not None:
        frames.append(usage)
    frames.append({"event": "done", "data": "[DONE]"})
    return frames


# sqlite INTEGER is int64 — a path id beyond it overflows the driver and
# turned into a 500 (found by API fuzzing). Out-of-range ids are a 422.
_MAX_SQL_ID = 2**63 - 1

# Every model call costs the operator money and ships cluster content to an
# external service, so the model routes get a budget. The login route has had
# a limiter for ages; these had none, so one script could call them in a loop.
_AI_WINDOW_SECONDS = 60.0
_AI_MAX_PER_MINUTE = 20
_ai_calls: dict[str, list[float]] = {}
_ai_lock = Lock()

# The provider write routes get their own, smaller budget.
#
# **它们不发外网请求** —— 写一个 provider 只动数据库。所以这一条限流挡的
# 不是「花钱」，是另外两件事：
#
# - **行数无上限**：每个 POST 落一行，脚本可以一直写，库就一直涨。
# - **把当前模型反复切走**：保存一个 enabled 的 provider 会停用其它的
#   （单选规则），于是 AI 面板上正在用的模型被反复换掉。脚本能把它变成
#   一道「每次面板刷新时正在用的模型都在变」的单向门。
#
# 写比读贵（一个 provider 是多行），所以额度比模型调用小。
_PROVIDER_WINDOW_SECONDS = 60.0
_PROVIDER_MAX_PER_MINUTE = 10
_provider_calls: dict[str, list[float]] = {}
_provider_lock = Lock()


def _bucket_limited(
    buckets: dict[str, list[float]], lock: Lock, bucket: str,
    *, window: float, limit: int,
) -> bool:
    """Whether `bucket` is over its budget. Shared by both limiters.

    The key is the SESSION TOKEN, not the username: the username is typed
    in by whoever logs in (any provider accepts any name), so a budget
    keyed on it can be minted afresh by logging in again. The token is
    issued by the server and is not guessable.
    """
    now = time.monotonic()
    with lock:
        kept = [t for t in buckets.get(bucket, []) if now - t < window]
        if not kept:
            # Drop the bucket once its window is empty, or every session that
            # ever called the model leaves an entry behind for good.
            buckets.pop(bucket, None)
        # Sweep other idle buckets too (bounded dictionary size under many
        # one-shot sessions). Only when the dict grows; hot path stays O(1).
        if len(buckets) > 64:
            stale = [
                key for key, stamps in buckets.items()
                if key != bucket and not any(now - t < window for t in stamps)
            ]
            for key in stale:
                buckets.pop(key, None)
        if len(kept) >= limit:
            buckets[bucket] = kept
            return True
        kept.append(now)
        buckets[bucket] = kept
        return False


# shortcut: 限流计数在进程内。单进程下每分钟 20 次是每用户 20 次；多 worker
# 下会变成每进程 20 次。同上，真要多 worker 时挪进共享存储。
def _ai_rate_limited(bucket: str) -> bool:
    """Whether this caller is over their model-call budget."""
    return _bucket_limited(
        _ai_calls, _ai_lock, bucket,
        window=_AI_WINDOW_SECONDS, limit=_AI_MAX_PER_MINUTE,
    )


def _provider_rate_limited(bucket: str) -> bool:
    """Whether this caller is over their provider-write budget."""
    return _bucket_limited(
        _provider_calls, _provider_lock, bucket,
        window=_PROVIDER_WINDOW_SECONDS, limit=_PROVIDER_MAX_PER_MINUTE,
    )


def _limit_model_calls(request: Request) -> None:
    """Dependency: refuse the call when the caller is over their budget."""
    if _ai_rate_limited(current_session(request).token):
        raise HTTPException(status_code=429, detail="AI 请求过于频繁，请稍后再试")


def _limit_provider_writes(request: Request) -> None:
    """Dependency: refuse a provider write when the caller is over budget."""
    if _provider_rate_limited(current_session(request).token):
        raise HTTPException(status_code=429, detail="AI 模型配置请求过于频繁，请稍后再试")


_T = TypeVar("_T")

#: 非流式 AI 路由轮询客户端断连的间隔（秒）。
#:
#: Starlette 只在**响应已开始发送**后才观察到 `http.disconnect`；对一个
#: 普通的 `async def` 路由，它**不会**因为客户端断开而取消 handler。
#: 模型调用是一个能跑满 45 秒的长 await —— 读者点了「停止」或关了面板，
#: 浏览器确实断了，但后端照旧把它跑完（并计费）。
#:
#: 1 秒与 `logs.py` 的流式断连检查同一粒度。
_DISCONNECT_POLL_SECONDS = 1.0


class Disconnectable(Protocol):
    """`_abort_on_disconnect` 需要的那一个方法。

    刻意不接受整个 `Request`：这段逻辑只需要「客户端还在不在」，
    用协议表达比要求一个真实 HTTP 请求更容易测试（也不必在测试里
    硬转 `Request`）。
    """

    async def is_disconnected(self) -> bool: ...


async def _abort_on_disconnect(request: Disconnectable, coro: Awaitable[_T]) -> _T:
    """Await `coro`, cancelling it the moment the client is gone.

    读者点「停止」= abort 浏览器请求。没有这段，服务端会把模型调用跑到
    它自己返回或撞上 45 秒超时 —— 与「停止」的承诺正好相反。流式路由
    靠 `sse-starlette` 的断连监听取消 task group；非流式路由没有那层，
    所以这里自己轮询。

    取消会向上游传播：`litellm.acompletion` 被 cancel 掉，上游连接随
    之关闭（`aiohttp`/`httpx` 在取消时会断开 socket），模型不再继续
    生成，也不再接着计费。
    """
    task = asyncio.create_task(coro)
    try:
        while not task.done():
            done, _ = await asyncio.wait(
                {task}, timeout=_DISCONNECT_POLL_SECONDS,
            )
            if done:
                break
            if await request.is_disconnected():
                log.info("ai.analyze.client_disconnected")
                raise HTTPException(
                    status_code=499, detail="客户端已断开，模型调用已取消",
                )
        return task.result()
    finally:
        # 取消自己跑完的取消：无论是断连还是外部 cancel，都要把任务清掉，
        # 否则 goroutine 会在后台继续等模型。
        if not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


def _to_entity(p: AIProviderIn, *, id: int | None = None) -> AIProviderConfig:
    return AIProviderConfig(
        id=id,
        name=p.name, provider=p.provider, model=p.model,
        api_key=p.api_key, api_base=p.api_base,
        temperature=p.temperature, max_tokens=p.max_tokens,
        context_window=p.context_window,
        is_default=p.is_default, enabled=p.enabled, extra=p.extra,
    )


#: `/ai/analyze` 能收的 target_kind：Pod（单 Pod，默认）或四个工作负载
#: 类型（聚合日志）。
_ACCEPTED_TARGET_KINDS = ("Pod", *WORKLOAD_KINDS)


def _target_kind(raw: str) -> str:
    """把 `payload.target_kind` 收成一个 ResourceRef 的 kind。

    空 = Pod（和以前的请求一样）。四个工作负载类型 = 聚合日志：这些行来自
    该工作负载的 Pod（**可能**是多个副本，见 `build_user_prompt`），prompt
    头必须说清这一点，不能把它们叫做一个 Pod —— 一个 Deployment 的副本是
    不同进程，说成同一个 Pod 会让模型把两台机器的输出当成一件事。

    其它任何值都是 400：一个认不出的 kind 会让 prompt 头说一句关于这个对象
    的不存在的话。
    """
    if not raw:
        return "Pod"
    if raw not in _ACCEPTED_TARGET_KINDS:
        raise HTTPException(
            status_code=400,
            detail="target_kind 只接受 " + " / ".join(_ACCEPTED_TARGET_KINDS),
        )
    return raw


@dataclass(frozen=True, slots=True)
class RetrievalOutcome:
    """服务端取证的结果，外加**读者可以核对的覆盖事实**。

    此前这些事实只进了模型那份 prompt（`build_retrieval_prompt`）——
    界面上的人看不到「几个 Pod 读不到 / 几个被跳过 / 扫描与预算各裁了
    多少行」。模型知道证据不全而读者不知道，答案的边界就只对一半人成立。
    """

    prompt: str = ""
    redacted: int = 0
    unreadable_pods: tuple[str, ...] = ()
    skipped_pods: tuple[str, ...] = ()
    scan_dropped: int = 0
    budget_dropped: int = 0
    #: 最终进了 prompt 的那段取证行（已遮蔽、降噪、按预算裁剪），与
    #: `build_retrieval_prompt` 的 `## Retrieved logs` 逐行对应。
    #:
    #: 此前取证行**只**存在于给模型的 prompt 里：读者看不到它们，模型
    #: 逐字引用的那句话在界面上也匹配不到角标 —— 一个关于集群的结论，读者
    #: 既不能核对「模型究竟看到了哪几行」，也不能点过去看。回传这份**模型
    #: 看到的那一份**（不是原始日志），引用角标才认得出模型引用的行。
    lines: tuple[str, ...] = ()
    #: 这次取证按什么条件、在哪个范围读的（证据列表上方的来源说明）。
    query: str = ""
    namespace: str = ""
    since: str = ""
    until: str = ""
    pods_read: int = 0
    pods_total: int = 0

    def coverage(self) -> dict:
        """进 `AIAnalyzeOut` 与 evidence 帧的覆盖字段（键名与 DTO 相同）。"""
        return {
            "retrieval_unreadable_pods": list(self.unreadable_pods),
            "retrieval_skipped_pods": list(self.skipped_pods),
            "retrieval_scan_dropped": self.scan_dropped,
            "retrieval_budget_dropped": self.budget_dropped,
            "retrieval_lines": list(self.lines),
            "retrieval_query": self.query,
            "retrieval_namespace": self.namespace,
            "retrieval_since": self.since,
            "retrieval_until": self.until,
            "retrieval_pods_read": self.pods_read,
            "retrieval_pods_total": self.pods_total,
        }


#: 没有给 `retrieval` 时的结果 —— prompt 空、覆盖事实全为空。
NO_RETRIEVAL = RetrievalOutcome()


async def _retrieve_prompt(
    uc: AIUseCases, retrieval_uc: AIRetrievalUseCases,
    cluster: str, req: AIRetrievalIn,
    *, browser_lines: list[str] | None = None, browser_context: str = "",
    budget: int | None = None,
    explicit_selection: bool = False,
) -> RetrievalOutcome:
    """去集群取证，造出那段 prompt。

    **净化在服务端**：取回来的行也是日志，同样可能带着凭据 —— 它们要过
    与浏览器那份**同一条**遮蔽链路（`AIUseCases.prepare_retrieval_evidence`）。

    **坏输入在这里被拒**：时间窗解析失败、until ≤ since 之类，都要**在读
    集群之前**报错 —— `gather_pods` 把每个 Pod 的异常都记成「读不到」，
    所以一路传到 adapter 才抛的坏参数会被渲染成「我们读不到日志」。
    """
    request = RetrievalRequest(
        namespace=req.namespace,
        query=req.query,
        since=req.since or None,
        until=req.until or None,
        container=req.container or None,
        pod=req.pod or None,
        tail_lines=req.tail_lines,
        limit=req.limit,
        previous=req.previous,
    )
    result = await retrieval_uc.retrieve(cluster or None, request)
    prepared = uc.prepare_retrieval_evidence(list(result.lines))
    # **取证段也要过 token 预算。** 此前它完全绕过 `fit_budget`（那只作用于浏览器
    # 那份），实测 500 行 × 8000 字符 → 4.0M 字符 = 预算的 125 倍；现实的
    # 200 行 × 200 字符就已经 1.55 倍。provider 会回 `context_length` 400，而
    # 界面上没有任何东西可以减 —— 读者看到的只是一句「输入超出模型上下文上限」。
    #
    # 两份证据进的是**同一个 prompt**，所以合计要过同一个预算 —— 取证段拿的是
    # 浏览器那份**用剩的**（`retrieval_budget_for`），不是另外一整份。
    lines, budget_dropped = uc.fit_retrieval_budget(
        prepared.log_lines,
        uc.retrieval_budget_for(
            browser_lines or [], browser_context, budget=budget,
            explicit_selection=explicit_selection,
        ),
    )
    return RetrievalOutcome(
        prompt=build_retrieval_prompt(
            query=req.query,
            namespace=req.namespace,
            previous=req.previous,
            lines=lines,
            pods_total=result.pods_total,
            pods_read=result.pods_read,
            unreadable_pods=list(result.unreadable_pods),
            no_previous_instance_pods=list(result.no_previous_instance_pods),
            skipped_pods=list(result.skipped_pods),
            total_scanned=result.total_scanned,
            matched=result.matched,
            truncated=result.truncated,
            scan_dropped=result.scan_dropped,
            tail_lines=req.tail_lines,
            unreadable_field_kept=result.unreadable_field_kept,
            # 裁了就必须说 —— 否则模型把截取后的段落当成完整证据。
            budget_dropped=budget_dropped,
            budget_kept=len(lines),
            budget_total=len(prepared.log_lines),
        ),
        redacted=result.redacted_count,
        # 覆盖事实也带回给读者 —— 模型知道证据不全，读者同样要知道。
        unreadable_pods=tuple(result.unreadable_pods),
        skipped_pods=tuple(result.skipped_pods),
        scan_dropped=result.scan_dropped,
        budget_dropped=budget_dropped,
        # 读者也要能看见模型读到了哪几行（并可据此引用）。
        lines=tuple(lines),
        query=req.query,
        namespace=req.namespace,
        since=req.since or "",
        until=req.until or "",
        pods_read=result.pods_read,
        pods_total=result.pods_total,
    )


async def _retrieval_or_400(
    uc: AIUseCases, retrieval_uc: AIRetrievalUseCases,
    cluster: str, retrieval: AIRetrievalIn | None, *, what: str,
    browser_lines: list[str] | None = None, browser_context: str = "",
    budget: int | None = None,
    explicit_selection: bool = False,
) -> RetrievalOutcome:
    """`payload.retrieval` 给了就取证，没给就返回空的 `RetrievalOutcome`。

    抽出来是因为**六条路**（node / resource / pod / snippet + 两条 stream）都要
    同一套错误映射：坏输入 → 400（读集群之前拒），读集群失败 → 502。原来只有
    `/ai/analyze` 那两条路有，另外四条**拿不到任何服务端日志** —— 问「这个节点
    为什么 NotReady」「这个 Ingress 为什么不通」时，模型只有结构化事实。

    `budget`：这个模型的证据总预算（字符）。给了就按它算「取证段能用剩下的
    多少」—— 窗口小的模型（8k）不会因为写死的 32k 预算被撑爆。
    """
    if not retrieval:
        return NO_RETRIEVAL
    try:
        return await _retrieve_prompt(
            uc, retrieval_uc, cluster, retrieval,
            browser_lines=browser_lines, browser_context=browser_context,
            budget=budget, explicit_selection=explicit_selection,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001 — cluster read failures become 502
        log.error("ai.retrieval.failed", what=what, error_type=type(e).__name__)
        raise HTTPException(
            status_code=502, detail="取证时读集群失败",
        ) from e


#: 资源级提问的 kind 白名单（精确大小写）—— 与 `resource_context.RESOURCE_KINDS`
#: 同一份，这里不重列，否则两处会漂。


def _resource_kind_or_400(raw: str) -> str:
    """把路径里的 `kind` 收成白名单值。非白名单 → 400。

    不在白名单的 kind（Pod / Node / ConfigMap…）在这里就被拒掉：它们的
    组装路径不存在，放进服务层只会得到一个认不出的 ValueError。
    """
    if raw not in RESOURCE_KINDS:
        raise HTTPException(
            status_code=400,
            detail="kind 只接受 " + " / ".join(RESOURCE_KINDS),
        )
    return raw


def _resource_namespace_or_400(ns: str) -> str:
    """单个资源的命名空间必须是确切的名字，不接受 `_all` 或纯空白。

    传 `_all` 会让 repo 拉全命名空间列表，`_find_target` 只按 name 匹配时
    就会抓到另一个命名空间的同名 Service 冒充目标 —— 一句关于集群的假事实。
    """
    clean = ns.strip()
    if not clean or clean == "_all":
        raise HTTPException(
            status_code=400,
            detail="分析单个资源需要确切的命名空间，不能为 _all 或空白",
        )
    return clean


def _mask_key(k: str) -> str:
    if not k:
        return ""
    if len(k) <= 8:
        return "***"
    return f"{k[:4]}***{k[-4:]}"


def _to_out(p: AIProviderConfig, *, reveal_key: bool = True) -> AIProviderOut:
    """The provider as the API hands it out.

    `reveal_key` controls the masked key. It is False for a caller who may
    USE the model but not MANAGE it: the AI panel needs the provider list to
    find the active one, and the settings page needs the mask to show what
    key is configured — but the mask is four characters of the operator's
    credential on each end, and `ai.use` is a much weaker permission than
    `ai.manage`.
    """
    window, source = provider_window(p)
    return AIProviderOut(
        id=p.id or 0, name=p.name, provider=p.provider, model=p.model,
        api_base=p.api_base, temperature=p.temperature, max_tokens=p.max_tokens,
        context_window=p.context_window,
        context_window_effective=window,
        context_window_source=source,
        is_default=p.is_default, enabled=p.enabled, extra=p.extra,
        api_key_masked=_mask_key(p.api_key) if reveal_key else "",
    )


def provider_window(p: AIProviderConfig) -> tuple[int, str]:
    """这个 provider 实际生效的窗口与来源。

    `context_window` 填了就是它（manual），没填就问模型目录（auto），
    目录里没有就按兜底 8k（fallback）—— 见 `domain/services/model_window.py`。
    """
    detected = None
    if not p.context_window:
        from app.infrastructure.ai.model_catalog import detect_context_window

        detected = detect_context_window(p.provider, p.model)
    return resolve_window(p.context_window, detected)


@router.get(
    "/ai/providers",
    response_model=list[AIProviderOut],
)
async def list_providers(
    uc: AIUseCases = Depends(ai_uc),
):
    """Return ALL providers (enabled + disabled) so the UI can manage them.

    Culprit 是自托管单用户：登录进来的人就是这台机器的主人，模型与
    key 都由他自己配。掩码不再按权限分档 —— 它就是设置页本来就该
    显示的那份。
    """
    return [_to_out(p, reveal_key=True) for p in await uc.list_providers()]


def _line_truncated(lines: list[str]) -> bool:
    """这些行里有被 token 预算截断的那一行吗（` …[truncated]`）？

    单行截断时行数不变 —— `budget_dropped` 是 0 —— 所以它需要自己的标志，
    否则读者的「已按证据预算裁掉 N 行」提示不会出现。
    """
    from app.domain.services.log_budget import TRUNCATION_MARK

    return any(line.endswith(TRUNCATION_MARK) for line in lines)


@router.post(
    "/ai/providers",
    response_model=AIProviderOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_limit_provider_writes)],
    responses={400: {"description": "Invalid provider configuration"}},
)
async def add_provider(payload: AIProviderIn, uc: AIUseCases = Depends(ai_uc)):
    try:
        return _to_out(await uc.upsert_provider(_to_entity(payload)))
    except SingleActiveProviderError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ValueError as e:
        # Domain validation ("api_key required for non-ollama provider"):
        # bad input is a 400, never a 500. ValueError only — a KeyError
        # inside the use case is a server bug and must stay a 5xx.
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.put(
    "/ai/providers/{provider_id}",
    response_model=AIProviderOut,
    dependencies=[Depends(_limit_provider_writes)],
    responses={
        400: {"description": "Invalid provider configuration"},
        404: {"description": "Provider not found"},
    },
)
async def update_provider(
    payload: AIProviderIn,
    provider_id: int = Path(ge=1, le=_MAX_SQL_ID),
    uc: AIUseCases = Depends(ai_uc),
):
    try:
        return _to_out(await uc.upsert_provider(_to_entity(payload, id=provider_id)))
    except SingleActiveProviderError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete(
    "/ai/providers/{provider_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(_limit_provider_writes)],
    responses={404: {"description": "Provider not found"}},
)
async def delete_provider(
    provider_id: int = Path(ge=1, le=_MAX_SQL_ID),
    uc: AIUseCases = Depends(ai_uc),
):
    ok = await uc.delete_provider(provider_id)
    if not ok:
        raise HTTPException(status_code=404, detail="provider not found")
    return None


@router.post(
    "/ai/providers/{provider_id}/default",
    response_model=AIProviderOut,
    dependencies=[Depends(_limit_provider_writes)],
    responses={404: {"description": "Provider not found"}},
)
async def set_default(
    provider_id: int = Path(ge=1, le=_MAX_SQL_ID),
    uc: AIUseCases = Depends(ai_uc),
):
    try:
        return _to_out(await uc.set_default(provider_id))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/ai/providers/{provider_id}/enable",
    response_model=AIProviderOut,
    dependencies=[Depends(_limit_provider_writes)],
    responses={404: {"description": "Provider not found"}},
)
async def enable_provider(
    provider_id: int = Path(ge=1, le=_MAX_SQL_ID),
    uc: AIUseCases = Depends(ai_uc),
):
    """启用它，并停用其它。

    **启用是单选，配置不是。** 读者可以配好多个模型，需要时切一个。
    """
    try:
        return _to_out(await uc.enable_provider(provider_id))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/ai/providers/{provider_id}/disable",
    response_model=AIProviderOut,
    dependencies=[Depends(_limit_provider_writes)],
    responses={404: {"description": "Provider not found"}},
)
async def disable_provider(
    provider_id: int = Path(ge=1, le=_MAX_SQL_ID),
    uc: AIUseCases = Depends(ai_uc),
):
    """停用它。

    **停用最后一个启用的模型是允许的** —— 那样面板会说「还没配模型」。
    """
    try:
        return _to_out(await uc.disable_provider(provider_id))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post(
    "/ai/providers/{provider_id}/test",
    response_model=AIAnalyzeOut,
    summary="Test a saved provider with a minimal model call",
    dependencies=[Depends(_limit_model_calls)],
    responses={
        404: {"description": "Provider not found"},
        502: {"description": "Model call failed"},
        504: {"description": "Model call timed out"},
    },
)
async def test_provider(
    provider_id: int = Path(ge=1, le=_MAX_SQL_ID),
    uc: AIUseCases = Depends(ai_uc),
):
    """Send a tiny probe through a saved provider (works while disabled too).

    Provider SDK exceptions are collapsed into a generic 502: their message can
    echo the request payload (including log lines) or the API key.
    """
    try:
        return await uc.test_provider(provider_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except LLMTimeoutError as e:
        raise _llm_failure(e) from e
    except LLMProviderError as e:
        raise _llm_failure(e) from e
    except Exception as e:  # noqa: BLE001 — provider SDK errors must not leak details
        log.warning("ai.provider.test.failed", provider_id=provider_id, error_type=type(e).__name__)
        raise _llm_failure(e) from e


@router.get(
    "/ai/context",
    response_model=AIContextOut,
    summary="The cluster snapshot an AI question is grounded in",
)
async def ai_context(
    context: str | None = Query(default=None),
    namespace: str | None = Query(default=None, description="namespace name or '_all'"),
    view: str = Query(default="unknown", max_length=64),
    k8s: KubernetesAdapter = Depends(k8s_repo),
) -> AIContextOut:
    """组装给模型的集群快照。

    **以前这份快照是浏览器拼的。** 前端调 `/pods/stats`，把结果拼成一段
    markdown 再 POST 给模型。三个问题，每一个都因此而来：

    - **权限脱耦。** 那条路只要求 `ai.use`，而拼快照用的
      `/pods/stats` 要求 `pods.read`。有 `ai.use` 但没有 `pods.read` 的人
      读不到集群，却可以让模型替他读 —— 只要他自己编一份 context 发过去。
      权限检查从来就不在那条路上。
    - **两个口径。** 前端拼快照用的是裸 `phase`，而仪表盘用判定桶。一个
      phase 还是 Running 但容器已经报错的 Pod，在读者眼里是红的，在模型
      眼里是 running。答案从一开始就建立在错的前提上。
    - **事实可以编。** context 是客户端的自由文本，后端照单全收。

    所以快照在这里组装：读集群用同一个判定服务、同一个权限口径。**读不到
    的那一项就说读不到**（`unavailable`），不会变成 0 —— 「0 个节点」是关于
    集群的事实，「读不到节点」是关于权限的事实，两者不能互相冒充。

    **现在它的用途是节点级提问**（集群级提问已下线）：节点的问题需要节点
    的事实，而节点的事实由后端读出来，不由读者转述。
    """
    builder = ClusterContextBuilder(k8s)
    ctx = await builder.build(context, namespace, view)
    return AIContextOut(
        cluster=ctx.cluster,
        namespace=ctx.namespace,
        view=ctx.view,
        total_pods=ctx.total_pods,
        running=ctx.running,
        pending=ctx.pending,
        failed=ctx.failed,
        succeeded=ctx.succeeded,
        error_pods=ctx.error_pods,
        warning_pods=ctx.warning_pods,
        nodes_ready=ctx.nodes_ready,
        nodes_total=ctx.nodes_total,
        warning_events=ctx.warning_events,
        pods=list(ctx.pods),
        unavailable=list(ctx.unavailable),
        prompt=ctx.to_prompt(),
    )


@router.get(
    "/ai/nodes/context",
    response_model=AINodeContextOut,
    summary="The node facts an AI question is grounded in",
)
async def ai_node_context(
    context: str | None = Query(default=None),
    focus: str | None = Query(default=None, description="Node name to focus (matches submit)"),
    k8s: KubernetesAdapter = Depends(k8s_repo),
) -> AINodeContextOut:
    """组装给模型的**节点事实**。

    这份清单与节点页（NodesView）读的是**同一份**判定 —— 判定只有一份
    实现，在后端（`domain/services/node_verdict.py`）。读者在节点页看到
    「有问题」，模型看到的也是「有问题」。

    **读不到就说读不到。** 每个维度要么是事实，要么是 `unreadable`。
    没有第三种 —— 「0 个节点」「没有资源压力」这类默认值是关于集群的
    假事实。
    """
    ctx = await build_node_context_for_ai(k8s, cluster=context or "", focus=focus)
    return AINodeContextOut(
        cluster=ctx.cluster,
        total_nodes=ctx.total,
        ready_nodes=ctx.ready,
        not_ready_nodes=ctx.not_ready,
        nodes=[n.name for n in ctx.nodes],
        unavailable={k: list(v) for k, v in ctx.unavailable.items()},
        unavailable_summary=list(ctx.unavailable_summary),
        focus_missing=ctx.focus_missing,
        prompt=render_node_context(ctx),
    )


@router.post(
    "/ai/nodes/{name}",
    response_model=AIAnalyzeOut,
    summary="Answer a question about a node, grounded in node facts",
    dependencies=[
        Depends(_limit_model_calls),
    ],
)
async def analyze_node(
    name: str,
    payload: AIAnalyzeIn,
    request: Request,
    context: str | None = Query(default=None),
    uc: AIUseCases = Depends(ai_uc),
    k8s: KubernetesAdapter = Depends(k8s_repo),
    retrieval_uc: AIRetrievalUseCases = Depends(ai_retrieval_uc),
) -> AIAnalyzeOut:
    """就**一个节点**提问。

    上下文由**后端**组装（`/ai/nodes/context` 是同一份组装逻辑），用的是
    与节点页同一份判定 —— 读者在节点页看到的与模型看到的是同一件事。

    读不到的维度在提示里写成 `unreadable`。模型必须知道「没读到」与
    「没有问题」不是一回事 —— 否则它会说「这个节点没有内存压力」，而
    真相是我们没有权限读条件。

    `payload.log_lines` 在这条路上**不用**：节点的事实是结构化的，不是日志。
    带日志进来会让模型把结构化事实按日志的读法去读。

    `payload.target_kind` 同理**不用**：这条路的对象永远是节点，
    下面的 `ResourceRef` 写死了 `kind="Node"`。与 `log_lines` 一样，它是
    共享请求体上一个用不到的字段，不报错也不生效。
    """
    node_ctx = await build_node_context_for_ai(k8s, cluster=context or "", focus=name)
    if node_ctx.focus_missing:
        raise HTTPException(
            status_code=404,
            detail=f"节点 {name} 不在可读取的节点列表中",
        )
    if not node_ctx.has_data:
        raise HTTPException(
            status_code=503,
            detail="节点事实读不到 —— 不能在没有证据的情况下提问",
        )
    prompt = render_node_context(node_ctx)
    # **服务端取证**：节点事实是结构化的（条件 / 分配量 / taint），答不了
    # 「它为什么 NotReady」—— 那要日志。给了 `retrieval` 就后端自己去取。
    budget = await uc.budget_for(payload.provider_id)
    retrieval_outcome = await _retrieval_or_400(
        uc, retrieval_uc, context or "", payload.retrieval, what="node",
        browser_context=prompt, budget=budget,
    )
    try:
        result = await _abort_on_disconnect(request, uc.analyze_logs(
            payload.provider_id,
            ResourceRef(cluster=context or "", namespace="", kind="Node", name=name),
            [], payload.question, payload.scope,
            prompt, False,
            history=[(t.question, t.answer) for t in payload.history],
            retrieval_prompt=retrieval_outcome.prompt,
        ))
    except HTTPException:
        raise
    except LLMTimeoutError as e:
        raise _llm_failure(e) from e
    except LLMProviderError as e:
        raise _llm_failure(e) from e
    except (ValueError, LookupError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001 — SDK errors become a safe 502
        log.error("ai.analyze.node.failed", error_type=type(e).__name__)
        raise _llm_failure(e) from e
    return AIAnalyzeOut(
        answer=result.answer, model=result.model, latency_ms=result.latency_ms,
        input_tokens=result.input_tokens, output_tokens=result.output_tokens,
        # 遮蔽计数也要回传：节点事实里的 message（kubelet 的原话、事件原文）
        # 同样过了遮蔽那道门，而「本次遮蔽了几处」是读者唯一能当场核对的数。
        # 漏掉它等于让这条路上的遮蔽变成不可验证的承诺。
        #
        # 服务端取证取回来的行也是日志、也过了同一条遮蔽链路 —— 那份计数
        # 之前被丢在 `_retrieval_or_400` 里，读者看到的数少了它。
        redacted_count=result.redacted_count + retrieval_outcome.redacted,
        truncated=result.truncated,
        **retrieval_outcome.coverage(),
    )


@router.post(
    "/ai/nodes/{name}/stream",
    summary="Answer a question about a node, streaming the answer",
    dependencies=[Depends(_limit_model_calls)],
)
async def analyze_node_stream(
    name: str,
    payload: AIAnalyzeIn,
    context: str | None = Query(default=None),
    uc: AIUseCases = Depends(ai_uc),
    k8s: KubernetesAdapter = Depends(k8s_repo),
    retrieval_uc: AIRetrievalUseCases = Depends(ai_retrieval_uc),
):
    """流式版节点提问。证据与 `POST /ai/nodes/{name}` 完全同一份。

    SSE 协议与其余流式路由一致：`evidence` → `delta`* →（可选）`usage` → `done`。
    节点事实与一次分析经常跑过后端的硬超时；整包 JSON 意味着超时即全丢，
    流式至少保住已写出的部分。provider 与节点事实都在**开流之前**校验，
    所以坏请求是 400/404/503，而不是一条开了头才死的流。
    """
    node_ctx = await build_node_context_for_ai(k8s, cluster=context or "", focus=name)
    if node_ctx.focus_missing:
        raise HTTPException(
            status_code=404,
            detail=f"节点 {name} 不在可读取的节点列表中",
        )
    if not node_ctx.has_data:
        raise HTTPException(
            status_code=503,
            detail="节点事实读不到 —— 不能在没有证据的情况下提问",
        )
    prompt = render_node_context(node_ctx)
    ref = ResourceRef(cluster=context or "", namespace="", kind="Node", name=name)
    try:
        await uc.check_analyze(payload.provider_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    # 节点事实清单也过遮蔽（kubelet 的 message / 事件原文里可能有凭据）。
    prepared = uc.prepare_evidence([], prompt)
    budget = await uc.budget_for(payload.provider_id)
    retrieval_outcome = await _retrieval_or_400(
        uc, retrieval_uc, context or "", payload.retrieval, what="node-stream",
        browser_context=prompt, budget=budget,
    )

    async def event_gen() -> AsyncIterator[dict]:
        yield {
            "event": "evidence",
            "data": json.dumps(
                {"redacted_count": prepared.redacted_count + retrieval_outcome.redacted,
                 "masked_lines": {},
                 "denoised_count": 0, "collapsed": [], "budget_dropped": 0,
                 "line_truncated": _line_truncated(prepared.log_lines),
                 **retrieval_outcome.coverage()},
                ensure_ascii=False,
            ),
        }
        try:
            async for text in uc.analyze_stream(
                payload.provider_id, ref, [],
                payload.question, payload.scope,
                prompt, False, "",
                [(t.question, t.answer) for t in payload.history],
                retrieval_outcome.prompt,
            ):
                yield {"event": "delta", "data": json.dumps({"text": text}, ensure_ascii=False)}
        except LLMTimeoutError as exc:
            log.error("ai.analyze.node.stream.timeout")
            yield {
                "event": "error",
                "data": json.dumps({"detail": _llm_failure(exc).detail}, ensure_ascii=False),
            }
        except Exception as exc:  # noqa: BLE001
            log.error(
                "ai.analyze.node.stream.failed",
                error_type=type(exc).__name__,
                provider_code=getattr(exc, "code", ""),
            )
            yield {
                "event": "error",
                "data": json.dumps({"detail": _llm_failure(exc).detail}, ensure_ascii=False),
            }
        for frame in _tail_frames(uc):
            yield frame

    return EventSourceResponse(event_gen())


@router.get(
    "/ai/resources/{kind}/{namespace}/{name}/context",
    response_model=AIResourceContextOut,
    summary="The cross-resource facts an AI question is grounded in",
)
async def ai_resource_context(
    kind: str,
    namespace: str,
    name: str,
    context: str | None = Query(default=None, description="集群（kubeconfig context）名"),
    k8s: KubernetesAdapter = Depends(k8s_repo),
) -> AIResourceContextOut:
    """组装给模型的**单个资源事实**（Service / Ingress / 工作负载 / PVC / HPA）。

    与节点上下文同一条纪律：判定与页面同源，**读不到就说读不到** ——
    每个维度要么是事实，要么是 `unreadable`，没有第三种。「0 个端点」
    与「没读到端点」不能互相冒充。

    **顶层读取失败不吞**：列表读不到（权限 / 集群）由 `k8s_call` 映射成
    403/404/502；而「列表读到了但没有这个东西」是 200 + `found:false` ——
    那是关于集群的事实，不是错误。关联证据（Pod / 事件 / 后端 Service）
    读不到只降级那一段，不拖垮整个响应。
    """
    _resource_kind_or_400(kind)
    namespace = _resource_namespace_or_400(namespace)
    ctx = await k8s_call(
        build_resource_context(k8s, kind, namespace, name, cluster=context or ""),
        what=f"查询 {kind}",
    )
    return AIResourceContextOut(
        kind=ctx.kind, namespace=ctx.namespace, name=ctx.name, cluster=ctx.cluster,
        found=ctx.found, verdict_tone=ctx.verdict_tone, verdict_issue=ctx.verdict_issue,
        unavailable=list(ctx.unavailable), prompt=ctx.prompt,
    )


@router.post(
    "/ai/resources/{kind}/{namespace}/{name}",
    response_model=AIAnalyzeOut,
    summary="Answer a question about a resource, grounded in server-read facts",
    dependencies=[
        Depends(_limit_model_calls),
    ],
)
async def analyze_resource(
    kind: str,
    namespace: str,
    name: str,
    payload: AIAnalyzeIn,
    request: Request,
    context: str | None = Query(default=None, description="集群（kubeconfig context）名"),
    uc: AIUseCases = Depends(ai_uc),
    k8s: KubernetesAdapter = Depends(k8s_repo),
    retrieval_uc: AIRetrievalUseCases = Depends(ai_retrieval_uc),
) -> AIAnalyzeOut:
    """就**一个资源**提问。证据由**后端**读集群组装 —— 与 GET 同一份。

    **`payload.log_lines` / `payload.context` / `payload.target_kind` 在这条
    路上不用**：证据只来自服务端组装的事实清单，客户端传来的伪造文本
    一个字节都不能进提示词 —— 否则「读不到就说读不到」全部作废，读者
    写一句「集群昨天 OOM 了」，模型就会把它当成事实往下编。

    对象不存在 → 404（GET 是 200 + `found:false`：读到列表但没有这个东西，
    对「看一眼」是事实，对「提问」是没证据可问）。顶层读不到 → 403/404/502，
    与 GET 同一个 `k8s_call` 口径。
    """
    _resource_kind_or_400(kind)
    namespace = _resource_namespace_or_400(namespace)
    ctx = await k8s_call(
        build_resource_context(k8s, kind, namespace, name, cluster=context or ""),
        what=f"查询 {kind}",
    )
    if not ctx.found:
        raise HTTPException(
            status_code=404,
            detail=f"{kind} {name} 不在命名空间 {namespace} —— 不能对不存在的对象提问",
        )
    # **服务端取证**：Service / Ingress 的事实清单答不了「为什么 502」—— 那要
    # 后端 Pod 的日志。给了 `retrieval` 就后端自己去取。
    budget = await uc.budget_for(payload.provider_id)
    retrieval_outcome = await _retrieval_or_400(
        uc, retrieval_uc, context or "", payload.retrieval, what="resource",
        browser_context=ctx.prompt, budget=budget,
    )
    try:
        result = await _abort_on_disconnect(request, uc.analyze_logs(
            payload.provider_id,
            ResourceRef(cluster=context or "", namespace=namespace,
                        kind=kind, name=name),
            [], payload.question, payload.scope,
            ctx.prompt, False,
            history=[(t.question, t.answer) for t in payload.history],
            retrieval_prompt=retrieval_outcome.prompt,
        ))
    except HTTPException:
        raise
    except LLMTimeoutError as e:
        raise _llm_failure(e) from e
    except LLMProviderError as e:
        raise _llm_failure(e) from e
    except (ValueError, LookupError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001 — SDK errors become a safe 502
        log.error("ai.analyze.resource.failed", error_type=type(e).__name__)
        raise _llm_failure(e) from e
    return AIAnalyzeOut(
        answer=result.answer, model=result.model, latency_ms=result.latency_ms,
        input_tokens=result.input_tokens, output_tokens=result.output_tokens,
        # 取证段也过同一条遮蔽链路；那份计数此前丢在 _retrieval_or_400 里。
        redacted_count=result.redacted_count + retrieval_outcome.redacted,
        denoised_count=result.denoised_count,
        truncated=result.truncated,
        # 取证覆盖事实也回给读者：模型知道证据不全，读者同样要知道。
        **retrieval_outcome.coverage(),
    )


@router.post(
    "/ai/resources/{kind}/{namespace}/{name}/stream",
    summary="Answer a question about a resource, streaming the answer",
    dependencies=[Depends(_limit_model_calls)],
)
async def analyze_resource_stream(
    kind: str,
    namespace: str,
    name: str,
    payload: AIAnalyzeIn,
    context: str | None = Query(default=None, description="集群（kubeconfig context）名"),
    uc: AIUseCases = Depends(ai_uc),
    k8s: KubernetesAdapter = Depends(k8s_repo),
    retrieval_uc: AIRetrievalUseCases = Depends(ai_retrieval_uc),
):
    """流式版资源提问。证据与 `POST /ai/resources/{kind}/{ns}/{name}` 完全同一份。

    证据在**开流之前**由后端读集群组装（与 GET 同一份实现）；对象不存在是
    404，顶层读不到是 403/502，都发生在流开始之前。
    """
    _resource_kind_or_400(kind)
    namespace = _resource_namespace_or_400(namespace)
    ctx = await k8s_call(
        build_resource_context(k8s, kind, namespace, name, cluster=context or ""),
        what=f"查询 {kind}",
    )
    if not ctx.found:
        raise HTTPException(
            status_code=404,
            detail=f"{kind} {name} 不在命名空间 {namespace} —— 不能对不存在的对象提问",
        )
    ref = ResourceRef(cluster=context or "", namespace=namespace, kind=kind, name=name)
    try:
        await uc.check_analyze(payload.provider_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    prepared = uc.prepare_evidence([], ctx.prompt)
    budget = await uc.budget_for(payload.provider_id)
    retrieval_outcome = await _retrieval_or_400(
        uc, retrieval_uc, context or "", payload.retrieval, what="resource-stream",
        browser_context=ctx.prompt, budget=budget,
    )

    async def event_gen() -> AsyncIterator[dict]:
        yield {
            "event": "evidence",
            "data": json.dumps(
                {"redacted_count": prepared.redacted_count + retrieval_outcome.redacted,
                 "masked_lines": {},
                 "denoised_count": 0, "collapsed": [], "budget_dropped": 0,
                 "line_truncated": _line_truncated(prepared.log_lines),
                 **retrieval_outcome.coverage()},
                ensure_ascii=False,
            ),
        }
        try:
            async for text in uc.analyze_stream(
                payload.provider_id, ref, [],
                payload.question, payload.scope,
                ctx.prompt, False, "",
                [(t.question, t.answer) for t in payload.history],
                retrieval_outcome.prompt,
            ):
                yield {"event": "delta", "data": json.dumps({"text": text}, ensure_ascii=False)}
        except LLMTimeoutError as exc:
            log.error("ai.analyze.resource.stream.timeout")
            yield {
                "event": "error",
                "data": json.dumps({"detail": _llm_failure(exc).detail}, ensure_ascii=False),
            }
        except Exception as exc:  # noqa: BLE001
            log.error(
                "ai.analyze.resource.stream.failed",
                error_type=type(exc).__name__,
                provider_code=getattr(exc, "code", ""),
            )
            yield {
                "event": "error",
                "data": json.dumps({"detail": _llm_failure(exc).detail}, ensure_ascii=False),
            }
        for frame in _tail_frames(uc):
            yield frame

    return EventSourceResponse(event_gen())


@router.post(
    "/ai/pods/{namespace}/{name}",
    response_model=AIAnalyzeOut,
    summary="Answer a question about one Pod, grounded in server-read Pod facts",
    dependencies=[Depends(_limit_model_calls)],
)
async def analyze_pod(
    namespace: str,
    name: str,
    payload: AIAnalyzeIn,
    request: Request,
    context: str | None = Query(default=None, description="集群（kubeconfig context）名"),
    uc: AIUseCases = Depends(ai_uc),
    k8s: KubernetesAdapter = Depends(k8s_repo),
    events: EventUseCases = Depends(event_uc),
    retrieval_uc: AIRetrievalUseCases = Depends(ai_retrieval_uc),
) -> AIAnalyzeOut:
    """就**一个 Pod** 提问 —— 证据由**后端**读集群组装。

    与 `/ai/nodes/{name}`、`/ai/resources/{kind}/{ns}/{name}` 同一条纪律：
    客户端在 body 里塞的 `log_lines` / `context` / `target_kind` **一个字节
    都不进提示词**。证据是服务端读出来的：

    - Pod 判定（`pod_verdict` —— 与 Pod 列表 / 详情**同一份**判定函数）；
    - 每个容器的 state / reason / 重启次数 / started_at；
    - Pod conditions（读不到就是读不到，不写成「没有条件」）；
    - 这个 Pod 的事件原文（`involved` 精确过滤，与 Pod 详情页事件页签同口径）。

    Pod 不存在 → 404；顶层读不到 → 403/502（`k8s_call`）。**「读不到」与
    「没有」不互相冒充。**
    """
    namespace = _resource_namespace_or_400(namespace)
    ctx = await k8s_call(
        build_pod_context(k8s, events, namespace, name, cluster=context or ""),
        what="查询 Pod",
    )
    # **服务端取证**：Pod 事实（判定 / 容器状态 / conditions / 事件原文）答不了
    # 「它为什么重启」—— 那要日志本身。给了 `retrieval` 就后端自己去取。
    budget = await uc.budget_for(payload.provider_id)
    retrieval_outcome = await _retrieval_or_400(
        uc, retrieval_uc, context or "", payload.retrieval, what="pod",
        browser_context=ctx.prompt, budget=budget,
    )
    try:
        result = await _abort_on_disconnect(request, uc.analyze_logs(
            payload.provider_id,
            ResourceRef(cluster=context or "", namespace=namespace,
                        kind="Pod", name=name),
            [], payload.question, payload.scope,
            ctx.prompt, False,
            history=[(t.question, t.answer) for t in payload.history],
            retrieval_prompt=retrieval_outcome.prompt,
        ))
    except HTTPException:
        raise
    except LLMTimeoutError as e:
        raise _llm_failure(e) from e
    except LLMProviderError as e:
        raise _llm_failure(e) from e
    except (ValueError, LookupError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001 — SDK errors become a safe 502
        log.error("ai.analyze.pod.failed", error_type=type(e).__name__)
        raise _llm_failure(e) from e
    return AIAnalyzeOut(
        answer=result.answer, model=result.model, latency_ms=result.latency_ms,
        input_tokens=result.input_tokens, output_tokens=result.output_tokens,
        # 取证段也过同一条遮蔽链路；那份计数此前丢在 _retrieval_or_400 里。
        redacted_count=result.redacted_count + retrieval_outcome.redacted,
        denoised_count=result.denoised_count,
        truncated=result.truncated,
        # 取证覆盖事实也回给读者：模型知道证据不全，读者同样要知道。
        **retrieval_outcome.coverage(),
    )


@router.post(
    "/ai/pods/{namespace}/{name}/stream",
    summary="Answer a question about one Pod, streaming the answer",
    dependencies=[Depends(_limit_model_calls)],
)
async def analyze_pod_stream(
    namespace: str,
    name: str,
    payload: AIAnalyzeIn,
    context: str | None = Query(default=None, description="集群（kubeconfig context）名"),
    uc: AIUseCases = Depends(ai_uc),
    k8s: KubernetesAdapter = Depends(k8s_repo),
    events: EventUseCases = Depends(event_uc),
    retrieval_uc: AIRetrievalUseCases = Depends(ai_retrieval_uc),
):
    """流式版 Pod 事实提问。证据与 `POST /ai/pods/{ns}/{name}` 完全同一份。

    SSE 协议与 `/ai/analyze/{ns}/{name}/stream` 一致：`evidence` → `delta`* →
    （可选）`usage` → `done`。provider 在开流前就校验，所以缺失 / 停用的模型
    是 400，而不是一条流到一半死掉。
    """
    namespace = _resource_namespace_or_400(namespace)
    ctx = await k8s_call(
        build_pod_context(k8s, events, namespace, name, cluster=context or ""),
        what="查询 Pod",
    )
    ref = ResourceRef(cluster=context or "", namespace=namespace,
                      kind="Pod", name=name)
    try:
        await uc.check_analyze(payload.provider_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    # 这条路没有日志行（Pod 事实是结构化的），但事实清单**照样过遮蔽** ——
    # kubelet 的 message、事件原文里都可能有凭据。所以 `evidence` 帧里的
    # `redacted_count` 必须是真数，不能填 0：那是读者唯一能核对的数。
    # `masked_lines` / `collapsed` 是日志行的坐标系，这里如实为空。
    prepared = uc.prepare_evidence([], ctx.prompt)
    # 与非流式那条路同一份取证（Pod 事实答不了「为什么重启」—— 那要日志）。
    budget = await uc.budget_for(payload.provider_id)
    retrieval_outcome = await _retrieval_or_400(
        uc, retrieval_uc, context or "", payload.retrieval, what="pod-stream",
        browser_context=ctx.prompt, budget=budget,
    )

    async def event_gen() -> AsyncIterator[dict]:
        yield {
            "event": "evidence",
            "data": json.dumps(
                {"redacted_count": prepared.redacted_count + retrieval_outcome.redacted,
                 "masked_lines": {},
                 "denoised_count": 0, "collapsed": [], "budget_dropped": 0,
                 "line_truncated": _line_truncated(prepared.log_lines),
                 # 取证覆盖事实也要到读者面前（此前只在给模型的 prompt 里）。
                 **retrieval_outcome.coverage()},
                ensure_ascii=False,
            ),
        }
        try:
            async for text in uc.analyze_stream(
                payload.provider_id, ref, [],
                payload.question, payload.scope,
                ctx.prompt, False, "",
                [(t.question, t.answer) for t in payload.history],
                retrieval_outcome.prompt,
            ):
                yield {"event": "delta", "data": json.dumps({"text": text}, ensure_ascii=False)}
        except LLMTimeoutError as exc:
            log.error("ai.analyze.pod.stream.timeout")
            yield {
                "event": "error",
                "data": json.dumps({"detail": _llm_failure(exc).detail}, ensure_ascii=False),
            }
        except Exception as exc:  # noqa: BLE001
            log.error(
                "ai.analyze.pod.stream.failed",
                error_type=type(exc).__name__,
                provider_code=getattr(exc, "code", ""),
            )
            yield {
                "event": "error",
                "data": json.dumps({"detail": _llm_failure(exc).detail}, ensure_ascii=False),
            }
        for frame in _tail_frames(uc):
            yield frame

    return EventSourceResponse(event_gen())


@router.post(
    "/ai/analyze-snippet",
    response_model=AIAnalyzeOut,
    summary="Analyse a pasted log snippet that belongs to no Pod",
    dependencies=[Depends(_limit_model_calls)],
)
async def analyze_snippet(
    payload: AISnippetIn,
    request: Request,
    uc: AIUseCases = Depends(ai_uc),
    retrieval_uc: AIRetrievalUseCases = Depends(ai_retrieval_uc),
):
    """分析一段粘贴进来的日志片段。

    与 Pod 分析同一条遮蔽 / 降噪 / 预算链路。片段不属于任何集群对象，
    所以 prompt 的头写 `# Pasted log snippet` —— 不说清来源，模型会把
    它当成某个 Pod 的输出，甚至去猜 Pod 名。

    不带 `evidence_window`（读者粘贴的文本没有容器实例可言），也不做
    `target_kind` 校验（没有对象）。
    """
    if not payload.log_lines and not payload.context.strip():
        raise HTTPException(
            status_code=400,
            detail="没有证据可分析 —— 至少要有一段日志或文本",
        )
    ref = ResourceRef(cluster="", namespace="", kind="Snippet", name="snippet")
    # 粘贴的片段来自工单 / 聊天记录，读者常常想拿集群里**现在的**日志对照着看。
    # 这条路没有 `context`（集群名）参数 —— 片段不属于任何集群对象，取证用
    # 当前生效的那个 context。
    budget = await uc.budget_for(payload.provider_id)
    retrieval_outcome = await _retrieval_or_400(
        uc, retrieval_uc, "", payload.retrieval, what="snippet",
        browser_lines=payload.log_lines, browser_context=payload.context,
        budget=budget, explicit_selection=payload.explicit_selection,
    )
    try:
        result = await _abort_on_disconnect(request, uc.analyze_logs(
            payload.provider_id, ref, payload.log_lines, payload.question,
            payload.scope, payload.context, True,
            history=[(t.question, t.answer) for t in payload.history],
            explicit_selection=payload.explicit_selection,
            retrieval_prompt=retrieval_outcome.prompt,
        ))
    except HTTPException:
        raise
    except LLMTimeoutError as e:
        raise _llm_failure(e) from e
    except LLMProviderError as e:
        raise _llm_failure(e) from e
    except (ValueError, LookupError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001 — SDK errors become a safe 502
        log.error("ai.analyze.snippet.failed", error_type=type(e).__name__)
        raise _llm_failure(e) from e
    return AIAnalyzeOut(
        answer=result.answer, model=result.model, latency_ms=result.latency_ms,
        input_tokens=result.input_tokens, output_tokens=result.output_tokens,
        # 取证段也过同一条遮蔽链路；那份计数此前丢在 _retrieval_or_400 里。
        redacted_count=result.redacted_count + retrieval_outcome.redacted,
        denoised_count=result.denoised_count,
        budget_dropped=result.budget_dropped,
        line_truncated=result.line_truncated,
        truncated=result.truncated,
        **retrieval_outcome.coverage(),
    )


@router.post(
    "/ai/analyze-snippet/stream",
    summary="Analyse a pasted log snippet, streaming the answer",
    dependencies=[Depends(_limit_model_calls)],
)
async def analyze_snippet_stream(
    payload: AISnippetIn,
    uc: AIUseCases = Depends(ai_uc),
    retrieval_uc: AIRetrievalUseCases = Depends(ai_retrieval_uc),
):
    """流式版粘贴片段分析。SSE 协议与 `/ai/analyze/{ns}/{name}/stream` 一致。"""
    if not payload.log_lines and not payload.context.strip():
        raise HTTPException(
            status_code=400,
            detail="没有证据可分析 —— 至少要有一段日志或文本",
        )
    ref = ResourceRef(cluster="", namespace="", kind="Snippet", name="snippet")
    try:
        await uc.check_analyze(payload.provider_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    budget = await uc.budget_for(payload.provider_id)
    bounded = uc._bounded(payload.log_lines, payload.explicit_selection)
    offset0 = max(0, len(payload.log_lines) - len(bounded))
    window, budget_dropped = uc.fit_budget(
        bounded, payload.explicit_selection, budget=budget,
    )
    # 同 `/ai/analyze/.../stream`：keep_head 时保留的行从第 0 行开始。
    offset = 0 if payload.explicit_selection else offset0 + budget_dropped
    redacted = prepare_evidence(window, payload.context)
    masked_lines = {
        str(offset + i): new
        for i, (old, new) in enumerate(zip(window, redacted.log_lines))
        if old != new
    }
    prepared = uc.prepare_evidence(window, payload.context)
    collapsed = [[offset + idx, count] for idx, count in prepared.collapsed]
    retrieval_outcome = await _retrieval_or_400(
        uc, retrieval_uc, "", payload.retrieval, what="snippet-stream",
        browser_lines=payload.log_lines, browser_context=payload.context,
        budget=budget, explicit_selection=payload.explicit_selection,
    )

    async def event_gen() -> AsyncIterator[dict]:
        yield {
            "event": "evidence",
            "data": json.dumps(
                {
                    # 取证段也过同一条遮蔽链路；那份计数此前丢在
                    # _retrieval_or_400 里，读者唯一能核对的数少了它。
                    "redacted_count": prepared.redacted_count + retrieval_outcome.redacted,
                    "masked_lines": masked_lines,
                    "denoised_count": prepared.denoised_count,
                    "collapsed": collapsed,
                    "budget_dropped": budget_dropped,
                    # 单行被 token 预算截断（` …[truncated]`）—— 行数没变，
                    # `budget_dropped` 是 0，不给这个标志读者就看不到任何提示。
                    "line_truncated": _line_truncated(prepared.log_lines),
                    # 取证覆盖事实也要到读者面前（此前只在给模型的 prompt 里）。
                    **retrieval_outcome.coverage(),
                },
                ensure_ascii=False,
            ),
        }
        try:
            async for text in uc.analyze_stream(
                payload.provider_id, ref, payload.log_lines,
                payload.question, payload.scope,
                payload.context, True,
                "",
                [(t.question, t.answer) for t in payload.history],
                retrieval_outcome.prompt,
                explicit_selection=payload.explicit_selection,
            ):
                yield {"event": "delta", "data": json.dumps({"text": text}, ensure_ascii=False)}
        except LLMTimeoutError as exc:
            log.error("ai.analyze.snippet.stream.timeout")
            yield {
                "event": "error",
                "data": json.dumps({"detail": _llm_failure(exc).detail}, ensure_ascii=False),
            }
        except Exception as exc:  # noqa: BLE001
            log.error(
                "ai.analyze.snippet.stream.failed",
                error_type=type(exc).__name__,
                provider_code=getattr(exc, "code", ""),
            )
            yield {
                "event": "error",
                "data": json.dumps({"detail": _llm_failure(exc).detail}, ensure_ascii=False),
            }
        for frame in _tail_frames(uc):
            yield frame

    return EventSourceResponse(event_gen())


@router.post(
    "/ai/analyze/{namespace}/{name}",
    response_model=AIAnalyzeOut,
    summary="Answer a question about a Pod or a workload's Pods, grounded in evidence",
    dependencies=[
        Depends(_limit_model_calls),
    ],
)
async def analyze_logs(
    namespace: str,
    name: str,
    payload: AIAnalyzeIn,
    request: Request,
    context: str | None = None,
    uc: AIUseCases = Depends(ai_uc),
    retrieval_uc: AIRetrievalUseCases = Depends(ai_retrieval_uc),
):
    """带着证据问一个 Pod —— 或一个工作负载的几个 Pod —— 的问题。

    证据有两种形态：`log_lines`（日志行）与 `context`（事件原文等）。
    至少要有一份 —— 两份都空的话，模型只能凭问题里的字编答案，而那正是
    这个产品要避免的（「关于集群的假事实」）。

    **服务端取证**（`payload.retrieval`）：给了就**后端自己去集群取**这份
    证据 —— 条件由读者给，执行由服务端做，模型不参与决定检索什么。
    """
    if not payload.log_lines and not payload.context.strip() and not payload.retrieval:
        raise HTTPException(
            status_code=400,
            detail="没有证据可分析 —— 至少要有一段日志、一份事件原文，或一次服务端取证",
        )
    ref = ResourceRef(
        cluster=context or "", namespace=namespace,
        kind=_target_kind(payload.target_kind), name=name,
    )
    budget = await uc.budget_for(payload.provider_id)
    retrieval_outcome = await _retrieval_or_400(
        uc, retrieval_uc, context or "", payload.retrieval, what="analyze",
        browser_lines=payload.log_lines, browser_context=payload.context,
        budget=budget, explicit_selection=payload.explicit_selection,
    )
    try:
        result = await _abort_on_disconnect(request, uc.analyze_logs(
            payload.provider_id, ref, payload.log_lines, payload.question,
            payload.scope, payload.context, True,
            payload.evidence_window,
            [(t.question, t.answer) for t in payload.history],
            retrieval_outcome.prompt,
            explicit_selection=payload.explicit_selection,
        ))
    except HTTPException:
        raise
    except LLMTimeoutError as e:
        raise _llm_failure(e) from e
    except LLMProviderError as e:
        raise _llm_failure(e) from e
    except (ValueError, LookupError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001 — SDK errors become a safe 502
        log.error("ai.analyze.failed", error_type=type(e).__name__)
        raise _llm_failure(e) from e
    return AIAnalyzeOut(
        answer=result.answer, model=result.model, latency_ms=result.latency_ms,
        input_tokens=result.input_tokens, output_tokens=result.output_tokens,
        # 取证段也过同一条遮蔽链路；那份计数此前丢在 _retrieval_or_400 里。
        redacted_count=result.redacted_count + retrieval_outcome.redacted,
        denoised_count=result.denoised_count,
        budget_dropped=result.budget_dropped,
        line_truncated=result.line_truncated,
        truncated=result.truncated,
        **retrieval_outcome.coverage(),
    )


@router.post(
    "/ai/analyze/{namespace}/{name}/stream",
    summary="Answer a question about a Pod or a workload's Pods, streaming the answer",
    dependencies=[
        # 同 /ai/analyze：模型调用有预算。
        Depends(_limit_model_calls),
    ],
)
async def analyze_stream(
    namespace: str,
    name: str,
    payload: AIAnalyzeIn,
    context: str | None = None,
    uc: AIUseCases = Depends(ai_uc),
    retrieval_uc: AIRetrievalUseCases = Depends(ai_retrieval_uc),
):
    """The same answer as `/ai/analyze`, delivered token by token.

    A 500-line analysis regularly runs past the provider's hard timeout;
    streamed, the reader keeps what the model already wrote instead of
    losing the whole answer. The provider is checked before the response
    starts, so a missing or disabled provider is a 400 rather than a
    stream that dies halfway through.

    **服务端取证**（`payload.retrieval`）：与 `/ai/analyze` 同一条路 ——
    取证在**开流之前**做完，所以读集群失败是 400/502 而不是一条开了头
    才死的流。
    """
    if not payload.log_lines and not payload.context.strip() and not payload.retrieval:
        raise HTTPException(
            status_code=400,
            detail="没有证据可分析 —— 至少要有一段日志、一份事件原文，或一次服务端取证",
        )
    ref = ResourceRef(
        cluster=context or "", namespace=namespace,
        kind=_target_kind(payload.target_kind), name=name,
    )
    try:
        await uc.check_analyze(payload.provider_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    # 取证在**开流之前**做完 —— 读集群失败要是一个能说清的状态码，而不是
    # 一条开了头才死的流。
    budget = await uc.budget_for(payload.provider_id)
    retrieval_outcome = await _retrieval_or_400(
        uc, retrieval_uc, context or "", payload.retrieval, what="analyze-stream",
        browser_lines=payload.log_lines, browser_context=payload.context,
        budget=budget, explicit_selection=payload.explicit_selection,
    )

    # 遮蔽在流开始前做，因为**遮蔽了几处、哪几行变了**要先告诉读者。
    # 幂等，所以 `uc.analyze_stream` 内部再算一次不会翻倍。
    #
    # 索引的坐标系是**客户端发来的那份列表**（它知道自己在第几行发出去的）。
    # 发送上限是 500 行，且 token 预算可能再从前面裁掉若干行 —— `_bounded`
    # 与 `fit_budget` 都在用例里跑同一份逻辑。先用偏移量把界内行的编号对
    # 上去，不然行号会整体错位。
    bounded = uc._bounded(payload.log_lines, payload.explicit_selection)
    offset0 = max(0, len(payload.log_lines) - len(bounded))
    window, budget_dropped = uc.fit_budget(
        bounded, payload.explicit_selection, budget=budget,
    )
    # keep_head（显式选中）时裁掉的是**尾部**，保留下来的行从客户端列表的
    # 第 0 行开始 —— 偏移量不是 offset0 + budget_dropped。不区分的话，
    # 模型收到的是头部，而 masked_lines / collapsed 的坐标全指向尾部窗口。
    offset = 0 if payload.explicit_selection else offset0 + budget_dropped
    # 先把遮蔽算出来：**它的行数与传入的一致**，所以 `zip` 不会错位
    # （降噪会折行，折过的列表再与 `window` zip 就会把后一行对到前一行）。
    # 这一次不开降噪（纯遮蔽）—— 幂等，所以与下面那次降噪后的遮蔽一致。
    redacted = prepare_evidence(window, payload.context)
    masked_lines = {
        str(offset + i): new
        for i, (old, new) in enumerate(zip(window, redacted.log_lines))
        if old != new
    }
    # 降噪在服务端做：折叠重复行是「发给模型的行数」这条路的一部分，客户端
    # 能改自己的那份，但改不了服务端实际送出去的那份。坐标一起发回去 ——
    # 折叠之后模型引用的第 3 行在原文里已经不是第 3 行（见 log_denoise.py）。
    prepared = uc.prepare_evidence(window, payload.context)
    # `collapsed` 的坐标与 `masked_lines` 同一套（客户端列表里的下标）。
    collapsed = [
        [offset + idx, count] for idx, count in prepared.collapsed
    ]

    async def event_gen() -> AsyncIterator[dict]:
        # 先发坐标，再发答案：角标的坐标系必须已经就位。
        yield {
            "event": "evidence",
            "data": json.dumps(
                {
                    # 取证段也过同一条遮蔽链路；那份计数此前丢在
                    # _retrieval_or_400 里，读者唯一能核对的数少了它。
                    "redacted_count": prepared.redacted_count + retrieval_outcome.redacted,
                    "masked_lines": masked_lines,
                    "denoised_count": prepared.denoised_count,
                    "collapsed": collapsed,
                    "budget_dropped": budget_dropped,
                    # 单行被 token 预算截断（` …[truncated]`）—— 行数没变，
                    # `budget_dropped` 是 0，不给这个标志读者就看不到任何提示。
                    "line_truncated": _line_truncated(prepared.log_lines),
                    # 取证覆盖事实也要到读者面前（此前只在给模型的 prompt 里）。
                    **retrieval_outcome.coverage(),
                },
                ensure_ascii=False,
            ),
        }
        try:
            async for text in uc.analyze_stream(
                payload.provider_id, ref, payload.log_lines,
                payload.question, payload.scope,
                payload.context, True,
                payload.evidence_window,
                [(t.question, t.answer) for t in payload.history],
                retrieval_outcome.prompt,
                explicit_selection=payload.explicit_selection,
            ):
                yield {"event": "delta", "data": json.dumps({"text": text}, ensure_ascii=False)}
        except LLMTimeoutError as exc:
            log.error("ai.analyze.stream.timeout")
            yield {
                "event": "error",
                "data": json.dumps({"detail": _llm_failure(exc).detail}, ensure_ascii=False),
            }
        except Exception as exc:  # noqa: BLE001
            # In-band and safe: a provider exception can carry the request
            # payload (log lines!) or a key; only the categorized detail leaves.
            log.error(
                "ai.analyze.stream.failed",
                error_type=type(exc).__name__,
                provider_code=getattr(exc, "code", ""),
            )
            yield {
                "event": "error",
                "data": json.dumps({"detail": _llm_failure(exc).detail}, ensure_ascii=False),
            }
        for frame in _tail_frames(uc):
            yield frame

    return EventSourceResponse(event_gen())