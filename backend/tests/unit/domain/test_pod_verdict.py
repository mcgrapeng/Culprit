"""后端判定必须与前端 podVerdict.ts 逐条等价。

方案 A 把判定搬进后端并成为唯一源 —— 它成立的前提是：搬过来的实现和原来
那一份说的是同一件事。这个文件逐条钉住 `frontend/src/lib/podVerdict.ts` +
`container.ts` + `restart.ts` 的每一个分支，前端那一侧由
`frontend/src/lib/__tests__/podVerdict.spec.ts` 钉；两边对同一组 fixture 必须
给同一个答案。

一旦这里和前端分叉，同一个 Pod 会在列表（后端判定）和详情页（若回退到本地
计算）给出两个答案 —— 而那正是这个产品存在的理由要消灭的东西。
"""
from __future__ import annotations

from app.domain.entities.resources import Container, Pod
from app.domain.services.pod_verdict import (
    ContainerTone,
    VerdictTone,
    container_tone,
    is_noisy_restarts,
    pod_matches_filter,
    pod_needs_attention,
    pod_tone,
    pod_verdict_kind,
    pod_verdict_rank,
    pod_verdict_tone,
)


def container(
    name: str = "app", *, ready: bool = False, state: str = "running",
    reason: str | None = None, restart_count: int = 0,
) -> Container:
    return Container(
        name=name, image="img:1", ready=ready, state=state,
        restart_count=restart_count, reason=reason,
    )


def pod(*containers: Container, phase: str = "Running", name: str = "p") -> Pod:
    return Pod(
        name=name, namespace="default", phase=phase, node="n1", pod_ip="1.1.1.1",
        age_seconds=3600, created_at=None, containers=list(containers),
    )


# ── containerTone：reason 先看，ready 后看 ─────────────────────────────────

def test_waiting_crashloop_is_error():
    assert container_tone(container(state="waiting", reason="CrashLoopBackOff")) is ContainerTone.ERROR


def test_terminated_error_and_oomkilled_are_error():
    assert container_tone(container(state="terminated", reason="Error")) is ContainerTone.ERROR
    assert container_tone(container(state="terminated", reason="OOMKilled")) is ContainerTone.ERROR


def test_pull_and_config_failures_are_error():
    for reason in (
        "ImagePullBackOff", "ErrImagePull",
        "CreateContainerConfigError", "CreateContainerError",
    ):
        assert container_tone(container(state="waiting", reason=reason)) is ContainerTone.ERROR


def test_reason_beats_ready():
    """ready 是 kubelet 的异步快照，reason 是状态机的结论。

    ready 为真而 reason 说它没在运行时，reason 更权威 —— 判成 success 就会
    出现「红点悬停写着 ready」那种两个答案。
    """
    assert container_tone(container(ready=True, state="waiting", reason="CrashLoopBackOff")) is ContainerTone.ERROR


def test_ready_is_success():
    assert container_tone(container(ready=True, state="running")) is ContainerTone.SUCCESS


def test_running_not_ready_is_warning():
    """在跑但没就绪：就绪探针没过。起来了但不提供服务 —— 需要人看一眼。"""
    assert container_tone(container(ready=False, state="running")) is ContainerTone.WARNING


def test_pending_is_neutral_not_a_signal():
    """还在调度或拉镜像：正常，不是信号。灰，不是琥珀。"""
    assert container_tone(container(ready=False, state="waiting", reason="ContainerCreating")) is ContainerTone.NEUTRAL


# ── podTone：最坏优先 ─────────────────────────────────────────────────────

def test_pod_tone_worst_wins():
    ok = container("a", ready=True)
    warn = container("b", ready=False, state="running")
    bad = container("c", state="waiting", reason="CrashLoopBackOff")
    assert pod_tone([ok, warn]) is ContainerTone.WARNING
    assert pod_tone([ok, warn, bad]) is ContainerTone.ERROR
    # 全 success 是「没话可说」（None），与前端 podTone 的 undefined 同义：
    # 调用方按「健康行不出声」处理，不是「读不到」。
    assert pod_tone([ok]) is None


def test_no_containers_is_none_not_healthy():
    """读不到容器状态是 None（读不到），不是「没事」——不能装作一切正常。"""
    assert pod_tone([]) is None


def test_a_missing_container_statuses_field_is_a_warning_not_ok():
    """整个 `status.containerStatuses` 都没读到（`containers_readable=False`）
    ——「没读到」不是「没事」，不能落进 ok 桶。读到但空列表才是「没话可说」。
    """
    import dataclasses

    unreadable = dataclasses.replace(pod(), containers_readable=False)
    assert pod_verdict_tone(unreadable) is VerdictTone.WARNING
    assert pod_verdict_kind(unreadable) == "container"
    assert pod_matches_filter(unreadable, "ok") is False
    assert pod_matches_filter(unreadable, "warning") is True

    # 反例：读到但一个容器也没有（Pending 的 Pod 在调度前就是这个形状）——
    # 没话可说，仍算正常。两者不能塌成同一个。
    readable_empty = pod()
    assert readable_empty.containers_readable is True
    assert pod_verdict_tone(readable_empty) is None
    assert pod_matches_filter(readable_empty, "ok") is True


# ── 重启阶梯 ──────────────────────────────────────────────────────────────

def test_restart_ladder_threshold_is_10():
    assert is_noisy_restarts(9) is False
    assert is_noisy_restarts(10) is True
    assert is_noisy_restarts(21_320) is True


# ── 判定折叠 ──────────────────────────────────────────────────────────────

def test_restarts_axis_needs_a_look_but_never_breaks():
    """重启 21,320 次的 Pod 仍然是 Running —— 它没失败，它需要人。"""
    p = pod(container(ready=True, restart_count=21_320))
    assert pod_verdict_tone(p) is VerdictTone.WARNING
    assert pod_verdict_kind(p) == "restarts"


def test_container_axis_wins_over_restarts():
    p = pod(container(ready=True, restart_count=21_320), container("b", state="waiting", reason="CrashLoopBackOff"))
    assert pod_verdict_tone(p) is VerdictTone.ERROR
    assert pod_verdict_kind(p) == "container"


def test_healthy_pod_has_no_verdict():
    p = pod(container(ready=True))
    assert pod_verdict_tone(p) is None
    assert pod_verdict_kind(p) is None
    assert pod_needs_attention(p) is False


def test_phase_lies_verdict_does_not():
    """PRODUCT.md 的那句话：phase=Running 的 Pod 可能一塌糊涂。"""
    p = pod(container(state="waiting", reason="ImagePullBackOff"), phase="Running")
    assert p.phase == "Running"
    assert pod_verdict_tone(p) is VerdictTone.ERROR


def test_rank_orders_error_above_warning_above_healthy():
    bad = pod(container(state="waiting", reason="CrashLoopBackOff"))
    warn = pod(container(ready=True, restart_count=50))
    ok = pod(container(ready=True))
    assert pod_verdict_rank(bad) > pod_verdict_rank(warn) > pod_verdict_rank(ok)


# ── 筛选：判定桶 + phase 兼容 ─────────────────────────────────────────────

def test_filter_buckets_follow_verdict_not_phase():
    bad = pod(container(state="waiting", reason="CrashLoopBackOff"), name="bad")
    warn = pod(container(ready=True, restart_count=50), name="warn")
    ok = pod(container(ready=True), name="ok")
    assert pod_matches_filter(bad, "error") is True
    assert pod_matches_filter(warn, "error") is False
    assert pod_matches_filter(warn, "warning") is True
    assert pod_matches_filter(ok, "ok") is True
    assert pod_matches_filter(bad, "ok") is False


def test_phase_value_filter_still_works_for_old_bookmarks():
    """/?status=Failed 旧深链不能断 —— 它数的确实就是 phase。"""
    failed = pod(container(ready=False, state="terminated", reason="Error"), phase="Failed")
    running = pod(container(ready=True), phase="Running")
    assert pod_matches_filter(failed, "Failed") is True
    assert pod_matches_filter(running, "Failed") is False


def test_all_matches_everything():
    assert pod_matches_filter(pod(container(ready=True)), "all") is True


# ── 「读不到容器状态」不是「健康」 ──────────────────────────────────────────
#
# `container_tone` 早就把 `state="unknown"`（admission race、SDK 没给 state）
# 判成 UNREADABLE —— 但 `pod_tone` 从不看它：循环只看 ERROR 与 WARNING，
# UNREADABLE 直接掉在地上。于是：
#
#   tone = None → 没话可说 → 「正常」→ `status=ok` 筛得出它 → 绿
#
# 而真相是我们对这个容器一无所知。这与仓库其它维度（`endpoint_count` /
# `ready_replicas` / `memory_pressure`）的「读不到不是健康」是同一条线。


def test_an_unreadable_container_is_not_reported_as_healthy():
    p = pod(container(state="unknown", ready=False))
    assert pod_verdict_tone(p) is not None, "读不到容器状态不是「没话可说」"
    assert pod_verdict_tone(p) is VerdictTone.WARNING
    assert pod_verdict_kind(p) == "container"


def test_an_unreadable_container_is_not_in_the_ok_bucket():
    p = pod(container(state="unknown", ready=False))
    assert pod_matches_filter(p, "ok") is False, "读不到状态的行不能落在「正常」桶里"
    assert pod_matches_filter(p, "warning") is True


def test_a_healthy_pod_is_still_in_the_ok_bucket():
    """反例：真健康的 Pod 照旧是 ok —— 别把整页都染成 warning。"""
    p = pod(container(ready=True), name="ok")
    assert pod_verdict_tone(p) is None
    assert pod_matches_filter(p, "ok") is True


def test_error_beats_unreadable():
    """一个容器坏了、另一个读不到 —— 坏的赢（最坏优先）。"""
    bad = container(state="waiting", reason="CrashLoopBackOff")
    unknown = container(state="unknown", name="sidecar")
    assert pod_verdict_tone(pod(bad, unknown)) is VerdictTone.ERROR
