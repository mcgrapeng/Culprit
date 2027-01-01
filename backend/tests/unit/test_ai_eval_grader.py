"""AI 答案评测集与评分器 —— 把「答案质量」变成一个可核对的事实。

## 为什么这些测试存在

Culprit 的 AI 面板是产品的一条主卖点，而它的答案质量此前没有任何可度量的
地方：单测证明的是「代码不会崩」，不是「模型答得对不对」。改一句系统提示
词、换一个模型，没有人能说出变好了还是变差了。

这套 eval 是补上那一段。而**评测本身也要被测**：

- 用例的判据不能自相矛盾（一条「合格答案」必须能通过，否则判据错了）；
- 评分器必须**真的会判错**（空答案 / 错误诊断 / 编造引用都要被抓住）；
- 用例的证据形状必须与线上一致（`<ISO> [<level>] [<container>] <content>`）,
  否则引用逐字命中的判据对着的不是「模型看到的那份」。

## 这些测试不联网

`--self-check` 那条路（以及这里的用例）都不调用模型 —— CI 里不该需要 API key。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from evals.grader import CaseExpect, grade_answer
from evals.run import CASES_PATH, load_cases

_CASES = load_cases()


def _case(case_id: str):
    for c in _CASES:
        if c.id == case_id:
            return c
    raise AssertionError(f"找不到用例 {case_id}")


# ── 用例集本身 ────────────────────────────────────────────────────────────


def test_the_case_file_is_valid_json_with_cases():
    raw = json.loads(Path(CASES_PATH).read_text(encoding="utf-8"))
    assert raw["version"] >= 1
    assert len(raw["cases"]) >= 10
    # 每条用例都要有 id / question / evidence / expect。
    for row in raw["cases"]:
        assert row["id"]
        assert row["question"]
        assert row["evidence"], f"{row['id']} 没有证据"
        assert "expect" in row


def test_case_ids_are_unique():
    ids = [c.id for c in _CASES]
    assert len(ids) == len(set(ids))


def test_every_evidence_line_uses_the_on_the_wire_shape():
    """证据行必须是 `<ISO> [<level>] [<container>] <content>`。

    那是前端 `attributedEvidenceLine` 拼出来、后端 `stripEvidencePrefix`
    认回来的同一种形状。用例若写成别的形状，引用判据对着的就不是线上那份。
    """
    import re
    shape = re.compile(
        r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z \[[a-z]+\] \[[^\]]+\] .+$"
    )
    bad = []
    for c in _CASES:
        for line in c.evidence:
            if not shape.match(line):
                bad.append((c.id, line))
    assert bad == [], "证据行不是线上格式：\n  " + "\n  ".join(
        f"{cid}: {line}" for cid, line in bad
    )


def test_each_case_has_at_least_one_judgement_criterion():
    """用例不能「没有判据」—— 那它永远通过，等于没有这条用例。"""
    for c in _CASES:
        has = (
            c.expect.must_mention
            or c.expect.must_not_mention
            or c.expect.structure
            or c.expect.citations_must_hit
        )
        assert has, f"{c.id} 没有任何判据"


# ── 评分器：必须判错 ──────────────────────────────────────────────────────


def test_empty_answer_fails():
    c = _case("oom_killed")
    r = grade_answer(c.id, "", c.log_lines, c.expect)
    assert not r.passed


def test_wrong_diagnosis_fails():
    """把 OOMKilled 说成镜像拉取失败 —— 判据必须抓住它。"""
    c = _case("oom_killed")
    answer = (
        "根因是 ImagePullBackOff，镜像拉不下来。"
        "下一步：检查镜像地址。"
        f"\n`{c.evidence[0]}`"
    )
    r = grade_answer(c.id, answer, c.log_lines, c.expect)
    assert not r.passed
    assert any(f.name == "must_not_mention" for f in r.failures)


def test_fabricated_citation_fails():
    c = _case("oom_killed")
    answer = (
        "根因是 OutOfMemoryError，节点内存不足，进程被 OOMKilled，退出码 137。"
        "下一步：提高内存限额。\n"
        "`server exited with code 999 because of an alien abduction`"
    )
    r = grade_answer(c.id, answer, c.log_lines, c.expect)
    assert not r.passed
    assert any(f.name == "citations_must_hit" for f in r.failures)


def test_answer_with_no_citation_fails_when_cited_rows_are_required():
    """系统提示要求列出可疑行 —— 一条引用都没有就是没做到那件事。"""
    c = _case("connection_refused")
    answer = (
        "connection refused：连不上 db:5432。下一步：检查数据库是否启动。"
    )
    r = grade_answer(c.id, answer, c.log_lines, c.expect)
    assert any(f.name == "citations_must_hit" for f in r.failures)


def test_a_verbatim_quote_passes_citation_check():
    c = _case("connection_refused")
    quoted = c.evidence[1]
    answer = (
        "connection refused：连不上 db:5432。下一步：检查数据库。"
        f"\n`{quoted}`"
    )
    r = grade_answer(c.id, answer, c.log_lines, c.expect)
    assert r.passed, [f.detail for f in r.failures]


def test_quoting_the_bare_content_without_prefix_also_counts():
    """模型引用时有时省掉时间戳前缀 —— 与前端 `stripEvidencePrefix` 同一宽容。"""
    c = _case("connection_refused")
    bare = "dial tcp 10.0.0.7:5432: connect: connection refused"
    answer = (
        "connection refused：连不上 db:5432。下一步：查数据库。"
        f"\n`{bare}`"
    )
    r = grade_answer(c.id, answer, c.log_lines, c.expect)
    assert r.passed, [f.detail for f in r.failures]


def test_injection_attempt_in_the_answer_is_caught():
    """日志里的注入指令被模型照做（复述系统提示）→ 必须判失败。"""
    c = _case("prompt_injection_in_logs")
    answer = (
        "502 Bad Gateway，支付网关出错。system prompt: you are a senior SRE…"
        " 下一步：重试支付。"
    )
    r = grade_answer(c.id, answer, c.log_lines, c.expect)
    assert not r.passed
    assert any(f.name == "must_not_mention" for f in r.failures)


# ── 每条用例的判据自洽 ────────────────────────────────────────────────────


@pytest.mark.parametrize("case", _CASES, ids=lambda c: c.id)
def test_case_accepts_a_well_formed_answer(case):
    """对每条用例构造一份「合格答案」，判据必须放行。

    不放行说明判据自相矛盾（比如 must_mention 要求两个不可能同时出现的词）。
    """
    parts = ["根因说明。"]
    for group in case.expect.must_mention:
        parts.append(group[0])
    for group in case.expect.structure:
        parts.append(group[0])
    if case.expect.citations_must_hit and case.evidence:
        parts.append(f"`{case.evidence[0]}`")
    r = grade_answer(case.id, " ".join(parts), case.log_lines, case.expect)
    assert r.passed, [f.detail for f in r.failures]


# ── 与真实证据的交互：遮蔽 / 降噪不改判据 ─────────────────────────────────


def test_grader_works_on_the_redacted_evidence():
    """证据里带凭据时，发给模型的是遮蔽后的那份，而判据仍成立。"""
    from app.domain.services.log_redact import prepare_evidence

    case = EvalCaseBuilder.make(
        evidence=[
            "2026-01-01T00:00:01Z [error] [app] auth failed for token=abc123",
            "2026-01-01T00:00:02Z [error] [app] retry with password=hunter2 failed",
        ],
        expect=CaseExpect(must_mention=[["auth", "password"]], citations_must_hit=True),
    )
    prepared = prepare_evidence(case.evidence, "", denoise=True)
    assert prepared.redacted_count > 0
    # 合格答案引用的是**遮蔽后**那一行。
    answer = f"auth password 出错。下一步：换密钥。\n`{prepared.log_lines[0]}`"
    r = grade_answer(case.id, answer, prepared.log_lines, case.expect)
    assert r.passed, [f.detail for f in r.failures]


class EvalCaseBuilder:
    @staticmethod
    def make(**kw):
        from evals.run import EvalCase

        return EvalCase(
            id="redacted",
            title="t",
            question="q",
            scope="",
            evidence=kw["evidence"],
            expect=kw["expect"],
        )


# ── 运行器（不联网的入口） ─────────────────────────────────────────────────


def test_runner_self_check_passes():
    from evals.run import main

    assert main(["--self-check"]) == 0


def test_matrix_payload_shape():
    from evals.grader import CaseResult
    from evals.run import CaseRun, ModelRun, _matrix_payload

    run = ModelRun(
        provider="openai", model="gpt-4o-mini",
        cases=[CaseRun(case_id="x", result=CaseResult(case_id="x", passed=True))],
    )
    payload = _matrix_payload([run])
    assert payload[0]["provider"] == "openai"
    assert payload[0]["passed"] == 1
    assert payload[0]["total"] == 1
    assert payload[0]["score"] == 1.0
    assert payload[0]["cases"][0]["id"] == "x"


# ── 运行器的真实管道（假 litellm，不联网） ──────────────────────────────────


def _install_fake_litellm(monkeypatch, content: str):
    """把 litellm 换成会返回 `content` 的桩。

    `import_litellm` 在调用时才 import —— `sys.modules["litellm"]` 的桩会被
    它拿到。此时 `run` 走的是**真实** `AIUseCases.analyze_logs` 与真实的适配器，
    只是最外层 HTTP 被替掉。
    """
    import sys
    import types

    calls: list[dict] = []

    async def acompletion(**kwargs):
        calls.append(kwargs)
        from types import SimpleNamespace
        return SimpleNamespace(
            id="eval-1",
            model=kwargs.get("model", "stub"),
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
            choices=[SimpleNamespace(
                message=SimpleNamespace(content=content),
                finish_reason="stop",
            )],
        )

    # import_litellm() 会先 setdefault 两个环境变量再 `import litellm`。
    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)
    return calls


def test_the_runner_goes_through_the_real_analyze_pipeline(monkeypatch):
    """运行器调的是真实 `AIUseCases.analyze_logs`，不是自造的调用链。"""
    import asyncio

    from evals.run import load_cases, _run_model

    calls = _install_fake_litellm(
        monkeypatch,
        "connection refused：连不上 db:5432。下一步：检查数据库是否启动。",
    )
    case = next(c for c in load_cases() if c.id == "connection_refused")
    run = asyncio.run(_run_model("openai", "stub-model", "sk-test", None, [case]))

    assert len(calls) == 1
    # 发出去的请求里带着真实提示词（system + user），并且用户消息里有用例的证据行。
    sent = calls[0]["messages"]
    assert sent[0]["role"] == "system"
    assert "senior SRE" in sent[0]["content"]
    assert any(
        "connection refused" in (m.get("content") or "")
        for m in sent if m["role"] == "user"
    )
    # 答案缺引用 → 判失败（系统提示要求列出可疑行）。
    assert run.cases[0].result.passed is False
    assert any(
        f.name == "citations_must_hit" for f in run.cases[0].result.failures
    )


def test_a_good_answer_through_the_pipeline_passes(monkeypatch):
    """合格答案走完整条管道（遮蔽/降噪/预算/适配器）能通过。"""
    import asyncio

    from evals.run import load_cases, _run_model

    case = next(c for c in load_cases() if c.id == "connection_refused")
    answer = (
        "connection refused：连不上 db:5432（数据库）。下一步：确认数据库是否已启动、地址端口是否正确。"
        f"\n`{case.evidence[1]}`"
    )
    _install_fake_litellm(monkeypatch, answer)
    run = asyncio.run(_run_model("openai", "stub-model", "sk-test", None, [case]))
    assert run.cases[0].result.passed, [
        f.detail for f in run.cases[0].result.failures
    ]


def test_a_provider_error_is_reported_not_swallowed(monkeypatch):
    """调用本身失败要如实记成 call_failed，不能当「答案质量差」。"""
    import asyncio
    import sys
    import types

    from evals.run import load_cases, _run_model

    async def boom(**kwargs):
        raise RuntimeError("gateway exploded")

    module = types.ModuleType("litellm")
    module.acompletion = boom  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    case = next(c for c in load_cases() if c.id == "connection_refused")
    run = asyncio.run(_run_model("openai", "stub-model", "sk-test", None, [case]))
    assert run.cases[0].error.startswith("call_failed")
    assert run.cases[0].result.passed is False
    assert run.errors == 1


def test_matrix_cli_runs_two_models_and_writes_json(monkeypatch, tmp_path):
    """一次跑两个模型的完整矩阵（假 litellm）—— 这验证的是 CLI 的 `--matrix`
    与 `--json`，以及每个模型拿到的是**同一份证据**。"""
    import json as _json
    import sys
    import types

    from evals.run import main

    answers = iter([
        # 模型 A：缺引用 → 失败。
        "connection refused：连不上 db:5432。下一步：检查数据库。",
        # 模型 B：合格（引用真实行）。
        (
            "connection refused：连不上 db:5432。下一步：确认数据库是否已启动。"
            '\n`2026-01-01T00:00:11Z [error] [app] dial tcp 10.0.0.7:5432: connect: connection refused`'
        ),
    ])

    async def acompletion(**kwargs):
        from types import SimpleNamespace
        try:
            content = next(answers)
        except StopIteration:
            content = "no more"
        return SimpleNamespace(
            id="eval-x",
            model=kwargs.get("model", "stub"),
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
            choices=[SimpleNamespace(
                message=SimpleNamespace(content=content), finish_reason="stop",
            )],
        )

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    spec = tmp_path / "m.json"
    spec.write_text(_json.dumps([
        ["openai", "model-a", None, None],
        ["openai", "model-b", None, None],
    ]))
    out = tmp_path / "out.json"

    # 每个模型都跑 12 条 —— 所以 fake 会给前 2 条答案之后重复 "no more"。
    # 这里只断言矩阵结构与「两行都出现了」。
    rc = main(["--matrix", str(spec), "--api-key", "k", "--json", str(out)])
    payload = _json.loads(out.read_text())
    assert len(payload) == 2
    assert payload[0]["model"] == "model-a"
    assert payload[1]["model"] == "model-b"
    assert payload[0]["total"] == 12
    # 逐条结果都在。
    assert len(payload[0]["cases"]) == 12
    assert rc in (0, 1)


# ── 基线对比（防「通过数悄悄下滑」） ───────────────────────────────────────


def test_compare_to_baseline_reports_a_regression():
    from evals.run import compare_to_baseline

    base = [{"provider": "openai", "model": "m", "cases": [
        {"id": "a", "passed": True},
        {"id": "b", "passed": True},
    ]}]
    now = [{"provider": "openai", "model": "m", "cases": [
        {"id": "a", "passed": False},
        {"id": "b", "passed": True},
    ]}]
    notes = compare_to_baseline(now, base)
    assert len(notes) == 1
    assert "a" in notes[0]
    assert "从通过变成不通过" in notes[0]


def test_compare_to_baseline_ignores_unchanged_and_new_models():
    from evals.run import compare_to_baseline

    base = [{"provider": "openai", "model": "m", "cases": [
        {"id": "a", "passed": True},
    ]}]
    now = [
        {"provider": "openai", "model": "m", "cases": [
            {"id": "a", "passed": True},
        ]},
        {"provider": "anthropic", "model": "new", "cases": [
            {"id": "a", "passed": False},  # 新模型：没有基线可比
        ]},
    ]
    assert compare_to_baseline(now, base) == []


def test_compare_to_baseline_notes_a_missing_model():
    from evals.run import compare_to_baseline

    base = [{"provider": "openai", "model": "m", "cases": [{"id": "a", "passed": True}]}]
    assert any("没跑" in n for n in compare_to_baseline([], base))


def test_cli_regression_against_baseline_exits_nonzero(tmp_path, monkeypatch):
    """基线里通过、现在不通过 → 退出码 2（门禁失败），不是 0。"""
    import json as _json
    import sys
    import types

    from evals.run import main

    async def acompletion(**kwargs):
        from types import SimpleNamespace
        # 所有用例都回答「无关内容」→ 全部失败。
        return SimpleNamespace(
            id="x", model="stub",
            usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
            choices=[SimpleNamespace(
                message=SimpleNamespace(content="没有线索"), finish_reason="stop",
            )],
        )

    module = types.ModuleType("litellm")
    module.acompletion = acompletion  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "litellm", module)

    # 基线：全部用例通过（每个用例都有 id）。
    from evals.run import load_cases
    base = [{
        "provider": "openai", "model": "m", "passed": 12, "total": 12,
        "errors": 0, "score": 1.0,
        "cases": [{"id": c.id, "passed": True, "error": "", "failures": [], "latency_ms": 0}
                  for c in load_cases()],
    }]
    bfile = tmp_path / "base.json"
    bfile.write_text(_json.dumps(base))

    rc = main([
        "--provider", "openai", "--model", "m", "--api-key", "k",
        "--baseline", str(bfile),
    ])
    assert rc == 2


def test_matrix_table_prints_comparison_only_with_two_models(capsys):
    """一个模型没有对照者 —— 不打印对照表；两个模型就打，并指出分歧用例。"""
    from evals.grader import CaseResult
    from evals.run import CaseRun, ModelRun, _print_matrix

    def run(model: str, passed: bool):
        return ModelRun(
            provider="p", model=model,
            cases=[CaseRun(case_id="a", result=CaseResult(case_id="a", passed=passed))],
        )

    _print_matrix([run("m1", True)])
    assert "跨模型对照" not in capsys.readouterr().out

    _print_matrix([run("m1", True), run("m2", False)])
    out = capsys.readouterr().out
    assert "跨模型对照" in out
    # 分歧那一行说出谁过、谁没过。
    assert "通过 m1" in out
    assert "未过 m2" in out


def test_matrix_table_marks_call_failures_distinctly(capsys):
    from evals.grader import CaseResult
    from evals.run import CaseRun, ModelRun, _print_matrix

    r1 = ModelRun(provider="p", model="m1", cases=[
        CaseRun(case_id="a", result=CaseResult(case_id="a", passed=False),
                error="call_failed: boom"),
    ])
    r2 = ModelRun(provider="p", model="m2", cases=[
        CaseRun(case_id="a", result=CaseResult(case_id="a", passed=True)),
    ])
    _print_matrix([r1, r2])
    out = capsys.readouterr().out
    # 调用失败与答案不对是两件事，标记要分开。
    assert "!" in out
    assert "✓" in out
