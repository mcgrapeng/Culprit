"""地址闸：哪些地址服务端可以替用户去连。

**这个模块存在的理由。** Culprit 有三处会拿用户给的地址去发请求：

| 入口 | 地址是什么 | 请求里带什么 |
|---|---|---|
| `credentials` 插件的表单 | API Server 地址 | 用户的 Bearer Token / 账号密码 |
| `credentials` 插件的粘贴 kubeconfig | kubeconfig 里的 `server:` | 用户的集群凭证 |
| AI provider | `api_base` | **模型的 API key + 集群日志原文** |

三处都是「用户说去哪，服务端就去哪」。没有闸的时候，一个登录表单就能让
服务端去连 `169.254.169.254`（云 metadata，凭据就在那儿），或者去连内网
的任何服务 —— 而 AI 那条路还会把 API key 和日志原文一起送过去。

**纯规则在 `app.domain.value_objects.target_address`**（scheme、主机名拼写、
IP 字面量 —— 不做 I/O，所以纯层能依赖它）。**这个模块补上解析那一步**：
一个名字解析到 169.254.169.254 和直接写那个地址是同一件事，只是多了一步。

**三档策略。** `TargetPolicy.allow_private` 决定私网段（RFC1918 / loopback /
CGNAT）能不能连：

- credentials 那两处：登录页是**未认证**的，默认**允许**私网
  （`CREDENTIALS_ALLOW_PRIVATE_NETWORK` 默认为 true —— 连内网集群是这个插件
  的正常用法），真正把住的是下面那段：metadata / link-local 无条件挡。
- AI 的 api_base：模型服务**本来就在内网**（Ollama / vLLM），默认**允许**。

而 link-local 与云 metadata **任何策略下都不允许** —— 那些地址上没有模型
服务，它们的全部意义就是拿凭证。

**TOCTOU 的诚实说明。** 判完地址再发请求，中间有一个窗口：DNS 可以在这
之间改答案（DNS rebinding）。彻底堵住需要把解析出的 IP 钉进连接（自定义
transport），那超出了这个模块的职责。这里的取舍是：把「明显是 metadata」
挡住，把 rebinding 留给网络层的出口策略。
"""
from __future__ import annotations

import socket
from urllib.parse import urlparse

from app.domain.value_objects.target_address import (
    TargetPolicy,
    UnsafeTargetError,
    check_literal,
    is_blocked_ip,
    is_private_ip,
    metadata_hosts,
    normalize_hostname,
    parse_ip,
)

__all__ = [
    "TargetPolicy",
    "UnsafeTargetError",
    "check_target",
    "is_blocked_address",
    "normalize_hostname",
    "parse_ip",
]


def _resolve(host: str) -> list:
    """Resolve a hostname to its addresses. Empty when resolution fails.

    A failed resolution is not a block: the connection will fail on its own
    with a much better error message than anything this module could make
    up.
    """
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError):
        return []
    out = []
    for info in infos:
        parsed = parse_ip(str(info[4][0]))
        if parsed is not None:
            out.append(parsed)
    return out


def check_target(url: str, *, policy: TargetPolicy) -> str:
    """Raise `UnsafeTargetError` unless `url` may be contacted.

    Returns the URL unchanged when it passes, so callers can use it as
    `server = check_target(server, policy=...)`.
    """
    check_literal(url, policy=policy)

    host = normalize_hostname(urlparse(url).hostname or "")
    literal = parse_ip(host)
    if literal is not None:
        # An IP literal: already judged by `check_literal` for link-local.
        # The private-range half still applies here.
        if not policy.allow_private and is_private_ip(literal):
            raise UnsafeTargetError(
                f"{policy.label} points at a private address ({literal}). "
                "Set CREDENTIALS_ALLOW_PRIVATE_NETWORK=true to allow reaching "
                "addresses on your own network"
            )
        return url

    # A hostname: resolve it and judge the answers.
    for address in _resolve(host):
        if is_blocked_ip(address):
            raise UnsafeTargetError(
                f"{policy.label} ({host}) resolves to a link-local address "
                f"({address}), which this console does not contact"
            )
        if not policy.allow_private and is_private_ip(address):
            raise UnsafeTargetError(
                f"{policy.label} ({host}) resolves to a private address "
                f"({address}). Set CREDENTIALS_ALLOW_PRIVATE_NETWORK=true to "
                "allow reaching addresses on your own network"
            )
    return url


def is_blocked_address(host: str) -> bool:
    """Whether this host is one we never contact, whatever the policy.

    Used by the places that only need the unconditional half of the rule
    (metadata / link-local) and have no business with the private-network
    half.
    """
    name = normalize_hostname(host)
    if name in metadata_hosts():
        return True
    literal = parse_ip(host)
    if literal is not None:
        return is_blocked_ip(literal)
    return any(is_blocked_ip(a) for a in _resolve(name))
