"""证据包导出的路由。

一个端点，返回**单个 HTML 文件**（`text/html`）。导出的是文件：所以带
`Content-Disposition: attachment` 与一个含对象名的文件名 —— 前端拿到的
就是能直接另存的那一份。

## 为什么是 POST（尽管它只读集群）

要导出的内容里有一段可选的 AI 结论原文（几 KB 的自由文本），把它放进
query string 就等于把它先写进 access log / 代理日志 —— 而**遮蔽在服务端
做**正是为了不让这些字出现在别处。放进请求体，它只到我们的处理器。

这不是写操作：它不改集群、不存任何东西。只读是**产品边界**（同 MCP
那 13 个工具），不是 HTTP 动词的语义。

## 没有权限码

Culprit 是自托管单用户：没有「谁能导出」这一层。日志那一节总是尝试带上；
读不到就是集群真的不给（kubeconfig / Teleport 角色裁的），由 k8s_call 如实报。
"""
from __future__ import annotations

import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.application.use_cases.evidence_pack import EvidencePackUseCases
from app.interface.api.v1.dependencies import evidence_uc
from app.interface.api.v1.k8s_errors import k8s_call

router = APIRouter(tags=["evidence"])

#: 文件名里的对象名只留安全字符 —— 一个带 `/` 或引号的 Pod 名（K8s 不允许，
#: 但这是导出文件的文件名，别把「不会发生」当防线）会让响应头变成两个。
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _filename(namespace: str, name: str) -> str:
    # 与前端 `lib/download.ts::evidenceFilename` 同一规则（文件名在那边拼，
    # 因为浏览器不把 Content-Disposition 交给 XHR）。
    safe = _UNSAFE.sub("_", f"{namespace}-{name}")[:120].strip("-")
    return f"culprit-evidence-{safe or 'pod'}.html"


class EvidenceIn(BaseModel):
    """导出请求体 —— 只有那段可选 AI 结论是自由文本，其余都在路径/查询里。"""

    #: 把读者的 AI 结论也带进报告（可选）。
    ai_answer: str = Field(default="", max_length=20_000)
    #: 那份结论是哪个模型 / 哪个端点给的 —— 数据流向必须说得出这两个。
    ai_model: str = Field(default="", max_length=200)
    ai_endpoint: str = Field(default="", max_length=500)


@router.post(
    "/pods/{namespace}/{name}/evidence",
    response_class=Response,
)
async def export_evidence(
    namespace: str,
    name: str,
    payload: EvidenceIn | None = None,
    context: str | None = Query(default=None, description="cluster context"),
    uc: EvidencePackUseCases = Depends(evidence_uc),
):
    """导出一次排查的现场 —— 单文件、离线可开、导出前脱敏。

    返回的是完整 HTML 文档。没有外链（无 CDN、无外部字体、无 `<script>`），
    导出时间与数据流向写在页面上，日志与 AI 结论都在服务端过遮蔽。

    日志那一节总是尝试带上 —— Culprit 是自托管单用户，没有「调用者没有
    读日志权限」这回事；读不到就是集群真的不给（kubeconfig / Teleport
    角色裁的陈），由 k8s_call 如实报。
    """
    body = payload or EvidenceIn()
    html_text = await k8s_call(
        uc.render(
            context, namespace, name,
            ai_answer=body.ai_answer, ai_model=body.ai_model,
            ai_endpoint=body.ai_endpoint,
            include_logs=True,
        ),
        what="导出证据包",
    )
    return Response(
        content=html_text,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{quote(_filename(namespace, name))}"
            ),
            # 一份报告不该被缓存成一个「这个对象现在长这样」的答案。
            "Cache-Control": "no-store",
        },
    )
