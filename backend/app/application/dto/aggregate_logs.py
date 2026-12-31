"""聚合日志的 DTO。"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class AggregatedLineOut(BaseModel):
    """一条带归属的日志行。

    `pod` 是它与普通 `/pods/{ns}/{name}/logs` 那条路的区别 —— 没有它，
    多副本的行拼在一起就没有主人。
    """

    model_config = ConfigDict(from_attributes=True)
    timestamp: str
    content: str
    pod: str
    container: str
    severity: str = "unknown"


class AggregatedLogsOut(BaseModel):
    """`GET /logs/aggregate` 的响应。

    ## 四个 Pod 计数必须一起看

    - `pods_total`：selector 选中了几个 Pod；
    - `pods_read`：真读到了几个（哪怕它是 0 行日志 —— 那也是一个读到的
      空结果）；
    - `unreadable_pods`：读失败的那些。**读不到 ≠ 没有日志** —— 一个只
      读了 2 个副本的轴不可以说「整个工作负载只在这两个副本上说话」；
    - `skipped_pods`：超过上限被跳过的那些（没读，不是读不到）。

    `selector_readable` 是另一档：False = 没读到这个工作负载的 selector，
    于是根本无从得知它有哪些 Pod。那与「它选不中任何 Pod」是两个事实。

    `total` 是截断**前**的条数，`truncated` 说这次是不是被截了。
    """

    total: int
    truncated: bool = False
    #: 服务端遮蔽了几处疑似凭据。与 AI 证据那条路同一个数：聚合是一条新的
    #: 日志出口，遮蔽必须在这一层做（`log_redact.py` 是唯一实现）。
    redacted_count: int = 0
    selector_readable: bool = True
    pods_total: int = 0
    pods_read: int = 0
    unreadable_pods: list[str] = Field(default_factory=list)
    skipped_pods: list[str] = Field(default_factory=list)
    #: 这些 Pod **从未重启过** —— 读成功，答案是「没有上一轮」。
    #: 与 `unreadable_pods` 分开：混进去会让读者去查一个不存在的权限/网络问题。
    no_previous_instance_pods: list[str] = Field(default_factory=list)
    items: list[AggregatedLineOut] = Field(default_factory=list)
