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
from app.application.services.ai_timeline import build_timeline_lines
from app.domain.services.pod_verdict import (
    VerdictTone,
    ContainerTone,
    container_tone,
    pod_needs_attention,
    pod_verdict_kind,
    pod_verdict_tone,
)
from app.domain.value_objects.primitives import LabelSelector, ResourceRef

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


# ── Pod 级事实（`POST /ai/pods/{ns}/{name}` 的证据）──────────────────────
#
# 与 `resource_context.py` / `node_context.py` 同一条纪律：**每一项要么是读到
# 的事实，要么明写 `unreadable`**。这里多一条 Pod 特有的：
#
# * **空容器列表是「读不到」，不是「没有容器」。** `pod_verdict.pod_tone` 已经
#   这么写了（空列表返回 None —— 读不到，不是「没事」），这里照同一口径渲染，
#   否则模型会说「这个 Pod 没有任何容器」。
# * **conditions 是三态**：`conditions_readable=False` 是 apiserver 没给这个
#   字段；`True` 且为空才是「确实没有条件」。两者不能互相冒充。
# * **事件读不到只降级那一段**，不拖垮整次组装 —— 与资源上下文同法。
#
# 判定复用 `pod_verdict`（Pod 列表 / 详情用的同一份），容器那一行用同文件的
# `container_tone` —— 这里不自写任何判定。

#: 每个 Pod 取几条事件。与 Pod 详情页的事件窗口同一个过滤口径（`involved`
#: 精确匹配），只是给模型的量更小 —— 事件堆多了会把真正的那条埋掉。
POD_EVENT_LIMIT = 10


def _one_line(text: object) -> str:
    """把外部文本压成单行：防止换行伪造 `verdict:` / `# Verdict:` 等提示头。"""
    return " ".join(str(text).split())


@dataclass(frozen=True, slots=True)
class PodContext:
    """一次 Pod 上下文组装的结果。

    只有 `prompt` —— 它就是原样进提示词的那段文本。判定、读不到的维度都在
    文本里（`# Verdict:` / `# Could not read:`），没有第二个消费者要读它们
    的结构化形态，所以这里不多带一份会漂的副本。
    """

    prompt: str = ""


def _pod_section(pod: Pod) -> tuple[list[str], list[str]]:
    """Pod 自己的字段。返回 (行, 读不到的维度)。"""
    # `Pod.restart_count` 是**容器重启数之和** —— 容器状态读不到时它算出来是
    # 0，而那是「读不到」，不是「一次都没重启过」。写成 0 就是一句关于集群的
    # 假话，而模型会照着它说。读到但一个容器也没有是另一种事实：0 是真的。
    restarts = str(pod.restart_count) if pod.containers_readable or pod.containers else "unreadable"
    lines = [
        "## Pod",
        f"- name: {_one_line(pod.name)}",
        f"  namespace: {_one_line(pod.namespace)}",
        f"  phase: {_one_line(pod.phase)}",
        f"  node: {_one_line(pod.node or 'unset')}",
        f"  pod_ip: {_one_line(pod.pod_ip or 'unset')}",
        f"  age: {pod.age or 'unreadable'}",
        f"  reason: {_one_line(pod.reason or 'none')}",
        f"  message: {_one_line(pod.message or 'none')}",
        f"  owner: {_one_line(f'{pod.owner_kind}/{pod.owner_name}') if pod.owner else 'none'}",
        f"  restart_count: {restarts}",
    ]
    return lines, ([] if pod.age_seconds is not None else ["age"])


def _container_sections(pod: Pod) -> tuple[list[str], list[str]]:
    """每个容器的状态。三态：字段读不到 / 读到但空 / 逐条。

    `containers_readable=False` 是 apiserver 没给 `status.containerStatuses`
    —— 与「读到了，一个容器也没有」是两件事（与 `_condition_section` 同形）。
    """
    if not pod.containers_readable:
        return ["## Containers", "- containers: unreadable"], ["containers"]
    if not pod.containers:
        return ["## Containers", "- none"], []
    lines = ["## Containers"]
    # 单个容器读不到状态也要进 unavailable —— 此前只有「列表整体为空」才算，
    # 于是一个 `state=unknown` 的容器被报成 neutral，模型会说「正常启动中」。
    unreadable_dim: list[str] = []
    for c in pod.containers:
        tone = container_tone(c)
        if tone is ContainerTone.UNREADABLE:
            unreadable_dim.append("containers")
        lines += [
            f"- {_one_line(c.name)}",
            f"  image: {_one_line(c.image)}",
            f"  state: {_one_line(c.state)}",
            f"  ready: {str(c.ready).lower()}",
            f"  reason: {_one_line(c.reason or 'none')}",
            f"  message: {_one_line(c.message or 'none')}",
            f"  restart_count: {c.restart_count}",
            f"  started_at: {_one_line(c.started_at or 'none')}",
            f"  verdict: {tone.value}",
        ]
        # ── 这一轮怎么退出的 ──
        #
        # 137 = SIGKILL（最常见是 OOM）、143 = SIGTERM、1 = 应用自己报错退出。
        # 没有它，「terminated」在模型眼里只是「结束了」，它无从区分「被内核
        # 杀掉」与「自己跑完了」。
        if c.exit_code is not None:
            lines.append(f"  exit_code: {c.exit_code}")
        # ── 上一轮怎么退出的 ──
        #
        # 重启过的容器，根因在**上一轮**：现在跑着的那一轮只带 `startedAt`，
        # 而 OOMKilled / CrashLoopBackOff 的「为什么」写在上一轮里。此前整条链
        # 都没有这一段，模型只能从 `reason=OOMKilled` 这个字符串猜。
        #
        # `none` 是**事实**（「从未重启过」），不是「读不到」—— 留空会让模型
        # 以为上一轮状态未知，从而去编一个。
        lines.append(f"  last_state: {_one_line(c.last_state or 'none')}")
        if c.last_state:
            lines.append(f"  last_reason: {_one_line(c.last_reason or 'none')}")
            lines.append(f"  last_message: {_one_line(c.last_message or 'none')}")
            if c.last_exit_code is not None:
                lines.append(f"  last_exit_code: {c.last_exit_code}")
    return lines, unreadable_dim


def _condition_section(pod: Pod) -> tuple[list[str], list[str]]:
    """Pod conditions —— 三态：读不到 / 读到但没有 / 逐条。"""
    if not getattr(pod, "conditions_readable", True):
        return ["## Conditions", "- conditions: unreadable"], ["conditions"]
    conditions = tuple(getattr(pod, "conditions", ()) or ())
    if not conditions:
        return ["## Conditions", "- none"], []
    lines = ["## Conditions"]
    for c in conditions:
        lines.append(
            f"- {_one_line(c.type)} status={_one_line(c.status)} "
            f"reason={_one_line(c.reason or 'none')} message={_one_line(c.message or 'none')}"
        )
    return lines, []


def _own_pod_events(events, name: str) -> list:
    """只留**这个 Pod** 的事件（`involved_kind == "Pod"` 且名字精确相等）。

    抽出来是因为时间线那一段要用**同一份**过滤结果 —— 两处各写一遍会漂，
    漂了的代价是把一个同名 Job 的事件说成这个 Pod 的经历。
    """
    return [
        e for e in events
        if getattr(e, "involved_kind", "") == "Pod"
        and getattr(e, "involved_name", "") == name
    ]


def _pod_event_section(events, name: str) -> tuple[list[str], list[str]]:
    """这个 Pod 的事件原文（reason / message / 次数 / 时间）。

    过滤与 Pod 详情页事件页签**同口径**：`involved_kind == "Pod"` **且**
    `involved_name` 精确等于这个 Pod。仓储只按 `involved_name` 过滤，而同名
    的非 Pod 对象（一个叫同样名字的 Job）的事件不是这个 Pod 的事 —— 算进来
    就是把别的对象的事说成这个 Pod 的。
    """
    own = _own_pod_events(events, name)
    lines = ["## Events"]
    if not own:
        lines.append("- none")
    for e in own:
        lines.append(
            f"- {_one_line(e.type)} {_one_line(e.reason)} count={e.count} "
            f"last_seen={_one_line(e.last_seen or 'unknown')} message={_one_line(e.message)}"
        )
    return lines, []


async def build_pod_context(
    repo, events, namespace: str, name: str, *,
    cluster: str = "", as_of: str | None = None,
) -> PodContext:
    """读一个 Pod 并组装成给模型的事实清单。

    `repo` 是 `K8sRepositoryPort`（鸭子类型，与 `node_context.py` 同法）；
    `events` 是**既有的 events 用例**（同一形状的 `list_events`）—— 事件走
    它自己的缓存与排序，这里不另开一条读法。

    **顶层 Pod 读取失败不吞**：异常冒泡给路由层 `k8s_call`，由它映射成
    403/404/502 —— 「没权限」与「没有这个 Pod」是两件事。事件读不到只降级
    那一段。
    """
    ref = ResourceRef(cluster=cluster, namespace=namespace, kind="Pod", name=name)
    pod = await repo.get_pod(ref)
    sampled_at = as_of or now_iso()

    raw_events: list = []
    try:
        raw_events = await events.list_events(
            cluster or None, namespace, name, POD_EVENT_LIMIT,
        )
        event_lines, event_missing = _pod_event_section(raw_events, name)
    except Exception:  # noqa: BLE001 —— 事件读不到只降级这一段
        event_lines, event_missing = ["## Events", "- events: unreadable"], ["events"]

    # ── 时间线：什么时候开始的 ────────────────────────────────────────
    #
    # 「昨天还好好的，今天就不行了」是现场最高频的第一句话，而回答它要的是
    # 按时间排开的事实序列。此前 AI 这条路拿到的全是当前快照 —— 能说「现在
    # 怎么了」，说不出「什么时候开始的、之前发生过什么」。
    #
    # 读失败只降级这一段（与事件同一条纪律）：顶层 Pod 读取才冒泡。
    timeline_lines, timeline_missing = await build_timeline_lines(repo, pod, cluster)

    sections: list[list[str]] = []
    unavailable: list[str] = []
    for section, missing in (
        _pod_section(pod),
        _container_sections(pod),
        _condition_section(pod),
        (event_lines, event_missing),
        (timeline_lines, timeline_missing),
    ):
        sections.append(section)
        unavailable.extend(missing)

    tone = pod_verdict_tone(pod)
    kind = pod_verdict_kind(pod)
    tone_text = tone.value if tone is not None else "none"
    parts = [
        f"# Pod: {_one_line(namespace)}/{_one_line(name)}",
        f"# Cluster: {_one_line(cluster or 'default')}",
        f"# Verdict: {tone_text} / {kind or 'none'}",
        f"# As of: {_one_line(sampled_at)}",
    ]
    if not pod.containers_readable:
        # 判定是容器轴 + 重启轴的折叠（`pod_verdict`）。容器状态读不到时它
        # 落在 WARNING（读不到不是健康）—— 但「为什么」必须写出来，否则模型
        # 只看到 `# Verdict: warning / container` 而没有容器的 reason。
        parts.append(
            "# Verdict basis: unreadable (container statuses could not be read)"
        )
    if unavailable:
        parts.append("# Could not read: " + ", ".join(unavailable))
    for sec in sections:
        parts.extend(sec)

    return PodContext(prompt="\n".join(parts))
