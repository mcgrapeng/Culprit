"""证据包的用例：从集群读一遍，组装成一个可导出的事实集合。

## 它读什么

一次排查的现场是五件事，各有各的来源（也各有各的「读不到」）：

| 节 | 来源 | 读不到时 |
|---|---|---|
| 判定与资源 | 该对象的 use case（Pod / Deployment / …） | 整份报告失败（没对象） |
| 事件 | `events` 的 use case | 那一节写「未包含」 |
| 日志 | `logs` 的 use case（服务端读，非客户端传） | 那一节写「未包含」 |
| 检查器发现 | `checks` 的发现（按该对象过滤） | 那一节写「未包含」 |
| AI 结论（可选） | 调用方给的文本（读者问过的那个） | 不出这一节 |

**每一节都会缺席**。缺席不等于「没有」—— 那正是 `EvidenceSection.missing`
存在的理由：页面上那一节会明说「未包含：没有权限读事件」。

## 遮蔽

一切文本在拼进报告之前过 `log_redact` —— **包括调用方给的那段 AI 结论**
（它可能逐字引用了带口令的日志行）。组装就在这里做，所以遮蔽只有一份
实现：`redact_text`。

## 不做缓存

一份现场快照。缓存它没有意义（人导出它是因为刚刚有事发生），而缓存
住一份「昨天的现场」是最糟的那种过时 —— 报告上的时间会说谎。
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.application.ports.outbound import K8sRepositoryPort
from app.application.use_cases.logs import LogUseCases
from app.domain.services.checks.registry import run as run_checks
from app.domain.services.evidence_pack import (
    DataFlow,
    EvidencePack,
    EvidenceSection,
    render_html,
)
from app.domain.services.log_redact import redact_text
from app.domain.services.pod_verdict import pod_verdict_tone
from app.domain.value_objects.primitives import ResourceRef

#: 报告里带多少行日志。与日志面板的默认回填同一个量级 —— 再多一份报告就
#: 变成日志转储了，而它的用途是「让对方看到现场」，不是「给对方全部日志」。
LOG_TAIL = 200
#: 报告里带几条事件。
EVENT_LIMIT = 50
#: 报告里带几条检查器发现。
MAX_FINDINGS = 50


def _esc(text: str) -> str:
    """HTML 转义。报告里的一切文本都是不可信输入。"""
    import html

    return html.escape(text, quote=True)


def _ai_answer_html(answer: str) -> str:
    """把模型的 markdown 答案渲染成报告里的 HTML。

    ## 为什么不是 `<pre>`

    报告是给第三个人看的离线 HTML。同一段答案在界面上是渲染好的
    （`MarkdownAnswer.vue`），而在报告里此前是 `<pre>{_esc(text)}</pre>`
    —— 模型写的表格、标题、粗体在报告里是**未渲染的字面量**（`|`、`##`、
    `**`）。

    ## 三条安全约束（报告是「零外链、无脚本、离线可打开」）

    1. **原始 HTML 必须转义。** markdown-it 默认 `html=True` 会把
       `<script>alert(1)</script>` 原样输出 —— 所以显式 `html: False`。
    2. **图片不渲染。** `<img src="http://…">` 会让离线报告在打开时去拉远程
       资源，破坏「零外链」。与前端 `utils/markdown.ts` 同一条policy：模型
       回答集群问题时不需要拉任何东西。
    3. **只有 http(s) 链接可变 href。** `javascript:` / `data:` 之类不能被
       渲染成可点的链接。与前端 `safeHref`（`^https?://`）同一口径。

    `linkify: False` 还有一层作用：gfm-like 预设的 linkify 会把裸 URL 自动
    成链接，而它需要 `linkify-it-py` —— 一个我们没声明的依赖。关掉它就不
    需要那个包（与前端「不自动链接裸 URL」也一致）。
    """
    from markdown_it import MarkdownIt

    md = MarkdownIt("gfm-like", {"html": False, "linkify": False})
    md.disable("image")
    md.validateLink = lambda url: url.lower().startswith(("http://", "https://"))
    return md.render(answer)


def _verdict_text(pod, tone) -> str:
    """把 Pod 判定翻成一句人话。

    `VerdictTone` 只有 error / warning 两档 —— `None` 是「没话可说」，
    也就是健康（`pod_verdict.py` 里写明的语义）。措辞是**描述事实**，
    不是「应该做什么」：报告里不指挥读者。

    ## 每一档要说自己是**哪条来路**

    WARNING 不是只有「反复重启」一种来路（`pod_verdict.py` 的 `pod_tone`
    折叠了三条：running 但未就绪、状态读不到、重启次数多）。把它们一律
    写成「有容器在反复重启」，等于替这个 Pod 说了一句它没有证据支持的话
    —— 一个 restart_count=0、只是就绪探针没过的容器会被报告说成在反复重启。
    所以这里按 `container_tone` 逐条读出真实来路。
    """
    from app.domain.services.pod_verdict import (
        ContainerTone,
        container_tone,
        is_noisy_restarts,
    )

    if tone is None:
        return "该 Pod 判定正常：没有未就绪的容器，也没有异常重启"

    tones = [(c, container_tone(c)) for c in pod.containers]
    if tone.value == "error":
        broken = [c for c, t in tones if t is ContainerTone.ERROR]
        if broken:
            c = broken[0]
            return f"该 Pod 处于故障状态：容器 {c.name} {c.reason or c.state}"
        return "该 Pod 处于故障状态：有容器未就绪"

    # WARNING —— 按真实来路说，不把一条原因套到另一条上。
    unreadable = [c for c, t in tones if t is ContainerTone.UNREADABLE]
    if unreadable:
        return (
            f"该 Pod 需要看一眼：容器 {unreadable[0].name} 的状态读不到"
            "（不是正常，是无法判断）"
        )
    not_ready = [c for c, t in tones if t is ContainerTone.WARNING]
    if not_ready:
        return (
            f"该 Pod 需要看一眼：容器 {not_ready[0].name} 在运行但未就绪"
            "（就绪探针未通过）"
        )
    if is_noisy_restarts(pod.restart_count):
        return f"该 Pod 需要看一眼：容器已重启 {pod.restart_count} 次"
    return "该 Pod 需要看一眼"


class EvidencePackUseCases:
    def __init__(self, scope: str, repo: K8sRepositoryPort, logs: LogUseCases):
        self._scope = scope
        self._repo = repo
        self._logs = logs

    async def build(
        self, cluster: str | None, namespace: str, name: str, *,
        ai_answer: str = "", ai_model: str = "", ai_endpoint: str = "",
        exported_at: str | None = None,
        include_logs: bool = True,
    ) -> EvidencePack:
        """组装一份证据包。对象本身读不到就往上抛（没有对象的报告没有意义）。

        `include_logs=False` 时日志那一节写成「未包含：没有 pods.logs 权限」
        —— 不是「没有日志」。路由按调用者自己的权限传这个值：
        `evidence.export` 与 `pods.logs` 是两个码，持前者不意味着持后者。
        """
        ref = ResourceRef(
            cluster=cluster or "", namespace=namespace, kind="Pod", name=name,
        )
        pod = await self._repo.get_pod(ref)
        tone = pod_verdict_tone(pod)
        redacted = 0

        # ── 资源事实 ──────────────────────────────────────────────────
        containers = "".join(
            f"<tr><td>{_esc(c.name)}</td><td>{_esc(c.image)}</td>"
            f"<td>{_esc(c.state)}</td><td>{c.restart_count}</td>"
            f"<td>{'是' if c.ready else '否'}</td></tr>"
            for c in pod.containers
        )
        resource_body = (
            f"<p>Phase：{_esc(pod.phase)} · 节点：{_esc(pod.node or '—')} · "
            f"重启次数：{pod.restart_count}</p>"
            f"<table><thead><tr><th>容器</th><th>镜像</th><th>状态</th>"
            f"<th>重启</th><th>就绪</th></tr></thead>"
            f"<tbody>{containers}</tbody></table>"
        )
        sections: list[EvidenceSection] = [
            EvidenceSection("资源", resource_body),
        ]
        reads: list[str] = [
            f"Pod {_esc(namespace)}/{_esc(name)}",
        ]

        # ── 事件（读不到就写缺席）─────────────────────────────────────
        try:
            events = await self._repo.list_events(
                cluster, namespace, name, EVENT_LIMIT,
            )
        except Exception:
            sections.append(EvidenceSection(
                "事件", missing="没有读权限或 apiserver 失败"))
        else:
            reads.append(f"事件 {len(events)} 条")
            if not events:
                body = "<p>这个 Pod 没有事件。</p>"
            else:
                cap_note = (
                    f'<p class="meta">只取了最近 {EVENT_LIMIT} 条事件'
                    f"（仓库按条数截断且不报总数）—— 更早的事件可能还有。</p>"
                    if len(events) >= EVENT_LIMIT else ""
                )
                rows = "".join(
                    f"<tr><td>{_esc(e.type)}</td><td>{_esc(e.reason)}</td>"
                    f"<td>{e.count}</td><td>{_esc(e.last_seen or '—')}</td>"
                    f"<td>{_esc(redact_text(e.message).text)}</td></tr>"
                    for e in events
                )
                body = cap_note + (
                    "<table><thead><tr><th>类型</th><th>原因</th><th>次数</th>"
                    f"<th>最近</th><th>消息</th></tr></thead><tbody>{rows}</tbody></table>"
                )
            sections.append(EvidenceSection("事件", body))

        # ── 日志（服务端读 + 遮蔽）──────────────────────────────
        if not include_logs:
            # 「读不到」不是「没有」：没有 pods.logs 时说清是权限，不说「没日志」。
            sections.append(EvidenceSection(
                "日志", missing="调用者没有 pods.logs 权限"))
        else:
            try:
                entries = await self._logs.read_history(ref, None, LOG_TAIL)
            except Exception:
                sections.append(EvidenceSection(
                    "日志", missing="没有读权限或 apiserver 失败"))
            else:
                raw = [e.content for e in entries]
                masked, count = _redact_lines(raw)
                redacted += count
                reads.append(f"日志 {len(raw)} 行")
                if not masked:
                    body = "<p>没有可读的日志行。</p>"
                else:
                    body = (
                        f"<p class=\"meta\">最近 {len(masked)} 行"
                        f"（服务端已遮蔽 {count} 处）</p>"
                        f"<pre>{_esc(chr(10).join(masked))}</pre>"
                    )
                sections.append(EvidenceSection("日志", body))

        # ── 检查器发现（按该对象过滤）───────────────────────────────
        try:
            snapshot = await self._repo.read_check_snapshot(cluster, namespace)
        except Exception:
            sections.append(EvidenceSection(
                "检查器发现", missing="没有读权限或 apiserver 失败"))
        else:
            matched = [
                f for f in run_checks(snapshot)
                if f.name == name and (f.namespace or namespace) == namespace
            ]
            findings = matched[:MAX_FINDINGS]
            reads.append(f"检查器 {len(findings)} 条发现")
            if not findings:
                body = "<p>这个对象没有检查器发现。</p>"
            else:
                cut = (
                    f'<p class="meta">共 {len(matched)} 条发现，报告只列出前'
                    f" {MAX_FINDINGS} 条 —— 更多见界面上的检查器面板。</p>"
                    if len(matched) > MAX_FINDINGS else ""
                )
                rows = "".join(
                    f"<tr><td>{_esc(f.severity.value)}</td>"
                    f"<td>{_esc(f.rule_id)}</td><td>{_esc(f.message)}</td></tr>"
                    for f in findings
                )
                body = cut + (
                    "<table><thead><tr><th>严重度</th><th>规则</th>"
                    f"<th>说明</th></tr></thead><tbody>{rows}</tbody></table>"
                )
            sections.append(EvidenceSection("检查器发现", body))

        # ── AI 结论（可选；同样过遮蔽）───────────────────────────────
        ai_used = bool(ai_answer.strip())
        if ai_used:
            r = redact_text(ai_answer)
            redacted += r.count
            sections.append(EvidenceSection(
                "AI 结论",
                # markdown 渲染成真 HTML —— 模型写的表格 / 标题 / 粗体此前在
                # 报告里是未渲染的字面量。安全约束见 `_ai_answer_html`。
                f"<div class=\"ai-answer\">{_ai_answer_html(r.text)}</div>"
                f"<p class=\"meta\">模型：{_esc(ai_model or '—')}</p>",
            ))

        return EvidencePack(
            exported_at=exported_at or datetime.now(timezone.utc).isoformat(),
            cluster=cluster or "",
            namespace=namespace,
            target=name,
            target_kind="Pod",
            verdict=_verdict_text(pod, tone),
            # `VerdictTone` 只有 error / warning —— `None` 是「没话可说」，
            # 在报告里就是 ok（同 pod_verdict.py 写明的语义）。
            verdict_tone=tone.value if tone is not None else "ok",
            sections=tuple(sections),
            flow=DataFlow(
                cluster_reads=tuple(reads),
                redacted_count=redacted,
                ai_used=ai_used,
                ai_model=ai_model,
                ai_endpoint=ai_endpoint,
            ),
        )

    async def render(
        self, cluster: str | None, namespace: str, name: str, *,
        ai_answer: str = "", ai_model: str = "", ai_endpoint: str = "",
        include_logs: bool = True,
    ) -> str:
        """组装并渲染成单文件 HTML 文本。"""
        pack = await self.build(
            cluster, namespace, name,
            ai_answer=ai_answer, ai_model=ai_model, ai_endpoint=ai_endpoint,
            include_logs=include_logs,
        )
        return render_html(pack)


def _redact_lines(lines: list[str]) -> tuple[list[str], int]:
    """逐行遮住疑似凭据，返回 (行, 遮蔽处数)。"""
    from app.domain.services.log_redact import redact_lines

    return redact_lines(lines)
