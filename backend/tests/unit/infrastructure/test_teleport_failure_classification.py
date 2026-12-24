"""tsh 输出的失败分类：网络 vs 凭证 vs MFA，以及解析失败的两层。

`login()` 把 tsh 的 stderr 归成一类，而归错类的代价不对称：

- 网络问题归成「密码错」→ 读者反复重输正确的密码（真实发生过）；
- 解析失败一律说成「去连内网 / VPN」→ 解析器本身不可用时，读者去查了几个
  小时的 VPN（2026-12-24 现场，服务进程跑在限制网络的沙箱里）。

所以这里分两层守：先判「哪个阶段失败」（解析 / 连不上 / 都不是），解析阶段
再靠对照名判「解析器能不能用」——后者在 `test_net_reachability.py` 与
`test_login_*` 里守，这里只守阶段分类。

Go 把**所有**解析阶段失败都写成 `lookup <host>: <reason>`，reason 各种各样。
按 reason 枚举会漏掉没人想到的那些（`lookup h: no answer` 就漏过），漏了就会
掉进「密码错」——所以形状才是可靠信号。
"""
from __future__ import annotations

import pytest

from app.infrastructure.auth.plugins.teleport import (
    _is_dns_failure,
    _is_network_failure,
)

#: (tsh stderr, 是网络失败吗, 是解析阶段吗)
_CASES = [
    # ── 解析阶段：Go 的 `lookup <host>: <reason>`，reason 五花八门 ────────
    ("dial tcp: lookup gt.internal.zhiman.tech: no such host", True, True),
    ("lookup gt.internal.zhiman.tech: server misbehaving", True, True),
    # 关键词表里没有的 reason：漏掉就会掉进「密码错」，是最坏的结果。
    ("lookup gt.internal.zhiman.tech: i/o timeout", True, True),
    ("lookup gt.internal.zhiman.tech: no answer", True, True),
    ("lookup gt.internal.zhiman.tech: too many open files", True, True),
    # 非 Go 措辞
    ("could not resolve host gt.internal.zhiman.tech", True, True),
    ("Temporary failure in name resolution", True, True),
    # ── 连不上（地址已解析出来）：与 DNS 无关 ─────────────────────────
    ("dial tcp 10.0.0.2:443: connect: connection refused", True, False),
    ("dial tcp 10.0.0.2:443: i/o timeout", True, False),
    ("read tcp 10.0.0.2:443: i/o timeout", True, False),
    ("read tcp 10.0.0.2:443: connection reset by peer", True, False),
    ("connect: network is unreachable", True, False),
    ("dial tcp: lookup ok, no route to host", True, False),
    ("proxyconnect tcp: tls handshake timeout", True, False),
    # ── 都不是：凭证 / MFA / 配置，绝不能当成网络问题 ─────────────────
    ("ERROR: access denied to cluster", False, False),
    ("ERROR: invalid otp code", False, False),
    ("ERROR: cluster not found", False, False),
    ("ERROR: user not found", False, False),
]


@pytest.mark.parametrize("text,is_network,is_dns", _CASES)
def test_failure_classification(text, is_network, is_dns):
    assert _is_network_failure(text) is is_network, text
    assert _is_dns_failure(text) is is_dns, text


def test_every_dns_failure_is_also_a_network_failure():
    """解析失败必须同时算网络失败。

    `login()` 先问 `_is_network_failure` 才有机会问 `_is_dns_failure`；两处
    各写一张关键词表时，一个两边都没命中的 reason 会掉进 `invalid_credentials`。
    """
    for text, _is_network, is_dns in _CASES:
        if is_dns:
            assert _is_network_failure(text) is True, text


def test_a_dns_failure_is_never_silent_about_the_hostname():
    """分类函数不返回任何含主机名的字符串，调用方也就没有机会把它回出去。

    未认证接口：tsh 的原文（含内部域名、路径）不能进响应体。
    """
    for text, _is_network, _is_dns in _CASES:
        assert isinstance(_is_network_failure(text), bool)
        assert isinstance(_is_dns_failure(text), bool)
