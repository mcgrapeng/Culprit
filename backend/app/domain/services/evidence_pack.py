"""证据包 —— 一次排查的现场，压成一个能离线打开的单文件 HTML。

## 为什么是「单文件 / 离线」

现场的第三个人拿到的东西应该能直接双击打开：不用装 Culprit、不用内网、
不用联网。所以：

- **零外链**：没有 CDN、没有外部字体、没有远程图片、没有 `<script>`。
  样式全部内联在 `<style>` 里，字体用系统字体栈。
- 一份文件 = 一个结论：把它当附件发出去，对方看到的就是你看到的。

一个断网环境下打不开的报告，等于没有报告 —— 而「打不开」最常见的
原因就是一个 `<link href="https://…">`。

## 必须自己说清的两件事

1. **导出时间与范围**。一份没有时间的报告，第二天就分不清是几点的事；
   一份没写范围（集群 / 命名空间 / 哪个对象）的报告会被当成全集群的。
2. **数据流向**。这份报告里有没有**发给过模型**的内容？发给了谁？
   日志有没有被遮蔽、蔽了几处？读者要能一眼看出「这份东西里哪些是
   集群原文、哪些是模型说的、哪些被改过」。

   不写这一段，读者就无从判断「这份报告能不能外发」—— 而那正是他
   导出它的原因。

## 脱敏仍然在服务端

渲染前一切文本都过 `log_redact`。日志行由服务端读（不是客户端传上来
的），模型答案文字即使来自客户端也照样过一遍遮蔽 —— 它可能逐字引用了
一行带口令的日志。**一条规则，一份实现**，与 `/ai/analyze` 同一个函数。

## 读不到就写「读不到」

每一节都能单独缺席（没权限 / apiserver 失败）。缺席的一节**不能**渲染
成「没有」—— 那会让读者以为这个 Pod 没有事件。`EvidenceSection.missing`
就是它：页面上那一节会明说「未包含：<原因>」。
"""
from __future__ import annotations

import base64
import html
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class EvidenceSection:
    """报告里的一节。

    `missing` 非空 → 这一节**没读到**（原因写在这里），而不是「没有」。
    """

    title: str
    body: str = ""
    missing: str = ""


@dataclass(frozen=True, slots=True)
class DataFlow:
    """数据流向披露 —— 读者要知道这份报告里有什么、去过哪。

    `ai_used` 为真时 `ai_endpoint` / `ai_model` 说明它被发到哪里；否则
    这份报告的全部内容都是集群原文（已遮蔽）。
    """

    #: 从集群读了多少处内容（Pod、事件、日志行、发现）。
    cluster_reads: tuple[str, ...] = ()
    #: 遮蔽了几处疑似凭据（服务端算的那个数）。
    redacted_count: int = 0
    #: 有没有内容被发给过模型。
    ai_used: bool = False
    ai_model: str = ""
    ai_endpoint: str = ""


@dataclass(frozen=True, slots=True)
class EvidencePack:
    """一次排查的证据包。"""

    #: ISO-8601 导出时间（UTC）—— 没有时间的报告第二天就读不懂。
    exported_at: str
    cluster: str = ""
    namespace: str = ""
    target: str = ""
    #: 目标是什么（Pod / Deployment / …）。
    target_kind: str = "Pod"
    #: 一句话结论（判定的口径，不是模型说的）。
    verdict: str = ""
    #: 判定桶：error | warning | ok | unknown
    verdict_tone: str = "unknown"
    sections: tuple[EvidenceSection, ...] = ()
    flow: DataFlow = field(default_factory=DataFlow)

    @property
    def title(self) -> str:
        scope = f"{self.target_kind} {self.namespace}/{self.target}".strip()
        return f"Culprit evidence — {scope}"


def _esc(text: str) -> str:
    """HTML 转义。

    报告里的一切文本都是不可信输入（日志行可以是任何东西，模型答案是
    模型写的）。所以**每一个**插值都从这里过 —— 没有例外、没有「这个
    字段应该安全」。
    """
    return html.escape(text, quote=True)


def _css() -> str:
    """内联样式。

    系统字体栈 —— 不引外部字体。一个 `<link>` 到 Google Fonts 就让这份
    报告在断网时变成半页乱码。
    """
    return """
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body {
  margin: 0; padding: 24px;
  font: 14px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
        "Helvetica Neue", Arial, "Noto Sans", sans-serif;
  color: #1a1a1a; background: #fff;
}
@media (prefers-color-scheme: dark) {
  body { color: #e8e8e8; background: #161616; }
  .card { background: #1f1f1f; border-color: #333; }
  pre, code { background: #101010; }
  .meta { color: #9a9a9a; }
}
h1 { font-size: 20px; margin: 0 0 4px; }
h2 { font-size: 15px; margin: 0 0 8px; }
.meta { color: #6a6a6a; font-size: 12px; }
.card {
  border: 1px solid #e2e2e2; border-radius: 8px;
  padding: 14px 16px; margin: 14px 0; background: #fff;
}
.tone-error { border-left: 3px solid #c0392b; }
.tone-warning { border-left: 3px solid #b7791f; }
.tone-ok { border-left: 3px solid #2f855a; }
.tone-unknown { border-left: 3px solid #888; }
.missing { color: #b7791f; font-style: italic; }
pre {
  margin: 0; padding: 10px; border-radius: 6px; background: #f5f5f5;
  overflow-x: auto; font-size: 12px; line-height: 1.5;
  white-space: pre-wrap; word-break: break-word;
}
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid #eee; }
th { color: #6a6a6a; font-weight: 600; }
.flow-list { margin: 0; padding-left: 18px; }
/* AI 结论按 markdown 渲染 —— 它出的元素（引用、列表、标题、分隔线）要有样式，
   否则在报告里是一段没有层级的文字。 */
.ai-answer > :first-child { margin-top: 0; }
.ai-answer > :last-child { margin-bottom: 0; }
.ai-answer h2 { font-size: 15px; margin: 12px 0 6px; }
.ai-answer h3, .ai-answer h4 { font-size: 14px; margin: 10px 0 4px; }
.ai-answer p { margin: 6px 0; }
.ai-answer ul, .ai-answer ol { margin: 6px 0; padding-left: 20px; }
.ai-answer li { margin: 2px 0; }
.ai-answer blockquote {
  margin: 6px 0; padding: 2px 10px; border-left: 3px solid #e2e2e2; color: #555;
}
.ai-answer hr { border: 0; border-top: 1px solid #e2e2e2; margin: 12px 0; }
.ai-answer code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.92em; background: #f5f5f5; border-radius: 3px; padding: 1px 4px;
}
.ai-answer pre code { background: none; padding: 0; }
.ai-answer a { color: #1a5fb4; }
@media (prefers-color-scheme: dark) {
  .ai-answer code { background: #101010; }
  .ai-answer blockquote { border-left-color: #333; color: #aaa; }
  .ai-answer hr { border-top-color: #333; }
  .ai-answer a { color: #7cb7ff; }
}
"""


def _section_html(section: EvidenceSection) -> str:
    if section.missing:
        # 缺席的一节要说清楚是**没读到** —— 渲染成空表就是「没有」。
        return (
            f'<section class="card">'
            f'<h2>{_esc(section.title)}</h2>'
            f'<p class="missing">未包含：{_esc(section.missing)}</p>'
            f'</section>'
        )
    return (
        f'<section class="card">'
        f'<h2>{_esc(section.title)}</h2>'
        f'{section.body}'
        f'</section>'
    )


def _flow_html(flow: DataFlow) -> str:
    rows: list[str] = []
    for r in flow.cluster_reads:
        rows.append(f"<li>集群读取：{_esc(r)}</li>")
    rows.append(
        f"<li>服务端遮蔽：{flow.redacted_count} 处疑似凭据</li>"
    )
    if flow.ai_used:
        where = flow.ai_endpoint or "（未记录）"
        model = flow.ai_model or "（未记录）"
        rows.append(
            f"<li>模型：{_esc(model)} · {_esc(where)}"
            f"（这份报告里的 AI 段落发过给该模型）</li>"
        )
    else:
        rows.append("<li>模型：未使用 —— 本报告全部内容均为集群原文</li>")
    body = '<ul class="flow-list">' + "".join(rows) + "</ul>"
    return f'<section class="card"><h2>数据流向</h2>{body}</section>'


def render_html(pack: EvidencePack) -> str:
    """渲染成单文件 HTML —— 无外链、无脚本、离线可用。

    所有文本都从 `_esc` 过。**没有 `<script>`**：报告是静态的，而脚本是
    唯一能让一份「附件」在打开时做别的事的东西。
    """
    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_esc(pack.title)}</title>",
        f"<style>{_css()}</style>",
        "</head>",
        "<body>",
        f"<h1>{_esc(pack.title)}</h1>",
        f'<p class="meta">导出时间：{_esc(pack.exported_at)} · '
        f"集群：{_esc(pack.cluster or 'default')} · "
        f"范围：{_esc(pack.namespace or '_all')} · "
        f"导出工具：Culprit</p>",
        f'<section class="card tone-{_esc(pack.verdict_tone)}">'
        f"<h2>判定</h2>"
        f"<p>{_esc(pack.verdict or '（没有判定可给）')}</p>"
        f"</section>",
    ]
    parts.extend(_section_html(s) for s in pack.sections)
    parts.append(_flow_html(pack.flow))
    parts += ["</body>", "</html>"]
    return "\n".join(parts)


def inline_data_uri(png_bytes: bytes) -> str:
    """把一小张图嵌成 data: URI（`file://`/离线时也能显示）。

    只有非外链的内嵌资源才允许出现在报告里 —— 这是「零外链」的一个例外，
    因为它不发起请求。
    """
    b64 = base64.b64encode(png_bytes).decode("ascii")
    return f"data:image/png;base64,{b64}"
