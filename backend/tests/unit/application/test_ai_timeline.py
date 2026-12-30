"""AI 上下文里的「什么时候开始的」—— 时间线事实。

`domain/services/timeline.py` 已经把事件、ReplicaSet 发布、容器启动三类事实
对齐成一条带时间的轴（`/timeline` 路由在用）。而 AI 这条路此前拿到的全是
**当前快照**：Pod 的 `started_at`、工作负载的 `revision`。

于是「昨天还好好的，今天就不行了」——FDE 现场最高频的第一句话——模型答不了：
它能说「现在怎么了」，说不出「什么时候开始的、之前发生过什么」。而那正是
需求里「时间段」维度的一半。
"""
from __future__ import annotations

from app.application.services.ai_timeline import (
    TIMELINE_FACT_LIMIT,
    render_timeline_section,
)
from app.domain.entities.resources import K8sEvent, Pod
from app.domain.services.timeline import Timeline, TimelineFact


def _fact(kind="event", at="2026-01-01T10:00:00Z", title="BackOff", **kw):
    return TimelineFact(kind=kind, at=at, title=title, **kw)


def test_facts_are_rendered_in_time_order():
    tl = Timeline(facts=(
        _fact(at="2026-01-01T12:00:00Z", title="SECOND"),
        _fact(at="2026-01-01T10:00:00Z", title="FIRST"),
    ), total=2)
    text = render_timeline_section(tl)
    assert text.index("FIRST") < text.index("SECOND"), "必须按时间正序"


def test_each_fact_carries_its_timestamp():
    tl = Timeline(facts=(_fact(at="2026-01-01T10:00:00Z"),), total=1)
    text = render_timeline_section(tl)
    assert "2026-01-01T10:00:00Z" in text


def test_the_kinds_are_reported():
    """渲染器对三类一视同仁 —— 调用方决定收哪些（见 `build_timeline_lines`：
    事件不进时间线，因为 `## Events` 已经给了同一批）。"""
    tl = Timeline(facts=(
        _fact(kind="rollout", title="revision 7", revision=7),
        _fact(kind="container_start", title="app started"),
    ), total=2)
    text = render_timeline_section(tl)
    assert "rollout" in text and "container_start" in text
    assert "rev=7" in text


def test_an_empty_timeline_says_none_not_unreadable():
    """没有任何事实是**事实**（「这段时间什么都没发生」），不是读不到。"""
    text = render_timeline_section(Timeline())
    assert "none" in text.lower()
    assert "unreadable" not in text.lower()


def test_an_unreadable_source_is_named():
    """读不到的来源要点名 —— 省略它，模型会以为那段时间没有事件。"""
    tl = Timeline(facts=(_fact(),), total=1, unreadable=("events",))
    text = render_timeline_section(tl)
    assert "events" in text and "unreadable" in text.lower()


def test_truncation_is_disclosed_with_both_numbers():
    """截断了要说清「发了 N 条 / 共 M 条」—— 否则模型把子集当整体。"""
    tl = Timeline(facts=tuple(_fact(title=f"f{i}") for i in range(3)), total=99)
    text = render_timeline_section(tl)
    assert "3" in text and "99" in text


def test_the_limit_is_bounded():
    """进 prompt 的条数要有界 —— 时间线可以很长，而 prompt 有字符预算。"""
    assert 0 < TIMELINE_FACT_LIMIT <= 50


def test_undated_facts_are_disclosed():
    """有时间戳解析不了的事实没进轴 —— 那是数据脏，不是「没发生」。"""
    tl = Timeline(facts=(_fact(),), total=1, undated=4)
    text = render_timeline_section(tl)
    assert "4" in text
