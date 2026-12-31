"""Ingress / PVC / HPA 的判定 —— 三个形状不同，三条判定。

与 Pod / Node / Service / Workload 同一条纪律：**「读不到」不是「没有」**。
但这三个资源的「坏了」定义各不相同，所以不能共用一份判定：

| 资源 | 客在问的问题 | 判定的依据 |
|---|---|---|
| Ingress | 「域名打不开」 | 有没有拿到地址（status.loadBalancer） |
| PVC | 「Pod 一直 Pending」 | phase 是不是 Bound |
| HPA | 「扩不上去」 | 读不读得到指标、顶没顶到 max |

三条判定放在一个模块里：它们共享 `Tone` 与「读不到」的行话，拆到三个
文件里会把那几行反复抄三遍。
"""
from __future__ import annotations

from enum import Enum

from app.domain.entities.resources import (
    HorizontalPodAutoscaler,
    Ingress,
    PersistentVolumeClaim,
)

# 三条判定共用的三档。与 NodeTone / ServiceTone / WorkloadTone 同值同义。
class ResourceTone(str, Enum):
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


# ── Ingress ──────────────────────────────────────────────────────────────


class IngressIssueKind(str, Enum):
    """声明了但没被接住（最常见的「域名打不开」）。"""

    NO_LOAD_BALANCER = "no_load_balancer"
    NO_CLASS = "no_class"
    NO_HOSTS = "no_hosts"


class IngressVerdict:
    __slots__ = ("tone", "issue", "unknown_dimensions", "load_balancer_ips")

    def __init__(
        self,
        tone: ResourceTone,
        issue: IngressIssueKind | None = None,
        unknown_dimensions: tuple[str, ...] = (),
        load_balancer_ips: tuple[str, ...] = (),
    ) -> None:
        self.tone = tone
        self.issue = issue
        self.unknown_dimensions = unknown_dimensions
        self.load_balancer_ips = load_balancer_ips


def ingress_verdict(ingress: Ingress) -> IngressVerdict:
    """判定这个 Ingress。

    `no_load_balancer` 是最重要的一条：Ingress 自身不处理流量，它要被一个
    controller 认领并分配地址。地址为空 = 还没有 controller 在服务它（or
    刚部署，还没分到）。

    **没有 class 不一定是问题**：集群可能配了默认的 IngressClass。所以它只是
    warning，而地址为空才是 error —— 「没有 class 但拿到了地址」是一个完全
    健康的 Ingress（用集群默认 class）。
    """
    unknown: list[str] = []
    if not ingress.load_balancer_readable:
        unknown.append("load_balancer")

    def _v(tone: ResourceTone, issue: IngressIssueKind | None = None) -> IngressVerdict:
        return IngressVerdict(
            tone=tone, issue=issue,
            unknown_dimensions=tuple(unknown),
            load_balancer_ips=ingress.load_balancer_ips,
        )

    # ── 读到了，但一个地址也没有 ────────────────────────────────────
    #
    # 排在 class 前面：没有地址是最硬的症状（客户真的打不开），而没写
    # class 可能只是用了集群默认值。
    if ingress.load_balancer_readable and not ingress.load_balancer_ips:
        return _v(ResourceTone.ERROR, IngressIssueKind.NO_LOAD_BALANCER)

    # ── 没读到 status ───────────────────────────────────────────────
    if not ingress.load_balancer_readable:
        return _v(ResourceTone.WARNING)

    # ── 没写 class ────────────────────────────────────────────────
    # 不一定是问题：集群可能有默认 IngressClass。所以只是 warning。
    if not ingress.class_name:
        return _v(ResourceTone.WARNING, IngressIssueKind.NO_CLASS)

    # ── 没有任何 host 规则 ────────────────────────────────────────────
    if not ingress.hosts:
        return _v(ResourceTone.WARNING, IngressIssueKind.NO_HOSTS)

    return _v(ResourceTone.SUCCESS)


# ── PVC ────────────────────────────────────────────────────────────────


class PVCIssueKind(str, Enum):
    """绑没绑上。Pending 就是没绑上 —— 所有挂它的 Pod 会一起 Pending。"""

    PENDING = "pending"
    LOST = "lost"
    UNKNOWN_PHASE = "unknown_phase"


class PVCVerdict:
    __slots__ = ("tone", "issue", "unknown_dimensions", "phase")

    def __init__(
        self,
        tone: ResourceTone,
        issue: PVCIssueKind | None = None,
        unknown_dimensions: tuple[str, ...] = (),
        phase: str = "",
    ) -> None:
        self.tone = tone
        self.issue = issue
        self.unknown_dimensions = unknown_dimensions
        self.phase = phase


#: 视为健康的 phase。`Bound` 是唯一一个。
_BOUND = "Bound"


def pvc_verdict(pvc: PersistentVolumeClaim) -> PVCVerdict:
    """判定这个 PVC。

    只看 `phase` —— 那是 K8s 自己的权威结论（控制器写的），我们不去猜
    「活的产能/需求」之类的推论。`Pending` 就是没绑上。

    `phase` 为空是**没读到**（不是 Pending）—— 把它当成 Pending 会说
    「这个 PVC 绑不上」，而真相是我们没读到它的状态。
    """
    unknown: list[str] = []
    phase = pvc.phase or ""

    def _v(tone: ResourceTone, issue: PVCIssueKind | None = None) -> PVCVerdict:
        return PVCVerdict(tone=tone, issue=issue,
                          unknown_dimensions=tuple(unknown), phase=phase)

    if not phase:
        unknown.append("phase")
        return _v(ResourceTone.WARNING, PVCIssueKind.UNKNOWN_PHASE)

    if phase == _BOUND:
        return _v(ResourceTone.SUCCESS)

    if phase == "Lost":
        # Lost 是最坏的：底层 PV 没了，而 PVC 还指着它。
        return _v(ResourceTone.ERROR, PVCIssueKind.LOST)

    if phase == "Pending":
        return _v(ResourceTone.ERROR, PVCIssueKind.PENDING)

    # 未知的 phase 原文 —— 直接把原文留着，不猜它是好是坏。
    return _v(ResourceTone.WARNING)


# ── HPA ────────────────────────────────────────────────────────────────


class HPAIssueKind(str, Enum):
    """HPA 白装的三件事。"""

    # 一个指标都读不到 → 什么也不做。最常见的原因是 metrics-server 没装。
    METRICS_UNAVAILABLE = "metrics_unavailable"
    # 已经顶到 maxReplicas —— 扩不动了。
    AT_MAX_REPLICAS = "at_max_replicas"
    # 一个副本都没有可扩（scaleTarget 是 0 副本）。
    NO_TARGET_REPLICAS = "no_target_replicas"
    # 读不到副本数。
    REPLICAS_UNREADABLE = "replicas_unreadable"
    # controller 自己的 condition 说它扩不动（`AbleToScale=False` /
    # `ScalingActive=False`）。与 workload 的 `ProgressDeadlineExceeded`
    # 同一个形状：推理层此前完全没读 condition。
    CANNOT_SCALE = "cannot_scale"


class HPAVerdict:
    __slots__ = ("tone", "issue", "unknown_dimensions", "current_replicas")

    def __init__(
        self,
        tone: ResourceTone,
        issue: HPAIssueKind | None = None,
        unknown_dimensions: tuple[str, ...] = (),
        current_replicas: int | None = None,
    ) -> None:
        self.tone = tone
        self.issue = issue
        self.unknown_dimensions = unknown_dimensions
        self.current_replicas = current_replicas


def hpa_verdict(hpa: HorizontalPodAutoscaler) -> HPAVerdict:
    """判定这个 HPA。

    顺序：读不到指标 > 没可扩的 > 顶到上隐 > 读不到副本数 > 没事。
    """
    unknown: list[str] = []
    cur = hpa.current_replicas

    def _v(tone: ResourceTone, issue: HPAIssueKind | None = None) -> HPAVerdict:
        return HPAVerdict(tone=tone, issue=issue,
                          unknown_dimensions=tuple(unknown),
                          current_replicas=cur)

    if cur is None:
        unknown.append("current_replicas")
    # `metrics_unavailable=None` 是「没读到这个字段」—— 不是「有指标」。
    # 此前它落在 SUCCESS 且 unknown_dimensions 为空：一个根本没读到状态的
    # HPA 被判成健康。与其它维度同一条线（读不到不是健康）。
    if hpa.metrics_unavailable is None:
        unknown.append("metrics_unavailable")

    # ── controller 自己的 condition 说它扩不动 ─────────────────────────
    # `AbleToScale=False`（FailedGetScale：scale target 被删了）或
    # `ScalingActive=False`（FailedGetResourceMetric：指标读不到）——
    # HPA 自己已经宣告这次扩不起来。此前 conditions 被 mapper 读进实体，
    # 然后没有任何判定用它们：一个扩不动的 HPA 被判成 success。
    for c in hpa.conditions:
        if c.type in ("AbleToScale", "ScalingActive") and c.status == "False":
            return _v(ResourceTone.ERROR, HPAIssueKind.CANNOT_SCALE)

    # ── 一个指标都读不到 ────────────────────────────────────────────
    # 这是 HPA 白装最常见的原因（metrics-server 没装）。HPA 不会报错，
    # 它只是什么也不做 —— 所以列表上必须能看出来。
    if hpa.metrics_unavailable is True:
        return _v(ResourceTone.ERROR, HPAIssueKind.METRICS_UNAVAILABLE)

    # ── 读不到副本数 ────────────────────────────────────────────────
    if cur is None:
        return _v(ResourceTone.WARNING, HPAIssueKind.REPLICAS_UNREADABLE)

    # ── 一个副本也没有 ────────────────────────────────────────────────
    if cur == 0:
        return _v(ResourceTone.WARNING, HPAIssueKind.NO_TARGET_REPLICAS)

    # ── 顶到 maxReplicas ──────────────────────────────────────────────
    # 这时「扩不上去」是一个事实，而该看的是它为什么这么忙。
    if hpa.max_replicas is not None and cur >= hpa.max_replicas:
        return _v(ResourceTone.WARNING, HPAIssueKind.AT_MAX_REPLICAS)

    return _v(ResourceTone.SUCCESS)
