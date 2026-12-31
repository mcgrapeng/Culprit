"""这个节点现在怎么样 —— 唯一的那个函数（后端这一侧）。

## 为什么判定在后端

与 `pod_verdict.py` 同一个理由：**前端 `NodesView.vue` 里有一份判定策略，
而那份策略不会跟着后端走。** 节点级 AI 通路要用同一份判定来组装上下文
—— 如果两边各判一次，读者在节点页看到「正常」，模型看到的却是「有问题」，
或者反过来。

方案与 Pod 一样：**后端算判定并随每个 Node 返回**，前端退化成读字段。
一个实现，零漂移。

## 判定维度

节点健康的判定不止「Ready 这一个条件」：

| 维度 | 读的是什么 | 拿不到时 |
|---|---|---|
| Ready | `status.conditions[Ready]` | `status = Unknown` |
| NotReady 原因 | 同一条 condition 的 `reason` / `message` | `None`（不是空串） |
| 资源压力 | `MemoryPressure` / `DiskPressure` / `PIDPressure` | `None` |
| 网络 | `NetworkUnavailable` | `None` |
| Pod 密度 | `pod_count` vs `allocatable.pods` | 上限 `None` 时不判 |
| 版本 | `kubelet_version` / `os_image` | 空串（那是「没报」不是「没有」） |

## 「读不到」与「没有」

这是这一层唯一需要小心的事：

- `memory_pressure = False` —— 这个节点确实没有内存压力。**事实。**
- `memory_pressure = None` —— 没读到。**不是事实。**

把它们混成一个（`False` 当默认值），模型会说出「所有节点都没有资源
压力」这种关于集群的假事实 —— 而真相是「我们没有权限读条件」。
"""
from __future__ import annotations

from enum import Enum

from app.domain.entities.resources import Node


class NodeTone(str, Enum):
    """节点的严重度。

    与 Pod 的 `VerdictTone` 不同，节点**有** healthy 这一档 —— 节点页
    上的严重度格子需要一个绿色，而「没话可说」在节点这里就是「健康」。
    """

    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


class NodeIssueKind(str, Enum):
    NOT_READY = "not_ready"
    RESOURCE_PRESSURE = "resource_pressure"
    NETWORK = "network"
    POD_OVER_CAPACITY = "pod_over_capacity"
    #: 节点自己是 Ready，但它上跑的 Pod 里有没就绪的。
    #:
    #: `not_ready_pod_count` 早就被 adapter 数好了、写进了实体与 DTO，却没有
    #: 任何判定读它 —— 一个 Ready 的节点上跑着 12 个 CrashLoop 的 Pod，节点页
    #: 仍然是绿的（adapter 注释里写明的那个意图，`node_verdict` 没接上）。
    NOT_READY_PODS = "not_ready_pods"


#: allocatable / capacity 比例低于这个百分比就算「余量不多」。
#:
#: 与 `NodesView.vue` 里的 20 一致 —— 两处必须同值，否则读者在节点页看到
#: 「余量不多」，模型看到的却是「充足」。
HEADROOM_LOW_PCT = 20


class NodeVerdict:
    """一个节点的判定结果。

    `issue` 是 None 表示「没话可说」；`unknown_dimensions` 列出的是**读不到
    的维度** —— 它们不是「健康」，只是没读到。
    """

    __slots__ = (
        "tone", "issue", "unknown_dimensions",
        "cpu_headroom_pct", "memory_headroom_pct", "pod_capacity_pct",
    )

    def __init__(
        self,
        tone: NodeTone,
        issue: NodeIssueKind | None = None,
        unknown_dimensions: tuple[str, ...] = (),
        cpu_headroom_pct: int | None = None,
        memory_headroom_pct: int | None = None,
        pod_capacity_pct: int | None = None,
    ) -> None:
        self.tone = tone
        self.issue = issue
        self.unknown_dimensions = unknown_dimensions
        self.cpu_headroom_pct = cpu_headroom_pct
        self.memory_headroom_pct = memory_headroom_pct
        # Pod 密度占上限的百分比。None = 上限读不到。
        self.pod_capacity_pct = pod_capacity_pct


def _parse_cpu_millicores(raw: str) -> int | None:
    """`cpu` 的 K8s 数量字符串 → millicores。

    `500m` = 500 millicores；`2` = 2 核 = 2000 millicores。
    读不到就 None —— **不返回 0**。0 意味着「这个节点没有 CPU」。
    """
    if not raw:
        return None
    text = raw.strip()
    if text.endswith("m"):
        try:
            return int(float(text[:-1]))
        except ValueError:
            return None
    try:
        return int(float(text) * 1000)
    except ValueError:
        return None


def _parse_memory_mib(raw: str) -> int | None:
    """`memory` 的 K8s 数量字符串 → MiB。

    `128Mi` / `1Gi` / `512Ki` / `1073741824`（字节）。
    读不到就 None。
    """
    if not raw:
        return None
    text = raw.strip()
    units = {
        "Ki": 1 / 1024,
        "Mi": 1,
        "Gi": 1024,
        "Ti": 1024 * 1024,
        "K": 1000 / (1024 * 1024),
        "M": 1000 * 1000 / (1024 * 1024),
        "G": 1000 * 1000 * 1000 / (1024 * 1024),
        "T": 1000 * 1000 * 1000 * 1000 / (1024 * 1024),
    }
    for suffix, factor in units.items():
        if text.endswith(suffix):
            try:
                return int(float(text[: -len(suffix)]) * factor)
            except ValueError:
                return None
    try:
        # 裸数字是字节。
        return int(float(text) / (1024 * 1024))
    except ValueError:
        return None


def cpu_headroom_pct(node: Node) -> int | None:
    """CPU 的 allocatable / capacity 百分比。

    拿不到就是 None（读不到），**不是 0**。0 会被读成「这个节点的 CPU
    已经分不出一根针」—— 而真相是「我们没读到它的 capacity」。
    """
    cap = _parse_cpu_millicores(node.cpu_capacity)
    alloc = _parse_cpu_millicores(node.cpu_allocatable)
    if not cap or alloc is None:
        return None
    return round(alloc / cap * 100)


def memory_headroom_pct(node: Node) -> int | None:
    """内存的 allocatable / capacity 百分比。同 CPU。"""
    cap = _parse_memory_mib(node.memory_capacity)
    alloc = _parse_memory_mib(node.memory_allocatable)
    if not cap or alloc is None:
        return None
    return round(alloc / cap * 100)


def pod_capacity_pct(node: Node) -> int | None:
    """Pod 密度占上限的百分比。

    上限拿不到（`allocatable_pods` 是 None）**或** Pod 数读不到
    （`pod_count` 是 None）就是 None —— 不知道密度，不能拿 0 冒充
    （那会说「这个节点一个 Pod 都没有」）。
    """
    max_pods = node.allocatable_pods
    if not max_pods or max_pods <= 0 or node.pod_count is None:
        return None
    return min(100, round(node.pod_count / max_pods * 100))


def pod_over_capacity(node: Node) -> int | None:
    """超出上限的 Pod 数。没上限或没数到 Pod 时 None（不是 0）。"""
    max_pods = node.allocatable_pods
    if not max_pods or max_pods <= 0 or node.pod_count is None:
        return None
    over = node.pod_count - max_pods
    return over if over > 0 else 0


def node_verdict(node: Node) -> NodeVerdict:
    """判定这个节点。

    顺序按**严重度**：没就绪 > 资源压力 > 网络 > Pod 超载 > 余量不多。
    一个节点同时有多个问题时，只报最严重的那个 —— 与 Pod 判定同一个形状
    （`pod_verdict.py`）。

    读不到的维度**全部**列进 `unknown_dimensions`，即使这一轮判成了成功
    —— 「没读到」不是「健康」。
    """
    unknown: list[str] = []

    # Pod 数读不到 → 列进 unknown（「读不到不是健康」，与其它维度同一条线）。
    if node.pod_count is None:
        unknown.append("pod_count")

    # 三个百分比先算一次 —— 它们每一轮返回都要带着。
    cpu_pct = cpu_headroom_pct(node)
    mem_pct = memory_headroom_pct(node)
    cap_pct = pod_capacity_pct(node)

    def _verdict(tone: NodeTone, issue: NodeIssueKind | None = None) -> NodeVerdict:
        return NodeVerdict(
            tone=tone,
            issue=issue,
            unknown_dimensions=tuple(unknown),
            cpu_headroom_pct=cpu_pct,
            memory_headroom_pct=mem_pct,
            pod_capacity_pct=cap_pct,
        )

    # ── 没就绪 ──────────────────────────────────────────────────────
    if not node.is_ready:
        # 原因读不到**不是**「没就绪的原因未知」—— 它是「我们没读到」。
        if node.not_ready_reason is None:
            unknown.append("not_ready_reason")
        return _verdict(NodeTone.ERROR, NodeIssueKind.NOT_READY)

    # ── 资源压力 ────────────────────────────────────────────────────
    pressures = {
        "memory_pressure": node.memory_pressure,
        "disk_pressure": node.disk_pressure,
        "pid_pressure": node.pid_pressure,
    }
    for name, value in pressures.items():
        if value is None:
            unknown.append(name)
    if any(value is True for value in pressures.values()):
        return _verdict(NodeTone.ERROR, NodeIssueKind.RESOURCE_PRESSURE)

    # ── 网络 ────────────────────────────────────────────────────────
    if node.network_unavailable is None:
        unknown.append("network_unavailable")
    elif node.network_unavailable:
        return _verdict(NodeTone.ERROR, NodeIssueKind.NETWORK)

    # ── 节点上有没有没就绪的 Pod ────────────────────────────────────
    #
    # 节点自己是 Ready，但上面的 Pod 没跑起来 —— 这不是节点坏，而是这个
    # 节点上有人在跑的东西出了问题。与 Pod 超上限同级（WARNING）。
    if node.not_ready_pod_count is None:
        unknown.append("not_ready_pod_count")
    elif node.not_ready_pod_count > 0:
        return _verdict(NodeTone.WARNING, NodeIssueKind.NOT_READY_PODS)

    # ── Pod 超上限 ──────────────────────────────────────────────────
    over = pod_over_capacity(node)
    if over is None:
        unknown.append("allocatable_pods")
    elif over > 0:
        return _verdict(NodeTone.WARNING, NodeIssueKind.POD_OVER_CAPACITY)

    # ── 余量不多 ────────────────────────────────────────────────────
    if cpu_pct is None:
        unknown.append("cpu_capacity")
    if mem_pct is None:
        unknown.append("memory_capacity")
    if (cpu_pct is not None and cpu_pct < HEADROOM_LOW_PCT) or (
        mem_pct is not None and mem_pct < HEADROOM_LOW_PCT
    ):
        return _verdict(NodeTone.WARNING)

    return _verdict(NodeTone.SUCCESS)
