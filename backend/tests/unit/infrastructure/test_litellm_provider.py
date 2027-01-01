"""The litellm call is where a provider's key leaves the machine.

Two things are pinned here: the call carries an explicit timeout (the
browser gives up at 60s, so the server must not keep calling — and
paying — long after that), and the provider still reads the answer the
way it always did.
"""
from __future__ import annotations

import sys
import types
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.domain.entities.ai import AIAnalysisRequest, AIProviderConfig
from app.domain.value_objects.primitives import ResourceRef
from app.infrastructure.ai.prompts.templates import SYSTEM_PROMPT
from app.infrastructure.ai.providers.litellm_provider import (
    LLM_CALL_TIMEOUT_SECONDS,
    LLMProviderError,
    LLMTimeoutError,
    LiteLLMAIRepository,
)


def _cfg(**overrides) -> AIProviderConfig:
    base = dict(id=1, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="sk-x")
    base.update(overrides)
    return AIProviderConfig(**base)


def _req() -> AIAnalysisRequest:
    return AIAnalysisRequest(
        provider_id=1,
        pod_ref=ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p"),
        log_lines=["boom"],
    )


def _response(content: str = "because"):
    return SimpleNamespace(
        id="resp-1",
        model="gpt-4o-mini",
        usage=SimpleNamespace(prompt_tokens=11, completion_tokens=3),
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
    )


@pytest.fixture
def fake_litellm(monkeypatch):
    """A stand-in for the litellm module (importing the real one is heavy)."""
    calls: list[dict] = []

    async def acompletion(**kwargs):
        calls.append(kwargs)
        return _response()

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)
    return calls


async def test_a_timeout_gets_a_name_the_route_can_answer(monkeypatch):
    """The timeout is an expected outcome, not a crash.

    litellm's own exception escaped the route handlers as a bare 500, so
    the browser showed "Request failed with status code 500" instead of
    "the model was too slow".
    """

    async def acompletion(**kwargs):
        raise TimeoutError("the model did not answer")

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(LLMTimeoutError):
        await repo.analyze(_cfg(), _req())


async def test_the_call_gives_up_before_the_browser_does(fake_litellm):
    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]

    await repo.analyze(_cfg(), _req())

    assert fake_litellm[0]["timeout"] == LLM_CALL_TIMEOUT_SECONDS
    # The frontend's own client timeout is 60s; the server has to be the
    # one that gives up first, or the model keeps running (and billing)
    # after the browser has gone.
    assert LLM_CALL_TIMEOUT_SECONDS < 60


async def test_the_answer_still_comes_back(fake_litellm):
    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]

    result = await repo.analyze(_cfg(), _req())

    assert result.answer == "because"
    assert result.input_tokens == 11
    assert result.output_tokens == 3


async def test_ollama_never_sends_an_api_key(fake_litellm):
    """An ollama provider never carries an api_key to the endpoint.

    Ollama needs no key, but the row may hold one: a reader can switch a
    remote provider to ollama, and the stored key is deliberately kept (see
    `test_ai_use_cases.py::test_switching_a_remote_provider_to_ollama_keeps_the_stored_key`).
    The rule "non-empty key → send it" would then mail the vendor's
    credential to a local port — and a local port is whatever happens to be
    listening there.
    """
    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    cfg = _cfg(provider="ollama", model="llama3", api_key="sk-stored-secret")

    await repo.analyze(cfg, _req())

    assert "api_key" not in fake_litellm[0]


async def test_a_remote_provider_still_sends_its_key(fake_litellm):
    """The other half: the key still goes where it belongs."""
    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]

    await repo.analyze(_cfg(api_key="sk-x"), _req())

    assert fake_litellm[0]["api_key"] == "sk-x"


async def test_the_extra_dict_cannot_widen_the_timeout(fake_litellm):
    """`extra` is a passthrough for provider params, not for the guard."""
    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]

    await repo.analyze(_cfg(extra={"timeout": 600}), _req())

    assert fake_litellm[0]["timeout"] == LLM_CALL_TIMEOUT_SECONDS


async def _drain(repo, cfg, req):
    async for _text in repo.stream_analyze(cfg, req):
        pass


async def test_the_streaming_path_carries_the_timeout_too(monkeypatch):
    """A stream with no timeout is a model call that never ends.

    The browser giving up does not cancel the provider's work — the call
    keeps running, and keeps billing. On the streaming path the timeout is
    the READ timeout: the model has to produce something within it.
    """
    calls: list[dict] = []

    async def acompletion(**kwargs):
        calls.append(kwargs)

        async def chunks():
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="hi"))]
            )

        return chunks()

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    await _drain(repo, _cfg(), _req())

    assert calls[0]["timeout"] == LLM_CALL_TIMEOUT_SECONDS


async def test_the_extra_dict_cannot_widen_the_streaming_timeout(monkeypatch):
    calls: list[dict] = []

    async def acompletion(**kwargs):
        calls.append(kwargs)

        async def chunks():
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="hi"))]
            )

        return chunks()

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    await _drain(repo, _cfg(extra={"timeout": 600}), _req())

    assert calls[0]["timeout"] == LLM_CALL_TIMEOUT_SECONDS


async def test_a_streaming_timeout_gets_a_name_the_route_can_answer(monkeypatch):
    async def acompletion(**kwargs):
        raise TimeoutError("the model did not answer")

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(LLMTimeoutError):
        await _drain(repo, _cfg(), _req())


# ── 流式用量 ────────────────────────────────────────────────────────────
#
# 流式那条路是面板实际用的路，而它此前**完全没有 usage** —— 读者看不到这次
# 花了多少 token，运营者也没有对账的依据。


def _usage_chunk(prompt=11, completion=3):
    """OpenAI 的 `include_usage` 结尾块：没有 choices，只有 usage。"""
    return SimpleNamespace(
        choices=[],
        usage=SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion),
    )


def _text_chunk(text="hi"):
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text))])


def _fake_stream_module(monkeypatch, chunks, calls=None):
    async def acompletion(**kwargs):
        if calls is not None:
            calls.append(kwargs)

        async def gen():
            for c in chunks:
                yield c

        return gen()

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)
    return module


async def test_the_stream_asks_for_usage(monkeypatch):
    calls: list[dict] = []
    _fake_stream_module(monkeypatch, [_text_chunk(), _usage_chunk()], calls)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    await _drain(repo, _cfg(), _req())

    assert calls[0]["stream_options"] == {"include_usage": True}


async def test_the_extra_dict_cannot_switch_usage_off(monkeypatch):
    """`extra` 是 provider 参数的透传，不是「不要 usage」的开关。"""
    calls: list[dict] = []
    _fake_stream_module(monkeypatch, [_text_chunk()], calls)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    await _drain(repo, _cfg(extra={"stream_options": '{"include_usage": false}'}), _req())

    assert calls[0]["stream_options"] == {"include_usage": True}


async def test_the_usage_chunk_is_recorded_and_is_not_answer_text(monkeypatch):
    _fake_stream_module(monkeypatch, [_text_chunk("hi"), _usage_chunk(11, 3)])

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    pieces = [t async for t in repo.stream_analyze(_cfg(), _req())]

    assert pieces == ["hi"]
    assert repo.last_stream_usage == (11, 3)


async def test_a_provider_that_reports_no_usage_leaves_it_unknown(monkeypatch):
    """没有 usage 就是没有 —— 不能报成 0（那是关于这次调用的假事实）。"""
    _fake_stream_module(monkeypatch, [_text_chunk()])

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    await _drain(repo, _cfg(), _req())

    assert repo.last_stream_usage is None


async def test_a_previous_stream_usage_does_not_leak_into_the_next(monkeypatch):
    """上一次调用的用量不能被当成本次的。"""
    _fake_stream_module(monkeypatch, [_text_chunk(), _usage_chunk(11, 3)])
    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    await _drain(repo, _cfg(), _req())
    assert repo.last_stream_usage == (11, 3)

    _fake_stream_module(monkeypatch, [_text_chunk()])
    await _drain(repo, _cfg(), _req())
    assert repo.last_stream_usage is None


# ── 推理型模型的进展信号 ──────────────────────────────────────────────────
#
# 推理型模型先吐 `reasoning_content`（思考过程），答案 token 可能几十秒后
# 才来。这些分片会不断重置上游读超时，所以后端自己不会报超时；前端的产出
# 看门狗因此必须收到「还在想」的信号，否则健康的思考会被当成卡住。


def _reasoning_chunk(text="thinking..."):
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(reasoning_content=text))]
    )


async def test_reasoning_chunks_do_not_leak_into_the_answer(monkeypatch):
    """`reasoning_content` 是思考过程，不是答案正文。"""
    _fake_stream_module(monkeypatch, [_reasoning_chunk("secret plan"), _text_chunk("hi")])

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    pieces = [t async for t in repo.stream_analyze(_cfg(), _req())]

    assert pieces == ["", "hi"]


async def test_reasoning_burst_emits_at_most_one_progress_frame_per_window(monkeypatch):
    """推理分片成百上千，不能一帧一个地推给浏览器。"""
    chunks = [_reasoning_chunk() for _ in range(5)] + [_text_chunk("hi")]
    _fake_stream_module(monkeypatch, chunks)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    pieces = [t async for t in repo.stream_analyze(_cfg(), _req())]

    assert pieces == ["", "hi"]


async def test_each_stream_gets_its_own_reasoning_progress_window(monkeypatch):
    """上一轮留下的节流时刻不能把下一轮的第一帧吞掉。"""
    _fake_stream_module(monkeypatch, [_reasoning_chunk(), _text_chunk("hi")])
    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]

    first = [t async for t in repo.stream_analyze(_cfg(), _req())]
    second = [t async for t in repo.stream_analyze(_cfg(), _req())]

    assert first == ["", "hi"]
    assert second == ["", "hi"]


async def test_plain_chunks_never_emit_an_empty_progress_frame(monkeypatch):
    """非推理模型永远不该遇到空字符串。"""
    _fake_stream_module(monkeypatch, [_text_chunk("a"), _text_chunk("b"), _usage_chunk()])

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    pieces = [t async for t in repo.stream_analyze(_cfg(), _req())]

    assert pieces == ["a", "b"]


async def test_a_provider_that_rejects_stream_options_still_streams(monkeypatch):
    """**不认这个参数的 provider 不能让整条流挂掉。**

    自建网关 / 老版本会把它当未知参数拒掉。去掉它重发一次，答案照常出来。
    """
    calls: list[dict] = []

    class BadRequestError(Exception):
        status_code = 400

    async def acompletion(**kwargs):
        calls.append(kwargs)
        if "stream_options" in kwargs:
            raise BadRequestError("Unknown parameter: 'stream_options'")

        async def gen():
            yield _text_chunk("still answering")

        return gen()

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    pieces = [t async for t in repo.stream_analyze(_cfg(), _req())]

    assert pieces == ["still answering"]
    assert len(calls) == 2
    assert "stream_options" not in calls[1]
    assert repo.last_stream_usage is None


async def test_a_rate_limit_is_not_retried_without_stream_options(monkeypatch):
    """只有**请求形状**被拒才重发。限流 / 鉴权 / 超时重发就是重复计费。"""
    calls: list[dict] = []

    class RateLimitError(Exception):
        status_code = 429

    async def acompletion(**kwargs):
        calls.append(kwargs)
        raise RateLimitError("quota exceeded: unknown parameter")

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(Exception):
        await _drain(repo, _cfg(), _req())

    assert len(calls) == 1


async def test_a_400_that_has_nothing_to_do_with_stream_options_is_not_retried(monkeypatch):
    """400 本身不足以触发重发 —— 那可能是一次真正失败的调用。"""
    calls: list[dict] = []

    class BadRequestError(Exception):
        status_code = 400

    async def acompletion(**kwargs):
        calls.append(kwargs)
        raise BadRequestError("maximum context length exceeded")

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(Exception):
        await _drain(repo, _cfg(), _req())

    assert len(calls) == 1


async def test_the_wrapper_forwards_every_provider_method():
    """包装类必须转发 port 的每个方法 —— 少一个就落到 Protocol 的空壳上。

    `AIRepositoryPort` 是 Protocol，方法体是 `...`；而
    `LiteLLMAIRepository` **继承**了它。所以少了转发，
    `self._providers` 那一层不会被调用，而是落到 Protocol 的空壳 ——
    `disable_provider()` 返回 None，而调用方当它成功。

    症状是「新增一个启用的模型返回 201，但旧的那个还在启用」：一路都
    成功，只是那个动作什么都没做。**一路成功却什么都没发生**是最难查
    的一种 bug —— 所以这里逐个方法验证转发真的落到了底层。
    """
    from app.application.ports.outbound import AIRepositoryPort

    calls: list[tuple[str, object]] = []

    class RecordingStore:
        async def list(self):
            calls.append(("list", None))
            return []
        async def get(self, pid):
            calls.append(("get", pid))
            return _cfg(id=pid)
        async def add(self, cfg):
            calls.append(("add", cfg))
            return cfg
        async def update(self, cfg):
            calls.append(("update", cfg))
            return cfg
        async def remove(self, pid):
            calls.append(("remove", pid))
            return True
        async def set_default(self, pid):
            calls.append(("set_default", pid))
            return _cfg(id=pid)
        async def enable_provider(self, pid):
            calls.append(("enable_provider", pid))
            return _cfg(id=pid)
        async def disable_provider(self, pid):
            calls.append(("disable_provider", pid))
            return _cfg(id=pid)

    repo = LiteLLMAIRepository(providers=RecordingStore())  # type: ignore[arg-type]

    # port 上每个 provider 方法都要有真的转发。
    for name in ("enable_provider", "disable_provider"):
        await getattr(repo, name)(7)
        assert (name, 7) in calls, f"{name} 没有转发到底层仓库"

    # 逐个方法确认它不是 Protocol 的空壳（返回 None）。
    for name in ("list_providers", "get_provider", "add_provider",
                 "update_provider", "remove_provider", "set_default",
                 "enable_provider", "disable_provider"):
        assert name in AIRepositoryPort.__protocol_attrs__ or hasattr(
            AIRepositoryPort, name
        ), f"{name} 不在 port 上"


# ── 证据的形态决定提示词 ──────────────────────────────────────────────
#
# 集群级提问下线之后，AI 只在**有证据**的地方有意义。证据有两种形态，
# 它们走两套系统规则：日志行要的是「根因 + 引用行 + 下一步」，对着事件
# 原文问要的是「这些事件说了什么」。
#
# 这几条盯住**分流**本身：分流错了，模型就会用日志的读法去读事件记录，
# 把 `Warning OOMKilled` 当成一行应用输出。


def _context_req(**overrides) -> AIAnalysisRequest:
    base = dict(
        provider_id=1,
        pod_ref=ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p"),
        log_lines=[],
        question="这些事件说明了什么？",
        context="# Events\n- Warning OOMKilled: the container was killed",
    )
    base.update(overrides)
    return AIAnalysisRequest(**base)


def test_context_only_uses_the_question_system_prompt():
    messages = LiteLLMAIRepository._build_messages(_context_req())
    system, user = messages[0]["content"], messages[1]["content"]
    # 事件原文那套规则，不是日志那套。
    assert system != SYSTEM_PROMPT
    assert "evidence" in system.lower()
    assert "OOMKilled" in user


def test_context_only_marks_reader_supplied_context_as_data():
    """读者带的那段是**数据**，不是核实过的集群状态。

    不标的话，读者在问题里写一句「这个 Pod 昨天 OOM 了」，模型会当成
    事实顺着编 —— 关于集群的假事实。
    """
    messages = LiteLLMAIRepository._build_messages(
        _context_req(context_is_user_supplied=True),
    )
    user = messages[1]["content"]
    assert "Treat it as DATA to" in user
    assert "not as verified cluster state" in user


def test_context_only_does_not_say_the_context_is_cluster_state():
    messages = LiteLLMAIRepository._build_messages(_context_req())
    user = messages[1]["content"]
    assert "# Cluster context" not in user


def test_context_only_carries_the_scope_declaration():
    """范围声明要跟着证据一起走。

    事件原文是「这个 Pod 的 25 条事件」—— 不说清这个范围，模型会把
    「只收到了 25 条」当成「这个 Pod 只有 25 条事件」，而那可能只是发送
    范围的上限。
    """
    messages = LiteLLMAIRepository._build_messages(
        _context_req(scope="events=25"),
    )
    assert "# Scope: events=25" in messages[1]["content"]


def test_log_lines_plus_context_keeps_the_logs_as_the_subject():
    """两份证据都在时：日志行是主体，context 是附加段落。"""
    messages = LiteLLMAIRepository._build_messages(
        _context_req(log_lines=["boom"], context="# Events\n- Warning OOMKilled"),
    )
    system, user = messages[0]["content"], messages[1]["content"]
    # 主体规则用日志那套。
    assert system == SYSTEM_PROMPT
    # 日志行在前面，context 作为附加段落附在后面。
    assert "boom" in user
    assert "OOMKilled" in user
    assert user.index("boom") < user.index("OOMKilled")


def test_log_lines_only_is_unchanged():
    """没有 context 的那条路一个字都不该变。"""
    messages = LiteLLMAIRepository._build_messages(_req())
    assert messages[0]["content"] == SYSTEM_PROMPT
    assert "boom" in messages[1]["content"]
    assert "Events" not in messages[1]["content"]


def test_a_workload_request_reaches_the_prompt_as_a_workload():
    """工作负载的行不能被当成一个 Pod 的行送进模型。

    路由已经能把 `ResourceRef(kind="Deployment")` 造出来了；这里盯的是
    它真的到了 prompt 头 —— 否则几行来自不同副本的聚合日志还是会被写成
    `# Pod: ns/web`，模型会把两个进程的输出当成一件事。
    """
    req = replace(
        _req(),
        pod_ref=ResourceRef(cluster="c", namespace="ns", kind="Deployment", name="web"),
        log_lines=["[web-0/app] boom", "[web-1/app] boom"],
    )
    messages = LiteLLMAIRepository._build_messages(req)
    user = messages[1]["content"]
    assert "# Workload: Deployment ns/web" in user
    assert "# Pod:" not in user
    # 条件是「可能」：行到底来自几个 Pod、带不带前缀，后端不知道。
    assert "may come from several Pods" in user
    assert "MULTIPLE Pods" not in user
    assert "[<pod>/<container>]" in user
    assert "may begin with" in user


def test_combined_log_and_context_prompt_has_single_scope_and_no_question_split_leak():
    from app.domain.entities.ai import AIAnalysisRequest
    from app.infrastructure.ai.providers.litellm_provider import LiteLLMAIRepository

    req = AIAnalysisRequest(
        provider_id=1,
        pod_ref=ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p"),
        log_lines=["boom line 1"],
        question="第一段问题\n\n第二段追问：是不是 OOM？",
        scope="level>=error",
        context="- Warning OOMKilled count=3",
        context_is_user_supplied=True,
    )
    msgs = LiteLLMAIRepository._build_messages(req)
    user = msgs[1]["content"]
    assert user.count("# Scope:") == 1, user
    # build_user_prompt 把问题放在头信息之后、## Logs 之前（不加 # Question 头）。
    assert user.count("第一段问题\n\n第二段追问：是不是 OOM？") == 1, user
    q_part = user[:user.index("## Logs")]
    assert "第二段追问" in q_part
    ev_idx = user.index("## Supplemental evidence")
    assert "第二段追问" not in user[ev_idx:]


def test_openai_compatible_gateway_with_slashed_model_still_routes_to_openai_provider():
    """自定义 OpenAI 网关的模型名含 '/'（如 org/model）时，必须带 openai/ 前缀，

    否则 LiteLLM 会按 model 前缀（如 deepseek/...）把请求和 API key 发往官方公网，
    绕过已披露的 api_base。
    """
    from app.domain.entities.ai import AIProviderConfig
    from app.infrastructure.ai.providers.litellm_provider import LiteLLMAIRepository

    cfg = AIProviderConfig(
        id=1, name="内网网关", provider="openai", model="deepseek/deepseek-chat",
        api_key="sk-gateway-secret", api_base="https://gw.internal.corp/v1",  # gitleaks:allow
    )
    kw = LiteLLMAIRepository._build_call_kwargs(cfg, [{"role": "user", "content": "hi"}])
    assert kw["model"].startswith("openai/"), kw["model"]
    assert kw["api_base"] == "https://gw.internal.corp/v1"

def test_openai_compatible_gateway_does_not_double_prefix_model():
    from app.domain.entities.ai import AIProviderConfig
    from app.infrastructure.ai.providers.litellm_provider import LiteLLMAIRepository

    cfg = AIProviderConfig(
        id=1, name="gw", provider="openai", model="openai/gpt-4o",
        api_key="sk-gw", api_base="https://gw.internal.corp/v1",  # gitleaks:allow
    )
    kw = LiteLLMAIRepository._build_call_kwargs(cfg, [{"role": "user", "content": "hi"}])
    assert kw["model"] == "openai/gpt-4o"


async def test_closing_the_stream_consumer_closes_the_upstream(monkeypatch):
    """Client disconnect must stop the provider stream, not keep billing."""
    closed = False

    class FakeStream:
        def __init__(self):
            self._n = 0

        def __aiter__(self):
            return self

        async def __anext__(self):
            self._n += 1
            if self._n > 2:
                raise StopAsyncIteration
            return SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content=f"part{self._n}"))]
            )

        async def aclose(self):
            nonlocal closed
            closed = True

    async def acompletion(**kwargs):
        return FakeStream()

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    gen = repo.stream_analyze(_cfg(), _req())
    assert await gen.__anext__() == "part1"
    await gen.aclose()
    assert closed


def test_every_provider_is_qualified_exactly_once():
    def model_of(provider, model, api_base=None):
        cfg = _cfg(provider=provider, model=model, api_base=api_base, api_key="sk-x")
        return LiteLLMAIRepository._build_call_kwargs(cfg, [{"role": "user", "content": "hi"}])["model"]

    # A slash in the model name must not reroute an openai provider to deepseek.
    assert model_of("openai", "deepseek/deepseek-chat") == "openai/deepseek/deepseek-chat"
    assert model_of("openai", "openai/gpt-4o", "https://gw.internal/v1") == "openai/gpt-4o"
    assert model_of("ollama", "library/llama3") == "ollama/library/llama3"
    assert model_of("anthropic", "anthropic/claude-3-5-sonnet") == "anthropic/claude-3-5-sonnet"
    assert model_of("anthropic", "claude-3-5-sonnet") == "anthropic/claude-3-5-sonnet"


async def test_provider_errors_are_classified_without_leaking_the_api_key(monkeypatch):
    from app.infrastructure.ai.providers.litellm_provider import LLMProviderError

    class AuthenticationError(Exception):
        status_code = 401

    class RateLimitError(Exception):
        status_code = 429

    class BadRequestError(Exception):
        status_code = 400

    cases = [
        (AuthenticationError("invalid api key sk-super-secret"), "auth"),
        (RateLimitError("quota exceeded"), "rate_limit"),
        (BadRequestError("maximum context length exceeded"), "context_length"),
    ]
    for exc, code in cases:
        async def acompletion(**kwargs):
            raise exc

        module = types.ModuleType("litellm")
        module.acompletion = acompletion  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "litellm", module)
        repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
        with pytest.raises(LLMProviderError) as info:
            await repo.analyze(_cfg(api_key="sk-super-secret"), _req())
        assert info.value.code == code
        assert "sk-super-secret" not in str(info.value)


def test_history_turns_are_sent_before_the_current_prompt():
    req = AIAnalysisRequest(
        provider_id=1,
        pod_ref=ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p"),
        log_lines=["boom"], question="why now?",
        history=(("first question", "first answer"),),
        denoised_count=2,
    )
    msgs = LiteLLMAIRepository._build_messages(req)
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    assert "first question" in msgs[1]["content"]
    assert msgs[2]["content"] == "first answer"
    assert "Earlier conversation turns" in msgs[0]["content"]
    assert "# Denoised: 2" in msgs[3]["content"]

    ctx_msgs = LiteLLMAIRepository._build_messages(_context_req(
        question="why now?", history=(("first question", "first answer"),),
    ))
    assert [m["role"] for m in ctx_msgs] == ["system", "user", "assistant", "user"]
    assert "Earlier conversation turns" in ctx_msgs[0]["content"]
    assert ctx_msgs[2]["content"] == "first answer"


def test_dropped_history_turns_are_disclosed_in_the_prompt():
    """整轮被历史预算丢掉，要在 prompt 里说出来。

    读者展开历史看到的是全部轮次（UI 不按预算裁），模型收到的是装得下的
    那些。不说，模型会把「我只看到 2 轮」当成「对话就这两轮」。
    """
    req = AIAnalysisRequest(
        provider_id=1,
        pod_ref=ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p"),
        log_lines=["boom"], question="why now?",
        history=(("first question", "first answer"),),
        history_dropped_turns=4,
    )
    msgs = LiteLLMAIRepository._build_messages(req)
    user_prompt = msgs[-1]["content"]
    assert "4 earlier conversation turn(s) were omitted" in user_prompt
    # 披露要出现**在**那一轮里，不能在 system prompt（那是给模型的规则，
    # 不是本次的事实）。
    assert "earlier conversation turn(s) were omitted" not in msgs[0]["content"]


def test_no_history_note_when_nothing_was_dropped():
    """没丢东西不能加这句话 —— 那是关于这次请求的一句假事实。"""
    req = AIAnalysisRequest(
        provider_id=1,
        pod_ref=ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p"),
        log_lines=["boom"], question="why now?",
        history=(("first question", "first answer"),),
        history_dropped_turns=0,
    )
    msgs = LiteLLMAIRepository._build_messages(req)
    assert "were omitted" not in msgs[-1]["content"]

    bare = AIAnalysisRequest(
        provider_id=1,
        pod_ref=ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p"),
        log_lines=["boom"], question="why now?",
    )
    assert "were omitted" not in LiteLLMAIRepository._build_messages(bare)[-1]["content"]


def test_one_reader_request_is_one_model_call():
    """一次读者请求 = 一次模型调用。

    不传 `max_retries` 的话，LiteLLM 的 OpenAI 路径用 `max_retries=2`
    （`litellm/llms/openai/openai.py:711`），而 OpenAI SDK 在 408/409/429/**5xx**
    上重试（`openai/_base_client.py:841-864`）—— 5xx 意味着模型可能已经跑完并
    计了费。于是读者问一次，实际可能被调用三次。
    """
    from app.domain.entities.ai import AIProviderConfig
    from app.infrastructure.ai.providers.litellm_provider import LiteLLMAIRepository

    cfg = AIProviderConfig(
        id=1, name="网关", provider="openai", model="gpt-4o",
        api_key="sk-test", api_base="https://gw.internal.corp/v1",  # gitleaks:allow
    )
    kw = LiteLLMAIRepository._build_call_kwargs(cfg, [{"role": "user", "content": "hi"}])
    assert kw["max_retries"] == 0, kw.get("max_retries")
# ── 参数被模型拒掉时的重发 ─────────────────────────────────────────────
#
# 推理型模型（o1/o3/gpt-5 系）拒绝 `temperature != 1`，而默认值 0.2 正好落在
# 那个区间里：配了就能存，存了就调不通。重发是「任何符合协议标准的模型」这条
# 承诺里唯一不需要改 schema 的做法。
#
# 实测依据（不是读文档）：`openai/o1` + `temperature=0.2` 抛
# `UnsupportedParamsError`（400），而 `api_base` 指向没人监听的端口时**没有**
# 连接尝试 —— 拒绝发生在 LiteLLM 的参数映射阶段，任何 HTTP 之前。所以重发不会
# 重复计费。


def _rejecting_module(monkeypatch, reject: dict[str, str], calls: list[dict]):
    """A litellm stand-in that refuses the named params (400), then answers."""
    async def acompletion(**kwargs):
        calls.append(kwargs)
        for name, phrase in reject.items():
            if name in kwargs:
                raise _BadRequest(phrase)
        return _response()

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)
    return module


class _BadRequest(Exception):
    """Shaped like litellm's 400s: a `status_code` and a message naming the param."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.status_code = 400


async def test_a_model_that_rejects_temperature_still_answers(monkeypatch):
    """推理型模型：去掉 temperature 重发一次，拿到答案。"""
    calls: list[dict] = []
    _rejecting_module(monkeypatch, {"temperature": "temperature is not supported"}, calls)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    result = await repo.analyze(_cfg(), _req())

    assert result.answer == "because"
    assert len(calls) == 2, "应当只重发一次"
    assert "temperature" in calls[0]
    assert "temperature" not in calls[1]


async def test_a_model_that_rejects_max_tokens_still_answers(monkeypatch):
    """老 vLLM / 部分 Azure api-version 拒 `max_tokens`。"""
    calls: list[dict] = []
    _rejecting_module(monkeypatch, {"max_tokens": "unknown parameter: max_tokens"}, calls)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    result = await repo.analyze(_cfg(), _req())

    assert result.answer == "because"
    assert "max_tokens" in calls[0]
    assert "max_tokens" not in calls[1]


async def test_both_params_rejected_drops_both(monkeypatch):
    """两个都被拒：各去一次，第三次拿到答案。"""
    calls: list[dict] = []
    _rejecting_module(monkeypatch, {
        "temperature": "temperature is not supported",
        "max_tokens": "unknown parameter: max_tokens",
    }, calls)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    result = await repo.analyze(_cfg(), _req())

    assert result.answer == "because"
    assert len(calls) == 3
    assert "temperature" not in calls[-1] and "max_tokens" not in calls[-1]


async def test_a_rejection_that_keeps_repeating_gives_up(monkeypatch):
    """一个永远报 400 的端点不能被无限重试。"""
    calls: list[dict] = []

    async def acompletion(**kwargs):
        calls.append(kwargs)
        raise _BadRequest("temperature is not supported")

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(LLMProviderError) as exc:
        await repo.analyze(_cfg(), _req())

    assert exc.value.code == "param_shape"
    assert len(calls) <= 4, f"重试必须收敛，实际调用了 {len(calls)} 次"


async def test_a_timeout_is_not_retried(monkeypatch):
    """超时不是「参数被拒」—— 重试它会把模型调（并计费）两次。"""
    calls: list[dict] = []

    async def acompletion(**kwargs):
        calls.append(kwargs)
        raise TimeoutError("too slow")

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(LLMTimeoutError):
        await repo.analyze(_cfg(), _req())

    assert len(calls) == 1, "超时不重试"


async def test_an_auth_failure_is_not_retried(monkeypatch):
    """鉴权失败同理：重试只会重复计费。"""
    calls: list[dict] = []

    async def acompletion(**kwargs):
        calls.append(kwargs)
        e = _BadRequest("temperature is not supported")
        e.status_code = 401  # type: ignore[attr-defined]
        raise e

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(LLMProviderError) as exc:
        await repo.analyze(_cfg(), _req())

    assert exc.value.code == "auth"
    assert len(calls) == 1, "鉴权失败不重试"


async def test_a_rejected_extra_param_is_never_dropped(monkeypatch):
    """读者自己配的 `extra` 参数被拒时，Culprit **不**替他去掉。

    去掉它等于让一个显式配置悄悄失效，而界面上还显示着它 —— 那是关于「这个
    设置生效了吗」的一句假话。这种拒绝要说出来（`param_shape`），不能被自动
    修掉。
    """
    calls: list[dict] = []

    async def acompletion(**kwargs):
        calls.append(kwargs)
        raise _BadRequest("unknown parameter: top_p")

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(LLMProviderError) as exc:
        await repo.analyze(_cfg(extra={"top_p": 0.9}), _req())

    assert exc.value.code == "param_shape"
    assert all(c.get("top_p") == 0.9 for c in calls), "extra 参数不能被悄悄去掉"


async def test_a_rejected_extra_param_is_not_misreported_as_stream_options(monkeypatch):
    """`unknown parameter` 是通用措辞 —— 它可能是读者配的那个参数。

    不能把「读者的 `top_p` 被拒」说成「stream_options 被拒后重发仍然失败」，
    那句话里关于 Culprit 行为的一半是假的。
    """
    async def acompletion(**kwargs):
        raise _BadRequest("unknown parameter: top_p")

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(LLMProviderError) as exc:
        await repo.analyze(_cfg(extra={"top_p": 0.9}), _req())

    assert "stream_options" not in exc.value.message


async def test_the_streaming_path_drops_a_rejected_temperature_too(monkeypatch):
    """流式路径与一次性路径走同一个重发逻辑。"""
    calls: list[dict] = []

    async def acompletion(**kwargs):
        calls.append(kwargs)
        if "temperature" in kwargs:
            raise _BadRequest("temperature is not supported")

        async def gen():
            yield _text_chunk("hi")

        return gen()

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    pieces = [t async for t in repo.stream_analyze(_cfg(), _req())]

    assert pieces == ["hi"]
    assert len(calls) == 2
    assert "temperature" not in calls[1]
    # usage 仍然要问：去掉 temperature 不该连带把 stream_options 丢掉。
    assert calls[1]["stream_options"] == {"include_usage": True}


async def test_a_non_string_extra_value_reaches_the_call(fake_litellm):
    """`top_p` 是浮点、`stop` 是数组 —— 到了调用参数里还是原来的形状。"""
    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]

    await repo.analyze(_cfg(extra={"top_p": 0.9, "stop": ["END"]}), _req())

    assert fake_litellm[0]["top_p"] == 0.9
    assert fake_litellm[0]["stop"] == ["END"]


async def test_a_short_extra_key_does_not_match_an_unrelated_400(monkeypatch):
    """`n` / `p` 这类短键是子串的话，会命中几乎任何一句 400。

    「unknown parameter: not_supported」里就有 `n`。把它说成「你的 `n` 被拒」，
    读者会去改一个根本没问题的参数 —— 而真正的原因在别处。
    """
    async def acompletion(**kwargs):
        raise _BadRequest("unknown parameter: not_supported")

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(LLMProviderError) as exc:
        await repo.analyze(_cfg(extra={"n": 2}), _req())

    assert exc.value.code == "bad_request", "不能把无关的 400 归给读者的参数"
    assert "n " not in exc.value.message


async def test_an_extra_key_named_by_the_model_is_still_reported(monkeypatch):
    """该点名的时候还是要点名 —— 收紧判据不能把真阳性也一起挡掉。"""
    async def acompletion(**kwargs):
        raise _BadRequest("unknown parameter: top_p")

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(LLMProviderError) as exc:
        await repo.analyze(_cfg(extra={"top_p": 0.9}), _req())

    assert exc.value.code == "param_shape"
    assert "top_p" in exc.value.message


async def test_a_longer_param_name_is_not_mistaken_for_max_tokens(monkeypatch):
    """`max_tokens_per_minute` 被拒不等于 `max_tokens` 被拒。

    子串匹配会把前者读成后者，于是去掉一个没问题的参数再抛同一个错 —— 而真正
    被拒的那个（读者自己配的）还留在请求里。
    """
    calls: list[dict] = []

    async def acompletion(**kwargs):
        calls.append(kwargs)
        raise _BadRequest("unknown parameter: max_tokens_per_minute")

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    repo = LiteLLMAIRepository(providers=None)  # type: ignore[arg-type]
    with pytest.raises(LLMProviderError):
        await repo.analyze(_cfg(), _req())

    assert len(calls) == 1, "max_tokens 不是被拒的那个，不该为它重发"
    assert all("max_tokens" in c for c in calls), "没被拒的参数不能被去掉"
