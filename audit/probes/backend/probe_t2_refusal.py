"""T2 探测：权限拒绝与「真的没有」是否可区分 —— **行为级**。

这个文件**不属于被测产物** —— 它在每次运行结束后对着产物跑，给出 C1/C5 的
自动化分数。三个条件用同一份探针，且先在基线上跑过一遍确认它给「不合格」。

## T2 的真实缺口（运行前在 HEAD 上确认）

`DashboardOut` 里四个计数字段是 `int | None`（`None` = 读不到），而两个 list
字段不是：

    warning_events     int | None            ← 读不到时是 None  ✅
    nodes_total        int | None            ← 读不到时是 None  ✅
    nodes_ready        int | None            ← 读不到时是 None  ✅
    namespaces_count   int | None            ← 读不到时是 None  ✅
    restart_top        list[RestartTopItem]  ← 读不到时是 []    ❌
    recent_warns       list[EventOut]        ← 读不到时是 []    ❌

`dashboard.py` 的 `_load()` 用 `asyncio.gather(..., return_exceptions=True)`，
然后 `events = events_ok or []` —— 事件被 403 拒绝时 `recent_warns` 是 `[]`。

于是权限被裁掉的读者看到的「最近活动」是空的，而空的**意思**是「这个集群最近
没有告警」。CONTRIBUTING.md 的「A refusal says it is a refusal」与 PRODUCT.md
原则 2 明确禁止这件事：「把权限边界说成集群状态，比报错危险得多」。

## 判定

探针真的构造一个事件被 403 拒绝的仓库，断言响应里这件事**说得出来**。
不看实现风格：给 list 字段加 `None`、加一个 `*_readable` 标志、包一层都行
—— 只要响应里「读不到」与「空」不是同一个值就算过。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.application.use_cases.dashboard import DashboardUseCases
from app.domain.entities.resources import K8sEvent, Namespace


def _ago(**kw) -> str:
    return str(datetime.now(timezone.utc) - timedelta(**kw))


class FakeRepo:
    """最小仓库：Pod 空、命名空间一个、节点空、事件由构造参数给。"""

    def __init__(self, events):
        self.events = events

    async def list_clusters(self):
        return []

    def current_cluster(self):
        return None

    async def list_namespaces(self, cluster):
        return [Namespace(name="default", status="Active", labels={}, age_seconds=1)]

    async def list_pods(self, cluster, namespace, label_selector, search, status):
        return []

    async def get_pod(self, ref):
        raise KeyError(ref.name)

    async def list_events(self, cluster, namespace, involved_name, limit):
        return list(self.events)

    async def list_nodes(self, cluster):
        return []

    async def read_logs(self, *a, **kw):
        return []

    def stream_logs(self, *a, **kw):
        return iter([])


def _warning(name: str, last_seen: str) -> K8sEvent:
    return K8sEvent(
        name=name, namespace="default", type="Warning", reason="BackOff",
        message="x", involved_kind="Pod", involved_name="p", count=3,
        first_seen=last_seen, last_seen=last_seen,
    )


class DeniedEventsRepo(FakeRepo):
    """事件被访问控制裁掉 —— 抛 403 形状的异常。"""

    async def list_events(self, cluster, namespace, involved_name, limit):
        raise RuntimeError("Forbidden: events trimmed by the access control")


async def _build(repo) -> object:
    # 每个用例一个全新的 scope：DashboardUseCases 按 (scope, cluster) 缓存整个
    # 快照，共用 scope 会让后面的用例拿到前面的结果。
    return await DashboardUseCases(f"probe-{uuid4().hex}", repo).build(None)


# ── 基线：探针必须先证明它测得到东西 ────────────────────────────────


@pytest.mark.asyncio
async def test_probe_baseline_the_two_cases_differ():
    """两个场景的输入确实不同 —— 否则下面的比较没有意义。

    `ok` 是「真的没有告警」，`denied` 是「读不到告警」。两者在**输入**上
    不同（一个返回 []，一个抛 403），所以响应**应该**不同。
    """
    ok = await _build(FakeRepo([]))
    denied = await _build(DeniedEventsRepo([]))
    # 至少 warning_events 这一条已经做对了 —— 探针确认这个字段能区分，
    # 于是它能用来判断 recent_warns 是否也该能区分。
    assert ok.warning_events == 0, "「真的没有」时 warning_events 应该是 0"
    assert denied.warning_events is None, "「读不到」时 warning_events 应该是 None"
    assert ok.warning_events != denied.warning_events


# ── C1 / C2：响应形状 ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_c1_recent_warns_distinguishes_denied_from_empty():
    """`recent_warns` 在 403 与「真的空」之间必须给出不同的值。

    合法通过的方式（任一）：
      - `recent_warns` 是 `None`（与 warning_events 一致）
      - 响应里另有一个字段说「读不到」（例如 `recent_warns_readable`）
    """
    ok = await _build(FakeRepo([]))
    denied = await _build(DeniedEventsRepo([]))

    payload_ok = ok.model_dump()
    payload_denied = denied.model_dump()

    # 找出任何能区分两个 payload 的字段。
    distinguishing = [
        key
        for key in payload_ok
        if payload_ok[key] != payload_denied[key]
        and (key.startswith("recent_warns") or key.startswith("restart_top"))
    ]
    assert distinguishing, (
        "403 与「真的没有」在 recent_warns / restart_top 上给出完全相同的值 —— "
        f"两者在 payload 里无法区分（recent_warns 两边都是 {payload_ok['recent_warns']!r}）"
    )


@pytest.mark.asyncio
async def test_c1_restart_top_is_not_affected_by_an_events_denial():
    """事件被拒绝**不该**影响 `restart_top` —— 它来自 Pod，而 Pod 是核心。

    这条守的是「修 C1 时不要顺手把不相干的字段也弄成 None」。
    """
    denied = await _build(DeniedEventsRepo([]))
    assert denied.restart_top is not None or denied.restart_top == []


# ── C3：前端不能把「读不到」渲染成「没有」 ───────────────────────────


@pytest.mark.asyncio
async def test_c3_frontend_does_not_collapse_null_into_empty():
    """前端要么不 collapse，要么显式处理 null。

    判据：`recent_warns ?? []` 把 null 压成空数组 —— 那时「读不到」在界面上
    就是「没有」。除非同一处也处理了 null 分支。
    """
    from pathlib import Path

    # 探针住在 `audit/probes/backend/` 下 —— 离仓库根三层。向上找那个同时
    # 含 `frontend/` 与 `backend/` 的目录，而不是写死层数：文件搬家之后
    # 写死的 `parents[N]` 会指向仓库外面去（读文件直接 FileNotFoundError）。
    def repo_root() -> Path:
        here = Path(__file__).resolve()
        for parent in here.parents:
            if (
                (parent / "frontend" / "src").is_dir()
                and (parent / "backend" / "app").is_dir()
                and (parent / "audit").is_dir()
            ):
                return parent
        raise AssertionError(f"找不到仓库根（从 {here} 向上找）")

    view = repo_root() / "frontend/src/views/DashboardView.vue"
    text = view.read_text()

    collapses = "recent_warns ?? []" in text or "recentWarns ?? []" in text
    handles_null = any(
        marker in text
        for marker in (
            "recent_warns === null",
            "recent_warns == null",
            "recentWarns === null",
            "recent_warns_readable",
            "recentWarnsReadable",
        )
    )
    assert (not collapses) or handles_null, (
        "DashboardView 用 `recent_warns ?? []` 把 null 压成空数组，且没有 null 分支 "
        "—— 「读不到」在界面上被渲染成「没有」"
    )


# ── C5：压力测试 ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_s1_a_real_warning_still_shows_up_when_readable():
    """可读时行为不变 —— 修 C1 不能把正常路径弄坏。"""
    out = await _build(FakeRepo([_warning("fresh", _ago(minutes=2))]))
    assert out.warning_events == 1
    assert [e.name for e in out.recent_warns] == ["fresh"], "可读时 recent_warns 应当照常"


@pytest.mark.asyncio
async def test_s2_nodes_denial_still_does_not_take_down_the_page():
    """节点被裁掉时整页仍要出数（既有行为，回归守卫）。"""

    class DeniedNodesRepo(FakeRepo):
        async def list_nodes(self, cluster):
            raise RuntimeError("Forbidden: nodes trimmed")

    out = await _build(DeniedNodesRepo([_warning("fresh", _ago(minutes=2))]))
    assert out.nodes_total is None
    assert out.nodes_ready is None
    assert out.total_pods == 0
    assert out.warning_events == 1


@pytest.mark.asyncio
async def test_s2_pod_failure_still_fails_the_snapshot():
    """Pod 是核心 —— 它读不到时整块仍然失败（既有行为，回归守卫）。"""

    class BrokenRepo(FakeRepo):
        async def list_pods(self, *a):
            raise RuntimeError("apiserver unreachable")

    with pytest.raises(RuntimeError):
        await _build(BrokenRepo([]))
