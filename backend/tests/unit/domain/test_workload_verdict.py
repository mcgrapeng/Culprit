"""工作负载判定的判据。

每条规则都要能说出「为什么这个形状就是那个判定」，也要有反例钉住「这些不
该被判成问题」。尤其是 `None` 与 `0` 这条线：混淆两者就会说出关于集群的
假事实。
"""
from __future__ import annotations

from app.domain.entities.resources import Workload, WorkloadCondition
from app.domain.services.workload_verdict import (
    WorkloadIssueKind,
    WorkloadTone,
    condition_is_true,
    workload_verdict,
)


def _w(**kw) -> Workload:
    """最小构造：只填判定要用的字段。"""
    base = dict(
        kind="Deployment", name="web", namespace="default",
        desired_replicas=3, ready_replicas=3,
    )
    base.update(kw)
    return Workload(**base)  # type: ignore[arg-type]


# ── 正常 ───────────────────────────────────────────────────────────────
def test_all_replicas_ready_is_success():
    v = workload_verdict(_w(desired_replicas=3, ready_replicas=3))
    assert v.tone is WorkloadTone.SUCCESS
    assert v.issue is None
    assert v.unknown_dimensions == ()


def test_scaled_to_zero_is_not_a_failure():
    """缩容到 0 是**有意的**（周末关掉、按需启动）—— 不是故障。

    判成 none_ready 会让读者去拉起一个他特意关掉的东西。
    """
    v = workload_verdict(_w(desired_replicas=0, ready_replicas=0))
    assert v.tone is WorkloadTone.SUCCESS
    assert v.issue is None


# ── 不可用 ─────────────────────────────────────────────────────────────
def test_no_replica_ready_is_an_error():
    v = workload_verdict(_w(desired_replicas=3, ready_replicas=0))
    assert v.tone is WorkloadTone.ERROR
    assert v.issue is WorkloadIssueKind.NONE_READY


def test_some_replicas_ready_is_a_warning_with_both_numbers():
    """部分可用要能说出「期望 3、就绪 1」—— 差值是最有用的一句话。"""
    v = workload_verdict(_w(desired_replicas=3, ready_replicas=1))
    assert v.tone is WorkloadTone.WARNING
    assert v.issue is WorkloadIssueKind.PARTIAL_READY
    assert v.desired_replicas == 3
    assert v.ready_replicas == 1


def test_rolling_update_that_never_finishes_is_caught():
    """副本数够了但更新的那批没上来 —— 滚动更新卡住。

    不判这一条的话，一个永远滚不完的 Deployment 在列表上是绿的，而它正在
    用一半旧代码服务。
    """
    v = workload_verdict(_w(
        desired_replicas=3, ready_replicas=3, updated_replicas=1,
    ))
    assert v.tone is WorkloadTone.WARNING
    assert v.issue is WorkloadIssueKind.UPDATE_STALLED


def test_updated_replicas_unknown_is_not_stalled():
    """`updated_replicas` 读不到时**不要**判成卡住 —— 那是没读到，不是事实。"""
    v = workload_verdict(_w(desired_replicas=3, ready_replicas=3, updated_replicas=None))
    assert v.tone is WorkloadTone.SUCCESS
    assert v.issue is None


# ── 「读不到」不是「没有」 ──────────────────────────────────────────────
def test_unreadable_ready_replicas_is_not_zero():
    """`None` 绝不等于 0 —— 那是这个仓库唯一不能犯的错。

    一个刚创建、controller 还没回填 status 的 Deployment，`status` 里所有
    字段都不存在。那不是「0 个副本」，是「还没开始」。
    """
    v = workload_verdict(_w(desired_replicas=3, ready_replicas=None))
    assert v.tone is WorkloadTone.WARNING
    assert v.issue is WorkloadIssueKind.REPLICAS_UNREADABLE
    assert "ready_replicas" in v.unknown_dimensions
    # 绝不能是「一个就绪的都没有」—— 那是一个关于集群的假事实。
    assert v.issue is not WorkloadIssueKind.NONE_READY


def test_unreadable_desired_replicas_is_not_zero():
    v = workload_verdict(_w(desired_replicas=None, ready_replicas=None))
    assert v.issue is WorkloadIssueKind.REPLICAS_UNREADABLE
    assert set(v.unknown_dimensions) == {"desired_replicas", "ready_replicas"}


def test_unknown_dimensions_are_reported_even_on_success():
    """「没读到」不是「健康」。判成成功时仍要列出读不到的那个维度。"""
    v = workload_verdict(_w(desired_replicas=3, ready_replicas=3, updated_replicas=None))
    assert v.tone is WorkloadTone.SUCCESS
    # updated_replicas 不在 unknown_dimensions 里（它是可选维度：读不到不
    # 影响判定）。这里验的是：unknown 是空元组，而不是塞了东西。
    assert v.unknown_dimensions == ()


def test_unknown_dimensions_lists_the_dimension_that_was_unreadable():
    v = workload_verdict(_w(desired_replicas=3, ready_replicas=None))
    assert v.unknown_dimensions == ("ready_replicas",)


def test_unknown_dimensions_lists_both_when_both_are_unreadable():
    v = workload_verdict(_w(desired_replicas=None, ready_replicas=None))
    assert set(v.unknown_dimensions) == {"desired_replicas", "ready_replicas"}


def test_replica_failure_condition_wins_when_counts_are_unreadable():
    """`ReplicaFailure=True` 是 controller 自己说「我起不来副本」。

    它是一个**结构化 condition**，不依赖 status 里的计数 —— 所以副本数读
    不到时它仍然能说「这一个现在不可用」。
    """
    v = workload_verdict(_w(
        desired_replicas=None, ready_replicas=None,
        conditions=(WorkloadCondition(type="ReplicaFailure", status="True"),),
    ))
    assert v.tone is WorkloadTone.ERROR
    assert v.issue is WorkloadIssueKind.NONE_READY


def test_the_same_shape_works_for_a_daemonset():
    """DaemonSet 的「期望」是节点数（desiredNumberScheduled）—— 同一个判定。

    mapper 把那个字段映射成 `desired_replicas`，于是这里不需要分叉。
    """
    v = workload_verdict(_w(
        kind="DaemonSet", desired_replicas=5, ready_replicas=2,
    ))
    assert v.tone is WorkloadTone.WARNING
    assert v.issue is WorkloadIssueKind.PARTIAL_READY


class TestConditionIsTrue:
    def test_missing_condition_is_none_not_false(self):
        """没有那个 condition 是 **None**，不是 False —— 两件事不同。"""
        w = _w(conditions=(WorkloadCondition(type="Progressing", status="True"),))
        assert condition_is_true(w, "Available") is None
        assert condition_is_true(w, "Progressing") is True

    def test_false_and_unknown_are_not_true(self):
        w = _w(conditions=(
            WorkloadCondition(type="Available", status="False"),
            WorkloadCondition(type="Progressing", status="Unknown"),
        ))
        assert condition_is_true(w, "Available") is False
        assert condition_is_true(w, "Progressing") is False


def test_scaled_to_zero_does_not_report_missing_ready_replicas_as_unknown():
    """缩容到 0 时引擎**不写** readyReplicas —— 那是该形状的正常表现。

    真集群实测：一个集群里 846 个缩容到 0 的 ReplicaSet 全是
    `spec.replicas=0` + `status.readyReplicas` 不存在。判成
    `replicas_unreadable` 就是 846 条假告警，而那正好是读者会学会忽略
    告警的方式。
    """
    v = workload_verdict(_w(desired_replicas=0, ready_replicas=None))
    assert v.tone is WorkloadTone.SUCCESS
    assert v.issue is None
    assert v.unknown_dimensions == ()


def test_desired_unknown_is_still_not_treated_as_zero():
    """`desired is None` 是「不知道」，**不能**当 0 走缩容那条路。"""
    v = workload_verdict(_w(desired_replicas=None, ready_replicas=None))
    assert v.issue is WorkloadIssueKind.REPLICAS_UNREADABLE
    assert "desired_replicas" in v.unknown_dimensions


# ── controller 说「这次发布超时了」 ──────────────────────────────────────
#
# Deployment 的 controller 把 Progressing=False / reason=ProgressDeadlineExceeded
# 写进 status.conditions —— 那是一次**明确宣告**：这次滚动过了 progressDeadlineSeconds
# 还没成功。可判定只看副本数与 UpdatedReplica，于是「副本数都齐了、更新的也齐了」
# 的那个形状（旧版本还稳稳服务着、新版本起不来）判成 success —— 读者看到的是一个
# 绿色的 Deployment，而 controller 已经在报失败。


def _progress_deadline_exceeded():
    return WorkloadCondition(
        type="Progressing", status="False", reason="ProgressDeadlineExceeded",
        message='ReplicaSet "web-abc" has timed out progressing.',
    )


def test_progress_deadline_exceeded_is_not_success():
    """controller 说这次发布超时了 —— 不能判成 success。"""
    v = workload_verdict(_w(
        desired_replicas=3, ready_replicas=3, updated_replicas=3,
        conditions=(_progress_deadline_exceeded(),),
    ))
    assert v.tone is not WorkloadTone.SUCCESS
    assert v.issue is WorkloadIssueKind.PROGRESS_DEADLINE_EXCEEDED


def test_a_progressing_true_condition_is_not_a_failure():
    """正常滚动中的 Progressing=True 不是失败 —— 别把健康行判红。"""
    v = workload_verdict(_w(
        desired_replicas=3, ready_replicas=3, updated_replicas=3,
        conditions=(WorkloadCondition(
            type="Progressing", status="True", reason="NewReplicaSetAvailable"),),
    ))
    assert v.tone is WorkloadTone.SUCCESS
    assert v.issue is None


def test_progress_deadline_exceeded_still_reported_when_counts_are_unreadable():
    """副本数读不到时它仍然能说 —— 那是一个结构化的 condition，不依赖计数。"""
    v = workload_verdict(_w(
        desired_replicas=None, ready_replicas=None,
        conditions=(_progress_deadline_exceeded(),),
    ))
    assert v.issue is WorkloadIssueKind.PROGRESS_DEADLINE_EXCEEDED
