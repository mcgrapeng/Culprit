"""日志时间窗 `since` 的解析 —— 「5m / 1h / 7d」或 ISO 时间戳 → 秒数。

## 为什么这个解析器住在 domain

它最早是 k8s adapter 里的一个私有函数。但聚合日志用例必须**在并发读 Pod
之前**就判定 since 是否合法：`gather_pods` 的 `_one` 把任何异常都记成
「这个 Pod 读不到」。于是若只让坏 since 一路传到 adapter，端点会回
**200、0 行、全部 Pod 进 `unreadable_pods`** —— 「你输入错了」被渲染成
「我们读不到日志」，这就把一条输入错误说成了集群事实。

用例层（application）不能去 import adapter 来校验，所以解析器上移到
domain：一份实现，adapter 与用例共用。两份实现必然漂移 —— 边界值（比如
下面那条 0 的规则）只会改在其中一份上。

## 一条比旧实现更严的规则：`0s` 必须报错

短格式的计数为 0（`0s` / `0m` / `0h` / `0d`）一律抛 `ValueError`。
kubelet 拒绝 `sinceSeconds=0`（请求直接 400），而让 0 通过就等于「没有时间
窗」—— 读者以为自己在看「最近 0 秒」，实际拿到的是全部日志。

## 还有一条上界：超出 int64 的秒数在这里拦下

短格式可以拼出任意大的数（`99999999999999999999d`），而 `sinceSeconds`
是 int32/int64 —— apiserver 对一个超界的值回 400。它一旦到了那一步，
聚合路就会把它记成「这个 Pod 读不到」，又回到「输入错误被说成集群事实」。
所以在 domain 层就拒：合法的请求在入口就是 400，不用等集群说话。

其余行为与旧实现一致：短格式 `^(\\d+)([smhd])$`（容忍首尾空白）；否则按
ISO 8601 解析（`Z` 与偏移由 datetime 处理）；无时区的按 UTC；算出的秒数
至少为 1。
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

_SHORT_FORM = re.compile(r"^(\d+)([smhd])$")
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}

#: `sinceSeconds` 的实际上界（int64）。比它大的窗口不是「一个更长的窗口」，
#: 是一个 apiserver 必然拒绝的数 —— 在这里说清，别让它变成某个 Pod「读不到」。
_MAX_SECONDS = 2**63 - 1


def since_to_seconds(since: str) -> int:
    """把 `since`（短格式或 ISO 8601）换成「多少秒之前」。

    无法解析时抛 `ValueError` —— 默默当成 since 0 会给出错误的时间窗。
    短格式计数为 0 也抛（见模块文档：kubelet 拒绝 sinceSeconds=0，放过去
    等于「没有时间窗」）。
    """
    m = _SHORT_FORM.match(since.strip())
    if m:
        n = int(m.group(1))
        unit = m.group(2)
        if n == 0:
            raise ValueError(f"since 的时间窗不能是 0: {since!r}")
        seconds = n * _UNIT_SECONDS[unit]
        if seconds > _MAX_SECONDS:
            raise ValueError(f"since 的时间窗超出了 sinceSeconds 能表达的范围: {since!r}")
        return seconds
    try:
        # stdlib since 3.11 handles the "Z" suffix and offsets natively.
        dt = datetime.fromisoformat(since.strip().replace("Z", "+00:00"))
    except ValueError as e:
        raise ValueError(f"unparseable since: {since!r}") from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(1, int((datetime.now(timezone.utc) - dt).total_seconds()))
