"""集群上下文的组装 —— 在后端。

以前快照是浏览器拼的：前端调 `/pods/stats`，把 phase 计数拼成 markdown
再 POST 给模型。这些测试盯住三件事，每一件都对应一个真实缺陷：

1. **口径一致。** 快照里的「坏了」用的是**判定桶**（`pod_verdict`），不是
   裸 phase。一个 phase 还是 Running 但容器已经报错的 Pod，在读者眼里是
   红的，在模型眼里不能是 running —— 答案从一开始就建立在错的前提上。

2. **读不到就是读不到。** 节点列表被访问控制裁掉时，快照说「读不到」，而
   不是「0 个节点」。前者是关于权限的事实，后者是关于集群的事实，两者
   不能互相冒充 —— 模型会照着后者编出「这个集群没有节点」。

3. **点名的 Pod 是真的。** 快照里点过名的 Pod，答案里才会被链接化，所以
   它们必须是模型真读到的那些。
"""
from __future__ import annotations

import asyncio

import pytest

from app.application.services.ai_context import ClusterContextBuilder
from app.domain.entities.resources import Container, K8sEvent, Node, Pod
from app.domain.value_objects.primitives import LabelSelector


def _pod(
    name: str,
    namespace: str = "ns",
    phase: str = "Running",
    restarts: int = 0,
    container_state: str = "running",
    container_reason: str | None = None,
) -> Pod:
    return Pod(
        name=name,
        namespace=namespace,
        phase=phase,
        node="n1",
        pod_ip="10.0.0.1",
        age_seconds=600,
        created_at="2026-01-01T00:00:00Z",
        containers=[
            Container(
                name="app",
                image="app:1",
                ready=container_state == "running",
                state=container_state,
                restart_count=restarts,
                reason=container_reason,
                message=None,
                started_at="2026-01-01T00:00:00Z",
            )
        ],
    )


def _node(name: str, status: str = "Ready") -> Node:
    return Node(
        name=name, status=status, roles=(), kubelet_version="v1.30",
        os_image="linux", cpu_capacity="1", memory_capacity="1Gi",
        cpu_allocatable="1", memory_allocatable="1Gi", pod_count=3,
        age_seconds=100,
    )


def _event(reason: str = "OOMKilled", name: str = "p1") -> K8sEvent:
    return K8sEvent(
        name=name, namespace="ns", type="Warning", reason=reason,
        message="the container was killed", involved_kind="Pod",
        involved_name=name, count=1, first_seen="2026-01-01T00:00:00Z",
        last_seen="2026-01-01T00:10:00Z",
    )


class _Repo:
    """A K8s port stand-in. Each piece can be made to fail on its own —
    that is the point: a snapshot must survive one permission cut."""

    def __init__(self, pods=None, nodes=None, events=None,
                 nodes_error=None, events_error=None) -> None:
        self.pods = pods if pods is not None else []
        self.nodes = nodes if nodes is not None else []
        self.events = events if events is not None else []
        self.nodes_error = nodes_error
        self.events_error = events_error

    async def list_pods(self, cluster, namespace, label_selector, search, status):
        return list(self.pods)

    async def list_nodes(self, cluster):
        if self.nodes_error:
            raise self.nodes_error
        return list(self.nodes)

    async def list_events(self, cluster, namespace, involved_name, limit):
        if self.events_error:
            raise self.events_error
        return list(self.events)


def _build(repo: _Repo):
    return asyncio.run(ClusterContextBuilder(repo).build("c1", "ns", "pods"))


def test_a_broken_container_is_counted_as_broken_not_as_running():
    """phase 还是 Running，但容器已经报错 —— 判定桶说「坏了」。

    裸 phase 会把它算成 running，模型于是从「一切正常」的前提出发。
    """
    repo = _Repo(pods=[
        _pod("healthy"),
        _pod("broken", container_state="waiting", container_reason="CrashLoopBackOff"),
    ])
    ctx = _build(repo)
    assert ctx.error_pods == 1
    assert ctx.warning_pods == 0
    assert ctx.running == 2  # 裸 phase 的口径 —— 两份口径都在快照里
    # 但「坏了」那一栏必须说 1。
    assert "broken=1" in ctx.to_prompt()


def test_noisy_restarts_count_as_needing_attention():
    repo = _Repo(pods=[_pod("noisy", restarts=284)])
    ctx = _build(repo)
    assert ctx.warning_pods == 1
    assert "needs_attention=1" in ctx.to_prompt()


def test_reading_the_node_list_is_not_being_read_as_zero_nodes():
    """节点读不到 → 说「读不到」，不是「0 个节点」。

    「0 个节点」是一个关于集群的断言，而模型会照着它回答「这个集群没有
    节点」。读不到是关于**权限**的事实 —— 两件事不能互相冒充。
    """
    repo = _Repo(nodes=[_node("n1")], nodes_error=PermissionError("no access"))
    ctx = _build(repo)
    assert ctx.nodes_total is None, "读不到被写成了 0"
    assert ctx.nodes_ready is None
    prompt = ctx.to_prompt()
    assert "ready=unavailable" in prompt
    assert "ready=0/0" not in prompt
    # 而且要明说它读不到、为什么。
    assert "Not available" in prompt
    assert "node list" in prompt


def test_events_that_cannot_be_read_are_not_reported_as_zero():
    repo = _Repo(events=[_event()], events_error=PermissionError("no access"))
    ctx = _build(repo)
    assert ctx.warning_events is None
    assert "warning events" in ctx.to_prompt()


def test_the_pods_named_in_the_snapshot_are_the_ones_that_need_attention():
    repo = _Repo(pods=[
        _pod("fine"),
        _pod("broken", container_state="waiting", container_reason="CrashLoopBackOff"),
    ])
    ctx = _build(repo)
    assert [p.split()[0] for p in ctx.pods] == ["ns/broken"]
    # 健康的那个不该被点名 —— 答案里只有这些名字会被链接化。
    assert not any(p.startswith("ns/fine") for p in ctx.pods)


def test_the_snapshot_says_which_namespace_it_is_about():
    """上下文里写的命名空间必须和统计的口径一致。

    以前前端取的是全集群的统计，却把「命名空间」写成当前选中的那个 ——
    于是模型拿到「Namespace: kube-system」和一份全集群的清单。
    """
    ctx = asyncio.run(
        ClusterContextBuilder(_Repo(pods=[_pod("p")])).build("c1", "kube-system", "pods")
    )
    assert ctx.namespace == "kube-system"
    assert "# Namespace: kube-system" in ctx.to_prompt()


def test_a_failing_pod_list_fails_the_whole_snapshot():
    """Pod 读不到 = 整份快照读不到。

    其它几项可以单独降级（读不到就说读不到），但 Pod 是这份快照的核心 ——
    没有它，剩下的数字（节点数、告警数）会让模型回答一个跟 Pod 无关的
    集群问题。
    """
    repo = _Repo(nodes=[_node("n1")])
    repo_pods_error = PermissionError("no access")

    class _Failing(_Repo):
        async def list_pods(self, cluster, namespace, label_selector, search, status):
            raise repo_pods_error

    with pytest.raises(PermissionError):
        _build(_Failing())


# ── 快照要不要交代「只看到了一部分」和「什么时候读的」（08-P3-2 / 08-P3-3）──


def test_the_snapshot_states_when_it_was_read():
    """采样时刻写进提示头：面板停半小时再问，事实已经是半小时前的。"""
    ctx = asyncio.run(
        ClusterContextBuilder(_Repo(pods=[_pod("p")])).build(
            "c1", "ns", "pods", as_of="2026-12-25T08:00:00.000Z",
        )
    )
    assert "# As of: 2026-12-25T08:00:00.000Z" in ctx.to_prompt()
    assert ctx.as_of == "2026-12-25T08:00:00.000Z"


def test_named_pods_are_marked_when_truncated():
    """点名的 Pod 被 MAX_NAMED_PODS 截断时必须写 `showing N of M`。

    否则「列了 8 个坏的」会被模型当成「一共就坏了 8 个」。健康 Pod
    不点名、也不该算进这个总数。
    """
    from app.application.services.ai_context import MAX_NAMED_PODS

    noisy = [_pod(f"noisy-{i}", restarts=50) for i in range(MAX_NAMED_PODS + 4)]
    ctx = asyncio.run(
        ClusterContextBuilder(_Repo(pods=noisy + [_pod("calm")])).build("c1", "ns", "pods")
    )
    prompt = ctx.to_prompt()
    assert ctx.attention_total == MAX_NAMED_PODS + 4
    assert f"## Pods that need attention (showing {MAX_NAMED_PODS} of {MAX_NAMED_PODS + 4})" in prompt


def test_warning_events_are_marked_when_truncated():
    from app.application.services.ai_context import MAX_EVENTS

    events = [_event(name=f"p{i}") for i in range(MAX_EVENTS + 3)]
    ctx = asyncio.run(
        ClusterContextBuilder(_Repo(pods=[_pod("p")], events=events)).build("c1", "ns", "pods")
    )
    prompt = ctx.to_prompt()
    assert f"## Recent warning events (showing {MAX_EVENTS} of {MAX_EVENTS + 3})" in prompt
    # 没有截断时不加后缀 —— 否则每个集群快照都挂一句废话。
    short = asyncio.run(
        ClusterContextBuilder(_Repo(pods=[_pod("p")], events=[_event()])).build("c1", "ns", "pods")
    )
    assert "## Recent warning events\n" in short.to_prompt()


# ── 上一次退出：模型判断「为什么死」的唯一凭据 ──────────────────────────


def _container_with_last(**kw):
    from app.domain.entities.resources import Container
    base = dict(name="app", image="img:1", ready=False, state="terminated",
                restart_count=7, reason="OOMKilled", message="killed",
                started_at=None, exit_code=137, last_state="terminated",
                last_reason="OOMKilled", last_message="out of memory",
                last_exit_code=137)
    base.update(kw)
    return Container(**base)


def _pod_with(container) -> Pod:
    """`Pod` 是 frozen 的 —— 用 `dataclasses.replace` 换掉容器列表。"""
    import dataclasses
    return dataclasses.replace(_pod("p", restarts=container.restart_count),
                               containers=[container])


def test_the_container_section_reports_the_exit_code():
    from app.application.services.ai_context import _container_sections

    lines, _unreadable = _container_sections(_pod_with(_container_with_last()))
    text = "\n".join(lines)
    assert "exit_code: 137" in text, "当前这一轮的退出码必须给模型"


def test_the_container_section_reports_why_the_previous_instance_exited():
    from app.application.services.ai_context import _container_sections

    lines, _unreadable = _container_sections(_pod_with(_container_with_last()))
    text = "\n".join(lines)
    assert "last_state: terminated" in text
    assert "last_reason: OOMKilled" in text
    assert "last_exit_code: 137" in text


def test_a_container_that_never_restarted_says_so_instead_of_omitting_it():
    """没有上一轮是**事实**，不是「读不到」—— 省略掉模型会以为上一轮状态未知。"""
    from app.application.services.ai_context import _container_sections

    never = _container_with_last(restart_count=0, exit_code=None,
                                 last_state=None, last_reason=None,
                                 last_message=None, last_exit_code=None)
    lines, _unreadable = _container_sections(_pod_with(never))
    text = "\n".join(lines)
    assert "last_state: none" in text, "从未重启过要明说，不能留空"


# ── 容器状态读不到 ≠ 「正常启动中」 ─────────────────────────────────────
#
# `state="unknown"`（admission race、SDK 没给 state）此前落到 `neutral`，而
# `# Verdict basis: unreadable` 只在**容器列表整体为空**时才加。于是模型看到
# `ready: false / verdict: neutral` 会说「这个 Pod 正常启动中」—— 而真相是
# 我们读不到它的状态。


def test_an_unreadable_container_state_is_not_reported_as_neutral():
    from app.application.services.ai_context import _container_sections

    unknown = Container(name="app", image="img:1", ready=False,
                        state="unknown", restart_count=0)
    lines, unreadable = _container_sections(_pod_with(unknown))
    text = "\n".join(lines)
    assert "verdict: unreadable" in text, "读不到状态必须明说，不能报 neutral"
    assert "verdict: neutral" not in text
    assert "containers" in unreadable, "这个维度读不到，要进 unavailable"


def test_a_waiting_container_is_still_neutral():
    """「还在调度或拉镜像」照旧是 neutral —— 那是正常，不是读不到。"""
    from app.application.services.ai_context import _container_sections

    waiting = Container(name="app", image="img:1", ready=False,
                        state="waiting", restart_count=0)
    lines, unreadable = _container_sections(_pod_with(waiting))
    assert "verdict: neutral" in "\n".join(lines)
    assert unreadable == []


def test_a_readable_container_reports_no_unreadable_dimension():
    from app.application.services.ai_context import _container_sections

    running = Container(name="app", image="img:1", ready=True,
                        state="running", restart_count=0)
    _lines, unreadable = _container_sections(_pod_with(running))
    assert unreadable == []
