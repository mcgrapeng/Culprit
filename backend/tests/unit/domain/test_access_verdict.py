"""Ingress / PVC / HPA 的判定。

三条判定形状不同，但共享同一条纪律：**「读不到」不是「没有」**。这一组
测试把三条的边界都钉住 —— 尤其是那几个会把「不知道」当成「坏了」的地方。
"""
from __future__ import annotations

from app.domain.entities.resources import (
    HorizontalPodAutoscaler,
    Ingress,
    PersistentVolumeClaim,
)
from app.domain.services.access_verdict import (
    HPAIssueKind,
    PVCIssueKind,
    ResourceTone,
    IngressIssueKind,
    hpa_verdict,
    ingress_verdict,
    pvc_verdict,
)


def _ing(**kw) -> Ingress:
    base = dict(
        name="web", namespace="default",
        class_name="nginx",
        load_balancer_ips=("1.2.3.4",),
        hosts=("web.example.com",),
        tls_count=1, backend_services=("web",),
        load_balancer_readable=True, age_seconds=600,
    )
    base.update(kw)
    return Ingress(**base)


def _pvc(**kw) -> PersistentVolumeClaim:
    base = dict(
        name="data", namespace="default", phase="Bound",
        capacity="10Gi", access_modes=("ReadWriteOnce",),
        storage_class_name="standard", volume_name="pvc-abc", age_seconds=600,
    )
    base.update(kw)
    return PersistentVolumeClaim(**base)


def _hpa(**kw) -> HorizontalPodAutoscaler:
    base = dict(
        name="web", namespace="default",
        target_kind="Deployment", target_name="web",
        min_replicas=1, max_replicas=10,
        current_replicas=3, desired_replicas=3,
        metrics_unavailable=False, age_seconds=600,
    )
    base.update(kw)
    return HorizontalPodAutoscaler(**base)


# ── Ingress ────────────────────────────────────────────────────────────


def test_a_healthy_ingress():
    v = ingress_verdict(_ing())
    assert v.tone is ResourceTone.SUCCESS
    assert v.issue is None


def test_an_ingress_with_no_load_balancer_address_is_an_error():
    """「域名打不开」的第一个要看的东西：它有没有拿到地址。

    Ingress 自身不处理流量 —— 没地址 = 还没 controller 认领它。
    """
    v = ingress_verdict(_ing(load_balancer_ips=()))
    assert v.tone is ResourceTone.ERROR
    assert v.issue is IngressIssueKind.NO_LOAD_BALANCER


def test_no_class_is_a_warning_not_an_error():
    """没写 class 不一定是问题：集群可能有默认 IngressClass。

    「没有 class 但拿到了地址」是一个完全健康的 Ingress。
    """
    v = ingress_verdict(_ing(class_name=None))
    assert v.tone is ResourceTone.WARNING
    assert v.issue is IngressIssueKind.NO_CLASS


def test_unreadable_load_balancer_is_not_an_error():
    """没读到 status 不是「没有地址」—— 那是没读到。"""
    v = ingress_verdict(_ing(load_balancer_readable=False, load_balancer_ips=()))
    assert v.tone is ResourceTone.WARNING
    assert "load_balancer" in v.unknown_dimensions
    assert v.issue is not IngressIssueKind.NO_LOAD_BALANCER


def test_an_ingress_without_hosts_is_a_warning():
    v = ingress_verdict(_ing(hosts=()))
    assert v.tone is ResourceTone.WARNING
    assert v.issue is IngressIssueKind.NO_HOSTS


# ── PVC ────────────────────────────────────────────────────────────────


def test_a_bound_pvc_is_healthy():
    v = pvc_verdict(_pvc())
    assert v.tone is ResourceTone.SUCCESS
    assert v.issue is None


def test_a_pending_pvc_is_an_error():
    """Pending = 没绑上 —— 所有挂它的 Pod 会一起 Pending。"""
    v = pvc_verdict(_pvc(phase="Pending"))
    assert v.tone is ResourceTone.ERROR
    assert v.issue is PVCIssueKind.PENDING


def test_a_lost_pvc_is_the_worst_case():
    v = pvc_verdict(_pvc(phase="Lost"))
    assert v.tone is ResourceTone.ERROR
    assert v.issue is PVCIssueKind.LOST


def test_an_empty_phase_is_unreadable_not_pending():
    """`phase` 为空是**没读到**（不是 Pending）。

    把它当 Pending 会说「这个 PVC 绑不上」，而真相是我们没读到它的状态。
    """
    v = pvc_verdict(_pvc(phase=""))
    assert v.issue is PVCIssueKind.UNKNOWN_PHASE
    assert v.issue is not PVCIssueKind.PENDING
    assert "phase" in v.unknown_dimensions
    assert v.tone is ResourceTone.WARNING


def test_an_unknown_phase_keeps_the_raw_value():
    v = pvc_verdict(_pvc(phase="Weird"))
    assert v.tone is ResourceTone.WARNING
    assert v.phase == "Weird"


# ── HPA ────────────────────────────────────────────────────────────────


def test_a_healthy_hpa():
    v = hpa_verdict(_hpa())
    assert v.tone is ResourceTone.SUCCESS
    assert v.issue is None


def test_no_metrics_at_all_is_an_error():
    """HPA 白装最常见的原因（metrics-server 没装）。

    HPA 不会报错 —— 它只是什么也不做。所以列表上必须能看出来。
    """
    v = hpa_verdict(_hpa(metrics_unavailable=True))
    assert v.tone is ResourceTone.ERROR
    assert v.issue is HPAIssueKind.METRICS_UNAVAILABLE


def test_metrics_unknown_is_not_unavailable():
    """`metrics_unavailable=None` 是「没读到这个信息」—— 不是「一个都读不到」。"""
    v = hpa_verdict(_hpa(metrics_unavailable=None))
    assert v.issue is not HPAIssueKind.METRICS_UNAVAILABLE


def test_an_unread_metrics_flag_is_listed_as_unknown():
    """`metrics_unavailable=None` 是「没读到这个字段」—— 不是「有指标」。

    此前它落在 SUCCESS 且 `unknown_dimensions` 为空：一个我们根本没读到
    状态的 HPA 被判成健康、没有任何未读维度。
    """
    v = hpa_verdict(_hpa(metrics_unavailable=None))
    assert "metrics_unavailable" in v.unknown_dimensions


def test_a_readable_metrics_flag_is_not_unknown():
    v = hpa_verdict(_hpa(metrics_unavailable=False))
    assert "metrics_unavailable" not in v.unknown_dimensions


def test_unreadable_current_replicas_is_a_warning_not_zero():
    v = hpa_verdict(_hpa(current_replicas=None))
    assert v.tone is ResourceTone.WARNING
    assert v.issue is HPAIssueKind.REPLICAS_UNREADABLE
    assert "current_replicas" in v.unknown_dimensions
    assert v.issue is not HPAIssueKind.NO_TARGET_REPLICAS


def test_zero_replicas_means_nothing_to_scale():
    v = hpa_verdict(_hpa(current_replicas=0))
    assert v.issue is HPAIssueKind.NO_TARGET_REPLICAS
    assert v.tone is ResourceTone.WARNING


def test_at_max_replicas_is_a_warning():
    """顶到上限时「扩不上去」是事实，这时该看的是它为什么这么忙。"""
    v = hpa_verdict(_hpa(current_replicas=10, max_replicas=10))
    assert v.issue is HPAIssueKind.AT_MAX_REPLICAS
    assert v.tone is ResourceTone.WARNING


def test_an_hpa_that_cannot_scale_is_not_healthy():
    """controller 自己写进 condition 的 `AbleToScale=False` 此前没人读 —

    与 workload 的 `ProgressDeadlineExceeded` 同一个形状：HPA 被判定 success，
    而它自己的 controller 说它扩不动（`FailedGetScale`，scale target 被删了）。
    """
    from app.domain.entities.resources import WorkloadCondition

    v = hpa_verdict(_hpa(conditions=(
        WorkloadCondition(
            type="AbleToScale", status="False", reason="FailedGetScale",
            message="the HPA was unable to compute the replica count",
        ),
    )))
    assert v.tone is ResourceTone.ERROR
    assert v.issue is HPAIssueKind.CANNOT_SCALE


def test_a_scaling_active_false_condition_is_reported():
    """`ScalingActive=False` 同样意味着它扩不动（指标读不到 / target 找不到）。"""
    from app.domain.entities.resources import WorkloadCondition

    v = hpa_verdict(_hpa(conditions=(
        WorkloadCondition(type="ScalingActive", status="False", reason="FailedGetResourceMetric"),
    )))
    assert v.tone is ResourceTone.ERROR
    assert v.issue is HPAIssueKind.CANNOT_SCALE


def test_an_hpa_with_true_conditions_stays_success():
    from app.domain.entities.resources import WorkloadCondition

    v = hpa_verdict(_hpa(conditions=(
        WorkloadCondition(type="AbleToScale", status="True", reason="SucceededGetScale"),
        WorkloadCondition(type="ScalingActive", status="True", reason="ValidMetricFound"),
    )))
    assert v.tone is ResourceTone.SUCCESS
    assert v.issue is None


def test_max_replicas_unreadable_does_not_trigger_at_max():
    """读不到上限就不能说「顶到上限」。"""
    v = hpa_verdict(_hpa(current_replicas=10, max_replicas=None))
    assert v.issue is None
    assert v.tone is ResourceTone.SUCCESS
