"""节点判定 —— 后端这一侧是**唯一**的实现。

与 `pod_verdict.py` 同一个理由：前端原来自己判（`NodesView.vue` 里的
`nodeIssue` / `podOverloaded`），而那份实现不会跟着后端走。节点级 AI
通路要用**同一份**判定 —— 否则读者在节点页看到「正常」，模型看到的却是
「有问题」。

这些测试盯住两件事：

1. **维度对不对**：NotReady 原因、压力、网络、Pod 密度、余量。
2. **「读不到」与「没有」分不分得开** —— 这是这一层唯一需要小心的事。
   `memory_pressure = False` 是事实；`memory_pressure = None` 是「没读到」。
   混成一个，模型就会说「所有节点都没有资源压力」这种关于集群的假事实。
"""
from __future__ import annotations

from app.domain.entities.resources import Node
from app.domain.services.node_verdict import (
    HEADROOM_LOW_PCT,
    NodeIssueKind,
    NodeTone,
    cpu_headroom_pct,
    memory_headroom_pct,
    node_verdict,
    pod_capacity_pct,
    pod_over_capacity,
)


def _node(**overrides) -> Node:
    base = dict(
        name="worker-1",
        status="Ready",
        roles=("worker",),
        kubelet_version="v1.29.9",
        os_image="Ubuntu 22.04",
        cpu_capacity="4",
        memory_capacity="8Gi",
        cpu_allocatable="3800m",
        memory_allocatable="7Gi",
        pod_count=10,
        age_seconds=3600,
        allocatable_pods=110,
        not_ready_reason=None,
        not_ready_message=None,
        memory_pressure=False,
        disk_pressure=False,
        pid_pressure=False,
        network_unavailable=False,
        not_ready_pod_count=0,
    )
    base.update(overrides)
    return Node(**base)


# ── 健康的节点 ─────────────────────────────────────────────────────────


def test_a_healthy_node_is_success():
    v = node_verdict(_node())
    assert v.tone is NodeTone.SUCCESS
    assert v.issue is None


def test_nothing_unreadable_on_a_fully_read_node():
    v = node_verdict(_node())
    assert v.unknown_dimensions == ()


# ── 没就绪 ─────────────────────────────────────────────────────────────


def test_a_not_ready_node_is_an_error():
    v = node_verdict(_node(status="NotReady"))
    assert v.tone is NodeTone.ERROR
    assert v.issue is NodeIssueKind.NOT_READY


def test_a_not_ready_node_with_no_reason_says_the_reason_is_unreadable():
    """没就绪但拿不到 reason —— 那是「读不到」，不是「没原因」。"""
    v = node_verdict(_node(status="NotReady", not_ready_reason=None))
    assert v.tone is NodeTone.ERROR
    assert "not_ready_reason" in v.unknown_dimensions


# ── 资源压力 ───────────────────────────────────────────────────────────


def test_memory_pressure_is_an_error():
    v = node_verdict(_node(memory_pressure=True))
    assert v.tone is NodeTone.ERROR
    assert v.issue is NodeIssueKind.RESOURCE_PRESSURE


def test_disk_pressure_is_an_error():
    v = node_verdict(_node(disk_pressure=True))
    assert v.tone is NodeTone.ERROR
    assert v.issue is NodeIssueKind.RESOURCE_PRESSURE


def test_pid_pressure_is_an_error():
    v = node_verdict(_node(pid_pressure=True))
    assert v.tone is NodeTone.ERROR
    assert v.issue is NodeIssueKind.RESOURCE_PRESSURE


def test_unreadable_pressure_is_listed_as_unreadable_not_healthy():
    """**关键的一条。**

    压力条件读不到时，判定仍然是「成功」（没证据说有问题），但那个维度
    必须出现在 `unknown_dimensions` 里 —— 让上层知道「这一项我们没读」。

    不列的话，上层会把它当成「这一项是健康的」，模型就会说「这个节点没有
    资源压力」。
    """
    v = node_verdict(_node(memory_pressure=None, disk_pressure=None, pid_pressure=None))
    assert set(v.unknown_dimensions) == {
        "memory_pressure", "disk_pressure", "pid_pressure",
    }
    # 判定本身不因此变成错误 —— 没证据说有问题。
    assert v.tone is NodeTone.SUCCESS


def test_a_node_that_is_not_ready_does_not_also_report_resource_pressure():
    """只报最严重的那一个 —— 与 Pod 判定同一个形状。"""
    v = node_verdict(_node(status="NotReady", memory_pressure=True))
    assert v.issue is NodeIssueKind.NOT_READY


# ── 网络 ───────────────────────────────────────────────────────────────


def test_an_unavailable_network_is_an_error():
    v = node_verdict(_node(network_unavailable=True))
    assert v.tone is NodeTone.ERROR
    assert v.issue is NodeIssueKind.NETWORK


def test_unreadable_network_is_listed_as_unreadable():
    v = node_verdict(_node(network_unavailable=None))
    assert "network_unavailable" in v.unknown_dimensions


# ── Pod 密度 ───────────────────────────────────────────────────────────


def test_pods_over_the_cap_are_a_warning():
    v = node_verdict(_node(pod_count=120, allocatable_pods=110))
    assert v.tone is NodeTone.WARNING
    assert v.issue is NodeIssueKind.POD_OVER_CAPACITY


def test_pod_capacity_pct_is_none_when_the_cap_is_unreadable():
    """上限读不到 —— 不知道密度，不能拿 0 冒充。

    0 会被读成「这个节点一个 Pod 都没有」。
    """
    assert pod_capacity_pct(_node(allocatable_pods=None)) is None
    assert pod_over_capacity(_node(allocatable_pods=None)) is None


def test_pod_capacity_pct_is_computed_when_the_cap_is_known():
    assert pod_capacity_pct(_node(pod_count=55, allocatable_pods=110)) == 50
    assert pod_over_capacity(_node(pod_count=55, allocatable_pods=110)) == 0


def test_a_full_pod_capacity_is_capped_at_100():
    """超载时百分比顶到 100 —— 靠颜色提示，不靠一个 109% 的数字。"""
    assert pod_capacity_pct(_node(pod_count=120, allocatable_pods=110)) == 100


# ── 余量 ───────────────────────────────────────────────────────────────


def test_a_node_hosting_not_ready_pods_is_flagged():
    """一个 Ready 的节点上跑着 12 个没就绪的 Pod —— 节点页此前是全绿的。

    adapter 的注释写明了这个意图（「一个 Ready 的节点上跑着 12 个 CrashLoop
    的 Pod，在节点页上仍然是绿的」），而 `node_verdict` 从没读过
    `not_ready_pod_count`：字段读进实体、传给 DTO、写进 AI 上下文，就是不进判定。
    """
    v = node_verdict(_node(not_ready_pod_count=12))
    assert v.tone is NodeTone.WARNING
    assert v.issue is NodeIssueKind.NOT_READY_PODS


def test_a_node_with_all_pods_ready_stays_success():
    assert node_verdict(_node(not_ready_pod_count=0)).tone is NodeTone.SUCCESS


def test_an_unreadable_not_ready_pod_count_is_listed_as_unknown():
    v = node_verdict(_node(not_ready_pod_count=None))
    assert "not_ready_pod_count" in v.unknown_dimensions


def test_low_headroom_is_a_warning():
    v = node_verdict(_node(cpu_allocatable="100m", cpu_capacity="4"))
    assert v.tone is NodeTone.WARNING
    # 100m / 4000m = 2.5% → 2
    assert cpu_headroom_pct(_node(cpu_allocatable="100m", cpu_capacity="4")) == 2


def test_the_headroom_threshold_matches_the_node_page():
    """**同一个阈值。**

    两处不同的话，读者在节点页看到「余量不多」，模型看到的却是「充足」。
    """
    # 恰好在阈值上：不算少。
    at_threshold = _node(
        cpu_allocatable=f"{HEADROOM_LOW_PCT}m", cpu_capacity="100m",
        memory_allocatable="8Gi",
    )
    assert node_verdict(at_threshold).tone is NodeTone.SUCCESS

    # 差一个百分点：算少。
    below = _node(
        cpu_allocatable=f"{HEADROOM_LOW_PCT - 1}m", cpu_capacity="100m",
        memory_allocatable="8Gi",
    )
    assert node_verdict(below).tone is NodeTone.WARNING


def test_unreadable_capacity_is_not_zero_headroom():
    """capacity 读不到 → headroom 是 None，不是 0。

    0 会被读成「CPU 已经分不出一根针」。
    """
    assert cpu_headroom_pct(_node(cpu_capacity="")) is None
    assert memory_headroom_pct(_node(memory_capacity="")) is None


def test_unreadable_capacity_is_listed_as_unreadable():
    v = node_verdict(_node(cpu_capacity="", memory_capacity=""))
    assert "cpu_capacity" in v.unknown_dimensions
    assert "memory_capacity" in v.unknown_dimensions


# ── 数量解析 ───────────────────────────────────────────────────────────


def test_cpu_quantities_parse_both_shapes():
    assert cpu_headroom_pct(_node(cpu_capacity="2", cpu_allocatable="1500m")) == 75
    assert cpu_headroom_pct(_node(cpu_capacity="2000m", cpu_allocatable="1000m")) == 50


def test_memory_quantities_parse_the_kubernetes_shapes():
    assert memory_headroom_pct(
        _node(memory_capacity="8Gi", memory_allocatable="4Gi")
    ) == 50
    # 裸数字是字节。
    assert memory_headroom_pct(
        _node(memory_capacity="1073741824", memory_allocatable="536870912")
    ) == 50


def test_an_unparseable_quantity_is_unreadable_not_zero():
    node = _node(cpu_capacity="unknown", cpu_allocatable="100m")
    assert cpu_headroom_pct(node) is None
