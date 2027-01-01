"""AI 上下文里的「什么时候开始的」—— 时间线事实。

## 为什么需要它

`domain/services/timeline.py` 已经把三类事实对齐成一条带时间的轴：

- **事件**（`K8sEvent` 的 `last_seen`）—— 「BackOff」「Failed」；
- **发布**（ReplicaSet 的 `revision` + `created_at`）—— 部署了第几版；
- **容器启动**（`started_at`）—— 容器什么时候起来的。

`/timeline` 路由在用它，而 AI 这条路此前拿到的全是**当前快照**：Pod 的
`started_at`、工作负载的 `revision`。

于是「昨天还好好的，今天就不行了」—— 现场最高频的第一句话 —— 模型答不了：
它能说「现在怎么了」，说不出「什么时候开始的、之前发生过什么」。而那正是
需求里「时间段」维度的一半。

## 纪律

与本目录其它上下文模块同一条：**读到的写事实，读不到的写 `unreadable`**。
「没有任何事实」是事实（「这段时间什么都没发生」），不是读不到 —— 两者混成
一个，模型就会把「我们没看到」说成「没发生」。

独立成模块而不是塞进 `ai_context.py`：那个文件已经贴着 500 行的上限。
"""
from __future__ import annotations

from app.domain.services.timeline import Timeline, collect
from app.domain.value_objects.primitives import LabelSelector

#: 进 prompt 的时间线条数上限。
#:
#: 时间线可以很长（一个命名空间一天几百条事件），而 prompt 有 token 预算。
#: 取最近的一段 —— 与日志那条路「保尾」同一理由：故障排查看的是刚发生的事。
TIMELINE_FACT_LIMIT = 20


def _one_line(text: object) -> str:
    """把外部文本压成单行：防止换行伪造 `# Verdict:` 之类的提示头。"""
    return " ".join(str(text).split())


def render_timeline_section(timeline: Timeline) -> str:
    """把一条时间线渲染成给模型的那一段文本。

    返回值**总是**一个 `## Timeline` 段 —— 空时间线也返回（写 `- none`），
    因为「没有事实」与「没读」对模型是两件事，而省略整段会被读成后者。
    """
    lines = ["## Timeline", "# What changed, in time order (oldest first)."]

    unreadable = list(timeline.unreadable)
    if unreadable:
        lines.append(
            f"- unreadable sources: {', '.join(_one_line(s) for s in unreadable)}"
            " (those kinds are absent below, not empty)"
        )

    facts = timeline.facts
    total = timeline.total
    if not facts:
        lines.append("- none")
    else:
        # `build_timeline` 排的是**倒序**（最新在前，`reverse=True`），而 prompt
        # 要正序（「最早在前」—— 与日志那条路的 `most recent last` 同一理由：
        # 因果顺序读反了，模型会把连锁症状当成根因）。
        #
        # 所以先取最近的 N 条（`facts` 的头部），再反转成时间正序。
        recent = list(facts)[:TIMELINE_FACT_LIMIT]
        shown = sorted(recent, key=lambda f: f.at)
        if len(shown) < len(facts) or len(facts) < total:
            lines.append(
                f"- showing the most recent {len(shown)} of {total} facts"
            )
        for f in shown:
            bits = [f"{_one_line(f.at)}", f"[{_one_line(f.kind)}]"]
            if f.severity:
                bits.append(f"({_one_line(f.severity)})")
            if f.count is not None and f.count > 1:
                bits.append(f"x{f.count}")
            if f.revision is not None:
                bits.append(f"rev={f.revision}")
            if f.subject_name:
                bits.append(f"{_one_line(f.subject_kind)}/{_one_line(f.subject_name)}")
            bits.append(_one_line(f.title))
            if f.detail:
                bits.append(f"— {_one_line(f.detail)}")
            lines.append("- " + " ".join(bits))

    if timeline.undated:
        # 有时间戳解析不了的事实没进轴 —— 那是数据脏，不是「没发生」。
        lines.append(
            f"- {timeline.undated} facts had an unparseable timestamp and are "
            "not on the axis"
        )
    return "\n".join(lines)


async def build_timeline_lines(repo, pod, cluster: str) -> tuple[list[str], list[str]]:
    """读这个 Pod 所在命名空间的「什么变了」，渲染成 prompt 的一段。

    返回 `(行, 读不到的维度)`。读失败只降级这一段 —— 与事件那条路同一条
    纪律：顶层 Pod 读取才冒泡。
    """
    from app.application.services.ai_timeline import render_timeline_section
    from app.domain.services.timeline import collect

    try:
        workloads = await repo.list_workloads(cluster or None, pod.namespace, "ReplicaSet")
    except Exception:  # noqa: BLE001 —— 发布历史读不到只降级这一类
        workloads = None
    try:
        pods = await repo.list_pods(cluster or None, pod.namespace, LabelSelector(), None, None)
    except Exception:  # noqa: BLE001
        pods = None

    unreadable: list[str] = []
    if workloads is None:
        unreadable.append("workloads")
    if pods is None:
        unreadable.append("pods")

    # **不收事件** —— `## Events` 那一段已经给了这个 Pod 的事件原文（同一批
    # 字段：reason / message / 次数 / 时间）。再进一次时间线是同一份证据进两段：
    # prompt 预算白花，而遮蔽计数会翻倍（读者看到「遮蔽了 2 处」而实际只有 1 处
    # —— 一个关于发出去多少的假数字）。
    #
    # 时间线在这里的**独有**价值是另外两类：`rollout`（ReplicaSet 的 revision，
    # 「什么时候发布了第几版」）与 `container_start`（容器这一轮什么时候起来的）
    # —— 把它们和事件按时间排开，才回答得了「什么时候开始的」。
    timeline = collect(
        events=(),
        workloads=list(workloads or ()),
        pods=list(pods or ()),
        unreadable=tuple(unreadable),
    )
    # 来源读不到**只在这一段里说**（`unreadable sources: …`），不进
    # `# Could not read:` —— 那行是 Pod 自身维度的声明，掺进时间线的来源会让
    # 「这个 Pod 读不到什么」这句话变脏。
    return render_timeline_section(timeline).split("\n"), []


