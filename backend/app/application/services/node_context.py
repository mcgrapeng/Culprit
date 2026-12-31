"""节点上下文的组装 —— 给模型看的**节点事实**。

## 为什么是「事实」而不是「描述」

模型拿到的是一份**可核对的清单**：这个节点叫什么、什么状态、为什么这样、
资源余量多少、装了多少 Pod、上限多少。

每一项要么是读到的**事实**，要么是 `None`（读不到）。**没有第三种。**

「0 个 Pod」「没有内存压力」这类**读不到的默认值**是最危险的一种：它们
看起来像事实，而模型会把它们当真说给读者听。上一轮节点卡住时就是这条。

## 判定与服务端同源

判定用 `domain/services/node_verdict.py` —— 与节点页（`NodesView.vue` 读的
那些字段）**同一份**。读者在节点页看到「有问题」，模型看到的也是「有问题」。

## 读不到就说读不到

`unavailable` 列出读不到的维度。它不是「这些维度没问题」，它是「我们没
读」。提示词里会把它原样带给模型，并明确要求模型**不要**把读不到的维度
当成「没有问题」。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.domain.entities.resources import Node
from app.domain.services.log_parser import now_iso
from app.domain.services.node_verdict import (
    NodeIssueKind,
    NodeTone,
    cpu_headroom_pct,
    memory_headroom_pct,
    node_verdict,
    pod_capacity_pct,
    pod_over_capacity,
)

#: 提示里点名多少个节点。
#:
#: 节点数可能上千，而模型真正需要的是「不健康的那些」加上几个上下文。
#: 全量清单会撑爆上下文，也会把重点埋掉。
MAX_NAMED_NODES = 12

#: 提示里点名多少个「健康的」节点作为对照。
#:
#: 只点名坏节点的话，模型会以为整个集群都在着火 —— 那是关于集群的假事实。
MAX_HEALTHY_NODES = 3


@dataclass(frozen=True, slots=True)
class NodeContext:
    """一次节点上下文组装的结果。"""

    cluster: str
    #: 节点总数。None = 读不到整个列表（权限不足）。
    total: int | None
    #: 就绪的节点数。None = 读不到。
    ready: int | None
    #: 没就绪的节点数。None = 读不到。
    not_ready: int | None
    #: 点名的节点（不健康的优先）。
    nodes: list[Node] = field(default_factory=list)
    #: 读不到的维度（节点名 → 维度名）。
    unavailable: dict[str, list[str]] = field(default_factory=dict)
    #: 组装时读不到的**整体**项（比如整个节点列表读不到）。
    unavailable_summary: list[str] = field(default_factory=list)
    #: True when the requested focus node is absent from the successfully read
    #: node list (typo / deleted node) — callers should refuse to answer.
    focus_missing: bool = False
    #: 取样时刻（UTC ISO）。面板停着半小时再问，读者与模型都要知道这份
    #: 事实是什么时候读的（08-P3-3）。
    as_of: str = ""

    @property
    def has_data(self) -> bool:
        return bool(self.nodes) or self.total is not None


def _issue_label(node: Node, issue: NodeIssueKind | None) -> str:
    """主要问题的**可读**说法。

    用英文标签（模型读英文更准），但带上 kubelet 给的原话 —— 那是唯一的
    诊断细节。
    """
    if issue is None:
        return "none"
    if issue is NodeIssueKind.NOT_READY:
        reason = node.not_ready_reason or "unknown"
        return f"not_ready (reason={reason})"
    if issue is NodeIssueKind.RESOURCE_PRESSURE:
        pressures = []
        if node.memory_pressure:
            pressures.append("memory")
        if node.disk_pressure:
            pressures.append("disk")
        if node.pid_pressure:
            pressures.append("pid")
        return f"resource_pressure ({'/'.join(pressures) or 'unknown'})"
    if issue is NodeIssueKind.NETWORK:
        return "network_unavailable"
    if issue is NodeIssueKind.POD_OVER_CAPACITY:
        over = pod_over_capacity(node)
        return f"pod_over_capacity (over={over if over is not None else 'unknown'})"
    return "none"


def _node_line(node: Node) -> str:
    """一个节点的清单行。

    **每一项要么是事实，要么是 `unreadable`。** 没有第三种 —— 这是本文件
    最重要的一条规则。
    """
    verdict = node_verdict(node)
    lines = [
        f"- {node.name}",
        f"  status: {node.status}",
    ]

    # NotReady 原因 —— 没就绪时这是最关键的一句。
    if not node.is_ready:
        reason = " ".join(str(node.not_ready_reason or "unreadable").split())
        message = " ".join(str(node.not_ready_message or "unreadable").split())
        lines.append(f"  not_ready_reason: {reason}")
        lines.append(f"  not_ready_message: {message}")

    # 资源压力：True / False / unreadable —— 三态，不两态。
    for label, value in (
        ("memory_pressure", node.memory_pressure),
        ("disk_pressure", node.disk_pressure),
        ("pid_pressure", node.pid_pressure),
        ("network_unavailable", node.network_unavailable),
    ):
        if value is None:
            lines.append(f"  {label}: unreadable")
        else:
            lines.append(f"  {label}: {str(value).lower()}")

    # 余量。读不到就是 unreadable，不是 0。
    cpu_pct = cpu_headroom_pct(node)
    mem_pct = memory_headroom_pct(node)
    lines.append(
        f"  cpu: allocatable={node.cpu_allocatable or 'unreadable'} "
        f"capacity={node.cpu_capacity or 'unreadable'} "
        f"headroom_pct={cpu_pct if cpu_pct is not None else 'unreadable'}"
    )
    lines.append(
        f"  memory: allocatable={node.memory_allocatable or 'unreadable'} "
        f"capacity={node.memory_capacity or 'unreadable'} "
        f"headroom_pct={mem_pct if mem_pct is not None else 'unreadable'}"
    )

    # Pod 密度。上限读不到就不说百分比。
    cap_pct = pod_capacity_pct(node)
    over = pod_over_capacity(node)
    lines.append(
        f"  pods: count={node.pod_count if node.pod_count is not None else 'unreadable'} "
        f"max={node.allocatable_pods if node.allocatable_pods is not None else 'unreadable'} "
        f"usage_pct={cap_pct if cap_pct is not None else 'unreadable'} "
        f"over={over if over is not None else 'unreadable'}"
    )
    # 非就绪 Pod 数。读不到就是 unreadable。
    if node.not_ready_pod_count is None:
        lines.append("  not_ready_pods: unreadable")
    else:
        lines.append(f"  not_ready_pods: {node.not_ready_pod_count}")

    lines.append(f"  kubelet: {node.kubelet_version or 'unreadable'}")
    lines.append(f"  os_image: {node.os_image or 'unreadable'}")
    if node.roles:
        lines.append(f"  roles: {', '.join(node.roles)}")

    # taints —— 回答「为什么我的 Pod 没调度到这个节点」的唯一凭据。
    #
    # 空元组是**事实**（「这个节点没有 taint」，普通节点就是这样），不是
    # 「读不到」—— 写成 unreadable 会让模型以为调度约束没读到。
    if node.taints:
        rendered = ", ".join(
            f"{t.key}={t.value}:{t.effect}" if t.value else f"{t.key}:{t.effect}"
            for t in node.taints
        )
        lines.append(f"  taints: {rendered}")
    else:
        lines.append("  taints: none")

    lines.append(f"  verdict: {verdict.tone.value} / {_issue_label(node, verdict.issue)}")
    if verdict.unknown_dimensions:
        lines.append(
            f"  unreadable_dimensions: {', '.join(verdict.unknown_dimensions)}"
        )
    return "\n".join(lines)


def build_node_context(
    nodes: list[Node],
    *,
    cluster: str = "",
    total: int | None = None,
    ready: int | None = None,
    not_ready: int | None = None,
    unavailable_summary: list[str] | None = None,
    focus: str | None = None,
    as_of: str | None = None,
) -> NodeContext:
    """组装节点上下文。

    `total` / `ready` / `not_ready` 是**整体**的数；调用方读不到时传 None
    —— 这里不替它猜。

    `focus` 是**聚焦的那个节点名**。给了它，那一个节点**一定**被点名 ——
    哪怕它健康、哪怕超编时只点名 MAX_NAMED_NODES 个不健康的节点。读者问的
    是「worker-07 怎么了」，答案里却没有 worker-07，那是荒谬的。

    聚焦节点不在列表里（读不到 / 名字打错）—— `focus_missing` 为 True，
    提示里会说明「这个节点不在读到的列表里」。
    """
    if total is None and nodes:
        total = len(nodes)
    if ready is None and nodes:
        ready = sum(1 for n in nodes if n.is_ready)
    if not_ready is None and nodes:
        not_ready = sum(1 for n in nodes if not n.is_ready)

    # 排序：不健康的在前，同档按名字 —— 提示词是给模型读的，稳定的顺序
    # 让它更容易注意到问题节点。
    def _sort_key(n: Node) -> tuple[int, str]:
        verdict = node_verdict(n)
        return (verdict.tone.value != NodeTone.SUCCESS.value, n.name)

    ordered = sorted(nodes, key=_sort_key)

    # 点名：不健康的最多 MAX_NAMED_NODES 个，健康的最多
    # MAX_HEALTHY_NODES 个作对照。
    unhealthy = [n for n in ordered if not n.is_ready]
    healthy = [n for n in ordered if n.is_ready]
    named = unhealthy[:MAX_NAMED_NODES] + healthy[:MAX_HEALTHY_NODES]

    # 聚焦的那个节点**一定要在**。
    focus_missing = False
    if focus:
        focused = [n for n in nodes if n.name == focus]
        if focused:
            node = focused[0]
            named = [node] + [n for n in named if n.name != focus]
        else:
            focus_missing = True

    unavailable: dict[str, list[str]] = {}
    for node in named:
        # `node_verdict` 已经把它列进 unknown_dimensions（2026-12 起）；
        # 这里再补一次就会在列表里出现两遍同一个维度名。
        dims = list(node_verdict(node).unknown_dimensions)
        if dims:
            unavailable[node.name] = dims

    summary = list(unavailable_summary or [])
    if focus_missing:
        summary.append(
            f"node {focus!r} is not in the list of nodes that could be read"
        )

    return NodeContext(
        cluster=cluster,
        total=total,
        ready=ready,
        not_ready=not_ready,
        nodes=named,
        unavailable=unavailable,
        unavailable_summary=summary,
        focus_missing=focus_missing,
        as_of=as_of or now_iso(),
    )


def render_node_context(ctx: NodeContext) -> str:
    """把节点上下文渲染成给模型的文本。

    读不到的项**写出来**（「unreadable」），而不是省略 —— 省略会让模型
    以为那些维度是正常的。
    """
    parts: list[str] = [f"# Cluster: {ctx.cluster or 'default'}"]
    parts.append(f"# As of: {ctx.as_of or now_iso()}")
    parts.append(f"# Nodes: {ctx.total if ctx.total is not None else 'unreadable'}")
    parts.append(
        f"# Ready nodes: {ctx.ready if ctx.ready is not None else 'unreadable'}"
    )
    parts.append(
        f"# NotReady nodes: {ctx.not_ready if ctx.not_ready is not None else 'unreadable'}"
    )
    if ctx.unavailable_summary:
        parts.append(
            "# Could not read: " + ", ".join(ctx.unavailable_summary)
        )
    if ctx.nodes:
        # 点名列表被 MAX_NAMED_NODES + MAX_HEALTHY_NODES 截断时要说清只列了
        # 多少（08-P3-2）：「20 个坏节点只看到 12 个」不能被当成全部在着火。
        heading = "## Nodes"
        if ctx.total is not None and ctx.total > len(ctx.nodes):
            heading += f" (showing {len(ctx.nodes)} of {ctx.total})"
        parts.append(heading)
        parts.extend(_node_line(n) for n in ctx.nodes)
    return "\n".join(parts)


async def build_node_context_for_ai(
    repo, *, cluster: str = "", focus: str | None = None,
) -> NodeContext:
    """从仓库读节点，组装成给模型的上下文。

    读不到节点列表时（权限不足等）—— 返回一个**说清楚读不到**的上下文，
    而不是「零个节点」。

    `repo` 是 `K8sRepositoryPort`（出站端口）。这里用鸭子类型而不是直接
    import 端口，是为了不把端口的**具体实现**带进服务层 ——
    `list_nodes` 是那个端口上的方法，够了。
    """
    try:
        nodes = await repo.list_nodes(cluster or None)
    except Exception:  # noqa: BLE001
        # 读不到就说读不到。**不返回空列表** —— 「零个节点」是关于集群的
        # 假事实，而真相是「我们没读到节点列表」。
        #
        # 不把异常原文拼进 `unavailable_summary`：那是要被原样送进模型
        # 提示词的文本，`ApiException` 的 str 会带 apiserver 地址、用户名、
        # 响应体片段 —— 模型会复述给读者，而这条链路通常还连着外部 API。
        return NodeContext(
            cluster=cluster,
            total=None,
            ready=None,
            not_ready=None,
            nodes=[],
            unavailable={},
            unavailable_summary=["node list: unreadable (permission or API error)"],
        )
    # A successful read of an empty list is a fact (0 nodes), not unreadable.
    return build_node_context(
        nodes, cluster=cluster, focus=focus,
        total=len(nodes),
        ready=sum(1 for n in nodes if n.is_ready),
        not_ready=sum(1 for n in nodes if not n.is_ready),
    )
