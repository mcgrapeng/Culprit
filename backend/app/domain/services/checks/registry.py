"""检查器的注册表与执行器。

## 规则集在一处

`ALL_RULES` 是从三个模块汇总来的单一列表 —— 加一条规则只需要写一个纯
函数、在这里登记一行。规则之间的执行顺序无关：它们互不调用，只看同一份
快照。

## 一条规则炸了怎么办

**别让一条规则的错误吃掉整份报告。** 但也不能悄悄吞掉 —— 规则是纯函数、
只读快照，它炸了就是代码 bug。所以这里让异常往上走：一个会抛异常的规则
出现在请求里比它被藏起来好（并且单测会立刻发现）。这条是被仔细想过才
决定不 catch 的。
"""
from __future__ import annotations

from app.domain.entities.checks import ClusterSnapshot
from app.domain.services.checks import rules_cluster, rules_network, rules_workload
from app.domain.services.checks.model import FindingRecord, Rule

ALL_RULES: tuple[Rule, ...] = (
    *rules_workload.RULES,
    *rules_network.RULES,
    *rules_cluster.RULES,
)

_BY_ID: dict[str, Rule] = {r.id: r for r in ALL_RULES}


def rule_by_id(rule_id: str) -> Rule | None:
    return _BY_ID.get(rule_id)


def run(snap: ClusterSnapshot, rules: tuple[Rule, ...] = ALL_RULES) -> list[FindingRecord]:
    """跑一遍全部规则，把它们盖成一个列表。

    排序：严重度（error → warning → info），然后 namespace / name ——
    读者最想先看到最严重的，而同一资源的多条发现要挨在一起。
    """
    out: list[FindingRecord] = []
    for rule in rules:
        for f in rule.fn(snap):
            out.append(
                FindingRecord(
                    rule_id=rule.id,
                    severity=rule.severity,
                    category=rule.category,
                    title=rule.title,
                    kind=f.kind,
                    name=f.name,
                    namespace=f.namespace,
                    message=f.message,
                    detail=dict(f.detail),
                )
            )
    out.sort(
        key=lambda r: (
            r.severity.rank,
            r.namespace or "",
            r.name,
            r.rule_id,
            r.message,
        )
    )
    return out
