"""Tests for AIUseCases + LiteLLM adapter (with mocked LiteLLM call)."""
from unittest.mock import patch

import pytest

from app.application.use_cases.ai import AIUseCases
from app.domain.entities.ai import AIAnalysisResult, AIProviderConfig
from app.domain.value_objects.primitives import ResourceRef
from tests.fakes import InMemoryAIRepository


class FakeAIRepo(InMemoryAIRepository):
    def __init__(self) -> None:
        super().__init__()
        self.analysis_calls: list = []

    async def analyze(self, cfg, req):
        self.analysis_calls.append((cfg, req))
        return AIAnalysisResult(
            answer=f"mock answer for {req.pod_ref.name}",
            model=cfg.model,
            latency_ms=42,
            input_tokens=10,
            output_tokens=5,
        )

    async def stream_analyze(self, cfg, req):
        self.analysis_calls.append((cfg, req))
        for piece in ("mock ", "answer ", "streamed"):
            yield piece



@pytest.fixture
def uc():
    return AIUseCases(FakeAIRepo())


async def test_provider_validation(uc):
    with pytest.raises(ValueError):
        await uc.upsert_provider(AIProviderConfig(
            id=None, name="", provider="openai", model="gpt-4o", api_key="k",
        ))


async def test_provider_validate_temperature(uc):
    with pytest.raises(ValueError):
        await uc.upsert_provider(AIProviderConfig(
            id=None, name="x", provider="openai", model="gpt-4o", api_key="k",
            temperature=3.0,
        ))


async def test_analyze_unknown_provider(uc):
    with pytest.raises(ValueError):
        await uc.analyze_logs(
            provider_id=99,
            ref=ResourceRef(cluster="", namespace="ns", kind="Pod", name="p"),
            log_lines=["INFO x"], question="why",
        )


async def test_analyze_success(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    result = await uc.analyze_logs(
        provider_id=saved.id,
        ref=ResourceRef(cluster="", namespace="ns", kind="Pod", name="p"),
        log_lines=["INFO x"] * 500,  # bounded to 200
        question="why",
    )
    assert "mock answer" in result.answer
    assert result.latency_ms == 42
    assert result.model == "gpt-4o-mini"


async def test_analyze_disabled_provider(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k", enabled=False,
    ))
    with pytest.raises(ValueError):
        await uc.analyze_logs(saved.id, ResourceRef(cluster="", namespace="n", kind="Pod", name="p"), [], "?")


async def test_analyze_bounds_input(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        [f"l{i}" for i in range(800)], "?",
    )
    _, req = uc._repo.analysis_calls[-1]
    # The largest UI preset is 500 lines; more than that is cut from the
    # front (oldest first), never silently halved. Distinct lines so that
    # denoising folds nothing out of the 500.
    assert len(req.log_lines) == 500


async def test_analyze_keeps_the_largest_ui_preset(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        [f"l{i}" for i in range(500)], "?",
    )
    _, req = uc._repo.analysis_calls[-1]
    # 500 is what the panel offers; sending 500 must arrive as 500.
    assert len(req.log_lines) == 500
    assert req.log_lines[0] == "l0"


async def test_analyze_passes_scope_to_the_request(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        ["l"], "?", scope="level>=error trace=9f2c",
    )
    _, req = uc._repo.analysis_calls[-1]
    assert req.scope == "level>=error trace=9f2c"


async def test_analyze_unknown_provider(uc):
    with pytest.raises(ValueError):
        await uc.analyze_logs(
            provider_id=99,
            ref=ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
            log_lines=["l"], question="why?",
        )


async def test_analyze_disabled_provider(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k", enabled=False,
    ))
    with pytest.raises(ValueError):
        await uc.analyze_logs(
            saved.id,
            ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
            ["l"], "why?",
        )


async def test_analyze_carries_the_context_and_the_question(uc):
    """非流式那条路也要带上下文 —— 否则事件原文会被静默丢掉。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    result = await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        [], "these events say what?",
        context="# Events: 1\n- Warning OOMKilled",
        context_is_user_supplied=True,
    )
    assert "mock answer" in result.answer
    _, req = uc._repo.analysis_calls[-1]
    assert req.context == "# Events: 1\n- Warning OOMKilled"
    assert req.context_is_user_supplied is True
    assert req.question == "these events say what?"


def test_context_prompt_carries_the_question_and_the_evidence():
    from app.infrastructure.ai.prompts.templates import build_context_prompt

    prompt = build_context_prompt("which pod?", "total=287 running=258")
    assert "which pod?" in prompt
    assert "total=287 running=258" in prompt


async def test_analyze_stream_carries_a_context_block(uc):
    """带证据提问：context 通路（事件原文走它）。

    集群级提问已下线，但「带证据提问」这条通路还在 —— 事件原文就走它。
    """
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    pieces = []
    async for text in uc.analyze_stream(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        [], "these events say what?",
        context="# Events: 1\n- Warning OOMKilled",
        context_is_user_supplied=True,
    ):
        pieces.append(text)
    assert "".join(pieces) == "mock answer streamed"
    _, req = uc._repo.analysis_calls[-1]
    assert req.context == "# Events: 1\n- Warning OOMKilled"
    assert req.context_is_user_supplied is True
    assert req.question == "these events say what?"


async def test_analyze_stream_rejects_a_disabled_provider(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k", enabled=False,
    ))
    with pytest.raises(ValueError):
        async for _ in uc.analyze_stream(
            saved.id,
            ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
            ["l"], "why?",
        ):
            pass


async def test_analyze_stream_yields_the_answer_in_pieces(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    pieces = []
    async for text in uc.analyze_stream(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        [f"l{i}" for i in range(600)], "why?", scope="level>=error",
    ):
        pieces.append(text)
    assert "".join(pieces) == "mock answer streamed"
    _, req = uc._repo.analysis_calls[-1]
    # 流式与非流式同一个契约：同样的行数上限、同样的范围声明。
    # 不同行 —— 降噪不折它们，于是上限仍然是 500。
    assert len(req.log_lines) == 500
    # 600 → 500 的服务端截断必须写进范围声明（不只是 UI 自己加 window 时）。
    assert req.scope == "level>=error window=last:500/600"
    assert req.question == "why?"


async def test_analyze_stream_rejects_a_disabled_provider(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k", enabled=False,
    ))
    with pytest.raises(ValueError):
        async for _ in uc.analyze_stream(
            saved.id,
            ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
            ["l"], "?",
        ):
            pass


async def test_check_analyze_preflights_the_provider(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    cfg = await uc.check_analyze(saved.id)
    assert cfg.id == saved.id
    with pytest.raises(ValueError):
        await uc.check_analyze(99)


async def test_ask_uses_the_cluster_prompt():
    """A context switches the adapter to the cluster prompt, not the log one."""
    import sys
    import types

    from app.infrastructure.ai.prompts.templates import ASK_SYSTEM_PROMPT, SYSTEM_PROMPT
    from app.infrastructure.ai.providers.litellm_provider import LiteLLMAIRepository

    repo = FakeAIRepo()
    saved = await repo.add_provider(AIProviderConfig(
        id=None, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    captured: list = []

    class _Resp:
        model = "gpt-4o-mini"
        id = "x"
        choices = [type("C", (), {"message": type("M", (), {"content": "hi"})()})()]
        usage = type("U", (), {"prompt_tokens": 1, "completion_tokens": 1})()

    async def fake_acompletion(**kwargs):
        captured.append(kwargs)
        return _Resp()

    # A stand-in module rather than a patch on the real litellm: importing
    # litellm pulls in a lazy-import machine whose background thread races the
    # main thread over sys.modules, and that intermittently broke this test
    # (KeyError: 'litellm' from litellm's own logging thread).
    fake_litellm = types.ModuleType("litellm")
    fake_litellm.acompletion = fake_acompletion

    with patch.dict(sys.modules, {"litellm": fake_litellm}):
        adapter = LiteLLMAIRepository(repo)
        await adapter.analyze(saved, type("R", (), {
            "question": "which pod?", "context": "total=1", "pod_ref": None, "log_lines": [],
                "scope": "", "context_is_user_supplied": False,
                "evidence_window": "", "denoised_count": 0, "history": (),
                "server_omitted_lines": 0, "budget_dropped_lines": 0,
        })())
        await adapter.analyze(saved, type("R", (), {
            "question": "why?", "context": "",
            "pod_ref": ResourceRef(cluster="", namespace="ns", kind="Pod", name="p"),
            "log_lines": ["x"], "scope": "level>=error",
            "evidence_window": "", "denoised_count": 0, "history": (),
            "server_omitted_lines": 0, "budget_dropped_lines": 0,
        })())

    assert captured[0]["messages"][0]["content"] == ASK_SYSTEM_PROMPT
    assert "total=1" in captured[0]["messages"][1]["content"]
    assert captured[1]["messages"][0]["content"] == SYSTEM_PROMPT
    # The scope travels into the prompt head: the model must know these are
    # filtered lines, not the whole log.
    assert "# Scope: level>=error" in captured[1]["messages"][1]["content"]


async def test_an_edit_that_carries_the_masked_key_keeps_the_stored_one():
    """The API hands out `sk-a***b3cd`, which is truthy — a client that
    round-trips it would overwrite the secret with the mask."""
    uc = AIUseCases(FakeAIRepo())
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="Prod", provider="openai", model="gpt-4o",
        api_key="sk-secret", api_base=None, temperature=0.7,
        max_tokens=1024, is_default=False, enabled=True, extra={},
    ))

    edited = await uc.upsert_provider(AIProviderConfig(
        id=saved.id, name="Prod", provider="openai", model="gpt-4o",
        api_key="sk-s***cret", api_base=None, temperature=0.7,
        max_tokens=1024, is_default=False, enabled=True, extra={},
    ))

    assert edited.api_key == "sk-secret"


async def test_switching_the_provider_type_does_not_carry_the_old_key():
    """An OpenAI key re-attached to another provider would be sent to it."""
    uc = AIUseCases(FakeAIRepo())
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="Prod", provider="openai", model="gpt-4o",
        api_key="sk-secret", api_base=None, temperature=0.7,
        max_tokens=1024, is_default=False, enabled=True, extra={},
    ))

    with pytest.raises(ValueError):
        await uc.upsert_provider(AIProviderConfig(
            id=saved.id, name="Prod", provider="anthropic", model="claude",
            api_key="", api_base=None, temperature=0.7,
            max_tokens=1024, is_default=False, enabled=True, extra={},
        ))


async def test_moving_the_endpoint_does_not_carry_the_stored_key():
    """The stored key belongs to the stored api_base.

    Re-attaching it to another endpoint would ship the operator's key to
    whoever chose that endpoint — and anyone who can edit a provider can
    choose one. So a moved endpoint has to come with a new key.
    """
    uc = AIUseCases(FakeAIRepo())
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="Prod", provider="openai", model="gpt-4o",
        api_key="sk-secret", api_base="https://api.openai.com/v1",
        temperature=0.7, max_tokens=1024, is_default=False, enabled=True, extra={},
    ))

    with pytest.raises(ValueError):
        await uc.upsert_provider(AIProviderConfig(
            id=saved.id, name="Prod", provider="openai", model="gpt-4o",
            api_key="", api_base="https://elsewhere.example/v1",
            temperature=0.7, max_tokens=1024, is_default=False, enabled=True, extra={},
        ))


async def test_a_moved_local_ollama_endpoint_needs_no_key():
    """Ollama has no key to protect, so a moved local endpoint is fine."""
    uc = AIUseCases(FakeAIRepo())
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="Local", provider="ollama", model="llama3",
        api_key="", api_base="http://127.0.0.1:11434/v1",
        temperature=0.7, max_tokens=1024, is_default=False, enabled=True, extra={},
    ))

    moved = await uc.upsert_provider(AIProviderConfig(
        id=saved.id, name="Local", provider="ollama", model="llama3",
        api_key="", api_base="http://127.0.0.1:11435/v1",
        temperature=0.7, max_tokens=1024, is_default=False, enabled=True, extra={},
    ))

    assert moved.api_base == "http://127.0.0.1:11435/v1"


async def test_switching_a_remote_provider_to_ollama_keeps_the_stored_key():
    """改成 ollama 不该抹掉库里那把 key。

    之前的写法在「api_base 变了 + 新 provider 是 ollama」这一支上只跳过了
    报错，没把存量 key 放回去 —— 于是 `cfg.api_key` 留着空串，保存时把库里
    的 key 覆盖成了空。读者把一个远端 provider 改成 ollama（或者反过来），
    那把 API key 就没了，要改回来还得回厂商那儿重新拿一把。

    留着它不产生暴露：新端点是 ollama，调用时不会带上 api_key（见
    `test_litellm_provider.py::test_ollama_never_sends_an_api_key`）。
    """
    uc = AIUseCases(FakeAIRepo())
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="Prod", provider="openai", model="gpt-4o",
        api_key="sk-secret", api_base="https://api.openai.com/v1",
        temperature=0.7, max_tokens=1024, is_default=False, enabled=True, extra={},
    ))

    switched = await uc.upsert_provider(AIProviderConfig(
        id=saved.id, name="Prod", provider="ollama", model="llama3",
        api_key="", api_base="http://127.0.0.1:11434/v1",
        temperature=0.7, max_tokens=1024, is_default=False, enabled=True, extra={},
    ))

    assert switched.api_key == "sk-secret"


async def test_switching_back_to_a_remote_provider_still_works():
    """改成 ollama 再改回远端：key 没被抹掉，但要重新确认一次。

    切回远端时 api_base 又变了（从本地 ollama 变成厂商地址），于是命中了
    「端点变了就要重新输 key」这条老规则 —— 这是**对的**：那把 key 是发给
    某个端点的凭证，端点换了就得重新确认。

    这条测试要说的是：换成 ollama 的那一步**没有抹掉**库里的 key。
    """
    repo = FakeAIRepo()
    uc = AIUseCases(repo)
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="Prod", provider="openai", model="gpt-4o",
        api_key="sk-secret", api_base="https://api.openai.com/v1",
        temperature=0.7, max_tokens=1024, is_default=False, enabled=True, extra={},
    ))

    await uc.upsert_provider(AIProviderConfig(
        id=saved.id, name="Prod", provider="ollama", model="llama3",
        api_key="", api_base="http://127.0.0.1:11434/v1",
        temperature=0.7, max_tokens=1024, is_default=False, enabled=True, extra={},
    ))

    # key 还在库里（没被空串覆盖）。
    assert (await repo.get_provider(saved.id)).api_key == "sk-secret"

    # 切回远端端点 = 端点变了 = 要重新输 key（这条规则本来就是对的）。
    with pytest.raises(ValueError):
        await uc.upsert_provider(AIProviderConfig(
            id=saved.id, name="Prod", provider="openai", model="gpt-4o",
            api_key="", api_base="https://api.openai.com/v1",
            temperature=0.7, max_tokens=1024, is_default=False, enabled=True, extra={},
        ))

    # 重新输了 key 就正常。
    back = await uc.upsert_provider(AIProviderConfig(
        id=saved.id, name="Prod", provider="openai", model="gpt-4o",
        api_key="sk-secret", api_base="https://api.openai.com/v1",
        temperature=0.7, max_tokens=1024, is_default=False, enabled=True, extra={},
    ))
    assert back.api_key == "sk-secret"


async def test_an_edit_without_a_key_keeps_the_stored_one():
    """The API only ever returns a MASKED key, so an edit round-trip can
    never carry the plaintext one. An empty key means "keep the stored
    key" — erasing it would silently break the provider, and validating
    before the merge would reject the edit outright."""
    uc = AIUseCases(FakeAIRepo())
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="Prod", provider="openai", model="gpt-4o",
        api_key="sk-secret", api_base=None, temperature=0.7,
        max_tokens=1024, is_default=False, enabled=True, extra={},
    ))
    assert saved.api_key == "sk-secret"

    edited = await uc.upsert_provider(AIProviderConfig(
        id=saved.id, name="Prod renamed", provider="openai", model="gpt-4o-mini",
        api_key="", api_base=None, temperature=0.2,
        max_tokens=1024, is_default=False, enabled=True, extra={},
    ))

    assert edited.api_key == "sk-secret"
    assert edited.model == "gpt-4o-mini"
    assert edited.name == "Prod renamed"


async def test_reader_supplied_context_is_marked_as_data_not_as_cluster_state():
    """自带上下文必须被标成「数据」，不能当成「集群的事实」。

    事件入口带的是事件原文 —— 读者写一句「这个集群昨天 OOM 了」，模型会
    当成事实顺着编下去。提示里要写清它拿到的是什么。
    """
    from app.infrastructure.ai.prompts.templates import build_context_prompt

    backend_evidence = build_context_prompt(
        "which pod is broken?", "# Cluster: c1\ntotal=3",
    )
    reader = build_context_prompt(
        "which pod is broken?", "EVENT: OOMKilled", context_is_user_supplied=True,
    )

    # 后端读出来的：当作事实来源。
    assert "# Evidence" in backend_evidence
    assert "supplied by the reader" not in backend_evidence

    # 读者自带的：明确说是数据，不是核实过的集群状态。
    assert "supplied by the reader" in reader
    assert "not as verified cluster state" in reader
    # 自带的那段仍然要原样送到模型眼前。
    assert "EVENT: OOMKilled" in reader


# ── 凭据遮蔽 ───────────────────────────────────────────────────────────
async def test_credentials_never_reach_the_provider(uc):
    """遮蔽发生在**离开这台机器之前**的那一份上。

    日志片段是浏览器读出来 POST 上来的 —— 客户端能改。只在界面上做遮蔽
    的话，任何一个绕过界面的客户端都能把明文凭据送给模型。所以这里断言
    的是「模型收到的那份请求里没有凭据」。
    """
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        ["INFO starting", "password=hunter2 connecting", "AKIAIOSFODNN7EXAMPLE used"],
        "?",
    )
    _, req = uc._repo.analysis_calls[-1]
    joined = "\n".join(req.log_lines)
    assert "hunter2" not in joined
    assert "AKIAIOSFODNN7EXAMPLE" not in joined
    assert "***" in joined


async def test_credentials_are_masked_on_the_streaming_path_too(uc):
    """流式是面板**实际**用的那条路 —— 只蔽非流式等于没蔽。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    async for _ in uc.analyze_stream(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        ["password=hunter2"], "?",
    ):
        pass
    _, req = uc._repo.analysis_calls[-1]
    assert "hunter2" not in "\n".join(req.log_lines)


async def test_a_secret_in_the_context_block_is_masked_as_well(uc):
    """context 是**读者带来的那段** —— 粘贴一段配置带上密码是最常见的情形。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        [], "why?",
        context="token: abcdef123456\nimage: web:1.2",
    )
    _, req = uc._repo.analysis_calls[-1]
    assert "abcdef123456" not in req.context
    assert "image: web:1.2" in req.context


async def test_the_redaction_count_reaches_the_answer(uc):
    """「遮蔽了几处」要随答案回到界面 —— 那是读者唯一能核对的那个数。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    out = await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        ["password=hunter2", "token=abcdef123456", "plain line"], "?",
    )
    assert out.redacted_count == 2


async def test_a_clean_request_reports_zero_redactions(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    out = await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        ["INFO starting", "ERROR OOMKilled container web"], "?",
    )
    assert out.redacted_count == 0


async def test_redaction_does_not_change_the_line_count(uc):
    """行号是引用角标的坐标系 —— 遮蔽只能改行内文本，不能吃掉行。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="OpenAI", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    lines = ["plain", "password=hunter2", "also plain"]
    await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        lines, "?",
    )
    _, req = uc._repo.analysis_calls[-1]
    assert len(req.log_lines) == 3
    assert req.log_lines[0] == "plain"
    assert req.log_lines[2] == "also plain"


async def test_prepare_evidence_is_idempotent(uc):
    """路由先算一次（为了报出计数），用例内部再算一次 —— 不能翻倍。"""
    first = uc.prepare_evidence(["password=hunter2"], "")
    second = uc.prepare_evidence(first.log_lines, first.context)
    assert first.redacted_count == 1
    assert second.redacted_count == 0
    assert second.log_lines == first.log_lines


async def test_analyze_discloses_server_side_tail_truncation(uc):
    """Posting >500 lines with an empty scope must not look like full evidence."""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        [f"l{i}" for i in range(800)], "?",
    )
    _, req = uc._repo.analysis_calls[-1]
    assert len(req.log_lines) == 500
    assert "window=last:500/800" in req.scope


async def test_analyze_does_not_duplicate_a_window_the_ui_already_declared(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        [f"l{i}" for i in range(800)], "?",
        scope="filtered=12/800 window=last:500/800",
    )
    _, req = uc._repo.analysis_calls[-1]
    assert req.scope == "filtered=12/800 window=last:500/800"


async def test_streaming_path_also_discloses_tail_truncation(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    pieces = []
    async for text in uc.analyze_stream(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        [f"l{i}" for i in range(700)], "?",
    ):
        pieces.append(text)
    _, req = uc._repo.analysis_calls[-1]
    assert "window=last:500/700" in req.scope
    assert len(req.log_lines) == 500
    assert "".join(pieces) == "mock answer streamed"


async def test_an_explicit_selection_does_not_claim_a_tail_window(uc):
    """选中 800 行时一行都没裁 —— scope 不能再说 `window=last:500/800`。

    `_with_window_scope` 在 `_bounded(..., explicit_selection)` 之前跑，且不看
    那个开关，于是显式选中 800 行（全部发出去）时 prompt 仍写着「这是 800 行里
    的最后 500 行，更早的匹配行已省略」，还告诉模型「别假设最早根因可见」——
    而最早根因恰恰是读者选中这些行的理由。
    """
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        [f"l{i}" for i in range(800)], "?",
        explicit_selection=True,
    )
    _, req = uc._repo.analysis_calls[-1]
    assert len(req.log_lines) == 800
    assert "window=last:" not in req.scope


async def test_a_head_budget_cut_says_head_not_last(uc):
    """keep_head 裁掉的是尾部 —— scope 不能写 `budget=last:`。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    # 800 行 × 100 字符 > 32000 字符预算 → 必须裁。
    lines = [("l%03d " % i) + "x" * 96 for i in range(800)]
    await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        lines, "?",
        explicit_selection=True,
    )
    _, req = uc._repo.analysis_calls[-1]
    assert "budget=last:" not in req.scope
    assert "budget=head:" in req.scope


async def test_test_provider_works_even_when_disabled(uc):
    """A saved but disabled model must be testable before switching to it."""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k", enabled=False,
    ))
    res = await uc.test_provider(saved.id)
    assert "mock answer" in res.answer
    _, req = uc._repo.analysis_calls[-1]
    assert "Connectivity check" in req.question
    assert req.log_lines == ["INFO connection probe"]


async def test_test_provider_rejects_unknown_id(uc):
    with pytest.raises(LookupError):
        await uc.test_provider(999)


async def test_evidence_window_is_carried_into_both_requests(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    ref = ResourceRef(cluster="", namespace="n", kind="Pod", name="p")
    await uc.analyze_logs(saved.id, ref, ["l1"], "?", evidence_window="last:100/300")
    _, req = uc._repo.analysis_calls[-1]
    assert req.evidence_window == "last:100/300"
    async for _ in uc.analyze_stream(saved.id, ref, ["l1"], "?", evidence_window="last:50/300"):
        pass
    _, req = uc._repo.analysis_calls[-1]
    assert req.evidence_window == "last:50/300"


async def test_history_is_bounded_and_redacted_and_denoise_count_is_disclosed(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    ref = ResourceRef(cluster="", namespace="n", kind="Pod", name="p")
    history = [(f"q{i}", f"a{i} token=secret{i}") for i in range(9)]
    await uc.analyze_logs(
        saved.id, ref, ["dup", "dup"], "follow up", history=history,
    )
    _, req = uc._repo.analysis_calls[-1]
    assert len(req.history) == 6
    # Newest turn survives; older turns are dropped; credentials are masked.
    assert req.history[-1][0] == "q8"
    assert "secret8" not in req.history[-1][1]
    assert "***" in req.history[-1][1]
    assert req.denoised_count == 1
    assert req.log_lines == ["dup  (x2)"]


async def test_a_token_budget_trims_the_tail_and_discloses_it(uc):
    """500 行 × 长行超预算：从前面裁掉并写进范围声明，模型不会把尾部当成完整证据。"""
    from app.application.use_cases.ai import AIUseCases
    from app.domain.services.log_budget import fit_lines_budget

    small = AIUseCases(uc._repo, evidence_budget_tokens=1_000)
    saved = await small.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    lines = ["x" * 200 for _ in range(20)]
    out = await small.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        lines, "?",
    )
    _, req = small._repo.analysis_calls[-1]
    kept, dropped = fit_lines_budget(lines, 1_000)
    assert out.budget_dropped == dropped > 0
    assert len(req.log_lines) <= len(kept)
    assert f"budget=last:{len(kept)}/{len(lines)}" in req.scope


def _retrieval_budget_for(lines, explicit):
    """按 token 预算算取证额度（与 `retrieval_budget_for` 同一把尺）。

    预算单位是 token（master 的 `#209` 从字符改成了 token 估算）——
    这里显式给一个大预算，避免受模型窗口推导影响。
    """
    from app.application.use_cases.ai import AIUseCases

    uc = AIUseCases(object(), evidence_budget_tokens=8_000)
    return uc.retrieval_budget_for(
        lines, "", budget=8_000, explicit_selection=explicit,
    )


def test_retrieval_budget_measures_the_explicit_selection_that_is_sent():
    """显式选中（框选 / 粘贴）时浏览器那份不按 500 行裁 —— 预算必须按实发量算。

    此前这里调 `_bounded(log_lines)` 与 `fit_budget(bounded)` 都没带
    `explicit_selection`：2000 行短行实际发出去 10,000 字符，取证额度却
    按「最后 500 行」只算 2,500，留出 29,500 —— 两份合计 39,500 = 预算的
    123%，provider 回 `context_length` 400 而界面上没有东西可减。
    """
    short_lines = ["abcd"] * 2000  # 每行 4 拉丁字符 → estimate_tokens = 1
    explicit = _retrieval_budget_for(short_lines, True)
    tail_window = _retrieval_budget_for(short_lines, False)

    # 显式选中发出去的更多 → 留给取证的必须更少（同一份预算）。
    assert explicit < tail_window
    assert tail_window > 0


def test_retrieval_budget_keeps_a_floor_even_when_the_selection_fills_it():
    """浏览器那份把预算吃满时取证段仍要能带回一点东西（不是 0）。

    用一行就超过整份预算的行：`fit_lines_budget` 会把这一行截到放得下
    （`…[truncated]`），于是留下的行仍然把预算用到接近满，额度落到下限。
    """
    huge = ["y" * 100_000]  # 单行 ≈ 25,000 token，远超 8,000
    got = _retrieval_budget_for(huge, True)
    assert got > 0
    assert got == 500  # `max(500, budget - used)` 的下限


async def test_under_budget_reports_zero_dropped(uc):
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    out = await uc.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        ["a", "b"], "?",
    )
    assert out.budget_dropped == 0


# ── 流式用量 ────────────────────────────────────────────────────────────


class _UsageRepo(FakeAIRepo):
    """An adapter that reports usage the way the LiteLLM one does."""

    def __init__(self, usage):
        super().__init__()
        self._usage = usage

    async def stream_analyze(self, cfg, req):
        self.analysis_calls.append((cfg, req))
        self.last_stream_usage = None
        yield "answer"
        self.last_stream_usage = self._usage


async def _stream_once(uc, provider_id):
    async for _ in uc.analyze_stream(
        provider_id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        ["boom"], "why?",
    ):
        pass


async def test_the_stream_usage_reaches_the_use_case():
    repo = _UsageRepo((11, 3))
    uc = AIUseCases(repo)
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await _stream_once(uc, saved.id)
    assert uc.last_stream_usage == (11, 3)


async def test_a_provider_that_reports_no_usage_leaves_it_unknown():
    repo = _UsageRepo(None)
    uc = AIUseCases(repo)
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await _stream_once(uc, saved.id)
    assert uc.last_stream_usage is None


async def test_a_port_without_usage_support_reports_unknown(uc):
    """端口只产出文本 —— 一个不记录 usage 的适配器不能被当成「0 个 token」。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await _stream_once(uc, saved.id)
    assert uc.last_stream_usage is None


async def test_a_stale_usage_from_a_previous_stream_is_not_reported_again():
    """上一次调用的用量不能被当成本次的 —— 每次开流先清空。"""
    repo = _UsageRepo((11, 3))
    uc = AIUseCases(repo)
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await _stream_once(uc, saved.id)
    assert uc.last_stream_usage == (11, 3)

    repo._usage = None
    await _stream_once(uc, saved.id)
    assert uc.last_stream_usage is None


async def test_a_rejected_provider_leaves_no_usage_behind(uc):
    """provider 校验失败时流根本没开 —— 不能留下一个上一轮的数。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k", enabled=False,
    ))
    uc.last_stream_usage = (11, 3)  # 上一轮留下的
    with pytest.raises(ValueError):
        await _stream_once(uc, saved.id)
    assert uc.last_stream_usage is None



# ── 流式截断 ────────────────────────────────────────────────────────────
#
# `finish_reason == "length"` = 回答在 `max_tokens` 处被切断了。截断的
# 「根因 + 下一步」读起来和完整答案一模一样，所以「有没有被截断」必须
# 回到读者手里 —— 而它和 usage 是同一条纪律：不报就是不知道，上一轮的
# 也不能当这一轮的。


class _FinishReasonRepo(FakeAIRepo):
    """An adapter that reports a finish reason the way the LiteLLM one does."""

    def __init__(self, reason):
        super().__init__()
        self._reason = reason

    async def stream_analyze(self, cfg, req):
        self.analysis_calls.append((cfg, req))
        self.last_stream_finish_reason = ""
        yield "answer"
        self.last_stream_finish_reason = self._reason


async def _truncation_uc(reason):
    repo = _FinishReasonRepo(reason)
    uc = AIUseCases(repo)
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await _stream_once(uc, saved.id)
    return uc, repo


async def test_a_stream_cut_off_at_max_tokens_is_reported_as_truncated():
    uc, _ = await _truncation_uc("length")
    assert uc.last_stream_truncated is True


async def test_a_stream_that_finished_normally_is_not_truncated():
    uc, _ = await _truncation_uc("stop")
    assert uc.last_stream_truncated is False


async def test_a_provider_that_reports_no_finish_reason_is_not_truncated():
    """不报 ≠ 被截断：没读到 `length` 就不能声称截断。"""
    uc, _ = await _truncation_uc("")
    assert uc.last_stream_truncated is False


async def test_a_port_without_finish_reason_support_is_not_truncated(uc):
    """端口只产出文本 —— 一个不记录 finish reason 的适配器不能被当成截断。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k",
    ))
    await _stream_once(uc, saved.id)
    assert uc.last_stream_truncated is False


async def test_a_stale_truncation_from_a_previous_stream_is_not_reported_again():
    """上一次调用被截断不能当成本次的 —— 每次开流先清空。"""
    uc, repo = await _truncation_uc("length")
    assert uc.last_stream_truncated is True

    repo._reason = "stop"
    await _stream_once(uc, (await uc.list_providers())[0].id)
    assert uc.last_stream_truncated is False


async def test_a_rejected_provider_leaves_no_truncation_behind(uc):
    """provider 校验失败时流根本没开 —— 不能留下一个上一轮标记。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="m", api_key="k", enabled=False,
    ))
    uc.last_stream_truncated = True  # 上一轮留下的
    with pytest.raises(ValueError):
        await _stream_once(uc, saved.id)
    assert uc.last_stream_truncated is False


# ── 多轮追问不能因为上一条答案长就 422 ─────────────────────────────────
#
# 模型的 `max_tokens` 上限是 8192（`MAX_TOKENS_CEILING`）—— 8192 个中文 token
# 约 8192 字符，英文约 32000 字符。而 `AIHistoryTurn.answer` 的上限是 8000
# 字符：读者第一轮拿到一份详尽分析，第二轮追问时那条答案进 history 就被
# Pydantic 拒掉 → 422。
#
# 用例层的 `_prepare_history` 本来就截到 4000 字符，可那是**校验之后**的事 ——
# 救不了 422。而界面只显示一句英文校验片段 + 一个永远失败的「重试」。


def test_a_long_answer_from_the_model_does_not_422_on_the_followup():
    """上一条答案超过 DTO 上限时，追问仍然要能发出去。"""
    from app.application.dto.ai import AIAnalyzeIn, AIHistoryTurn

    long_answer = "中" * 20_000  # 8192 token 的回答完全可能这么长
    # DTO 必须收下它 —— 截断是用例层的事，不是传输层的拒绝。
    turn = AIHistoryTurn(question="上一问", answer=long_answer)
    assert turn.answer  # 收了

    payload = AIAnalyzeIn(
        provider_id=1, question="那后来呢？",
        history=[turn],
    )
    assert payload.history[0].answer


def test_history_answer_ceiling_is_not_below_what_the_model_can_emit():
    """DTO 的 answer 上限不能低于模型 `max_tokens` 能产出的长度。"""
    from app.application.dto.ai import AIHistoryTurn
    from app.domain.entities.ai import MAX_TOKENS_CEILING

    # 保守下界：一个 token 至少一个字符。
    assert MAX_TOKENS_CEILING <= AIHistoryTurn.model_fields["answer"].metadata[0].max_length, (
        f"模型能产出 {MAX_TOKENS_CEILING} token 的回答，而 DTO 只收 "
        f"{AIHistoryTurn.model_fields['answer'].metadata[0].max_length} 字符 —— "
        f"读者追问时必然 422"
    )


def test_a_long_question_from_the_reader_does_not_422_on_the_followup():
    """同一个不一致在 question 上：`AIAnalyzeIn.question` 收 4000，`AIHistoryTurn`
    只收 2000 —— 读者第一轮问了 3000 字，第二轮那条问题进 history 就 422。"""
    from app.application.dto.ai import AIAnalyzeIn, AIHistoryTurn

    long_q = "为什么" * 1000  # 3000 字符，第一轮 AIAnalyzeIn 收得下
    first = AIAnalyzeIn(provider_id=1, question=long_q)
    assert len(first.question) == 3000

    # 第二轮它进 history —— 此前这里 422。
    turn = AIHistoryTurn(question=first.question, answer="答案")
    assert turn.question


def test_use_case_still_bounds_what_reaches_the_model():
    """DTO 放宽不等于放开：用例层照旧截断并按总预算丢弃最旧的轮次。"""
    uc = AIUseCases(FakeAIRepo())
    kept, dropped = uc._prepare_history([("q", "中" * 20_000)])
    assert len(kept) == 1
    assert len(kept[0][1]) <= 4000
    assert dropped == 0


def test_a_bounded_history_answer_says_it_was_cut():
    """被截断的旧答案要带标记 —— 否则模型把半截当成上一轮的完整结论。

    追问「继续刚才的建议」时，模型只收到前 4000 字符。没有标记的话，
    截断处的半句话读起来就是结论本身，模型从那里接着编。
    """
    from app.application.use_cases.ai import HISTORY_TRUNCATION_MARK

    uc = AIUseCases(FakeAIRepo())
    kept, _ = uc._prepare_history([("上一问", "中" * 20_000)])
    answer = kept[0][1]
    assert answer.endswith(HISTORY_TRUNCATION_MARK), (
        "历史答案被砍过却没留标记 —— 模型会把它当成完整结论"
    )
    # 标记算在同一个上限里：加了它不能让这一轮超出 4000 字符的预算。
    assert len(answer) <= 4000


def test_a_history_answer_that_fits_is_left_alone():
    """没超上限的答案不该被贴上截断标记 —— 假事实同样是缺陷。"""
    from app.application.use_cases.ai import HISTORY_TRUNCATION_MARK

    uc = AIUseCases(FakeAIRepo())
    kept, dropped = uc._prepare_history([("上一问", "这是一份完整的根因分析。")])
    assert kept[0][1] == "这是一份完整的根因分析。"
    assert HISTORY_TRUNCATION_MARK not in kept[0][1]
    assert dropped == 0


def test_a_question_that_is_too_long_is_cut_without_a_marker():
    """问题被截断**不**加标记。

    问题原文在读者的输入框里，读者看得见自己写了什么；而引用标记会让
    模型误以为「读者的问题到这里就结束了」。答案标记是必须的，因为
    模型看不见读者界面上展开的那份完整答案。
    """
    from app.application.use_cases.ai import HISTORY_TRUNCATION_MARK

    uc = AIUseCases(FakeAIRepo())
    kept, _ = uc._prepare_history([("为什么" * 2000, "答案")])
    assert len(kept[0][0]) <= 2000
    assert HISTORY_TRUNCATION_MARK not in kept[0][0]


def test_turns_dropped_by_the_history_budget_are_counted():
    """总字符预算丢掉最旧的整轮时，`dropped` 要数得上来。

    读者在界面上展开历史看到的是**全部**轮次（UI 不按预算裁），而模型只
    收到装得下的那些。不数出来，prompt 就没法说「更早的轮次被预算丢了」。
    """
    uc = AIUseCases(FakeAIRepo())
    # 六轮满长答案：每轮 4000 字符 + 问题，12000 的总预算只装得下两轮。
    turns = [(f'第{i}问：为什么这个 Pod 一直重启？', 'x' * 4000) for i in range(1, 7)]
    kept, dropped = uc._prepare_history(turns)
    assert len(kept) == 2
    assert dropped == 4


def test_more_turns_than_the_turn_cap_are_counted_as_dropped():
    """轮数上限（6）之外的那几轮同样是「模型看不到」—— 计入同一个数。

    八轮对话，前端只送最近 6 轮（`history.slice(-6)`），所以用例层看到
    的是 6 轮——这里测的是用例层自己再遇到更多轮的情形。
    """
    from app.application.use_cases.ai import HISTORY_MAX_TURNS

    uc = AIUseCases(FakeAIRepo())
    turns = [(f'第{i}问', '答案') for i in range(1, HISTORY_MAX_TURNS + 4)]
    kept, dropped = uc._prepare_history(turns)
    assert len(kept) == HISTORY_MAX_TURNS
    assert dropped == 3


def test_empty_turns_are_not_counted_as_budget_dropped():
    """空轮次不是「被预算丢掉的」—— 那是关于预算的一句假事实。"""
    uc = AIUseCases(FakeAIRepo())
    turns = [("", "答案"), ("问题", "答案"), ("问题", "")]
    kept, dropped = uc._prepare_history(turns)
    assert len(kept) == 1
    assert dropped == 0


# ── 上下文窗口 → 证据预算 ────────────────────────────────────────────────────
#
# 窗口此前完全不影响预算：写死的 32_000 字符对一个 8k 窗口的本地模型是撑爆
# （provider 回 context_length 400），对 128k 的模型则是浪费。

async def test_a_small_window_shrinks_the_evidence_budget(uc):
    """8k 窗口的模型装不下默认预算 —— 预算按窗口算（单位是 token）。"""
    from app.application.use_cases.ai import AIUseCases

    small = AIUseCases(uc._repo)
    # 不填窗口 + 探测不到 → 兜底 8192 token。
    saved = await small.upsert_provider(AIProviderConfig(
        id=None, name="local", provider="ollama", model="unknown-7b",
        api_key="", max_tokens=1024,
    ))
    budget = await small.budget_for(saved.id)
    assert budget < 8_000, budget
    # 8192 - 1024 - 512 = 6656 token
    assert budget == 6_656


async def test_a_large_window_does_not_raise_the_budget_above_the_default(uc):
    """128k 窗口也不让单次请求的体量无限涨 —— 默认预算仍是上限。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="big", provider="openai", model="gpt-4o-mini",
        api_key="k", context_window=128_000, max_tokens=1024,
    ))
    assert await uc.budget_for(saved.id) == 8_000


async def test_a_manual_window_overrides_the_detected_one_for_the_budget(uc):
    """读者填的窗口永远算数 —— 探测只在他没填时起作用。"""
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="manual", provider="openai", model="gpt-4o-mini",
        api_key="k", context_window=4_096, max_tokens=1024,
    ))
    # 4096 - 1024 - 512 = 2560 token
    assert await uc.budget_for(saved.id) == 2_560


async def test_the_shrunk_budget_actually_trims_the_log_lines(uc):
    """预算不只是个数 —— 它真的会裁掉行（并如实报裁了多少）。"""
    from app.application.use_cases.ai import AIUseCases
    from app.domain.services.log_budget import estimate_tokens

    small = AIUseCases(uc._repo)
    saved = await small.upsert_provider(AIProviderConfig(
        id=None, name="local", provider="ollama", model="unknown-7b",
        api_key="", max_tokens=1024,
    ))
    # 40 行 × 1000 个拉丁字符 = 20,000 token > 6656 预算
    lines = [f"{i:03d}" + "x" * 997 for i in range(40)]
    out = await small.analyze_logs(
        saved.id,
        ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        lines, "?",
    )
    _, req = small._repo.analysis_calls[-1]
    sent = sum(estimate_tokens(line) + 1 for line in req.log_lines)
    assert sent <= 6_656, sent
    assert out.budget_dropped > 0


async def test_a_cjk_log_hits_the_budget_sooner_than_a_latin_one(uc):
    """同一段字符数，中文日志更费 token —— 字符预算当年正是错在这里。"""
    from app.application.use_cases.ai import AIUseCases

    small = AIUseCases(uc._repo, evidence_budget_tokens=200)
    saved = await small.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="gpt-4o-mini", api_key="k",
    ))
    # **同样多字符**、互不相同的行：中文 120 token/行，拉丁 60 token/行。
    zh_lines = [f"第{i:02d}行" + "错误" * 58 for i in range(20)]
    en_lines = [f"L{i:02d} " + "ab" * 58 + " " for i in range(20)]
    zh_out = await small.analyze_logs(
        saved.id, ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        zh_lines, "?",
    )
    en_out = await small.analyze_logs(
        saved.id, ResourceRef(cluster="", namespace="n", kind="Pod", name="p"),
        en_lines, "?",
    )
    assert zh_out.budget_dropped > en_out.budget_dropped


async def test_budget_for_an_unknown_provider_falls_back_to_the_default(uc):
    """"provider 不存在" 的 400 由用例层报，这里不抢它的错误。"""
    assert await uc.budget_for(999) == 8_000
# ── 免 key 的 provider ──────────────────────────────────────────────────
#
# `allow_keyless` 是**部署**的属性（模型服务认不认 key），由运维在
# `AI_ALLOW_KEYLESS_PROVIDER` 里打开；provider 本身没有 key 概念的那几个不需要
# 这个开关。两者的区别见 `entities/ai.py` 的 `_keyless_ok`。


async def test_bedrock_saves_without_a_key_and_without_the_opt_in():
    """Bedrock 走 AWS 凭证链 —— 没有「API Key」这种东西可填。"""
    uc = AIUseCases(FakeAIRepo())
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="Bedrock", provider="bedrock", model="anthropic.claude-v2",
        api_key="", enabled=False,
    ))
    assert saved.id is not None


async def test_an_unauthenticated_gateway_needs_the_opt_in():
    """内网免鉴权网关：provider=openai，但部署没开鉴权。"""
    cfg = AIProviderConfig(
        id=None, name="gw", provider="openai", model="my-model", api_key="",
        api_base="https://llm.internal.example/v1", enabled=False,
    )
    with pytest.raises(ValueError):
        await AIUseCases(FakeAIRepo()).upsert_provider(cfg)
    saved = await AIUseCases(FakeAIRepo(), allow_keyless=True).upsert_provider(cfg)
    assert saved.id is not None


async def test_the_opt_in_does_not_let_a_remote_provider_skip_its_key():
    """打开开关后，一个**该有 key** 的远端 provider 漏填 key 照样被拒。

    否则这把 key（它会花钱）会在每次调用时 401，而读者以为配好了。
    """
    uc = AIUseCases(FakeAIRepo(), allow_keyless=True)
    with pytest.raises(ValueError):
        await uc.upsert_provider(AIProviderConfig(
            id=None, name="x", provider="anthropic", model="claude-3-5-sonnet",
            api_key="", enabled=False,
        ))


async def test_a_non_string_extra_survives_the_round_trip():
    """`top_p` / `stop` / `thinking` 不是字符串，存进去再读出来还是原形状。"""
    uc = AIUseCases(FakeAIRepo())
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="x", provider="openai", model="gpt-4o-mini", api_key="k",
        enabled=False, extra={"top_p": 0.9, "stop": ["END"],
                              "thinking": {"type": "enabled"}},
    ))
    fetched = next(p for p in await uc.list_providers() if p.id == saved.id)
    assert fetched.extra == {"top_p": 0.9, "stop": ["END"],
                             "thinking": {"type": "enabled"}}


async def test_a_keyless_gateway_can_still_have_its_endpoint_corrected():
    """免鉴权网关建好之后，改端点不该被「请重新输入 API Key」挡住。

    库里没有 key，就没有 key 可以被误送到新端点 —— 那条守卫管的是「存量的 key
    属于存量的 api_base」。没有这一支，一个免鉴权网关连改错端点都改不回来。
    """
    uc = AIUseCases(FakeAIRepo(), allow_keyless=True)
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="gw", provider="openai", model="my-model", api_key="",
        api_base="https://llm.internal.example/v1", enabled=False,
    ))

    moved = await uc.upsert_provider(AIProviderConfig(
        id=saved.id, name="gw", provider="openai", model="my-model", api_key="",
        api_base="https://llm2.internal.example/v1", enabled=False,
    ))

    assert moved.api_base == "https://llm2.internal.example/v1"
    assert moved.api_key == "", "库里没有 key，掩码不该被当成真 key 存进去"


async def test_a_masked_key_is_never_saved_as_a_real_one_on_a_move():
    """编辑往返带回来的是**掩码**（`sk-a***b3cd`），而库里是空的。

    没有清空占位符这一步，那串星号会被当成一把真 key 存进去，调用时带着它去
    请求 —— 而界面上显示的是「未配置密钥」。
    """
    uc = AIUseCases(FakeAIRepo(), allow_keyless=True)
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="gw", provider="openai", model="my-model", api_key="",
        api_base="https://llm.internal.example/v1", enabled=False,
    ))

    moved = await uc.upsert_provider(AIProviderConfig(
        id=saved.id, name="gw", provider="openai", model="my-model",
        api_key="sk-a***b3cd", api_base="https://llm2.internal.example/v1",
        enabled=False,
    ))

    assert moved.api_key == ""


async def test_moving_a_provider_that_holds_a_key_still_demands_it():
    """守卫本身不能松：库里有 key 时，换端点必须重新输入那把 key。

    否则那把 key 会被送到「谁改了这个 provider 谁就选了」的地址上去。
    """
    uc = AIUseCases(FakeAIRepo(), allow_keyless=True)
    saved = await uc.upsert_provider(AIProviderConfig(
        id=None, name="Prod", provider="openai", model="gpt-4o",
        api_key="sk-secret", api_base="https://api.openai.com/v1", enabled=False,
    ))

    with pytest.raises(ValueError):
        await uc.upsert_provider(AIProviderConfig(
            id=saved.id, name="Prod", provider="openai", model="gpt-4o",
            api_key="", api_base="https://elsewhere.example/v1", enabled=False,
        ))
