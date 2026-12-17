"""确定性检查器的模型 —— 发现、规则、严重度。

## 检查器不是服务健康判定

`*_verdict.py` 那些函数回答「这一个资源现在怎么样」，输出三档颜色给一行
用。检查器回答的是另一个问题：「这个集群里有哪些**写法上的毛病**」——
没写探针、镜像用 `latest`、单副本没 PDB、selector 选了但为空。它是一组
**规则**，每条规则是一个纯函数：`ClusterSnapshot -> 发现列表`。

## 为什么规则不调模型

规则要能解释、要能复现、要在没有 API key 的集群上也能跑。模型可以做解释
（「这条为什么重要」），但「这个 Pod 有没有探针」是个字段读数，不是判断。
把字段读数交给模型，得到的会是「可能有探针」这种句子。

## 规则函数不写自己的编号和严重度

`Finding` 只有「哪个资源、哪一句人话、几个键值」。编号和严重度由
`Rule` 持有、由 runner 盖章 —— 规则函数里再写一遍的话，两处会漂：改了
`Rule.severity` 而发现上还是老的，界面就会按老的排序。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Iterable


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"

    @property
    def rank(self) -> int:
        return {"error": 0, "warning": 1, "info": 2}[self.value]


@dataclass(frozen=True, slots=True)
class Finding:
    """一条发现：哪个资源，具体哪一处，人话一句。

    `message` 是**填好数字的具体句子**（"container api: no readinessProbe"），
    不是规则标题的复述 —— 读者在清单里要能直接看出「哪一个」而不必点进去。

    `detail` 是给界面用的键值对（可空）：容器名、实际镜像、副本数。
    """

    kind: str
    name: str
    namespace: str | None = None
    message: str = ""
    detail: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Rule:
    """一条规则：编号、严重度、分类，以及那个纯函数。

    `id` 是稳定字符串 —— 前端按它做 i18n，改动它等于改接口。
    """

    id: str
    severity: Severity
    category: str
    title: str
    fn: Callable[[object], Iterable[Finding]]


@dataclass(frozen=True, slots=True)
class FindingRecord:
    """跑完全部规则的结果，带规则本身的元数据。

    `title` 冗余在每条发现上：界面按严重度筛完之后要显示「这条规矩叫
    什么」，再回去查一次表是多余的。
    """

    rule_id: str
    severity: Severity
    category: str
    title: str
    kind: str
    name: str
    namespace: str | None
    message: str
    detail: dict[str, str] = field(default_factory=dict)
