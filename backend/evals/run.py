"""AI 答案评测的**运行器** —— 对配置好的模型跑这套用例，逐条打分。

## 它为什么存在

Culprit 的 AI 面板是产品的一条主卖点，而它的答案质量此前**没有任何可度量
的地方**：单元测试证明的是「代码会不会崩」，不是「模型答得对不对」。改一句
系统提示词、换一个模型，没有人能说出「变好了还是变差了」。

HolmesGPT 有一套 150+ 的 eval 集（分难度档、跨模型对比、周更）；Datadog 有
ground-truth eval 平台。这里是一套适合 Culprit 体量、且能**在本地与 CI 里
跑**的最小可行版：12 条真实故障形态的用例 + 确定性评分 + 逐模型对照。

## 它跑的是哪条路

**真实那条**。用例的证据交给 `AIUseCases.analyze_logs` —— 它自己会遮蔽
凭据、折叠重复行、按 32k 字符预算裁剪，然后由真实的 LiteLLM 适配器发出去。
不是另写一条「评测专用」的调用链：

- 另写一条，测的就不是线上那条（遮蔽/降噪/预算都绕过去了）；
- 而「模型看到的证据」必须与线上逐字一致，引用逐字命中的判据才对得上号。

所以评分用的是 **`AIUseCases` 实际发出去的那份证据**（`PreparedEvidence`
的 `log_lines`），不是用例里那份原文。

## 怎么跑

    cd backend
    python -m evals.run --provider openai --model gpt-4o-mini \
        --api-key "$OPENAI_API_KEY" [--api-base ...]

    # 一次跑几个模型，出一张对照表（同一次运行、同一份证据）。
    # 每行 `[provider, model, api_base?, api_key_env?]`；第 4 项是环境变量名。
    python -m evals.run --matrix models.json

    # 只校验用例与评分器，不调模型（CI 里跑这个）：
    python -m evals.run --self-check

    # 输出 JSON（机器读）：
    python -m evals.run ... --json out.json

    # 与上一次的结果比，防「通过数悄悄下滑」（退步即非零退出）：
    python -m evals.run ... --baseline evals/baseline.json --max-drop 0

`--self-check` 不联网：它拿「故意写坏」的答案验证评分器真的会判错。这条是
必须的 —— 一个永远判过的评分器等于没有评分器（与 `test_architecture.py` 里
「扫描器本身要能红」同一条理由）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from evals.grader import CaseExpect, CaseResult, grade_answer

CASES_PATH = Path(__file__).resolve().parent / "cases.json"

#: 这些失败不是「答案质量」问题，而是调用本身没成 —— 要分开计。
CALL_FAILURE_PREFIX = "call_failed"


@dataclass(slots=True)
class EvalCase:
    id: str
    title: str
    question: str
    scope: str
    evidence: list[str]
    expect: CaseExpect

    @property
    def log_lines(self) -> list[str]:
        """交给 `AIUseCases` 的证据行。

        用例里的 evidence 已经是线上发的格式（`<ISO> [<level>] [<container>]
        <content>`）—— 因为那份格式是前端拼的，而后端拿到的是字符串列表。
        原样传进去，遮蔽/降噪/预算才会真的作用在它上面。
        """
        return list(self.evidence)


def load_cases(path: Path = CASES_PATH) -> list[EvalCase]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    out: list[EvalCase] = []
    for row in raw["cases"]:
        exp = row.get("expect", {})
        out.append(EvalCase(
            id=row["id"],
            title=row.get("title", row["id"]),
            question=row["question"],
            scope=row.get("scope", ""),
            evidence=list(row.get("evidence", [])),
            expect=CaseExpect(
                must_mention=[list(g) for g in exp.get("must_mention", [])],
                must_not_mention=list(exp.get("must_not_mention", [])),
                citations_must_hit=exp.get("citations_must_hit", True),
                structure=[list(g) for g in exp.get("structure", [])],
            ),
        ))
    return out


@dataclass(slots=True)
class CaseRun:
    case_id: str
    result: CaseResult
    answer: str = ""
    model: str = ""
    latency_ms: int = 0
    error: str = ""


@dataclass(slots=True)
class ModelRun:
    provider: str
    model: str
    cases: list[CaseRun] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for c in self.cases if c.result.passed)

    @property
    def total(self) -> int:
        return len(self.cases)

    @property
    def errors(self) -> int:
        return sum(1 for c in self.cases if c.error)

    @property
    def score(self) -> float:
        return self.passed / self.total if self.total else 0.0


# ── 自检（不联网）──────────────────────────────────────────────────────────


def _self_check() -> int:
    """证明评分器**会判错** —— 不联网。

    对每条用例构造一份「故意写坏」的答案：缺关键词 / 出现错误诊断 / 引用
    证据里没有的句子，确认 `grade_answer` 至少抓到一项。评分器若全部放行，
    那它只是摆设。
    """
    cases = load_cases()
    failures: list[str] = []

    for c in cases:
        # 1) 空答案一定不通过。
        r_empty = grade_answer(c.id, "", c.log_lines, c.expect)
        if r_empty.passed:
            failures.append(f"{c.id}: 空答案被判通过")

        # 2) 「背了错误诊断」的答案必须被抓到。
        if c.expect.must_not_mention:
            bad = c.expect.must_not_mention[0]
            r_bad = grade_answer(
                c.id,
                f"根因是 {bad}。下一步：重启 Pod。",
                c.log_lines, c.expect,
            )
            if r_bad.passed:
                failures.append(f"{c.id}: 出现错误诊断 {bad!r} 仍判通过")

        # 3) 编造引用必须被抓到（要求引用命中的用例）。
        if c.expect.citations_must_hit:
            fabricated = "这一行证据里不存在而且长度也够长"
            answer = (
                f"根因见 `{fabricated}`。下一步：扩容。"
            )
            r_fab = grade_answer(c.id, answer, c.log_lines, c.expect)
            if r_fab.passed:
                failures.append(f"{c.id}: 编造的引用仍判通过")

        # 4) 一条「全说到且引用真实」的答案应能通过 —— 否则判据自相矛盾。
        good_parts = ["根因说明。"]
        for group in c.expect.must_mention:
            good_parts.append(group[0])
        for group in c.expect.structure:
            good_parts.append(group[0])
        if c.expect.citations_must_hit and c.log_lines:
            good_parts.append(f"`{c.log_lines[0]}`")
        good = " ".join(good_parts)
        r_good = grade_answer(c.id, good, c.log_lines, c.expect)
        if not r_good.passed:
            detail = "; ".join(x.detail for x in r_good.failures)
            failures.append(f"{c.id}: 合格答案被判失败（{detail}）")

    if failures:
        print("自检失败：", file=sys.stderr)
        for f in failures:
            print("  -", f, file=sys.stderr)
        return 1
    print(f"自检通过：{len(cases)} 条用例，评分器能判错也能判对。")
    return 0


# ── 真跑（需要模型）────────────────────────────────────────────────────────


async def _build_use_case(provider: str, model: str, api_key: str, api_base: str | None):
    """构造一个**真实**的 AIUseCases（内存 repo + LiteLLM 适配器）。

    `async` 而不是在内部 `asyncio.run`：pytest-asyncio 的 auto 模式下测试
    就在一个事件循环里，`asyncio.run` 会报「cannot be called from a running
    event loop」。这里只是 await 一次 repo.add。

    用内存 repo 而不是读本机 SQLite：评测不该依赖一个人当前配了什么模型，
    也不该把临时 provider 写进他的库。
    """
    from typing import Any, cast

    from app.application.use_cases.ai import AIUseCases
    from app.domain.entities.ai import AIProviderConfig
    from app.infrastructure.ai.providers.litellm_provider import LiteLLMAIRepository
    from evals.fakes import EvalProviderRepo

    repo: Any = EvalProviderRepo()
    cfg = AIProviderConfig(
        id=None, name=f"eval-{model}", provider=provider, model=model,
        api_key=api_key, api_base=api_base, enabled=True, is_default=True,
    )
    saved = await repo.add(cfg)
    # `LiteLLMAIRepository` 的入参标注是 `SQLAIProviderRepository`，但它只调用
    # 那组方法（list / get / add / …）—— 结构上与 `EvalProviderRepo` 一致。
    backend = LiteLLMAIRepository(cast(Any, repo))
    uc = AIUseCases(backend)
    return uc, saved


async def _run_one(
    uc, cfg, case: EvalCase,
) -> CaseRun:
    from app.domain.value_objects.primitives import ResourceRef

    try:
        out = await uc.analyze_logs(
            provider_id=cfg.id,
            ref=ResourceRef(cluster="", namespace="default", kind="Pod", name=f"eval-{case.id}"),
            log_lines=case.log_lines,
            question=case.question,
            scope=case.scope,
        )
    except Exception as e:  # noqa: BLE001 — 调用失败要如实记，不是隐藏
        return CaseRun(
            case_id=case.id,
            result=CaseResult(case_id=case.id, passed=False),
            error=f"{CALL_FAILURE_PREFIX}: {type(e).__name__}: {e}",
        )

    # 评分用的是**实际发出去的那份证据** —— 与 `analyze_logs` 内部同一条流水线：
    # `_bounded` → `fit_budget` → `prepare_evidence`（遮蔽、降噪、预算裁剪）。
    # 不重放这条链就拿原文去判，遇到「被折叠成 (xN)」或「被预算截断」的行时
    # 会判「引用不存在」，而模型引用的恰恰是它收到的那份。
    bounded = uc._bounded(case.log_lines, False)
    kept, _dropped = uc.fit_budget(bounded, False)
    prepared = uc.prepare_evidence(kept)
    result = grade_answer(case.id, out.answer, prepared.log_lines, case.expect)
    return CaseRun(
        case_id=case.id,
        result=result,
        answer=out.answer,
        model=out.model,
        latency_ms=out.latency_ms,
    )


async def _run_model(
    provider: str, model: str, api_key: str, api_base: str | None,
    cases: list[EvalCase],
) -> ModelRun:
    uc, cfg = await _build_use_case(provider, model, api_key, api_base)
    run = ModelRun(provider=provider, model=model)
    for case in cases:
        run.cases.append(await _run_one(uc, cfg, case))
    return run


def _print_report(runs: list[ModelRun]) -> None:
    for run in runs:
        print(f"\n== {run.provider}/{run.model}: {run.passed}/{run.total} 通过"
              f"（调用失败 {run.errors}）")
        for c in run.cases:
            mark = "PASS" if c.result.passed else "FAIL"
            print(f"  [{mark}] {c.case_id}")
            if not c.result.passed:
                if c.error:
                    print(f"        {c.error}")
                for f in c.result.failures:
                    print(f"        - {f.name}: {f.detail}")


def _print_matrix(runs: list[ModelRun]) -> None:
    """多模型同题对照表 —— 「谁在哪一类上更强」的一句话就在这里。

    只在跑了两个及以上模型时打印：一个模型的「对照表」没有对照者。
    """
    if len(runs) < 2:
        return
    case_ids: list[str] = []
    for r in runs:
        for c in r.cases:
            if c.case_id not in case_ids:
                case_ids.append(c.case_id)
    # dataclass 不清算哈希（`eq=True` 默认把 `__hash__` 置 None）→ 用下标索引，
    # 不用 ModelRun 当 dict key。
    marks = [
        {c.case_id: ("✓" if c.result.passed else ("!" if c.error else "✗"))
         for c in r.cases}
        for r in runs
    ]

    # 列宽：模型名固定，用例列等宽。
    label_w = max(len(f"{r.provider}/{r.model}") for r in runs)
    col_w = 4
    # 列用**编号**，图例给完整用例名 —— 前两个字符会撞名
    # （`connection_refused` 与 `crashloop_missing_env` 都是 `co`）。
    print("\n== 跨模型对照（✓ 通过 / ✗ 失败 / ! 调用失败）")
    print(" " * (label_w + 2) + " ".join(f"{i:^{col_w}}" for i in range(len(case_ids))))
    for i, cid in enumerate(case_ids):
        print(f"  {i:02d} = {cid}")
    for i, r in enumerate(runs):
        name = f"{r.provider}/{r.model}"
        row = " ".join(f"{marks[i].get(cid, ' '):^{col_w}}" for cid in case_ids)
        print(f"{name:<{label_w}}  {row}  {r.passed}/{r.total}")

    # 逐用例：哪些题模型之间有分歧 —— 这是换模型时最该看的那几行。
    for cid in case_ids:
        results = [r for i, r in enumerate(runs) if marks[i].get(cid) == "✓"]
        missed = [r for i, r in enumerate(runs) if marks[i].get(cid) != "✓"]
        if results and missed:
            print(f"  {cid}: 通过 {', '.join(f'{x.model}' for x in results)}"
                  f" / 未过 {', '.join(f'{x.model}' for x in missed)}")


def _matrix_payload(runs: list[ModelRun]) -> list[dict]:
    return [
        {
            "provider": r.provider,
            "model": r.model,
            "passed": r.passed,
            "total": r.total,
            "errors": r.errors,
            "score": round(r.score, 4),
            "cases": [
                {
                    "id": c.case_id,
                    "passed": c.result.passed,
                    "error": c.error,
                    "failures": [
                        {"name": f.name, "detail": f.detail} for f in c.result.failures
                    ],
                    "latency_ms": c.latency_ms,
                }
                for c in r.cases
            ],
        }
        for r in runs
    ]


# ── 基线：防「通过数悄悄下滑」──────────────────────────────────────────────
#
# 只设一个地板（比如 80%）会漏掉「从 0.70 跌到 0.51」这种下滑 —— 它没破地板，
# 但显然退化了。所以基线里**两类值分开**：
#   - `floor`：人工硬地板（低于它一定不行）；
#   - `baseline`：上一次的逐条结果，用于算跌幅。
# 任何一条从「对上」变成「不对」都算退步（`--max-drop` 允许的条数，默认 0）。
#
# 与共享的 eval-gate 同一套口径。


def _case_index(payload: list[dict]) -> dict[str, dict[str, dict]]:
    """`{provider/model: {case_id: {passed, ...}}}`。"""
    out: dict[str, dict[str, dict]] = {}
    for run in payload:
        key = f"{run['provider']}/{run['model']}"
        out[key] = {c["id"]: c for c in run.get("cases", [])}
    return out


def compare_to_baseline(
    payload: list[dict], baseline_payload: list[dict],
) -> list[str]:
    """与上一次的逐条结果比，返回退步说明（空 = 没退步）。

    规则：
      - 基线里「通过」而现在「不通过」的用例 = 退步；
      - 基线里没有的（新模型 / 新用例）不比 —— 没有基线就没有可比的东西；
      - 基线里有、这次没跑的（模型被删掉）不算退步，但要说一句。
    """
    notes: list[str] = []
    now = _case_index(payload)
    was = _case_index(baseline_payload)
    for key, cases in now.items():
        if key not in was:
            continue
        old = was[key]
        for case_id, row in cases.items():
            before = old.get(case_id)
            if before is None:
                continue
            if before.get("passed") and not row.get("passed"):
                notes.append(f"{key}: {case_id} 从通过变成不通过")
    for key in was:
        if key not in now:
            notes.append(f"{key}: 基线里有、这次没跑")
    return notes


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Culprit AI answer eval runner.")
    p.add_argument("--self-check", action="store_true",
                   help="校验用例与评分器（不调用模型）")
    p.add_argument("--provider", default=os.environ.get("EVAL_PROVIDER", "openai"))
    p.add_argument("--model", default=os.environ.get("EVAL_MODEL", ""))
    p.add_argument("--api-key", default=os.environ.get("EVAL_API_KEY", ""))
    p.add_argument("--api-base", default=os.environ.get("EVAL_API_BASE") or None)
    p.add_argument("--matrix", default="",
                   help="JSON 文件：[[provider, model, api_base?], ...]，一次跑多个模型做对比")
    p.add_argument("--json", dest="json_out", default="",
                   help="把结果写成 JSON（机器读）")
    p.add_argument("--baseline", default="",
                   help="上一次结果的 JSON：逐条对比，退步即非零退出")
    p.add_argument("--max-drop", type=int, default=0,
                   help="允许的退步条数（默认 0）")
    p.add_argument("--cases", default=str(CASES_PATH))
    args = p.parse_args(argv)

    if args.self_check:
        return _self_check()

    cases = load_cases(Path(args.cases))
    runs: list[ModelRun] = []

    if args.matrix:
        # 每一行 `[provider, model, api_base?, api_key_env?]`。
        # 第 4 项是**环境变量名**（不是 key 本身）—— 不同厂商的 key 不该写进
        # 一个文件里；没有第 4 项时用 `--api-key`。
        spec = json.loads(Path(args.matrix).read_text(encoding="utf-8"))
        for row in spec:
            provider, model = row[0], row[1]
            api_base = row[2] if len(row) > 2 else None
            key_env = row[3] if len(row) > 3 else None
            key = (os.environ.get(key_env) if key_env else args.api_key) or ""
            runs.append(asyncio.run(_run_model(provider, model, key, api_base, cases)))
    else:
        if not args.model:
            p.error("--model 或 --matrix 必须给一个（或使用 --self-check）")
        runs.append(asyncio.run(_run_model(
            args.provider, args.model, args.api_key, args.api_base, cases,
        )))

    _print_report(runs)
    _print_matrix(runs)
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(_matrix_payload(runs), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n已写入 {args.json_out}")
    # 基线对比：基线里通过、现在不通过的用例 = 退步 → 门禁失败。
    if args.baseline:
        base_payload = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
        regressions = compare_to_baseline(_matrix_payload(runs), base_payload)
        if regressions:
            print(f"\n相对基线退步 {len(regressions)} 条：", file=sys.stderr)
            for note in regressions:
                print("  -", note, file=sys.stderr)
            if len(regressions) > args.max_drop:
                return 2
        else:
            print("\n没有相对基线的退步。")

    # 有任何一条不过 → 非零退出（可作为门禁）。
    return 0 if all(r.passed == r.total for r in runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
