"""地址闸：三处「用户说去哪，服务端就去哪」都要过同一道门。

**这个文件守的是一条产品承诺。** Culprit 替用户去连三个地方：

| 入口 | 地址 | 请求里带什么 |
|---|---|---|
| credentials 插件（表单） | API Server 地址 | 用户的集群凭证 |
| credentials 插件（粘贴 kubeconfig） | kubeconfig 里的 `server:` | 用户的集群凭证 |
| AI provider | `api_base` | 模型的 API key + 集群日志原文 |

三处都是「用户说去哪，服务端就去哪」。没有闸的时候，一个**未认证**的登录
表单就能让服务端去连云 metadata —— 实例凭证就在那儿；而 AI 那条路会把 API
key 和集群日志原文一起送过去。

**分档是产品决定的，不是安全教条。** link-local 与云 metadata 任何策略下都
挡（那些地址上没有模型服务，它们的全部意义就是拿凭证）；私网段默认放行给
AI 的 api_base（模型服务本来就在内网，这是自托管产品的常态），但对
credentials 那两处默认要显式开闸（登录页是未认证的）。

最后一节是「守卫本身能红」：把规则改成坏的样子，确认它真的会拦。
"""
from __future__ import annotations

import socket

import pytest

from app.domain.value_objects.target_address import (
    TargetPolicy,
    UnsafeTargetError,
    check_literal,
    parse_ip,
)
from app.infrastructure.net.target_guard import check_target, is_blocked_address

#: The credential plugin's address: an unauthenticated login form supplies it.
STRICT = TargetPolicy(allow_private=False, label="API Server 地址")
#: The AI provider's address: set by someone who already holds `ai.manage`,
#: and normally pointing at a model server on the operator's own network.
LOOSE = TargetPolicy(allow_private=True, label="api_base")


# ── metadata 与 link-local：无条件挡 ──────────────────────────────────────
@pytest.mark.parametrize("url", [
    "https://169.254.169.254/latest/meta-data/",
    "http://169.254.169.254/",
    "https://169.254.169.253/",
    "https://metadata.google.internal/",
    "https://metadata.google.internal./",      # trailing dot — same host
    "https://METADATA.GOOGLE.INTERNAL/",       # case
    "https://metadata.goog/",
    "https://metadata/",
    "https://instance-data/",
    "https://instance-data.ec2.internal/",
    "https://metadata.azure.internal/",
    "https://[::ffff:169.254.169.254]/",       # IPv4-mapped IPv6
    "https://[fd00:ec2::254]/",
    "https://2852039166/",                     # decimal 169.254.169.254
    "https://[fe80::1]/",                      # IPv6 link-local
])
def test_metadata_and_link_local_are_never_contacted(url: str):
    """Both policies refuse them: there is no model server on those addresses.

    The IPv4-mapped IPv6 spelling is the one worth naming: `::ffff:169.254.169.254`
    routes to the IPv4 address, and `ipaddress.is_link_local` does not see it.
    The trailing-dot form is the second: `metadata.google.internal.` is the
    same host as `metadata.google.internal`.
    """
    for policy in (STRICT, LOOSE):
        with pytest.raises(UnsafeTargetError):
            check_target(url, policy=policy)


@pytest.mark.parametrize("url", [
    "https://169.254.169.254/",
    "https://metadata.google.internal/",
    "https://[::ffff:169.254.169.254]/",
])
def test_the_domain_rule_refuses_metadata_without_dns(url: str):
    """The pure rule (no I/O) refuses metadata on its own.

    The DNS half lives in the infrastructure layer; this half has to stand
    on its own, because it is what the domain entity uses.
    """
    with pytest.raises(UnsafeTargetError):
        check_literal(url, policy=LOOSE)


def test_a_name_that_resolves_to_metadata_is_refused(monkeypatch):
    """A hostname pointing at 169.254.169.254 is the same attack, one step later."""
    import app.infrastructure.net.target_guard as guard

    monkeypatch.setattr(
        guard, "_resolve", lambda host: [parse_ip("169.254.169.254")]
    )
    with pytest.raises(UnsafeTargetError) as e:
        check_target("https://internal.example/", policy=LOOSE)
    assert "link-local" in str(e.value)


# ── 私网段：分档 ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("url", [
    "https://10.0.0.5:6443/",
    "https://192.168.1.10/",
    "https://172.16.0.1/",
    "https://127.0.0.1:8000/",
    "https://[::1]/",
])
def test_private_ranges_are_a_policy_decision(url: str):
    """Private ranges are allowed by default — the product's main use case.

    The credentials plugin exists to reach an **internal** cluster; the
    documented example is `https://10.0.0.5:6443`. Blocking private
    addresses by default would break the product's primary path.

    What actually needs blocking is the credential-theft part: metadata
    and link-local addresses, which are refused under every policy (see
    the tests above). An operator who wants the stricter posture sets
    `CREDENTIALS_ALLOW_PRIVATE_NETWORK=false`.
    """
    check_target(url, policy=LOOSE)  # 不抛
    with pytest.raises(UnsafeTargetError):
        check_target(url, policy=STRICT)


def test_the_operator_can_close_the_private_network(monkeypatch):
    """`CREDENTIALS_ALLOW_PRIVATE_NETWORK=false` closes the private ranges.

    The setting exists for the deployment that wants only public API
    servers — the point is that the operator decides, not that the product
    guesses.
    """
    from app.infrastructure.config.settings import get_settings

    monkeypatch.setenv("CREDENTIALS_ALLOW_PRIVATE_NETWORK", "false")
    get_settings.cache_clear()
    assert get_settings().credentials_allow_private_network is False


def test_private_network_is_allowed_by_default():
    """The default is open for private ranges — that is the product's use case."""
    from app.infrastructure.config.settings import get_settings

    assert get_settings().credentials_allow_private_network is True


# ── 地址拼写 ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("host,expected", [
    ("127.0.0.1", "127.0.0.1"),
    ("2130706433", "127.0.0.1"),          # decimal
    ("0x7f000001", "127.0.0.1"),          # hex
    ("017700000001", "127.0.0.1"),        # octal
    ("0x7f.0.0.1", "127.0.0.1"),
    ("10.0.0.1", "10.0.0.1"),
    ("::ffff:169.254.169.254", "::ffff:169.254.169.254"),
])
def test_every_spelling_getaddrinfo_accepts_is_parsed(host: str, expected: str):
    """The parser must agree with the resolver.

    `socket.getaddrinfo` accepts decimal, hex and octal spellings of an
    IPv4 address. A gate that parses fewer of them than the network layer
    accepts is a gate with a hole in it — so the two are compared here,
    against the real resolver.
    """
    assert str(parse_ip(host)) == expected
    resolved = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)[0][4][0]
    assert str(parse_ip(host)) == str(parse_ip(resolved))


def test_a_non_address_host_is_not_parsed_as_one():
    assert parse_ip("k8s.example.com") is None
    assert parse_ip("") is None


def test_a_bad_scheme_is_refused():
    for url in ("ftp://k8s.example.com", "file:///etc/passwd", "gopher://x/"):
        with pytest.raises(UnsafeTargetError):
            check_target(url, policy=LOOSE)


def test_a_url_without_a_host_is_refused():
    with pytest.raises(UnsafeTargetError):
        check_target("https:///v1/chat", policy=LOOSE)


def test_is_blocked_address_ignores_the_private_policy():
    """The unconditional half of the rule, on its own."""
    assert is_blocked_address("169.254.169.254") is True
    assert is_blocked_address("metadata.google.internal") is True
    assert is_blocked_address("10.0.0.5") is False
    assert is_blocked_address("k8s.example.com") is False


# ── 守卫本身能红 ──────────────────────────────────────────────────────────
def test_the_guard_would_catch_a_real_violation(monkeypatch):
    """把规则改成坏的样子，确认它真的会拦。

    每条样本单独一段 monkeypatch —— 一段坏了的补丁会污染下一段。

    写法是「规则坏掉之前会拦，坏掉之后不拦」：两半都断言，读者一眼能看出
    这条规则真的在起作用，而不只是碰巧通过。
    """
    import app.infrastructure.net.target_guard as guard

    # 1) metadata 名单
    with pytest.raises(UnsafeTargetError):
        check_literal("https://metadata.google.internal/", policy=LOOSE)
    with monkeypatch.context() as m:
        m.setattr("app.domain.value_objects.target_address.METADATA_HOSTS", frozenset())
        check_literal("https://metadata.google.internal/", policy=LOOSE)  # 不抛

    # 2) link-local 判定
    #    用 169.254.1.1 而不是 169.254.169.254 —— 后者也在 metadata 名单里，
    #    会被上一条规则先挡住，那样这条样本就测不到 link-local 判定了。
    with pytest.raises(UnsafeTargetError):
        check_literal("https://169.254.1.1/", policy=LOOSE)
    with monkeypatch.context() as m:
        m.setattr(
            "app.domain.value_objects.target_address.is_blocked_ip",
            lambda ip: False,
        )
        check_literal("https://169.254.1.1/", policy=LOOSE)  # 不抛

    # 3) 解析（名字指向 metadata）
    with monkeypatch.context() as m:
        m.setattr(
            guard, "_resolve",
            lambda host: [parse_ip("169.254.169.254")],
        )
        with pytest.raises(UnsafeTargetError):
            check_target("https://internal.example/", policy=LOOSE)

    with monkeypatch.context() as m:
        m.setattr(guard, "_resolve", lambda host: [])
        check_target("https://internal.example/", policy=LOOSE)  # 不抛

    # 4) 私网段
    with pytest.raises(UnsafeTargetError):
        check_target("https://10.0.0.5/", policy=STRICT)
    with monkeypatch.context() as m:
        m.setattr(guard, "is_private_ip", lambda ip: False)
        check_target("https://10.0.0.5/", policy=STRICT)  # 不抛
