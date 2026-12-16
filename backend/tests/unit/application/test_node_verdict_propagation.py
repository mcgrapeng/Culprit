"""节点判定的**传播** —— 从领域实体到 DTO。

判定算在 `domain/services/node_verdict.py`，但读者看到的是 DTO 上的字段。
中间这段路（实体 → DTO → 判定 → DTO）很容易漏掉一两个维度 —— 而漏掉的
维度在前端会变成「读不到」，在 AI 通路里会变成「模型说这个节点正常」。

这些测试盯住**每个维度都到了 DTO 上**。
"""
from __future__ import annotations

import itertools

from app.application.use_cases import nodes as nodes_uc
from app.domain.entities.resources import Node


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


class _Repo:
    def __init__(self, nodes):
        self._nodes = nodes

    async def list_nodes(self, cluster):
        return list(self._nodes)


# 序号 —— 每个测试一个**唯一的 scope**。
#
# 节点列表是按 scope + cluster 缓存的（`ScopedCaches`）。共用一个 scope
# 时，第一个测试的结果会被后面的测试直接拿到 —— 于是「这个测试失败」
# 看起来像判定算错了，其实读到的是上一个节点的缓存。
#
# 用计数序号而不是 `id(node)`：CPython 会复用已回收对象的地址，那会让
# 两个测试撞上同一个 scope。
_seq = itertools.count()


async def _list(node: Node):
    uc = nodes_uc.NodeUseCases(f"test-node-{next(_seq)}", _Repo([node]))
    out = await uc.list_nodes(None)
    assert len(out) == 1
    return out[0]


async def test_a_healthy_node_comes_back_successful():
    out = await _list(_node())
    assert out.verdict_tone == "success"
    assert out.verdict_issue is None
    assert out.verdict_unknown_dimensions == []


async def test_a_not_ready_node_carries_its_reason():
    out = await _list(_node(
        status="NotReady", not_ready_reason="KubeletNotReady",
        not_ready_message="network not ready",
    ))
    assert out.verdict_tone == "error"
    assert out.verdict_issue == "not_ready"
    assert out.not_ready_reason == "KubeletNotReady"
    assert out.not_ready_message == "network not ready"


async def test_the_pressure_dimensions_reach_the_dto():
    out = await _list(_node(memory_pressure=True))
    assert out.verdict_tone == "error"
    assert out.verdict_issue == "resource_pressure"
    assert out.memory_pressure is True
    assert out.disk_pressure is False
    assert out.pid_pressure is False


async def test_the_unreadable_dimensions_reach_the_dto_as_none():
    """**关键的一条。**

    读不到的压力条件到 DTO 上仍是 None —— 不是 False。False 会让前端说
    「没有资源压力」，让模型说「所有节点都没有资源压力」。
    """
    out = await _list(_node(memory_pressure=None, disk_pressure=None, pid_pressure=None))
    assert out.memory_pressure is None
    assert out.disk_pressure is None
    assert out.pid_pressure is None
    assert "memory_pressure" in out.verdict_unknown_dimensions


async def test_the_not_ready_pod_count_reaches_the_dto():
    out = await _list(_node(not_ready_pod_count=3))
    assert out.not_ready_pod_count == 3


async def test_an_unreadable_not_ready_pod_count_stays_none():
    out = await _list(_node(not_ready_pod_count=None))
    assert out.not_ready_pod_count is None


async def test_the_headroom_percentages_reach_the_dto():
    out = await _list(_node(cpu_capacity="4", cpu_allocatable="3800m"))
    # 3800m / 4000m = 95% 余量
    assert out.cpu_headroom_pct == 95
    assert out.memory_headroom_pct == 88


async def test_the_pod_capacity_percentage_reaches_the_dto():
    """**这一条在前端是可见的** —— Pod 密度条。

    它以前在前端自己算（`podPct()`），而前端那版把「上限读不到」当成
    0% —— 一个关于节点的假事实。
    """
    out = await _list(_node(pod_count=55, allocatable_pods=110))
    assert out.pod_capacity_pct == 50


async def test_an_unreadable_pod_cap_leaves_the_percentage_none():
    out = await _list(_node(allocatable_pods=None))
    assert out.pod_capacity_pct is None
    assert "allocatable_pods" in out.verdict_unknown_dimensions
