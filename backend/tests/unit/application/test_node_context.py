"""节点上下文 —— 给模型看的那份事实清单。

## 这份测试盯住什么

**读到的写事实，读不到的写 `unreadable`。** 没有第三种。

那个「第三种」就是「0 个节点」「没有资源压力」这类默认值 —— 它们看起来
像事实，而模型会把它们当真说给读者听。上一轮节点卡住时就是这条。

所以这些测试断言的是**文本里的每一个 `unreadable`**：读不到的维度必须
**出现在**提示里，不能被省略（省略 = 模型以为那是正常的）。
"""
from __future__ import annotations

from app.application.services.node_context import (
    MAX_HEALTHY_NODES,
    MAX_NAMED_NODES,
    build_node_context,
    render_node_context,
)
from app.domain.entities.resources import Node


def _node(name: str = "worker-1", **overrides) -> Node:
    base = dict(
        name=name,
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


# ── 三态：事实 / 无压力 / 读不到 ────────────────────────────────────────


def test_a_read_node_reports_the_facts():
    ctx = build_node_context([_node()], cluster="prod")
    prompt = render_node_context(ctx)
    assert "status: Ready" in prompt
    assert "memory_pressure: false" in prompt
    assert "disk_pressure: false" in prompt
    assert "pid_pressure: false" in prompt
    assert "network_unavailable: false" in prompt
    assert "unreadable" not in prompt


def test_an_unreadable_pressure_is_written_as_unreadable():
    """**关键的一条。**

    读不到压力条件时，提示里必须写 `unreadable` —— 省略它等于告诉模型
    「这一项正常」。
    """
    ctx = build_node_context([
        _node(memory_pressure=None, disk_pressure=None, pid_pressure=None),
    ], cluster="prod")
    prompt = render_node_context(ctx)
    assert "memory_pressure: unreadable" in prompt
    assert "disk_pressure: unreadable" in prompt
    assert "pid_pressure: unreadable" in prompt
    # **不能**出现 "memory_pressure: false" —— 那是在编。
    assert "memory_pressure: false" not in prompt


def test_an_unreadable_headroom_is_written_as_unreadable():
    ctx = build_node_context([
        _node(cpu_capacity="", memory_capacity=""),
    ], cluster="prod")
    prompt = render_node_context(ctx)
    assert "headroom_pct=unreadable" in prompt
    assert "capacity=unreadable" in prompt


def test_an_unreadable_pod_cap_is_written_as_unreadable():
    ctx = build_node_context([
        _node(allocatable_pods=None),
    ], cluster="prod")
    prompt = render_node_context(ctx)
    assert "max=unreadable" in prompt
    assert "usage_pct=unreadable" in prompt


def test_an_unreadable_not_ready_pod_count_is_written_as_unreadable():
    ctx = build_node_context([
        _node(not_ready_pod_count=None),
    ], cluster="prod")
    prompt = render_node_context(ctx)
    assert "not_ready_pods: unreadable" in prompt


def test_a_not_ready_node_carries_its_reason_and_message():
    ctx = build_node_context([
        _node(
            status="NotReady",
            not_ready_reason="KubeletNotReady",
            not_ready_message="container runtime network not ready",
        ),
    ], cluster="prod")
    prompt = render_node_context(ctx)
    assert "not_ready_reason: KubeletNotReady" in prompt
    assert "not_ready_message: container runtime network not ready" in prompt


def test_a_not_ready_node_without_a_reason_says_unreadable():
    ctx = build_node_context([
        _node(status="NotReady", not_ready_reason=None, not_ready_message=None),
    ], cluster="prod")
    prompt = render_node_context(ctx)
    assert "not_ready_reason: unreadable" in prompt
    assert "not_ready_message: unreadable" in prompt


# ── 聚焦 ───────────────────────────────────────────────────────────────


def test_the_focused_node_is_always_named():
    """读者问的是 worker-07，答案里就不能没有 worker-07。

    哪怕它健康、哪怕超编时只点名那几个不健康的 —— 聚焦的那个**一定**在。
    """
    nodes = [_node(f"worker-{i}") for i in range(1, 30)]
    ctx = build_node_context(nodes, cluster="prod", focus="worker-7")
    assert "worker-7" in [n.name for n in ctx.nodes]


def test_the_focused_node_comes_first():
    nodes = [_node("worker-1"), _node("worker-2", status="NotReady")]
    ctx = build_node_context(nodes, cluster="prod", focus="worker-1")
    assert ctx.nodes[0].name == "worker-1"


def test_a_focus_that_is_not_in_the_list_says_so():
    """节点名打错 / 读不到 —— 提示里要说，不能当作「这个节点没问题」。"""
    ctx = build_node_context([_node("worker-1")], cluster="prod", focus="ghost")
    assert any("ghost" in s for s in ctx.unavailable_summary)


# ── 数量与点名 ─────────────────────────────────────────────────────────


def test_the_counts_are_the_cluster_facts():
    nodes = [
        _node("worker-1"),
        _node("worker-2", status="NotReady"),
        _node("worker-3"),
    ]
    ctx = build_node_context(nodes, cluster="prod")
    assert ctx.total == 3
    assert ctx.ready == 2
    assert ctx.not_ready == 1


def test_unhealthy_nodes_are_named_before_healthy_ones():
    """提示是给模型读的 —— 坏节点必须在前面，否则会被埋掉。"""
    nodes = [_node("good-1"), _node("bad-1", status="NotReady")]
    ctx = build_node_context(nodes, cluster="prod")
    assert ctx.nodes[0].name == "bad-1"


def test_healthy_nodes_are_named_as_contrast():
    """只点名坏节点的话，模型会以为整个集群都在着火。"""
    nodes = [_node("bad-1", status="NotReady")] + [_node(f"good-{i}") for i in range(10)]
    ctx = build_node_context(nodes, cluster="prod")
    named = [n.name for n in ctx.nodes]
    assert "bad-1" in named
    assert any(n.startswith("good-") for n in named)


def test_the_named_count_is_bounded():
    """节点可能上千 —— 全量清单会撑爆上下文。"""
    nodes = [_node(f"w-{i}") for i in range(200)]
    ctx = build_node_context(nodes, cluster="prod")
    assert len(ctx.nodes) <= MAX_NAMED_NODES + MAX_HEALTHY_NODES


def test_the_counts_are_not_the_named_count():
    """点名的数量与集群的数量是两回事 —— 不能混。"""
    nodes = [_node(f"w-{i}") for i in range(50)]
    ctx = build_node_context(nodes, cluster="prod")
    assert ctx.total == 50
    assert len(ctx.nodes) < 50


# ── 整体读不到 ─────────────────────────────────────────────────────────


def test_an_unreadable_node_list_says_so_instead_of_saying_zero():
    """**最关键的一条。**

    读不到节点列表时，总体数是 None（读不到），**不是 0**。0 会让模型说
    「这个集群没有节点」—— 一个关于集群的假事实。
    """
    ctx = build_node_context([], cluster="prod")
    assert ctx.total is None
    assert ctx.ready is None
    assert ctx.not_ready is None
    prompt = render_node_context(ctx)
    assert "# Nodes: unreadable" in prompt
    assert "# Nodes: 0" not in prompt


def test_an_unreadable_summary_is_rendered():
    ctx = build_node_context(
        [], cluster="prod",
        unavailable_summary=["node list: forbidden"],
    )
    prompt = render_node_context(ctx)
    assert "# Could not read: node list: forbidden" in prompt


def test_a_context_with_no_data_says_it_has_no_data():
    ctx = build_node_context([], cluster="prod")
    assert ctx.has_data is False


def test_a_context_with_nodes_has_data():
    ctx = build_node_context([_node()], cluster="prod")
    assert ctx.has_data is True


# ── 判定同源 ───────────────────────────────────────────────────────────


def test_the_verdict_in_the_prompt_comes_from_the_shared_service():
    """提示里的判定与服务端判定是**同一份**。

    节点页（NodesView）读的也是这个判定 —— 两处不同的话，读者看到的与
    模型看到的就不是同一件事。
    """
    ctx = build_node_context([
        _node("worker-1", status="NotReady", not_ready_reason="KubeletNotReady"),
    ], cluster="prod")
    prompt = render_node_context(ctx)
    assert "verdict: error / not_ready (reason=KubeletNotReady)" in prompt


def test_a_healthy_node_says_it_has_no_issue():
    ctx = build_node_context([_node()], cluster="prod")
    prompt = render_node_context(ctx)
    assert "verdict: success / none" in prompt


# ── 采样时刻与点名截断（08-P3-2 / 08-P3-3）───────────────────────────────


def test_node_context_states_when_it_was_read():
    ctx = build_node_context([_node()], cluster="prod", as_of="2026-12-25T08:00:00.000Z")
    assert "# As of: 2026-12-25T08:00:00.000Z" in render_node_context(ctx)


def test_named_nodes_are_marked_when_truncated():
    """超过点名上限（不健康 12 + 健康 3）时说清只列了多少。"""
    nodes = [_node(f"worker-{i}") for i in range(MAX_NAMED_NODES + MAX_HEALTHY_NODES + 5)]
    ctx = build_node_context(nodes, cluster="prod")
    prompt = render_node_context(ctx)
    assert f"## Nodes (showing {len(ctx.nodes)} of {len(nodes)})" in prompt
    # 没超编就不加。
    few = build_node_context([_node("a"), _node("b")], cluster="prod")
    assert "## Nodes\n" in render_node_context(few)


# ── taints：回答「为什么 Pod 没调度到这个节点」 ─────────────────────────
#
# 全仓此前 grep `taint` 零命中 —— 读者问「为什么我的 Pod 没调度到这个节点」，
# 答案（`node.kubernetes.io/unschedulable`、专用节点 taint、NoSchedule /
# NoExecute）模型一个字都看不到，只能靠 `pod_count` 猜。


def test_a_node_with_taints_lists_them():
    from app.domain.entities.resources import NodeTaint

    node = _node(taints=(
        NodeTaint(key="node.kubernetes.io/unschedulable", effect="NoSchedule"),
        NodeTaint(key="dedicated", effect="NoExecute", value="gpu"),
    ))
    text = render_node_context(build_node_context([node], cluster="prod"))
    assert "node.kubernetes.io/unschedulable" in text
    assert "NoSchedule" in text
    assert "dedicated" in text and "gpu" in text


def test_a_node_without_taints_says_none_not_unreadable():
    """没有 taint 是**事实**（普通节点就是这样）—— 不能写成 unreadable，
    那会让模型以为我们读不到调度约束。"""
    text = render_node_context(build_node_context([_node()], cluster="prod"))
    assert "taints: none" in text
    assert "taints: unreadable" not in text
