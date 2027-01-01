"""`POST /ai/analyze/{ns}/{name}` 的**服务端取证**分支。

盯住的几件事：

1. **证据由后端读集群组装。** `payload.retrieval` 给出条件，后端自己去
   集群取 —— 浏览器一个字都没传。
2. **遮蔽在服务端。** 取回来的日志里带的凭据，模型看不到 —— 因为日志
   片段是客户端能改的东西，只在界面上遮是假的。
3. **读不到 ≠ 没有。** 某个 Pod 读不到，报的是「读不到」，不是「没日志」。
4. **坏输入在读集群之前被拒。** 一路传到 adapter 才抛的坏参数会被
   `gather_pods` 渲染成「读不到日志」—— 那是在编。
5. **不取证时行为不变。** `retrieval` 缺省 = 以前的路径，逐字不变。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.domain.entities.resources import LogEntry, Pod
from app.infrastructure.auth.session import DEV_TOKEN
from app.infrastructure.cache.ttl_cache import invalidate_scope
from app.main import app
from app.interface.api.v1.dependencies import ai_repo, k8s_repo


class _FakeK8s:
    def __init__(self, *, pods=(), logs=None, fail_logs=()):
        self._pods = list(pods)
        self._logs = logs or {}
        self._fail_logs = set(fail_logs)
        self.read_calls: list[tuple] = []

    async def list_pods(self, cluster, namespace, label_selector, search, status):
        if search:
            return [p for p in self._pods if p.name == search]
        return list(self._pods)

    async def read_logs(self, ref, container, tail_lines, since, previous=False,
                        until=None):
        self.read_calls.append((ref.name, container, tail_lines, since))
        if ref.name in self._fail_logs:
            raise RuntimeError("forbidden")
        return list(self._logs.get(ref.name, []))

    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def get_pod(self, ref): raise KeyError(ref.name)
    async def list_events(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def list_workloads(self, cluster, namespace, kind): return []
    async def list_ingresses(self, cluster, namespace): return []
    async def list_pvcs(self, cluster, namespace): return []
    async def list_hpas(self, cluster, namespace): return []
    def stream_logs(self, *a, **kw): return iter([])


class _FakeAI:
    def __init__(self):
        self.requests: list = []

    async def get_provider(self, pid):
        from app.domain.entities.ai import AIProviderConfig

        return AIProviderConfig(
            id=1, name="local", provider="ollama", model="qwen2.5",
            api_key="", enabled=True,
        )

    async def list_providers(self):
        return []

    async def analyze(self, cfg, req):
        from app.domain.entities.ai import AIAnalysisResult

        self.requests.append(req)
        return AIAnalysisResult(
            answer="because", model=cfg.model, latency_ms=3,
            input_tokens=5, output_tokens=2,
        )

    async def stream_analyze(self, cfg, req):
        self.requests.append(req)
        yield "because"


def _pod(name, ns="default"):
    return Pod(
        name=name, namespace=ns, phase="Running", node="n1", pod_ip="10.0.0.1",
        age_seconds=60, created_at=None, labels={},
    )


def _entry(content="line", ts="2026-01-01T00:00:01Z", container="app"):
    return LogEntry(timestamp=ts, content=content, container=container,
                    severity="info")


@pytest.fixture
def k8s():
    f = _FakeK8s()
    app.dependency_overrides[k8s_repo] = lambda: f
    yield f
    app.dependency_overrides.pop(k8s_repo, None)


@pytest.fixture
def ai():
    repo = _FakeAI()
    app.dependency_overrides[ai_repo] = lambda: repo
    yield repo
    app.dependency_overrides.pop(ai_repo, None)


@pytest.fixture(autouse=True)
def _flush():
    invalidate_scope(DEV_TOKEN)
    yield
    invalidate_scope(DEV_TOKEN)


@pytest.fixture
def client():
    return TestClient(app)


BASE = {"provider_id": 1, "question": "why?"}


class TestTheServerFetchesTheEvidence:
    def test_it_reads_the_cluster_and_puts_the_lines_in_the_prompt(
        self, client, k8s, ai,
    ):
        k8s._pods = [_pod("web-1")]
        k8s._logs = {"web-1": [_entry("boom from the cluster")]}

        r = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "retrieval": {"namespace": "default"}},
        )
        assert r.status_code == 200, r.text
        # 后端真的去集群读了。
        assert k8s.read_calls, "取证没有触发集群读取"
        # 而模型收到的那段里真的有它。
        prompt = ai.requests[0].retrieval_prompt
        assert "boom from the cluster" in prompt

    def test_the_query_filters_the_fetched_lines(self, client, k8s, ai):
        k8s._pods = [_pod("web-1")]
        k8s._logs = {"web-1": [_entry("all good"), _entry("ERROR boom")]}

        client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={
                **BASE,
                "retrieval": {"namespace": "default", "query": "level:error"},
            },
        )
        prompt = ai.requests[0].retrieval_prompt
        assert "boom" in prompt
        assert "all good" not in prompt

    def test_the_retrieved_lines_are_a_separate_section(self, client, k8s, ai):
        """取证那份与浏览器那份**不在同一个坐标系**里，混排会让角标指错。"""
        k8s._pods = [_pod("web-1")]
        k8s._logs = {"web-1": [_entry("retrieved line")]}

        client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={
                **BASE,
                "log_lines": ["browser line"],
                "retrieval": {"namespace": "default"},
            },
        )
        req = ai.requests[0]
        assert "browser line" in req.log_lines
        assert "retrieved line" in req.retrieval_prompt
        # 取证那段**不**混进 log_lines —— 角标的坐标系是 log_lines。
        assert "retrieved line" not in req.log_lines


class TestTheServerMasks:
    def test_a_secret_in_the_fetched_logs_never_reaches_the_model(
        self, client, k8s, ai,
    ):
        """遮蔽必须在服务端。

        日志片段是浏览器 POST 上来的，**客户端能改**。只在界面上遮的话，
        任何一个绕过界面的客户端都能把明文送给模型。
        """
        k8s._pods = [_pod("web-1")]
        k8s._logs = {
            "web-1": [_entry("Authorization: Bearer sk-live-SECRETVALUE123")],
        }

        client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "retrieval": {"namespace": "default"}},
        )
        prompt = ai.requests[0].retrieval_prompt
        assert "sk-live-SECRETVALUE123" not in prompt

    def test_the_response_counts_the_masks_in_the_retrieved_lines_too(
        self, client, k8s, ai,
    ):
        """取证段里遮蔽的那几处也要进响应的 `redacted_count`。

        此前那份计数丢在 `_retrieval_or_400` 里 —— 读者唯一能核对的数
        （「本次遮蔽了几处」）少了取证段那一部分。
        """
        k8s._pods = [_pod("web-1")]
        k8s._logs = {
            "web-1": [_entry("Authorization: Bearer sk-live-SECRETVALUE123")],
        }
        r = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "retrieval": {"namespace": "default"}},
        )
        assert r.status_code == 200, r.text
        assert r.json()["redacted_count"] >= 1


class TestHonesty:
    def test_an_unreadable_pod_is_reported_as_unreadable(
        self, client, k8s, ai,
    ):
        k8s._pods = [_pod("web-1"), _pod("web-2")]
        k8s._logs = {"web-1": [_entry("ok")]}
        k8s._fail_logs = {"web-2"}

        client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "retrieval": {"namespace": "default"}},
        )
        prompt = ai.requests[0].retrieval_prompt
        assert "web-2" in prompt
        assert "NOT known to be empty" in prompt

    def test_the_coverage_facts_reach_the_reader_not_only_the_prompt(
        self, client, k8s, ai,
    ):
        """取证段的覆盖事实此前只进了给模型的 prompt —— 读者看不到。

        模型知道「这几个 Pod 读不到」，界面上的人却以为证据是全的。
        响应里必须带着同一组事实。
        """
        k8s._pods = [_pod("web-1"), _pod("web-2")]
        k8s._logs = {"web-1": [_entry("ok")]}
        k8s._fail_logs = {"web-2"}

        r = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "retrieval": {"namespace": "default"}},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["retrieval_unreadable_pods"] == ["web-2"]
        assert body["retrieval_skipped_pods"] == []
        assert body["retrieval_scan_dropped"] == 0
        assert body["retrieval_budget_dropped"] == 0

    def test_the_stream_evidence_frame_carries_the_coverage_facts(
        self, client, k8s, ai,
    ):
        """流式那条路也一样：evidence 帧要带上覆盖事实。"""
        k8s._pods = [_pod("web-1"), _pod("web-2")]
        k8s._logs = {"web-1": [_entry("ok")]}
        k8s._fail_logs = {"web-2"}

        with client.stream(
            "POST", "/api/v1/ai/analyze/default/web-1/stream",
            json={**BASE, "retrieval": {"namespace": "default"}},
        ) as resp:
            assert resp.status_code == 200
            lines = list(resp.iter_lines())
        data_line = next(
            line for line in lines
            if line.startswith("data:") and "retrieval_unreadable_pods" in line
        )
        evidence = json.loads(data_line[len("data:"):].strip())
        assert evidence["retrieval_unreadable_pods"] == ["web-2"]
        assert evidence["retrieval_skipped_pods"] == []
        assert evidence["retrieval_scan_dropped"] == 0
        assert evidence["retrieval_budget_dropped"] == 0

    def test_a_bad_since_is_a_400_and_nothing_is_read(self, client, k8s, ai):
        k8s._pods = [_pod("web-1")]
        r = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={
                **BASE,
                "retrieval": {"namespace": "default", "since": "yesterday"},
            },
        )
        assert r.status_code == 400
        assert k8s.read_calls == []

    def test_no_evidence_at_all_is_still_a_400(self, client, k8s, ai):
        """不取证、也没有日志/事件 → 400（模型不能凭问题里的字编答案）。"""
        r = client.post("/api/v1/ai/analyze/default/web-1", json=BASE)
        assert r.status_code == 400
        assert "取证" in r.json()["detail"]


class TestNothingChangesWithoutRetrieval:
    def test_the_prompt_has_no_retrieval_section(self, client, k8s, ai):
        r = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "log_lines": ["hello"]},
        )
        assert r.status_code == 200, r.text
        assert ai.requests[0].retrieval_prompt == ""
        assert k8s.read_calls == []


class TestStreaming:
    def test_the_stream_carries_the_retrieved_evidence(self, client, k8s, ai):
        k8s._pods = [_pod("web-1")]
        k8s._logs = {"web-1": [_entry("streamed evidence")]}

        with client.stream(
            "POST", "/api/v1/ai/analyze/default/web-1/stream",
            json={**BASE, "retrieval": {"namespace": "default"}},
        ) as resp:
            assert resp.status_code == 200
            list(resp.iter_lines())
        assert "streamed evidence" in ai.requests[0].retrieval_prompt

    def test_a_bad_retrieval_is_a_400_before_the_stream_opens(
        self, client, k8s, ai,
    ):
        """取证在**开流之前**做完 —— 读集群失败要是一个能说清的状态码，
        而不是一条开了头才死的流。"""
        k8s._pods = [_pod("web-1")]
        r = client.post(
            "/api/v1/ai/analyze/default/web-1/stream",
            json={
                **BASE,
                "retrieval": {"namespace": "default", "until": "not-a-time"},
            },
        )
        assert r.status_code == 400
        assert k8s.read_calls == []


class TestTheRetrievedSectionRespectsTheCharacterBudget:
    """取证段此前**完全绕过**字符预算（`fit_budget` 只作用于浏览器那份）。

    实测：500 行 × 8000 字符（DTO 允许的上限）→ 取证段 4.0M 字符 = 预算的
    **125 倍**；而现实的 200 行 × 200 字符就已经是 1.55 倍。provider 会回
    `context_length` 400，而界面上没有任何东西可以减 —— 读者看到的只是一句
    「输入超出模型上下文上限」。
    """

    def test_a_huge_retrieval_is_cut_to_the_budget(self, client, k8s, ai):
        k8s._pods = [_pod("web-1")]
        # 每行 8000 字符 —— DTO 的单行上限。500 行远超 32,000 字符预算。
        # **行必须互不相同**：500 条一样的行会被降噪折成 1 条（那是对的），
        # 那样这条断言就成了假绿 —— 它会通过，而预算根本没被测到。
        k8s._logs = {"web-1": [_entry(f"{i:06d} " + "x" * 7990) for i in range(500)]}

        r = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "retrieval": {"namespace": "default", "limit": 500}},
        )
        assert r.status_code == 200, r.text
        prompt = ai.requests[0].retrieval_prompt
        assert len(prompt) <= 32_000, f"取证段 {len(prompt)} 字符，超出 32,000 预算"

    def test_the_cut_is_disclosed_rather_than_silent(self, client, k8s, ai):
        """裁了就必须说 —— 否则模型把截取后的段落当成完整证据。"""
        k8s._pods = [_pod("web-1")]
        # **行必须互不相同**：500 条一样的行会被降噪折成 1 条（那是对的），
        # 那样这条断言就成了假绿 —— 它会通过，而预算根本没被测到。
        k8s._logs = {"web-1": [_entry(f"{i:06d} " + "x" * 7990) for i in range(500)]}

        client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "retrieval": {"namespace": "default", "limit": 500}},
        )
        prompt = ai.requests[0].retrieval_prompt
        assert "budget" in prompt.lower(), "裁剪没有在取证段里声明"

    def test_an_explicit_selection_shrinks_the_retrieval_budget(
        self, client, k8s, ai,
    ):
        """显式选中（框选 / 粘贴）时浏览器那份不按 500 行裁 —— 取证额度必须按实发量给。

        2000 行短行在 `explicit_selection=true` 下全部发出去（10,000 字符），
        不显式时只发最后 500 行（2,500 字符）。同一份取证在显式选中下拿到的
        额度更少 → 被裁掉的行更多。
        """
        k8s._pods = [_pod("web-1")]
        k8s._logs = {
            "web-1": [_entry(f"{i:06d} " + "y" * 390) for i in range(500)],
        }
        browser = ["abcd"] * 2000

        plain = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={
                **BASE,
                "log_lines": browser,
                "retrieval": {"namespace": "default", "limit": 500},
            },
        )
        selected = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={
                **BASE,
                "log_lines": browser,
                "explicit_selection": True,
                "retrieval": {"namespace": "default", "limit": 500},
            },
        )
        assert plain.status_code == 200, plain.text
        assert selected.status_code == 200, selected.text
        # 显式选中发出去的行更多 → 取证被裁掉的更多（此前两者完全相同）。
        assert (
            selected.json()["retrieval_budget_dropped"]
            > plain.json()["retrieval_budget_dropped"]
        )

    def test_a_small_retrieval_is_left_alone(self, client, k8s, ai):
        """预算够的时候一个字都不动 —— 预算不是「永远裁」。"""
        k8s._pods = [_pod("web-1")]
        k8s._logs = {"web-1": [_entry("boom"), _entry("bang")]}

        client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "retrieval": {"namespace": "default"}},
        )
        prompt = ai.requests[0].retrieval_prompt
        assert "boom" in prompt and "bang" in prompt
        assert "budget" not in prompt.lower()


class TestTheRetrievedEvidenceIsVisibleToTheReader:
    """取证行此前**只**存在于给模型的 prompt 里。

    读者看不到模型究竟读了哪几行，就无法核对一句关于集群的结论；模型逐字
    引用的取证行也匹配不到引用角标。响应与 `evidence` 帧都要带上**模型看到
    的那一份**（已遮蔽、降噪、按预算裁剪），以及取证条件。
    """

    def test_the_response_carries_the_exact_lines_the_model_saw(self, client, k8s, ai):
        k8s._pods = [_pod("web-1")]
        k8s._logs = {"web-1": [_entry("boom from the cluster")]}

        r = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "retrieval": {"namespace": "default", "query": "boom"}},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        lines = body["retrieval_lines"]
        assert len(lines) == 1
        assert "boom from the cluster" in lines[0]
        # 与 prompt 里那段逐行对应（同一个 `lines` 列表）。
        assert f"- {lines[0]}" in ai.requests[0].retrieval_prompt

    def test_the_response_carries_the_scope_the_lines_were_read_with(
        self, client, k8s, ai,
    ):
        k8s._pods = [_pod("web-1"), _pod("web-2")]
        k8s._logs = {"web-1": [_entry("ok")], "web-2": []}

        r = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={
                **BASE,
                "retrieval": {
                    "namespace": "default", "query": "level:err", "since": "2h",
                },
            },
        )
        body = r.json()
        assert body["retrieval_query"] == "level:err"
        assert body["retrieval_namespace"] == "default"
        assert body["retrieval_since"] == "2h"
        assert body["retrieval_pods_total"] == 2
        assert body["retrieval_pods_read"] == 2

    def test_the_lines_are_the_masked_ones_not_the_raw_ones(self, client, k8s, ai):
        """展示给读者的是**模型看到的那一份**（已遮蔽）—— 不是明文原文。"""
        k8s._pods = [_pod("web-1")]
        k8s._logs = {
            "web-1": [_entry("Authorization: Bearer sk-live-SECRETVALUE123")],
        }

        r = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "retrieval": {"namespace": "default"}},
        )
        body = r.json()
        joined = "\n".join(body["retrieval_lines"])
        assert "SECRETVALUE123" not in joined
        assert "***" in joined

    def test_without_retrieval_there_are_no_retrieved_lines(self, client, k8s, ai):
        r = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "log_lines": ["hello"]},
        )
        body = r.json()
        assert body["retrieval_lines"] == []
        assert body["retrieval_query"] == ""
        assert body["retrieval_namespace"] == ""

    def test_the_stream_evidence_frame_carries_the_retrieved_lines(
        self, client, k8s, ai,
    ):
        k8s._pods = [_pod("web-1")]
        k8s._logs = {"web-1": [_entry("streamed evidence")]}

        with client.stream(
            "POST", "/api/v1/ai/analyze/default/web-1/stream",
            json={**BASE, "retrieval": {"namespace": "default"}},
        ) as resp:
            assert resp.status_code == 200
            lines = list(resp.iter_lines())
        data_line = next(
            line for line in lines
            if line.startswith("data:") and "retrieval_lines" in line
        )
        evidence = json.loads(data_line[len("data:"):].strip())
        assert len(evidence["retrieval_lines"]) == 1
        assert "streamed evidence" in evidence["retrieval_lines"][0]
        assert evidence["retrieval_namespace"] == "default"
        assert evidence["retrieval_pods_total"] == 1



class TestTheWindowSetsTheRetrievalBudget:
    """预算按**这个模型**的窗口算（单位是 token）—— 此前是写死的 32k 字符。

    8k 窗口的本地模型装不下默认预算：provider 回 `context_length` 400，读者
    只看到一句「输入超出模型上下文上限」。窗口一小，取证段就必须跟着小。
    """

    def test_a_small_window_cuts_the_retrieval_below_the_default_budget(
        self, client, k8s, ai,
    ):
        # 工具的 fake provider 是 ollama/qwen2.5 —— 目录里没有，按兜底 8192
        # token 算，预算 = 8192 - 1024 - 512 = 6656 token。
        k8s._pods = [_pod("web-1")]
        k8s._logs = {"web-1": [_entry(f"{i:06d} " + "x" * 3990) for i in range(20)]}

        r = client.post(
            "/api/v1/ai/analyze/default/web-1",
            json={**BASE, "retrieval": {"namespace": "default", "limit": 500}},
        )
        assert r.status_code == 200, r.text
        prompt = ai.requests[0].retrieval_prompt
        from app.domain.services.log_budget import estimate_tokens

        # 一个 8k 窗口的模型装不下 8000 token 的证据。
        assert estimate_tokens(prompt) <= 6_656 + 500, estimate_tokens(prompt)

    async def test_a_large_window_leaves_the_default_budget_in_place(self, ai):
        """128k 的模型不因为窗口大就把单次请求放大到 4 倍 —— 默认预算仍是上限。"""
        from app.application.use_cases.ai import AIUseCases
        from app.domain.entities.ai import AIProviderConfig
        from app.infrastructure.ai.model_catalog import detect_context_window

        class BigWindowAI(_FakeAI):
            async def get_provider(self, pid):
                return AIProviderConfig(
                    id=1, name="big", provider="openai", model="gpt-4o-mini",
                    api_key="k", enabled=True,
                )

        uc = AIUseCases(BigWindowAI(), detect_window=detect_context_window)
        # 128000 窗口算出来远大于默认 8000 token —— 但默认预算仍是上限。
        assert await uc.budget_for(1) == 8_000
