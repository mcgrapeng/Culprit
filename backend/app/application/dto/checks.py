"""检查器发现的 DTO。"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class FindingOut(BaseModel):
    """一条发现。

    `message` 是**填好数字的具体句子** —— 不是规则标题的复述。
    """

    model_config = ConfigDict(from_attributes=True)
    rule_id: str
    severity: str  # error | warning | info
    category: str
    title: str
    kind: str
    name: str
    namespace: Optional[str] = None
    message: str = ""
    detail: dict[str, str] = Field(default_factory=dict)


class RuleOut(BaseModel):
    """一条规则的元数据（清单页顶部的「这个检查器会查哪些规矩」）。"""

    id: str
    severity: str
    category: str
    title: str


class ChecksOut(BaseModel):
    """`GET /checks` 的响应。

    `rules_total` 与 `rules` 是**全部规则**（不只是有发现的那些）—— 一个
    永远不报的规则和「没有这个规则」在界面上要看得出差别。

    `scope_total` 是这次快照里被检查的资源总数；`total` 是发现条数。
    两个数字都给了，读者才能判断「0 条发现」是「查了 500 个对象没问题」
    还是「一个对象都没查到」。
    """

    total: int
    facets: dict[str, int] = Field(default_factory=dict)
    scope_total: int
    rules_total: int
    rules: list[RuleOut] = Field(default_factory=list)
    #: 这次快照读不到的规则族 —— 那些规则**没跑过**，不是「跑过没报」。
    #:
    #: 没有它，PDB / NetworkPolicy / discovery 读不到时界面照样说「38 条规则
    #: 全部通过」—— 而其中三四条根本没有被评估。
    skipped_rules: list[str] = Field(default_factory=list)
    items: list[FindingOut] = Field(default_factory=list)
