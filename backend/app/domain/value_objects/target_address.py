"""地址的值对象：这个地址值不值得去连。

**纯规则，不做 I/O。** 这里只回答「从地址本身能看出什么」—— scheme、主机名
拼写、IP 字面量。DNS 解析在
`app.infrastructure.net.target_guard`（那是要做 I/O 的地方）。

分层的理由：规则本身是领域知识（什么叫「不该连的地址」），而解析是基础设施
关注点（一次 getaddrinfo 调用）。把这个值对象放在 domain，纯层就有了不依赖
基础设施的判定能力，基础设施那一层只需要补上解析那一步。

**为什么要有这个规则。** Culprit 有三处替用户去连地址：

| 入口 | 地址 | 请求里带什么 |
|---|---|---|
| credentials 插件（表单） | API Server 地址 | 用户的集群凭证 |
| credentials 插件（粘贴 kubeconfig） | kubeconfig 里的 `server:` | 用户的集群凭证 |
| AI provider | `api_base` | 模型的 API key + 集群日志原文 |

没有规则的时候，一个登录表单就能让服务端去连云 metadata —— 凭证就在那儿。

**三档策略。** `TargetPolicy.allow_private` 决定私网段（RFC1918 / loopback /
CGNAT）能不能连：

- credentials 那两处：登录页是**未认证**的，默认**允许**私网
  （`CREDENTIALS_ALLOW_PRIVATE_NETWORK` 默认为 true），靠下面的无条件规则挡住
  metadata / link-local。
- AI 的 api_base：模型服务**本来就在内网**（Ollama / vLLM），默认**允许**。

而 link-local 与云 metadata **任何策略下都不允许** —— 那些地址上没有模型
服务，它们的全部意义就是拿凭证。
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlparse

#: 云 metadata 的主机名。这些名字在各家云上是「拿实例凭证」的入口。
METADATA_HOSTS = frozenset({
    "metadata.google.internal",   # GCP
    "metadata.goog",              # GCP 的短名
    "metadata",                   # 通用短名
    "instance-data",              # AWS（老式）
    "instance-data.ec2.internal", # AWS
    "169.254.169.254",            # AWS / Azure / GCP / DigitalOcean
    "fd00:ec2::254",              # AWS IPv6
    "metadata.azure.internal",    # Azure
})


def metadata_hosts() -> frozenset[str]:
    """The metadata host names, read from the module.

    A function rather than a bare constant so that the lookup always reads
    the current value: an imported name is a copy, and a test that patches
    the source module would leave the copy alone — making a disabled guard
    look like an enabled one.
    """
    return METADATA_HOSTS


@dataclass(frozen=True, slots=True)
class TargetPolicy:
    """How strict to be about one target.

    `allow_private` decides whether RFC1918 / loopback / unique-local
    addresses are acceptable. It is a property of the *call site*, not of
    the address: the AI model server is expected to be on the LAN, while
    the credential plugin's API server address comes from an
    unauthenticated form.
    """

    allow_private: bool
    #: Human-readable name of the field, used in the error message.
    label: str = "address"

    #: Hosts the operator allows explicitly. Empty means "no host
    #: restriction beyond the rules below".
    allowed_hosts: frozenset[str] = frozenset()


class UnsafeTargetError(ValueError):
    """The address must not be contacted.

    A `ValueError` so the HTTP layer's existing `except ValueError` turns
    it into a 400 without a second exception type to remember.
    """


def normalize_hostname(host: str) -> str:
    """Fold a hostname to the form the metadata list is written in.

    Two things matter:
    - the trailing dot of a fully-qualified name (`metadata.google.internal.`
      resolves to the same host as `metadata.google.internal`),
    - case.
    """
    return host.strip().lower().rstrip(".")


def parse_ip(host: str) -> ipaddress._BaseAddress | None:
    """Parse `host` as an IP address, in every form a URL can carry.

    Returns None when it is not an IP literal (i.e. it is a hostname).

    The literal forms that matter here:
    - `169.254.169.254` — plain,
    - `::ffff:169.254.169.254` — IPv4-mapped IPv6, which `ipaddress`
      parses as an IPv6 address but which **routes to the IPv4 address**.
      `is_link_local` is False on it; `ipv4_mapped` is not None,
    - `0x7f.0.0.1` / `0177.0.0.1` / `2130706433` — the hex, octal and
      decimal spellings `socket.getaddrinfo` accepts but `ipaddress` does
      not.
    """
    text = host.strip()
    if not text:
        return None

    # Strip an IPv6 zone index (`fe80::1%eth0`).
    if "%" in text:
        text = text.split("%", 1)[0]

    # Bracketed IPv6 literal.
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1]

    try:
        return ipaddress.ip_address(text)
    except ValueError:
        pass

    # `0x7f.0.0.1` / `0177.0.0.1` — the hex/octal spellings glibc accepts.
    if text.count(".") == 3:
        try:
            values = []
            for part in text.split("."):
                if part.lower().startswith("0x"):
                    values.append(int(part, 16))
                elif part.startswith("0") and len(part) > 1:
                    values.append(int(part, 8))
                else:
                    values.append(int(part))
            if all(0 <= v <= 255 for v in values):
                return ipaddress.IPv4Address(".".join(str(v) for v in values))
        except ValueError:
            pass

    # A single integer in any base: `2130706433` (decimal), `0x7f000001`
    # (hex), `017700000001` (octal). `socket.getaddrinfo` accepts all three,
    # so the parser has to as well — otherwise the address reaches the
    # network in a spelling the gate cannot see.
    if text.lower().startswith("0x") or text.isdigit():
        try:
            if text.lower().startswith("0x"):
                value = int(text, 16)
            elif len(text) > 1 and text.startswith("0"):
                value = int(text, 8)
            else:
                value = int(text)
            if 0 <= value <= 0xFFFFFFFF:
                return ipaddress.IPv4Address(value)
        except ValueError:
            pass

    return None


def is_blocked_ip(ip: ipaddress._BaseAddress) -> bool:
    """Whether this IP is one we never contact.

    True for link-local (169.254.0.0/16, fe80::/10) and for the
    IPv4-mapped IPv6 spellings of those addresses.
    """
    if isinstance(ip, ipaddress.IPv6Address):
        # `::ffff:169.254.169.254` routes to the IPv4 address, and
        # `is_link_local` does not see it. Unwrap first.
        mapped = ip.ipv4_mapped
        if mapped is not None:
            return is_blocked_ip(mapped)
    return bool(ip.is_link_local)


def is_private_ip(ip: ipaddress._BaseAddress) -> bool:
    """Whether this IP is on a network the product expects to reach.

    Loopback, RFC1918, carrier-grade NAT, and IPv6 unique-local. These are
    where a model server or an internal API server lives.
    """
    if isinstance(ip, ipaddress.IPv6Address):
        mapped = ip.ipv4_mapped
        if mapped is not None:
            return is_private_ip(mapped)
        if ip.is_site_local:
            return True
        # fc00::/7 — unique local addresses.
        if ip in ipaddress.ip_network("fc00::/7"):
            return True
        return ip.is_loopback
    return bool(
        ip.is_private or ip.is_loopback or ip.is_link_local
        or ip in ipaddress.ip_network("100.64.0.0/10")  # CGNAT
    )


def check_literal(url: str, *, policy: TargetPolicy) -> str:
    """Check what can be told about `url` without resolving it.

    Returns the URL unchanged when it passes.

    The checks, in order:

    1. the scheme must be http or https,
    2. the host must be present,
    3. the host must not be a metadata name (in any spelling),
    4. if the host is an IP literal, it must not be link-local.

    The DNS half — "does this name point at a link-local address?" — is in
    `app.infrastructure.net.target_guard`, because it does I/O.
    """
    try:
        parsed = urlparse(url)
        scheme = (parsed.scheme or "").lower()
        host = (parsed.hostname or "").strip()
    except ValueError:
        raise UnsafeTargetError(f"{policy.label} is not a valid URL") from None
    if scheme not in ("http", "https"):
        raise UnsafeTargetError(f"{policy.label} must be an http(s) URL")
    if not host:
        raise UnsafeTargetError(f"{policy.label} is missing a host")

    name = normalize_hostname(host)

    # Metadata host names — before any DNS, because these names are never
    # a legitimate target whatever they resolve to.
    #
    # The name is looked up on the module rather than through the imported
    # binding, so a test that empties the list actually empties it (an
    # imported name is a copy — patching the source module would leave
    # this one alone, and the guard would look like it had been disabled
    # when it had not).
    if name in metadata_hosts():
        raise UnsafeTargetError(
            f"{policy.label} points at a cloud metadata endpoint, which this "
            "console does not contact"
        )

    literal = parse_ip(host)
    if literal is not None and is_blocked_ip(literal):
        raise UnsafeTargetError(
            f"{policy.label} points at a link-local address, which this "
            "console does not contact"
        )

    if policy.allowed_hosts and name not in policy.allowed_hosts:
        raise UnsafeTargetError(
            f"{policy.label} ({host}) is not in the operator's allow-list"
        )

    return url
