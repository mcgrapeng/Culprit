"""这个 Service 现在怎么样 —— 唯一的那个函数。

## 为什么 Service 值得一个判定

FDE 在客户现场被问的第一句话通常是「我们的服务怎么不通了」。回答它要
看的不是 Service 自己的字段，是**它和 Pod 之间那一段**：

    Service 的 selector  ──选中了谁──►  Pod 的 labels
    Pod 的 labels       ──就绪了吗──►  Endpoints 里的地址

链上任何一环断了都不通，而每一个断点给出的**答案不同**：

| 判定 | 意味着 | 该做什么 |
|---|---|---|
| `no_selector` | 这个 Service 不是选 Pod 的（ExternalName / 手写 Endpoints） | 不是缺陷，不用查 |
| `no_endpoints` | selector 选了，但没有任何**就绪**的地址被它匹配上 | 查 selector 与 labels / 查 Pod 为什么不就绪 |
| `endpoints_unreadable` | **没读到** Endpoints | 查权限或 apiserver，别下结论 |
| `no_ports` | 没有声明端口 | 这个 Service 连不上，是配置残缺 |
| `single_endpoint` | 只有一个就绪地址 | 能用，但没有冗余 —— 那个 Pod 一挂就断 |

## 「读不到」与「没有」

这一层唯一需要小心的事，与 `pod_verdict.py` / `node_verdict.py` 同一条：

- `endpoint_count = 0` —— 读了，确实没有就绪的地址。**事实。**
- `endpoint_count = None` —— 没读到。**不是事实。**

混成一个（`0` 当默认值），就会说出「这个 Service 后面没有 Pod」这种关于
集群的假话 —— 而真相是「我们没有权限读 Endpoints」。那比报错更坏，因为它
会让读者去改一个本来就对的 selector。

`endpoints_error` 是那条读失败时的原因（若有）—— 有它才能说清「为什么没
读到」，而不是把「读不到」当成一个中性的未知。
"""
from __future__ import annotations

from enum import Enum

from app.domain.entities.resources import Service


class ServiceTone(str, Enum):
    """与 `NodeTone` 一样有 healthy 这一档。

    Service 与 Node 是同一类：页面上的严重度格子需要一个绿色，而「没话可说」
    在它们这里就是「健康」。与 Pod 不同 —— Pod 的「没话可说」是 None
    （`VerdictTone` 只有两档），因为 Pod 列表里绝大多数行确实没事可报。
    """

    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"


class ServiceIssueKind(str, Enum):
    """断在哪一环。声明顺序就是严重度顺序（NONE 在最后 = 没事）。"""

    NO_ENDPOINTS = "no_endpoints"
    NO_PORTS = "no_ports"
    ENDPOINTS_UNREADABLE = "endpoints_unreadable"
    SINGLE_ENDPOINT = "single_endpoint"


class ServiceVerdict:
    """一个 Service 的判定。

    `issue is None` = 没话可说（健康）。`unknown_dimensions` 列出**读不到
    的维度** —— 它们不是健康的，只是没读到。
    """

    __slots__ = ("tone", "issue", "unknown_dimensions", "endpoint_count")

    def __init__(
        self,
        tone: ServiceTone,
        issue: ServiceIssueKind | None = None,
        unknown_dimensions: tuple[str, ...] = (),
        endpoint_count: int | None = None,
    ) -> None:
        self.tone = tone
        self.issue = issue
        self.unknown_dimensions = unknown_dimensions
        self.endpoint_count = endpoint_count


def has_selector(service: Service) -> bool:
    """这个 Service 是不是靠 selector 选 Pod。

    `ExternalName` 类型与手写 `Endpoints` 的 Service 都没有 selector ——
    它们「没有就绪地址」不是缺陷，是本来就不是那么工作的。判成
    `no_endpoints` 会让读者去「修」一个不需要修的 Service。
    """
    if service.type == "ExternalName":
        return False
    return bool(service.selector)


def service_verdict(service: Service) -> ServiceVerdict:
    """判定这个 Service。

    顺序按严重度：不通 > 缺端口 > 不知道 > 只有单点。

    读不到的维度**全部**列进 `unknown_dimensions`，即使这一轮判成了成功 ——
    「没读到」不是「健康」。
    """
    unknown: list[str] = []
    count = service.endpoint_count
    selector = has_selector(service)

    def _verdict(tone: ServiceTone, issue: ServiceIssueKind | None = None) -> ServiceVerdict:
        return ServiceVerdict(
            tone=tone,
            issue=issue,
            unknown_dimensions=tuple(unknown),
            endpoint_count=count,
        )

    # ── 没读到 Endpoints ────────────────────────────────────────────
    # 先记下来（它决定了后面那个「0」能不能信），但**不**在这里返回 ——
    # 「缺端口」更硬（不依赖那个读不到的数），所以它排前面。
    endpoints_unreadable = count is None
    if endpoints_unreadable and selector:
        # 只有「靠 selector 选 Pod」的 Service 才有「就绪地址」这个维度。
        # ExternalName / 手写 Endpoints 没有这个概念 —— 记成 unknown 会是
        # 一条关于它的假事实（「我们没读到」），而真相是「不该读」。
        unknown.append("endpoints")

    # ── 没有声明端口 ────────────────────────────────────────────────
    # `spec.ports` 为空是**读到了**的事实（不是 unknown）。而 ExternalName
    # 类型本来就不需要端口 —— 它只是把一个名字解析到另一个名字（DNS 层），
    # 不经过 kube-proxy。对它报 `no_ports` 会让读者去修一个不需要修的 Service。
    if not service.ports and service.type != "ExternalName":
        return _verdict(ServiceTone.ERROR, ServiceIssueKind.NO_PORTS)

    # ── selector 选了但没有就绪地址 ────────────────────────────────
    # 这是回答「服务为什么不通」的那一条：selector 与 labels 对不上，或者
    # 对上了但 Pod 都没有就绪（readiness 没过、CrashLoop）。
    if selector and count == 0:
        return _verdict(ServiceTone.ERROR, ServiceIssueKind.NO_ENDPOINTS)

    # ── 读不到就绪地址 ──────────────────────────────────────────────
    if endpoints_unreadable and selector:
        return _verdict(ServiceTone.WARNING, ServiceIssueKind.ENDPOINTS_UNREADABLE)

    # ── 只有一个就绪地址：没有冗余 ──────────────────────────────────
    # 它「能用」，所以不是 warning：真实集群里单副本 Service 占多数，把
    # 它们全染成 warning 会让琥珀失去信号意义。issue 仍保留，界面用中性
    # 提示说明「无冗余」；分面归到 ok。
    if count == 1:
        return _verdict(ServiceTone.SUCCESS, ServiceIssueKind.SINGLE_ENDPOINT)

    # ── 其余：没事可说 ──────────────────────────────────────────────
    #
    # 无 selector 的 Service（ExternalName / 手写 Endpoints）也落到这里：
    # 它的地址不由 selector 维护，我们不判「该有多少」—— 那不是能从数据里
    # 读出来的事实。
    return _verdict(ServiceTone.SUCCESS)
