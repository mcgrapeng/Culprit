"""这个工作负载现在怎么样 —— 唯一的那个函数。

## 四个资源共用一份判定

Deployment / StatefulSet / DaemonSet / ReplicaSet 在「能不能用」这件事上
是**同一个形状**：

    desired_replicas  ──►  ready_replicas  ──►  available_replicas

差异只在字段名上（Deployment 说 `availableReplicas`，StatefulSet 说
`readyReplicas`，DaemonSet 说 `numberReady` 对 `desiredNumberScheduled`），
而那个差异由 mapper 吃掉了。判定的逻辑是完全一样的。

分四份实现会把同一逻辑抄四遍，然后四份会漂 —— 就像 `podVerdict.ts` 与
`pod_verdict.py` 曾经漂过那样。所以这里只有一份。

## 为什么 DaemonSet 也走这条路

DaemonSet 没有 `replicas` —— 它的「期望」是节点数。但那仍然是同一个问题：
`desiredNumberScheduled` 个节点该跑起来，`numberReady` 个在跑。**期望 vs
就绪**，同一条判定。mapper 把 `desiredNumberScheduled` 映射成
`desired_replicas`，于是这里不需要分叉。

## 「读不到」与「没有」

与 Pod / Node / Service 同一条，而且在这里尤其容易踩：

- `ready_replicas = 0` —— 读了，确实没一个就绪。**事实。**
- `ready_replicas = None` —— 没读到（或这个资源根本不报这个字段）。
  **不是事实。**

一个刚创建、还没来得及被 controller 回填 status 的 Deployment，它的
`status` 里所有字段都不存在 —— 那不是「0 个副本」，那是「还没开始」。把它
当成失败会让读者去排查一个还没开始的部署。
"""
from __future__ import annotations

from enum import Enum

from app.domain.entities.resources import Workload


class WorkloadTone(str, Enum):
    """与 `NodeTone` / `ServiceTone` 同一套三档。"""

    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


class WorkloadIssueKind(str, Enum):
    """断在哪一环。声明顺序就是严重度顺序（NONE 在最后 = 没事）。"""

    # 一个就绪的都没有 —— 这个工作负载现在完全不可用。
    NONE_READY = "none_ready"
    # 就绪的比期望的少 —— 部分可用，但不够。
    PARTIAL_READY = "partial_ready"
    # 副本数够了，但更新的那一批还没就绪（滚动更新卡住了）。
    UPDATE_STALLED = "update_stalled"
    # controller 自己宣告：这次滚动过了 progressDeadlineSeconds 还没成功
    # （`Progressing=False` / `reason=ProgressDeadlineExceeded`）。
    PROGRESS_DEADLINE_EXCEEDED = "progress_deadline_exceeded"
    # 读不到副本数 —— 不能下结论。
    REPLICAS_UNREADABLE = "replicas_unreadable"


class WorkloadVerdict:
    """一个工作负载的判定。

    `issue is None` = 没话可说（健康）。`unknown_dimensions` 列出**读不到
    的维度** —— 它们不是健康的，只是没读到。
    """

    __slots__ = ("tone", "issue", "unknown_dimensions", "desired_replicas", "ready_replicas")

    def __init__(
        self,
        tone: WorkloadTone,
        issue: WorkloadIssueKind | None = None,
        unknown_dimensions: tuple[str, ...] = (),
        desired_replicas: int | None = None,
        ready_replicas: int | None = None,
    ) -> None:
        self.tone = tone
        self.issue = issue
        self.unknown_dimensions = unknown_dimensions
        self.desired_replicas = desired_replicas
        self.ready_replicas = ready_replicas


def condition_is_true(workload: Workload, kind: str) -> bool | None:
    """某个 condition 是不是 True。

    `None` = **没有这个 condition**（没读到）—— 不是 False。三个返回值是
    必须的：Deployment 在刚创建时可能还没有 `Available` 这个 condition，
    那时「它没 Available」与「它 Available=False」是两件不同的事。
    """
    for c in workload.conditions:
        if c.type == kind:
            return c.status == "True"
    return None


def workload_verdict(workload: Workload) -> WorkloadVerdict:
    """判定这个工作负载。

    顺序按严重度：完全不可用 > 部分可用 > 更新卡住 > 读不到 > 没事。

    **读不到的维度全部列进 `unknown_dimensions`**，即使这一轮判成了成功 ——
    「没读到」不是「健康」。
    """
    unknown: list[str] = []
    desired = workload.desired_replicas
    ready = workload.ready_replicas

    def _verdict(tone: WorkloadTone, issue: WorkloadIssueKind | None = None) -> WorkloadVerdict:
        return WorkloadVerdict(
            tone=tone,
            issue=issue,
            unknown_dimensions=tuple(unknown),
            desired_replicas=desired,
            ready_replicas=ready,
        )

    if desired is None:
        unknown.append("desired_replicas")
    # 期望 0 个副本时，引擎**不写** `readyReplicas`（没有副本可写）——
    # 那是该形状的正常表现，不是「没读到」。记成 unknown 会让一个正常
    # 缩容的工作负载在列上显示「读不到」。
    if ready is None and desired != 0:
        unknown.append("ready_replicas")

    # ── 期望 0 个副本 ────────────────────────────────────────────
    #
    # 缩容到 0 是**有意的**（周末关掉、按需启动）。那不是故障，是「现在不该
    # 有副本」。判成 none_ready 会让读者去拉起一个他特意关掉的东西。
    #
    # **它排在「读不到」前面，是因为真集群就是这个形状**：`spec.replicas=0`
    # 的 ReplicaSet，引擎根本不写 `status.readyReplicas`（没有副本可写）——
    # 实测：1 个集群的 846 个缩容到 0 的 ReplicaSet 全是这样。把它算成
    # 「读不到副本数」是 846 条假告警，而那正好是读者会学会忽略告警的方式。
    #
    # 只期望为 0 时才能这么说：`desired is None` 是「不知道」，不能当 0。
    if desired == 0:
        return _verdict(WorkloadTone.SUCCESS)

    # ── 读不到副本数 ───────────────────────────────────────────────
    #
    # 只要有一个读完不到，就说不出「够了没有」—— 不知道期望几个就无法判断。
    # 但 **有一个例外**：`ReplicaFailure=True` 是 controller 自己说「我起不来
    # 副本」。那是一个结构化的 condition，不依赖计数，所以它仍然能说「这一个
    # 现在不可用」。
    if desired is None or ready is None:
        if _replica_failure(workload):
            return _verdict(WorkloadTone.ERROR, WorkloadIssueKind.NONE_READY)
        if _progress_deadline_exceeded(workload):
            return _verdict(
                WorkloadTone.WARNING,
                WorkloadIssueKind.PROGRESS_DEADLINE_EXCEEDED,
            )
        return _verdict(WorkloadTone.WARNING, WorkloadIssueKind.REPLICAS_UNREADABLE)

    # 上面已经两个都不是 None 了 —— 从这里往下，数字是可值的。

    # ── 一个就绪的都没有 ────────────────────────────────────────────
    if ready == 0:
        return _verdict(WorkloadTone.ERROR, WorkloadIssueKind.NONE_READY)

    # ── 就绪的比期望的少 ────────────────────────────────────────────
    if ready < desired:
        # 「还差几个」是最有用的一句话。但它要读的是那两个数，而不是猜。
        return _verdict(WorkloadTone.WARNING, WorkloadIssueKind.PARTIAL_READY)

    # ── 副本数够了，但更新的那一批还没就绪 ──────────────────────────
    #
    # 滚动更新卡住就是这个形状：旧的还在（所以 ready == desired），新的上
    # 不来（updated < desired）。不判这一条的话，一个永远滚不完的 Deployment
    # 在列表上是绿的 —— 而它正在用一半旧代码服务。
    updated = workload.updated_replicas
    if updated is not None and updated < desired:
        return _verdict(WorkloadTone.WARNING, WorkloadIssueKind.UPDATE_STALLED)

    # ── controller 说这次发布超时了 ──────────────────────────────────
    #
    # `Progressing=False` + `ProgressDeadlineExceeded` 是 controller 的**明确
    # 宣告**：这次滚动过了 `progressDeadlineSeconds` 还没成功。上面的副本数
    # 判断看不到它 —— 那个形状是「旧版本还稳稳服务着、新版本起不来」：就绪数
    # 与 updated 数都齐了，判定于是说 success，而 controller 在报失败。
    if _progress_deadline_exceeded(workload):
        return _verdict(
            WorkloadTone.WARNING, WorkloadIssueKind.PROGRESS_DEADLINE_EXCEEDED,
        )

    # ── 其余：没事可说 ──────────────────────────────────────────────
    return _verdict(WorkloadTone.SUCCESS)


def _progress_deadline_exceeded(workload: Workload) -> bool:
    """controller 宣告这次滚动超时了（`Progressing=False` 且 reason 是它）。

    看 reason 而不是只看 `Progressing=False`：`Progressing=False` 也可能是
    别的成因（例如 `ProgressDeadlineExceeded` 以外的原因），只有这个
    reason 才是「过了期限还没成功」。同理，`Progressing=True` 是健康滚动，
    不是失败。
    """
    for c in workload.conditions:
        if (
            c.type == "Progressing"
            and c.status == "False"
            and (c.reason or "") == "ProgressDeadlineExceeded"
        ):
            return True
    return False


def _replica_failure(workload: Workload) -> bool:
    """`ReplicaFailure=True`（Deployment 的 condition）—— controller 说它
    自己起不来副本。

    这一条在副本数读不到时仍然能说：那是一个**结构化的 condition**，不依
    赖 status 里的计数。它说「我试过，起不来」，而那是关于集群的事实。
    """
    return condition_is_true(workload, "ReplicaFailure") is True
