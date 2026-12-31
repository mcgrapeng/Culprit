"""这个 Pod 现在怎么样 —— 唯一的那个函数（后端这一侧）。

## 为什么判定在后端

前端 `frontend/src/lib/podVerdict.ts` 原本是判定的唯一实现，而它的注释写着
「把计数放到后端则会复制一份判定策略，那是另一个会漂的实现」。服务端分页
必须按判定筛选和排序 —— 于是那个警告真的摆在了面前：分页要真，判定就得有
一份后端实现。

方案 A 是**让后端成为唯一源**，而不是复制：后端算判定并随每个 Pod 返回，
前端退化成读字段（`podVerdict.ts` 保留计算分支，只为兼容 30 秒缓存里那批
没有 verdict 字段的旧数据）。一个实现，零漂移 —— 正是那条注释想要的结果。

## 逐条等价（与 podVerdict.ts / container.ts / restart.ts 对齐）

    containerTone:  waiting + crashloopbackoff          -> error
                    terminated + error|oomkilled        -> error
                    imagepullbackoff / errimagepull /
                    createcontainerconfigerror /
                    createcontainererror                -> error
                    ready                               -> success
                    running 且未 ready                   -> warning
                    其余                                 -> neutral

    isNoisyRestarts: count >= 10（阶梯 10 / 100 / 1000）

    podVerdictTone:  容器 error                          -> error
                    容器 warning 或重启噪声               -> warning
                    否则                                 -> None（没话可说）

**reason 先看，ready 后看**：ready 是 kubelet 的异步快照，reason 是状态机给出
的结论 —— state 是 waiting 就说明容器没在运行，ready 不可能比 reason 更权威。

**重启轴永远不提成「坏了」**：重启 21,320 次的 Pod 仍然是 Running，它没失败，
它需要人看一眼。
"""
from __future__ import annotations

from enum import Enum

from app.domain.entities.resources import Container, Pod
from app.domain.value_objects.enums import ContainerState

# 重启阶梯（与 frontend/src/lib/restart.ts 的 RESTART_* 常量同值）。
# `>=` 让每个常量是它那一档的**第一个**值：10 就是 elevated。
RESTART_ELEVATED = 10
RESTART_HIGH = 100
RESTART_CRITICAL = 1000


class ContainerTone(str, Enum):
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"
    NEUTRAL = "neutral"
    #: **读不到这个容器的状态** —— 与 `NEUTRAL`（「还在调度或拉镜像，正常」）
    #: 是两件事。
    #:
    #: 此前 `state="unknown"`（admission race、SDK 没给 state）落到 NEUTRAL，
    #: 而 AI 上下文只在**容器列表整体为空**时才声明 unreadable。于是模型看到
    #: `ready: false / verdict: neutral` 会说「正常启动中」—— 而真相是我们
    #: 读不到它的状态。仓库其它维度（endpoint_count / ready_replicas /
    #: memory_pressure）都做了三态，只有容器状态这一处是二态。
    UNREADABLE = "unreadable"


class VerdictTone(str, Enum):
    """判定说了话的两档。**没有 healthy 成员** —— 「没话可说」是 None，
    调用方按那个意思处理（健康行不出声、格子是绿的），不是「读不到」。"""

    ERROR = "error"
    WARNING = "warning"


def is_noisy_restarts(count: int) -> bool:
    """重启次数够不够提。阶梯只决定值不值得提，不判断好坏。"""
    return count >= RESTART_ELEVATED


def container_tone(c: Container) -> ContainerTone:
    """一个容器的判定。"""
    reason = (c.reason or "").lower()
    if c.state == "waiting" and reason == "crashloopbackoff":
        return ContainerTone.ERROR
    if c.state == "terminated" and reason in ("error", "oomkilled"):
        return ContainerTone.ERROR
    # 拉不下来 / 配不出来的容器是坏了，不是「还在起步」—— 它是要动手的事。
    if reason in (
        "imagepullbackoff",
        "errimagepull",
        "createcontainerconfigerror",
        "createcontainererror",
    ):
        return ContainerTone.ERROR
    if c.ready:
        return ContainerTone.SUCCESS
    # 在跑，但没就绪：就绪探针没过。「起来了但不提供服务」是需要人看一眼。
    if c.state == "running":
        return ContainerTone.WARNING
    # **读不到状态** —— admission race / SDK 没给 state。它不是「还在起步」，
    # 也不是「没事」：我们对这个容器一无所知。
    if c.state == ContainerState.UNKNOWN.value:
        return ContainerTone.UNREADABLE
    # 还在调度或拉镜像：正常，不是信号。
    return ContainerTone.NEUTRAL


def pod_tone(containers: list[Container]) -> ContainerTone | None:
    """容器轴：最坏优先。空容器列表是 None —— 读不到，不是「没事」。

    `UNREADABLE` 也要参与「最坏优先」：此前循环只认 ERROR 与 WARNING，
    于是 `state="unknown"` 的容器**直接掉在地上** → `tone=None` → 这个 Pod
    是「健康」的 → `status=ok` 筛得出它、列表上是一行绿。

    而真相是我们对这个容器一无所知。仓库其它维度（`endpoint_count` /
    `ready_replicas` / `memory_pressure`）的「读不到不是健康」是同一条线。

    它落在 WARNING 而不是 ERROR：读不到不等于坏了（别去修一个不存在的
    故障），但也不能说它没事 —— 「要人看一眼」正是这一档的意思。
    """
    if not containers:
        return None
    worst: ContainerTone | None = None
    for c in containers:
        t = container_tone(c)
        if t is ContainerTone.ERROR:
            return ContainerTone.ERROR
        if t is ContainerTone.WARNING:
            worst = ContainerTone.WARNING
        elif t is ContainerTone.UNREADABLE and worst is None:
            # 比 WARNING 弱（已有一个 warning 就保留它），比 SUCCESS / NEUTRAL 强。
            worst = ContainerTone.UNREADABLE
    return worst


def pod_verdict_tone(pod: Pod) -> VerdictTone | None:
    """这个 Pod 现在怎么样 —— 折叠容器轴与重启轴，取较劣者。"""
    # 整个 `status.containerStatuses` 字段都没读到（不是「读到空列表」）：
    # 判定没有依据 —— 「没读到」不是「没事」，落到 WARNING 而不是 None。
    # 与容器级 `UNREADABLE` 同一条线：读不到不等于坏了，但不能说它健康。
    if not pod.containers_readable:
        return VerdictTone.WARNING
    c = pod_tone(pod.containers)
    if c is ContainerTone.ERROR:
        return VerdictTone.ERROR
    if (
        c in (ContainerTone.WARNING, ContainerTone.UNREADABLE)
        or is_noisy_restarts(pod.restart_count)
    ):
        return VerdictTone.WARNING
    return None


def pod_verdict_kind(pod: Pod) -> str | None:
    """判定的哪一条轴说了话：'container' / 'restarts' / None。"""
    if not pod.containers_readable:
        return "container"
    c = pod_tone(pod.containers)
    if c in (ContainerTone.ERROR, ContainerTone.WARNING, ContainerTone.UNREADABLE):
        return "container"
    return "restarts" if is_noisy_restarts(pod.restart_count) else None


def pod_needs_attention(pod: Pod) -> bool:
    return pod_verdict_tone(pod) is not None


def pod_verdict_rank(pod: Pod) -> int:
    """排序权重：坏了 2 > 要人看一眼 1 > 正常 0。"""
    tone = pod_verdict_tone(pod)
    if tone is VerdictTone.ERROR:
        return 2
    if tone is VerdictTone.WARNING:
        return 1
    return 0


def ready_count(pod: Pod) -> int:
    """就绪的容器数 —— 排序键 `containers` 的口径。

    与前端 `usePodSorting.ts` 的 `readyCount` 同源（数 `c.ready`）；行内的
    「n/m」徽标走判定口径（数 `container_tone == success`），两者在正常
    数据上一致，这个差异是前端已有的、不是这次引入的。
    """
    return sum(1 for c in pod.containers if c.ready)


def pod_matches_filter(pod: Pod, status: str) -> bool:
    """状态筛选：判定桶（error / warning / ok）+ phase 值兼容旧书签。

    phase 会撒谎：按 phase 筛「Failed」得 0 条，而唯一坏掉的那个 phase 还是
    Running。判定桶是默认语义；`?status=Failed` 这种旧深链按字段匹配，不能断。
    """
    if status == "all":
        return True
    tone = pod_verdict_tone(pod)
    if status in ("error", "warning"):
        return tone is not None and tone.value == status
    if status == "ok":
        return tone is None
    return pod.phase == status
