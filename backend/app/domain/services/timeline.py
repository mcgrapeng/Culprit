"""什么变了 —— 把带时间戳的事实对齐到一条轴。

## 为什么这一页存在

FDE 在客户现场最常听到的一句话是「昨天还好好的，今天就不行了」。要回答
它，缺的不是「现在的状态」，而是**按时间排开的一串事实**：什么时候发了
新版本、什么时候 Pod 被重建过、什么时候开始报错。

## 只用真的带时间戳的东西

这条轴上的每一条都来自 Kubernetes 里**确实写着时间**的字段：

| 来源 | 时间字段 | 说明什么 |
|---|---|---|
| Event | `first_seen` / `last_seen` | 发生过什么（且发生了几次） |
| ReplicaSet | `created_at` + `deployment.kubernetes.io/revision` | Deployment 发过第几版、什么时候 |
| Container | `started_at` | 这个容器这一轮什么时候起来的 |

**没有「副本数变化」这一类。** Kubernetes 不记录历史副本数 —— 只有当前值。
一个能回答「昨天几个副本」的功能需要 Prometheus 或审计日志，而这里都没有。
编一条「副本从 3 变成 1」就是关于集群的假话。

同理没有 「镜像变化」的独立事件：镜像换了会带来一个新的 ReplicaSet（新版
本的 Pod 模板），那已经由 revision 那条表达了。

## 「读不到」与「没有变更」

`None` 与空 tuple 在这里必须分得开：

- 一个 Deployment 从来没滚动过（第一个 ReplicaSet 还是 rev 1 且仍是在用
  的那一版）→ 轴上确实只有它一条，没有「变更」。
- 一个 ReplicaSet 的 `revision` 注解没有（有人手工建的 RS）→ 它不是一次
  发布，不能当成 rev 0 放进轴里。
- 事件读不到（403）→ 那一类**整段缺失**，由 `unreadable` 说出来，而不是
  让人以为「集群里没有事件」。

## 截断要说出来

轴是有上限的（默认 200 条）。`total` 是截断前的条数，`truncated` 说这次是
不是截了。把 500 条悄悄砍成 200 条，读者会以为 200 条就是全部。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

#: 一条事实的类型 —— 与实体上那个字段是同一个词表。
KIND_EVENT = "event"
KIND_ROLLOUT = "rollout"
KIND_CONTAINER_START = "container_start"

#: 这个集群里我们读不到某类事实时用的档位（供 `unreadable` 用）。
SOURCE_EVENTS = "events"
SOURCE_WORKLOADS = "workloads"
SOURCE_PODS = "pods"


@dataclass(frozen=True, slots=True)
class TimelineFact:
    """一条带时间的事实。

    `at` 是 ISO-8601 UTC 字符串 —— 排序键也是它。`at` 为 `None` 的事实
    不进轴（没有时间的「什么时候」没有意义），由调用方记进 `undated`。
    """

    kind: str
    at: str
    title: str
    # 这条事实是关于谁的（kind / name / namespace）。空 = 与具体对象无关。
    subject_kind: str = ""
    subject_name: str = ""
    namespace: str = ""
    # 事件专属：Warning 还是 Normal。其它类型是 None。
    severity: str | None = None
    # 事件专属：同一事件重复的次数。别的类型是 None。
    count: int | None = None
    # 顺序编号（ReplicaSet 的 revision）。其它类型是 None。
    revision: int | None = None
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Timeline:
    """对齐好的一条轴。"""

    facts: tuple[TimelineFact, ...] = ()
    #: 截断**前**的总条数。`len(facts) < total` 就是被截了。
    total: int = 0
    #: 读不到的来源（`SOURCE_EVENTS` / `SOURCE_WORKLOADS`）。空 = 都读到了。
    unreadable: tuple[str, ...] = ()
    #: 有时间戳解析不了、因此没进轴的事实条数。0 是正常，非 0 说明数据脏。
    undated: int = 0

    @property
    def truncated(self) -> bool:
        return len(self.facts) < self.total


def parse_moment(raw: str | None) -> datetime | None:
    """把 Kubernetes 给的时间戳解析成带 tz 的 datetime。

    三种写法都见过：`2026-12-18T02:29:16Z`、带偏移的
    `2026-12-18T02:29:16+00:00`、以及没有 tz 的（某些评测环境）。
    统一成 UTC；解析不了返回 `None` —— 调用方把它算进 `undated`，
    **不要**当成「1970 年」扔进轴里排到最前面。
    """
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _sort_key(fact: TimelineFact) -> tuple[datetime, str]:
    """轴按时间倒序（最近的在最上面）。

    同一时刻用 kind + title 兜底：没有稳定次序的排序会让同一份数据两次
    请求给出不同的顺序，而读者会以为中间发生了什么。
    """
    moment = parse_moment(fact.at)
    # 进轴的都保证过 parse_moment 不是 None；这里的 fallback 只为类型干净。
    epoch = moment or datetime.min.replace(tzinfo=timezone.utc)
    return (epoch, f"{fact.kind}|{fact.title}")


def build_timeline(
    facts: list[TimelineFact],
    *,
    limit: int = 200,
    unreadable: tuple[str, ...] = (),
) -> Timeline:
    """把事实排成一条轴，截断到 `limit`。

    `total` 记的是**截断前**的条数 —— 两个数字一起给出去，读者才能知道
    这次是不是被截了。`limit <= 0` 表示不截（调用方保证不这么传，但这里
    不想在 `limit=0` 时把所有事实都丢掉）。
    """
    dated = [f for f in facts if parse_moment(f.at) is not None]
    undated = len(facts) - len(dated)
    ordered = sorted(dated, key=_sort_key, reverse=True)
    total = len(ordered)
    if limit and limit > 0:
        ordered = ordered[:limit]
    return Timeline(
        facts=tuple(ordered),
        total=total,
        unreadable=tuple(unreadable),
        undated=undated,
    )


# ── 实体 → 事实 ─────────────────────────────────────────────────────────
#
# 这三个函数只读实体、不碰 Kubernetes SDK（`domain/` 里不能 import 它）。
# 每个函数都对「没时间戳」保持静默 —— 那些事实留给 `build_timeline` 数进
# `undated`，而不是在这里编一个时间。


def facts_from_events(events) -> list[TimelineFact]:
    """Event → 事实。

    一个 Event 有**两个**时间：`first_seen` 与 `last_seen`。取 `last_seen`
    —— 那才是「上一次发生」；一个从九月开始重试了 48930 次的事件，如果
    取 `first_seen` 它就会永远排在轴的最底下，而它刚刚还在发生。

    `last_seen` 缺了就退回 `first_seen`（新版 events 只报 last）。两个都
    没有 → 这条事件没有时间，不进轴（由 `count_undated` 数出来）。
    """
    out: list[TimelineFact] = []
    for e in events:
        at = e.last_seen or e.first_seen
        if not at:
            continue
        subject = e.involved_name or e.name
        out.append(TimelineFact(
            kind=KIND_EVENT,
            at=at,
            title=e.reason or e.name,
            subject_kind=e.involved_kind,
            subject_name=subject,
            namespace=e.namespace,
            severity=e.type,
            count=e.count or None,
            detail=e.message,
        ))
    return out


def facts_from_workloads(workloads) -> list[TimelineFact]:
    """工作负载 → 事实。

    只有 **ReplicaSet 且带 revision 注解** 的那些才是一条「发布」：那是
    Deployment 每次滚动都会留下的新旧两版 RS。没有注解的 RS（手工建的、
    或这个集群没写）不是一次发布，进轴就会伪造一个 Kubernetes 里不存在
    的「第 0 版」。

    时间用 RS 的 `created_at` —— Deployment 没有「上一次滚动的时间」这个
    字段，而每一次滚动都新建了一个 RS，所以 RS 的创建时间就是那一次发布
    的时间。
    """
    out: list[TimelineFact] = []
    for w in workloads:
        if w.kind != "ReplicaSet" or w.revision is None or not w.created_at:
            continue
        # 归到它的 Deployment 上（有属主就用属主名）。
        owner = w.owner_name or w.name
        images = ", ".join(w.images[:2])
        out.append(TimelineFact(
            kind=KIND_ROLLOUT,
            at=w.created_at,
            title=f"{owner} rev {w.revision}",
            subject_kind=w.owner_kind or "ReplicaSet",
            subject_name=owner,
            namespace=w.namespace,
            revision=w.revision,
            detail=images,
        ))
    return out


def facts_from_pods(pods) -> list[TimelineFact]:
    """Pod → 事实。只取容器的 `started_at`（这一轮什么时候起来的）。

    重启次数不是一条带时间的事实（它是个计数），所以不单独造一条 ——
    「什么时候重启的」在开始时间上，而它对应的警告事件会在 events 那一类
    里出现。
    """
    out: list[TimelineFact] = []
    for p in pods:
        for c in p.containers:
            if not c.started_at:
                continue
            out.append(TimelineFact(
                kind=KIND_CONTAINER_START,
                at=c.started_at,
                title=f"{p.name}/{c.name} started",
                subject_kind="Pod",
                subject_name=p.name,
                namespace=p.namespace,
                detail=f"restarts: {c.restart_count}",
            ))
    return out


def count_undated(events, pods) -> int:
    """有实体、但没时间戳 —— 因此进不了轴的条数。

    它不是 0 的时候读者应该知道：一份缺了 3 条时间的轴与一份完整的轴
    看上去一样，而「同一时间发生的那件事就是元凶」的推论在那 3 条上
    不成立。
    """
    n = 0
    for e in events:
        if not (e.last_seen or e.first_seen):
            n += 1
    for p in pods:
        for c in p.containers:
            if not c.started_at:
                # 每个没时间的容器算一条 —— 与 facts_from_pods 的粒度一致。
                n += 1
    return n


def collect(
    *, events, workloads, pods, limit: int = 200,
    unreadable: tuple[str, ...] = (),
) -> Timeline:
    """把三个来源接成一条轴。

    这是唯一一个调用方需要的入口：它同时处理「哪些来源读不到」与「多少
    条没时间」，调用方不需要自己拼。
    """
    facts = (
        facts_from_events(events)
        + facts_from_workloads(workloads)
        + facts_from_pods(pods)
    )
    t = build_timeline(facts, limit=limit, unreadable=unreadable)
    return Timeline(
        facts=t.facts,
        total=t.total,
        unreadable=t.unreadable,
    # build_timeline 数的是「传进来的 at 解析不了」；`count_undated` 数的是
    # 「根本没有时间戳字段」—— 两者都要报，不重合（前者进了轴、后者没进）。
    undated=count_undated(events, pods) + t.undated,
    )
