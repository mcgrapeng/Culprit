"""Service 判定 —— 后端这一侧是**唯一**的实现。

这些测试盯住三件事：

1. **每一条断点都能说清**：没有就绪地址、没声明端口、读不到 Endpoints、
   只有一个就绪地址。
2. **「读不到」与「没有」分得开** —— 这是这一层唯一需要小心的事。
   `endpoint_count = 0` 是事实（读了，确实没有）；`= None` 是「没读到」。
   混成一个，就会说出「这个 Service 后面没有 Pod」这种关于集群的假事实。
3. **无 selector 的 Service 不被误判**：ExternalName / 手写 Endpoints 本来
   就不是靠 selector 工作的，判成 `no_endpoints` 会让读者去修一个不需要修
   的 Service。
"""
from __future__ import annotations

from app.domain.entities.resources import Service, ServicePort
from app.domain.services.service_verdict import (
    ServiceIssueKind,
    ServiceTone,
    has_selector,
    service_verdict,
)


def _svc(**overrides) -> Service:
    base = dict(
        name="web",
        namespace="default",
        type="ClusterIP",
        cluster_ip="10.96.0.10",
        external_ips=(),
        ports=(ServicePort(
            name="http", port=80, target_port="8080", protocol="TCP", node_port=None,
        ),),
        selector={"app": "web"},
        age_seconds=600,
        labels={},
        endpoint_count=3,
        not_ready_endpoint_count=0,
    )
    base.update(overrides)
    return Service(**base)


# ── 正常 ───────────────────────────────────────────────────────────────


def test_a_service_with_endpoints_is_healthy():
    v = service_verdict(_svc())
    assert v.tone is ServiceTone.SUCCESS
    assert v.issue is None
    assert v.unknown_dimensions == ()
    assert v.endpoint_count == 3


# ── 不通 ───────────────────────────────────────────────────────────────


def test_a_selector_service_with_no_ready_addresses_is_an_error():
    """「服务为什么不通」最常见的那一条答案：selector 选了，但一个就绪地址
    都没有（selector 与 labels 对不上，或 Pod 都没就绪）。"""
    v = service_verdict(_svc(endpoint_count=0, not_ready_endpoint_count=2))
    assert v.tone is ServiceTone.ERROR
    assert v.issue is ServiceIssueKind.NO_ENDPOINTS


def test_no_ports_is_an_error():
    """没有声明端口是配置残缺 —— 这个 Service 连不上。

    注意 `ports=()` 是**读到了**的事实，不是 unknown。
    """
    v = service_verdict(_svc(ports=()))
    assert v.tone is ServiceTone.ERROR
    assert v.issue is ServiceIssueKind.NO_PORTS
    assert "ports" not in v.unknown_dimensions


# ── 「读不到」与「没有」 ────────────────────────────────────────────────


def test_an_unreadable_endpoints_count_is_not_zero():
    """`endpoint_count = None` 是「没读到」，不是「后面没有 Pod」。

    它必须是 WARNING + 一个专门的 issue（而不是 ERROR + no_endpoints）——
    后者会让读者去改一个本来就对的 selector。
    """
    v = service_verdict(_svc(endpoint_count=None))
    assert v.tone is ServiceTone.WARNING
    assert v.issue is ServiceIssueKind.ENDPOINTS_UNREADABLE
    assert "endpoints" in v.unknown_dimensions
    # 它绝不能被当成 0。
    assert v.issue is not ServiceIssueKind.NO_ENDPOINTS


def test_unreadable_endpoints_is_reported_when_the_service_is_otherwise_fine():
    """即使别的都没问题，「没读到」也**必须**报出来 —— 不是「健康」。"""
    v = service_verdict(_svc(endpoint_count=None))
    assert v.tone is not ServiceTone.SUCCESS
    assert "endpoints" in v.unknown_dimensions


def test_single_ready_endpoint_is_an_advisory_not_a_warning():
    """只有一个就绪地址：能用，但没有冗余 —— 记成 advisory，不染 warning。"""
    v = service_verdict(_svc(endpoint_count=1))
    assert v.tone is ServiceTone.SUCCESS
    assert v.issue is ServiceIssueKind.SINGLE_ENDPOINT


# ── 无 selector 的 Service 不被误判 ─────────────────────────────────────


def test_an_external_name_service_is_not_judged_for_endpoints():
    """ExternalName 不是靠 selector 工作的 —— 它只是把名字解析到另一个名字。

    它没有 selector，也没有就绪地址这个概念。判成 `no_endpoints` 或
    `endpoints_unreadable` 都是关于它的假事实。
    """
    svc = _svc(type="ExternalName", selector={}, endpoint_count=None, ports=())
    assert not has_selector(svc)
    v = service_verdict(svc)
    assert v.tone is ServiceTone.SUCCESS
    assert v.issue is None
    # 「没读到」不该被记成它的一个未知维度 —— 它就没有那个维度。
    assert "endpoints" not in v.unknown_dimensions


def test_a_service_without_a_selector_is_not_judged_for_endpoints():
    """手写 Endpoints 的 Service（selector 为空）：地址不由 selector 维护，
    我们不判「该有多少」。"""
    svc = _svc(selector={}, endpoint_count=None)
    assert not has_selector(svc)
    v = service_verdict(svc)
    assert v.tone is ServiceTone.SUCCESS
    assert v.issue is None


def test_has_selector_is_false_for_an_empty_selector():
    assert not has_selector(_svc(selector={}))
    assert has_selector(_svc(selector={"app": "web"}))


# ── 严重度顺序 ──────────────────────────────────────────────────────────


def test_missing_ports_outranks_unreadable_endpoints():
    """没声明端口更硬 —— 它不依赖那个读不到的数。

    一个既没端口又读不到 Endpoints 的 Service 报 `no_ports`（确定的事），
    而不是 `endpoints_unreadable`（不确定的事）。
    """
    v = service_verdict(_svc(ports=(), endpoint_count=None))
    assert v.issue is ServiceIssueKind.NO_PORTS
    # 但「读不到」这个维度仍然记着。
    assert "endpoints" in v.unknown_dimensions


def test_no_endpoints_outranks_single_endpoint():
    """0 个和 1 个不会同时成立（0 是 ERROR），但确认一下这个边界。"""
    assert service_verdict(_svc(endpoint_count=0)).issue is ServiceIssueKind.NO_ENDPOINTS
    assert service_verdict(_svc(endpoint_count=1)).issue is ServiceIssueKind.SINGLE_ENDPOINT


def test_a_selectorless_service_with_zero_addresses_is_not_no_endpoints():
    """手写 Endpoints 的 Service，当前地址为 0 —— 不报 `no_endpoints`。

    这条盯的是一个容易漏的组合：**无 selector** 且 `endpoint_count == 0`。
    「没有 selector」意味着地址不由控制器维护（由人或别的系统写 Endpoints
    对象），所以「0 个地址」不是「selector 匹配不上」那个问题。

    若把判定写成 `if count == 0: no_endpoints`（忘了 `selector` 这个前提），
    这条会红 —— 而那时的表现是一个手写 Endpoints 的 Service 被标成「坏了」，
    读者会去改一个它根本没有的 selector。
    """
    svc = _svc(selector={}, endpoint_count=0)
    assert not has_selector(svc)
    v = service_verdict(svc)
    assert v.tone is ServiceTone.SUCCESS
    assert v.issue is None
