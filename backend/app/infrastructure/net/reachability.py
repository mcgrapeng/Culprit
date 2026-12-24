"""可达性探测：把「解析器不可用」和「这个名字解析不出来」分开说。

**为什么有这个模块。** 登录页的前置检查只负责一件事 —— 告诉读者下一步该做
什么。把所有解析失败都归因为「没连内网 / VPN」会把人带偏：这台服务器的解析
器可能整个不工作（没有 DNS 配置、进程的网络被沙箱限制），那时候连公网域名都
解析不了，跟内网一点关系都没有，而旧文案让人反复去查 VPN。

**怎么区分：对照。** 目标域名解析失败时，再问解析器一个固定的公网名字。

- 对照名解析得出来 → 解析器在工作，是目标这个名字没有记录（内网 DNS 没生效 /
  没连 VPN / 地址写错）；
- 对照名也解析不出来 → 解析器本身不可用，或者这台服务器访问不到公网 DNS。

**不漏主机名。** 这些检查走未认证接口，消息里只说事实，不出现任何主机名 ——
包括对照名。
"""
from __future__ import annotations

import asyncio
import socket

__all__ = ["probe_tcp", "resolver_works"]

#: 只用来判断「解析器还能不能工作」，不出现在任何消息里。
_CONTROL_HOST = "example.com"

#: 对照解析的预算：解析器不可用时它自己会等上游超时，不能让它拖住整次检查。
_CONTROL_TIMEOUT = 2.0

#: 解析出来了但端口不通：网络可达性问题，与 DNS 无关。
_UNREACHABLE_FIX = "确认这台服务器到该地址的网络可达（内网 / VPN / 安全组），再重新检查"

#: 目标名解析不出来、解析器本身正常。
_NAME_FIX = (
    "确认这台服务器已连接公司内网 / VPN、内网 DNS 已生效；"
    "也核对一下地址有没有写错"
)

#: 连对照名都解析不出来。两种可能都写在 detail 里，不替读者下结论。
_RESOLVER_FIX = (
    "先确认服务进程自己的网络与 DNS 可用（沙箱 / 防火墙 / 解析器配置），"
    "必要时换到沙箱外重启它；若这台服务器本来就不访问公网 DNS，"
    "改用同网络内能解析的名字来核对"
)


def _resolve(host: str, port: int) -> list:
    return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)


def _resolves(name: str, port: int = 443) -> bool:
    try:
        _resolve(name, port)
    except OSError:  # gaierror 是 OSError 的子类
        return False
    return True


async def resolver_works(*, timeout: float = _CONTROL_TIMEOUT) -> bool:
    """Whether this process's resolver can resolve a public name at all.

    A single ``no such host`` is ambiguous — it covers "this name has no
    record" and "the resolver is unusable". Callers that only have a failure
    message (a subprocess's stderr, an HTTP client's exception) ask this to
    decide which of the two they are looking at.
    """
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_resolves, _CONTROL_HOST), timeout=timeout,
        )
    except asyncio.TimeoutError:
        return False


def _connect(infos: list, timeout: float) -> bool:
    for family, socktype, proto, _canon, sockaddr in infos:
        try:
            with socket.socket(family, socktype, proto) as sock:
                sock.settimeout(timeout)
                sock.connect(sockaddr)
            return True
        except OSError:
            continue
    return False


async def probe_tcp(host: str, port: int, *, timeout: float = 3.0) -> tuple[bool, str, str]:
    """TCP 可达性探测，返回 ``(ok, detail, fix)``：detail 说事实，fix 说下一步。

    成功时后两项是空串。解析失败按上面的对照结果分成两个分支。
    """
    try:
        infos = await asyncio.wait_for(
            asyncio.to_thread(_resolve, host, port), timeout=timeout,
        )
    except asyncio.TimeoutError:
        return False, "探测超时", _UNREACHABLE_FIX
    except OSError:
        if await resolver_works():
            return (
                False,
                "这个域名解析不出来；解析器本身正常（公网域名能解析）",
                _NAME_FIX,
            )
        return (
            False,
            "连公网域名也解析不出来：解析器不可用，或这台服务器访问不到公网 DNS",
            _RESOLVER_FIX,
        )

    try:
        connected = await asyncio.wait_for(
            asyncio.to_thread(_connect, infos, timeout), timeout=timeout + 1.0,
        )
    except asyncio.TimeoutError:
        return False, "探测超时", _UNREACHABLE_FIX
    if connected:
        return True, "", ""
    return False, "端口连不上（连接超时或被拒）", _UNREACHABLE_FIX
