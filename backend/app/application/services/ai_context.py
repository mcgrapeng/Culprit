"""集群上下文的组装 —— 在**后端**，不在前端。

以前这份快照是浏览器拼的：前端调 `/pods/stats`，把 phase 计数、节点就绪
数、告警数拼成一段 markdown，再 POST 给模型。三个问题：

**一、权限脱耦。** 那条路只要求 `ai.use`，而拼快照用的
`/pods/stats` 要求 `pods.read`。一个有 `ai.use` 但没有 `pods.read` 的人，
本来读不到集群，却可以**让模型替他读** —— 只要他自己编一份 context 发过去。
那不是权限检查失效，那是权限检查从来不在那条路上。

**二、同一屏两个口径。** 前端拼快照用的是裸 `phase`，而仪表盘和 Pod 列表
用的是判定桶（`pod_verdict.py`）。一个 phase 仍是 Running 但容器已经报错
的 Pod，在仪表盘上标红，在给模型的快照里是「running」。模型拿到的前提和
读者看到的事实对不上，答案从一开始就建立在错的前提上。

**三、事实可以编。** context 是客户端的自由文本 —— 后端照单全收。上面两条
都只是「上下文可能不准」，这一条是「上下文可以凭空造」。

所以快照在这里组装：读集群用同一个 use case、同一个判定服务，同一份权限。
**`None` 仍然是「读不到」**，不会被写成 0 —— 「0 个节点」是一个关于集群的
事实，而「读不到节点」是关于权限的事实，两者不能互相冒充。
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from app.application.ports.outbound import K8sRepositoryPort
from app.domain.entities.resources import K8sEvent, Node, Pod
from app.domain.services.log_parser import now_iso
from app.domain.services.pod_verdict import (
    VerdictTone,
    pod_needs_attention,
    pod_verdict_kind,
    pod_verdict_tone,
)
from app.domain.value_objects.primitives import LabelSelector

# 快照里点名多少个 Pod。模型不需要全部 —— 全集群 300 个 Pod 的清单会撑爆
# 上下文，而且真正值得看的永远是「坏了的」和「吵的」那几个。
MAX_NAMED_PODS = 8
# 告警事件取几条。
MAX_EVENTS = 5


def _showing_suffix(shown: int, total: int | None) -> str:
    """截断时说清「共多少、只列了前几」—— 模型不能把收到的当全部。"""
    if total is not None and total > shown:
        return f" (showing {shown} of {total})"
    return ""


@dataclass(frozen=True, slots=True)
class ClusterContext:
    """一次集群上下文组装的结果。

    `pods` 是快照里点过名的 Pod —— 答案里的 Pod 名**只**链接这些，因为它们
    是模型真正读到的东西，所以链接一定指向真实存在的 Pod。

    `unavailable` 列出读不到的那几项。读不到就说读不到。
    """

    cluster: str
    namespace: str
    view: str
    total_pods: int
    running: int
    pending: int
    failed: int
    succeeded: int
    # 坏了的 / 要人看一眼的 —— 用**判定桶**，不是裸 phase。
    error_pods: int
    warning_pods: int
    nodes_ready: int | None
    nodes_total: int | None
    warning_events: int | None
    pods: tuple[str, ...] = ()
    events: tuple[tuple[str, str, str, str], ...] = ()
    unavailable: tuple[str, ...] = ()
    extra: str = ""
    #: 取样时刻（UTC ISO）。面板停着半小时再问，模型和读者都要知道这份
    #: 事实是什么时候读的（08-P3-3）。
    as_of: str = ""
    #: 值得点名的 Pod 总数（点名的 list 被 MAX_NAMED_PODS 截断，模型要知道
    #: 自己只看到了一部分 —— 08-P3-2）。
    attention_total: int = 0

    def to_prompt(self) -> str:
        """给模型看的那份。

        机器面向，所以保持英文：模型读它，不是读者读它。
        """
        def _one_line(value: object) -> str:
            return " ".join(str(value).split())

        lines: list[str] = [
            f"# Cluster: {self.cluster or 'default'}",
            f"# Namespace: {self.namespace}",
            f"# As of: {self.as_of or now_iso()}",
            f"# View: {self.view}",
            "",
            "## Pod phases",
            (
                f"total={self.total_pods} running={self.running} "
                f"pending={self.pending} failed={self.failed} "
                f"succeeded={self.succeeded}"
            ),
            "",
            "## Pod health (verdict buckets)",
            f"broken={self.error_pods} needs_attention={self.warning_pods} ok={max(self.total_pods - self.error_pods - self.warning_pods, 0)}",
            "",
            "## Nodes",
            f"ready={self._nodes_text()}",
            "",
            "## Warning events",
            str(self.warning_events if self.warning_events is not None else "unavailable"),
        ]
        if self.pods:
            heading = "## Pods that need attention" + _showing_suffix(
                len(self.pods), self.attention_total,
            )
            lines += ["", heading]
            lines += [f"- {_one_line(p)}" for p in self.pods]
        if self.events:
            heading = "## Recent warning events" + _showing_suffix(
                len(self.events), self.warning_events,
            )
            lines += ["", heading]
            lines += [
                f"- [{_one_line(reason)}] {_one_line(kind)}/{_one_line(name)}: {_one_line(msg)}"
                for reason, kind, name, msg in self.events
            ]
        if self.unavailable:
            lines += [
                "",
                "## Not available",
                "These could not be read; do not state them as facts:",
                *[f"- {_one_line(u)}" for u in self.unavailable],
            ]
        if self.extra:
            lines += ["", self.extra]
        return "\n".join(lines)

    def _nodes_text(self) -> str:
        if self.nodes_total is None:
            return "unavailable"
        if self.nodes_ready is None:
            return f"?/{self.nodes_total}"
        return f"{self.nodes_ready}/{self.nodes_total}"


class ClusterContextBuilder:
    """把集群现状组装成模型的上下文。

    复用**同一套**判定服务（`pod_verdict`）和**同一个** K8s 端口 ——
    这正是这份快照与仪表盘口径一致的原因，而不是靠两处代码碰巧写一样。
    """

    def __init__(self, k8s: K8sRepositoryPort) -> None:
        self._k8s = k8s

    async def build(
        self,
        cluster: str | None,
        namespace: str | None,
        view: str = "unknown",
        extra: str = "",
        *,
        as_of: str | None = None,
    ) -> ClusterContext:
        from app.application.ports.outbound import LabelSelector

        # 每一份数据互相独立：节点列表被访问控制裁掉时 `list_nodes` 抛 403，
        # 而 Pod 数和告警数明明读得到 —— 整块失败会让读者看到「查询集群概览
        # 失败」，而实际上他只是没权限看节点。
        pods_r, nodes_r, events_r = await asyncio.gather(
            self._k8s.list_pods(cluster, namespace, LabelSelector(), None, None),
            self._k8s.list_nodes(cluster),
            self._k8s.list_events(cluster, namespace, None, 500),
            return_exceptions=True,
        )

        unavailable: list[str] = []
        if isinstance(pods_r, BaseException):
            raise pods_r
        pods: list[Pod] = pods_r

        nodes: list[Node] | None = None
        if isinstance(nodes_r, BaseException):
            unavailable.append("node list (not readable with your permissions)")
        else:
            nodes = nodes_r

        events: list[K8sEvent] | None = None
        if isinstance(events_r, BaseException):
            unavailable.append("warning events (not readable with your permissions)")
        else:
            events = events_r

        phase = {p: 0 for p in ("Running", "Pending", "Failed", "Succeeded")}
        for pod in pods:
            phase[pod.phase] = phase.get(pod.phase, 0) + 1

        # 判定桶 —— 与仪表盘、Pod 列表同一个服务。
        error_pods = warning_pods = 0
        for pod in pods:
            tone = pod_verdict_tone(pod)
            if tone is VerdictTone.ERROR:
                error_pods += 1
            elif tone is VerdictTone.WARNING:
                warning_pods += 1

        named = self._named_pods(pods)
        events_out = self._recent_warnings(events or [])
        attention_total = sum(
            1 for pod in pods if pod_needs_attention(pod) or pod.restart_count > 0
        )

        return ClusterContext(
            cluster=cluster or "",
            namespace=namespace or "all",
            view=view,
            total_pods=len(pods),
            running=phase.get("Running", 0),
            pending=phase.get("Pending", 0),
            failed=phase.get("Failed", 0),
            succeeded=phase.get("Succeeded", 0),
            error_pods=error_pods,
            warning_pods=warning_pods,
            nodes_ready=(None if nodes is None else sum(1 for n in nodes if n.is_ready)),
            nodes_total=(None if nodes is None else len(nodes)),
            warning_events=(
                None if events is None else sum(1 for e in events if e.is_warning)
            ),
            pods=tuple(named),
            events=tuple(events_out),
            unavailable=tuple(unavailable),
            extra=extra,
            as_of=as_of or now_iso(),
            attention_total=attention_total,
        )

    def _named_pods(self, pods: list[Pod]) -> list[str]:
        """值得点名的 Pod：坏了的、要人看一眼的、吵的。

        排序口径与判定服务一致 —— 坏了的排前面，其次是要人看一眼的，其次
        是重启次数多的。这样模型看到的顺序就是读者在列表里看到的顺序。
        """
        ranked = sorted(
            pods,
            key=lambda p: (
                -{"error": 2, "warning": 1}.get(
                    (pod_verdict_tone(p).value if pod_verdict_tone(p) else ""), 0
                ),
                -p.restart_count,
                p.name,
            ),
        )
        out: list[str] = []
        for pod in ranked:
            if not pod_needs_attention(pod) and pod.restart_count <= 0:
                continue
            kind = pod_verdict_kind(pod)
            suffix = f" ({kind})" if kind else ""
            out.append(f"{pod.namespace}/{pod.name} restarts={pod.restart_count}{suffix}")
            if len(out) >= MAX_NAMED_PODS:
                break
        return out

    def _recent_warnings(self, events: list[K8sEvent]) -> list[tuple[str, str, str, str]]:
        warnings = [e for e in events if e.is_warning]
        warnings.sort(key=lambda e: e.last_seen or "", reverse=True)
        return [
            (e.reason or "", e.involved_kind or "", e.involved_name or "", e.message or "")
            for e in warnings[:MAX_EVENTS]
        ]
