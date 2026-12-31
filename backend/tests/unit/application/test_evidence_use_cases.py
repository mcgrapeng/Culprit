"""证据包用例：组装各来源、遮蔽、缺席。"""
from __future__ import annotations

import pytest

from app.application.use_cases.evidence_pack import EvidencePackUseCases
from app.application.use_cases.logs import LogUseCases
from app.domain.entities.checks import ClusterSnapshot
from app.domain.entities.resources import Container, K8sEvent, LogEntry, Pod


def _pod(**kw) -> Pod:
    base = dict(
        name="web-1", namespace="default", phase="Running", node="n1",
        pod_ip="10.0.0.1", age_seconds=60, created_at=None,
        containers=[Container(
            name="app", image="nginx:1.25", ready=True, state="running",
            restart_count=0, started_at="2026-01-01T00:30:00Z")],
    )
    base.update(kw)
    return Pod(**base)


def _event(**kw) -> K8sEvent:
    base = dict(
        name="e1", namespace="default", type="Warning", reason="BackOff",
        message="restarting", involved_kind="Pod", involved_name="web-1",
        count=3, first_seen="2026-01-01T00:00:00Z",
        last_seen="2026-01-01T01:00:00Z",
    )
    base.update(kw)
    return K8sEvent(**base)


class FakeRepo:
    def __init__(self, *, pod=None, events=(), logs=(), fail=()):
        self._pod = pod if pod is not None else _pod()
        self._events = list(events)
        self._logs = list(logs)
        self._fail = set(fail)

    async def get_pod(self, ref): return self._pod

    async def list_events(self, cluster, namespace, involved, limit):
        if "events" in self._fail:
            raise RuntimeError("forbidden")
        return self._events

    async def read_logs(self, ref, container, tail_lines, since, previous=False):
        if "logs" in self._fail:
            raise RuntimeError("forbidden")
        return self._logs

    async def read_check_snapshot(self, cluster, namespace):
        if "checks" in self._fail:
            raise RuntimeError("forbidden")
        return ClusterSnapshot()

    async def list_clusters(self): return []
    def current_cluster(self): return None
    async def list_namespaces(self, cluster): return []
    async def list_pods(self, *a, **kw): return []
    async def list_nodes(self, cluster): return []
    async def list_services(self, cluster, namespace): return []
    async def list_workloads(self, cluster, namespace, kind): return []
    async def list_ingresses(self, cluster, namespace): return []
    async def list_pvcs(self, cluster, namespace): return []
    async def list_hpas(self, cluster, namespace): return []
    def stream_logs(self, *a, **kw): return iter([])


def _uc(**kw) -> EvidencePackUseCases:
    repo = FakeRepo(**kw)
    return EvidencePackUseCases("dev", repo, LogUseCases(repo))


@pytest.mark.asyncio
async def test_the_pack_carries_resource_events_and_logs():
    pack = await _uc(
        events=[_event()],
        logs=[LogEntry(timestamp="2026-01-01T01:00:00Z", content="hi",
                       container="app")],
    ).build(None, "default", "web-1")
    titles = [s.title for s in pack.sections]
    assert "资源" in titles
    assert "事件" in titles
    assert "日志" in titles


@pytest.mark.asyncio
async def test_an_exported_at_is_filled_in():
    pack = await _uc().build(None, "default", "web-1")
    assert pack.exported_at
    assert "T" in pack.exported_at


@pytest.mark.asyncio
async def test_a_given_exported_at_is_respected():
    pack = await _uc().build(
        None, "default", "web-1", exported_at="2026-01-01T00:00:00Z")
    assert pack.exported_at == "2026-01-01T00:00:00Z"


@pytest.mark.asyncio
async def test_log_lines_are_redacted_and_counted():
    pack = await _uc(
        logs=[LogEntry(timestamp="t", content="password=hunter2",
                       container="app")],
    ).build(None, "default", "web-1")
    logs = next(s for s in pack.sections if s.title == "日志")
    assert "hunter2" not in logs.body
    assert pack.flow.redacted_count >= 1


@pytest.mark.asyncio
async def test_the_ai_answer_is_redacted_and_counted():
    pack = await _uc().build(
        None, "default", "web-1", ai_answer="look: api_key=sk-abcdefghijkl",
        ai_model="m1")
    ai = next(s for s in pack.sections if s.title == "AI 结论")
    assert "sk-abcdefghijkl" not in ai.body
    assert pack.flow.ai_used is True
    assert pack.flow.redacted_count >= 1


@pytest.mark.asyncio
async def test_no_ai_answer_means_no_ai_section():
    pack = await _uc().build(None, "default", "web-1")
    assert not any(s.title == "AI 结论" for s in pack.sections)
    assert pack.flow.ai_used is False


@pytest.mark.asyncio
async def test_an_unreadable_event_source_is_marked_missing():
    pack = await _uc(fail=("events",)).build(None, "default", "web-1")
    ev = next(s for s in pack.sections if s.title == "事件")
    assert ev.missing
    assert "没有事件" not in ev.body


@pytest.mark.asyncio
async def test_an_unreadable_log_source_is_marked_missing():
    pack = await _uc(fail=("logs",)).build(None, "default", "web-1")
    logs = next(s for s in pack.sections if s.title == "日志")
    assert logs.missing


@pytest.mark.asyncio
async def test_include_logs_false_declares_the_permission_gap():
    """没有 pods.logs 时说清是权限，不说「没日志」。"""
    pack = await _uc(logs=[]).build(
        None, "default", "web-1", include_logs=False)
    logs = next(s for s in pack.sections if s.title == "日志")
    assert "pods.logs" in logs.missing


@pytest.mark.asyncio
async def test_the_pod_verdict_is_carried():
    noisy = _pod(containers=[Container(
        name="app", image="nginx:1.25", ready=True, state="running",
        restart_count=9, started_at="2026-01-01T00:30:00Z")])
    pack = await _uc(pod=noisy).build(None, "default", "web-1")
    assert pack.verdict
    assert pack.verdict_tone in ("error", "warning", "ok")


@pytest.mark.asyncio
async def test_a_healthy_pod_is_tone_ok():
    pack = await _uc(pod=_pod()).build(None, "default", "web-1")
    assert pack.verdict_tone == "ok"


@pytest.mark.asyncio
async def test_a_warning_from_an_unready_container_does_not_claim_restarts():
    """WARNING 有三条来路（重启 / running 未就绪 / 状态读不到），报告只能说自己知道的那条。

    此前 `_verdict_text` 把任意 WARNING 都写成「有容器在反复重启」——
    一个 `running` 但就绪探针没过、restart_count=0 的 Pod 会被报告说成在
    反复重启；而它对集群说的这句话没有证据支持。
    """
    unready = _pod(containers=[Container(
        name="app", image="nginx:1.25", ready=False, state="running",
        restart_count=0, started_at="2026-01-01T00:30:00Z")])
    pack = await _uc(pod=unready).build(None, "default", "web-1")
    assert pack.verdict_tone == "warning"
    assert "反复重启" not in pack.verdict


@pytest.mark.asyncio
async def test_a_warning_from_unreadable_container_state_says_so():
    """状态读不到 → WARNING：报告要说「读不到」，不能说「在反复重启」。"""
    unreadable = _pod(containers=[Container(
        name="app", image="nginx:1.25", ready=False, state="unknown",
        restart_count=0, started_at=None)])
    pack = await _uc(pod=unreadable).build(None, "default", "web-1")
    assert pack.verdict_tone == "warning"
    assert "反复重启" not in pack.verdict
    assert "读不到" in pack.verdict


@pytest.mark.asyncio
async def test_a_restart_warning_still_says_restarts():
    noisy = _pod(containers=[Container(
        name="app", image="nginx:1.25", ready=True, state="running",
        restart_count=12, started_at="2026-01-01T00:30:00Z")])
    pack = await _uc(pod=noisy).build(None, "default", "web-1")
    assert pack.verdict_tone == "warning"
    assert "已重启 12 次" in pack.verdict


@pytest.mark.asyncio
async def test_events_at_the_cap_say_older_ones_may_exist():
    """仓储按 limit 截断且不报总数 —— 报告只能说「只取了最近 N 条」。

    与 `resource_context._events` 同一条：达到上限时加一行 note，
    不猜总数。没有这行，一份「事件 50 条」的表格读起来像「就这些」。
    """
    from app.application.use_cases.evidence_pack import EVENT_LIMIT

    events = [_event(name=f"e{i}") for i in range(EVENT_LIMIT)]
    pack = await _uc(events=events).build(None, "default", "web-1")
    ev = next(s for s in pack.sections if s.title == "事件")
    assert str(EVENT_LIMIT) in ev.body
    assert "更早" in ev.body or "older" in ev.body.lower()


@pytest.mark.asyncio
async def test_findings_at_the_cap_say_more_were_cut():
    """检查器发现超过 MAX_FINDINGS 时被切片 —— 报告要说「还有」不是「就这些」。"""
    from app.application.use_cases.evidence_pack import MAX_FINDINGS
    from app.domain.services.checks.model import FindingRecord, Severity

    # run_checks 由 snapshot 产生；用 monkeypatch 替掉更直接
    monkeypatch = pytest.MonkeyPatch()
    try:
        many = [
            FindingRecord(rule_id=f"r{i}", severity=Severity.WARNING,
                          category="c", title="t", kind="Pod", name="web-1",
                          namespace="default", message="m")
            for i in range(MAX_FINDINGS + 3)
        ]
        monkeypatch.setattr(
            "app.application.use_cases.evidence_pack.run_checks",
            lambda snapshot: many,
        )
        pack = await _uc().build(None, "default", "web-1")
        sec = next(s for s in pack.sections if s.title == "检查器发现")
        assert str(MAX_FINDINGS) in sec.body
        assert "更多" in sec.body or "more" in sec.body.lower()
    finally:
        monkeypatch.undo()


@pytest.mark.asyncio
async def test_render_produces_a_standalone_document():
    html_text = await _uc().render(None, "default", "web-1")
    assert html_text.startswith("<!DOCTYPE html>")
    assert "http://" not in html_text
    assert "<script" not in html_text


# ── AI 结论要按 markdown 渲染成 HTML ────────────────────────────────────
#
# 报告是给第三个人看的离线 HTML。AI 结论此前是 `<pre>{_esc(text)}</pre>` ——
# 模型写的表格、标题、粗体在报告里是**未渲染的字面量**（`|`、`##`、`**`），
# 而同一段答案在界面上是渲染好的（`MarkdownAnswer.vue`）。
#
# 三件安全约束（报告是「零外链、无脚本、离线可打开」）：
#   - 原始 HTML 要**转义**，不能直通 —— markdown-it 默认 `html=True` 会放行
#     `<script>`；
#   - 图片不能渲染 —— `<img src>` 会让离线报告打开时去拉远程资源；
#   - `javascript:` 之类的链接不能变成可点的 href。


@pytest.mark.asyncio
async def test_the_ai_answer_renders_markdown_as_html():
    pack = await _uc().build(
        None, "default", "web-1",
        ai_answer="## 根因\n\n**缓存击穿**\n\n| 字段 | 值 |\n|---|---|\n| a | b |",
        ai_model="m1")
    ai = next(s for s in pack.sections if s.title == "AI 结论")
    assert "<table>" in ai.body, "markdown 表格要渲染成真表格"
    assert "<strong>" in ai.body or "<b>" in ai.body, "粗体要渲染"
    assert "<pre>" not in ai.body, "整段不该再裹在 <pre> 里"
    assert "| 字段 |" not in ai.body, "表格字面量不该留在报告里"


@pytest.mark.asyncio
async def test_raw_html_in_the_answer_is_escaped_not_passed_through():
    """markdown-it 默认 `html=True` 会把 `<script>` 原样输出 —— 必须显式关掉。"""
    pack = await _uc().build(
        None, "default", "web-1", ai_answer="<script>alert(1)</script>", ai_model="m1")
    ai = next(s for s in pack.sections if s.title == "AI 结论")
    assert "<script" not in ai.body
    assert "&lt;script" in ai.body


@pytest.mark.asyncio
async def test_an_image_in_the_answer_is_not_rendered_as_an_img_tag():
    """离线报告不能外联 —— `<img src="http://…">` 打开时就会去拉。"""
    pack = await _uc().build(
        None, "default", "web-1",
        ai_answer="![x](http://evil.example/p.png)", ai_model="m1")
    ai = next(s for s in pack.sections if s.title == "AI 结论")
    assert "<img" not in ai.body


@pytest.mark.asyncio
async def test_a_javascript_link_does_not_become_a_clickable_href():
    pack = await _uc().build(
        None, "default", "web-1",
        ai_answer="[x](javascript:alert(1))", ai_model="m1")
    ai = next(s for s in pack.sections if s.title == "AI 结论")
    assert "javascript:" not in ai.body.replace("javascript:alert(1)", ""), (
        "javascript: 不能被渲染成 href"
    )
    assert "<a " not in ai.body or "javascript:" not in ai.body.split("<a ")[1].split(">")[0]


@pytest.mark.asyncio
async def test_the_model_line_still_says_which_model():
    pack = await _uc().build(
        None, "default", "web-1", ai_answer="**ok**", ai_model="gpt-test")
    ai = next(s for s in pack.sections if s.title == "AI 结论")
    assert "gpt-test" in ai.body
