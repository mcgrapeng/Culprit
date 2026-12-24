"""可达性探测的措辞：把「这个名字没记录」和「解析器不可用」分开。

这两个分支的**下一步完全不同** —— 前者去连内网 / VPN，后者去修服务进程自己的
网络。旧实现把两者一律说成「没连内网 / VPN」，于是一台跑在沙箱里、DNS 整个
不可用的服务器，会让人反复去查 VPN（2026-12-24 现场）。

这里的测试只守措辞与分支，不碰真实网络：解析与连接都打桩。
"""
from __future__ import annotations

import asyncio
import socket

import pytest

from app.infrastructure.net import reachability
from app.infrastructure.net.reachability import probe_tcp

_TARGET = "proxy.internal.example"
_INFOS = [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("10.0.0.5", 443))]


def _no_record(host: str, _port: int) -> list:
    """解析器工作正常，只是这个名字没有记录。"""
    if host == reachability._CONTROL_HOST:
        return _INFOS
    raise socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided")


def _resolver_down(_host: str, _port: int) -> list:
    """解析器自己不可用 —— 对照名也一样。"""
    raise socket.gaierror(socket.EAI_AGAIN, "temporary failure in name resolution")


@pytest.fixture()
def resolver_works(monkeypatch):
    monkeypatch.setattr(reachability, "_resolve", _no_record)
    monkeypatch.setattr(reachability, "_connect", lambda infos, timeout: False)


async def test_reachable_returns_ok_with_empty_detail_and_fix(monkeypatch):
    monkeypatch.setattr(reachability, "_resolve", lambda host, port: _INFOS)
    monkeypatch.setattr(reachability, "_connect", lambda infos, timeout: True)
    assert await probe_tcp(_TARGET, 443) == (True, "", "")


async def test_name_without_record_says_the_resolver_works(resolver_works):
    ok, detail, fix = await probe_tcp(_TARGET, 443)
    assert ok is False
    assert "解析器本身正常" in detail
    assert "内网" in fix and "VPN" in fix


async def test_resolver_down_is_not_blamed_on_the_intranet(monkeypatch):
    """对照名也解析不出来：不能让读者去查 VPN。"""
    monkeypatch.setattr(reachability, "_resolve", _resolver_down)
    monkeypatch.setattr(reachability, "_connect", lambda infos, timeout: False)

    ok, detail, fix = await probe_tcp(_TARGET, 443)
    assert ok is False
    assert "公网域名也解析不出来" in detail
    assert "内网" not in fix
    assert "DNS" in fix


async def test_control_lookup_timeout_counts_as_resolver_down(monkeypatch):
    """对照解析超时也算解析器不可用：它不能无限等，也不能说成内网问题。"""
    monkeypatch.setattr(reachability, "_resolve", _no_record)

    real_to_thread = asyncio.to_thread

    async def slow_control(fn, /, *args):
        if fn is reachability._resolves:
            await asyncio.sleep(reachability._CONTROL_TIMEOUT + 5)
        return await real_to_thread(fn, *args)

    monkeypatch.setattr(reachability.asyncio, "to_thread", slow_control)

    ok, detail, fix = await probe_tcp(_TARGET, 443)
    assert ok is False
    assert "公网域名也解析不出来" in detail
    assert "内网" not in fix


async def test_target_resolve_timeout_is_reported_as_a_timeout(monkeypatch):
    async def never_returns(fn, /, *args):
        await asyncio.sleep(5)
        return []

    monkeypatch.setattr(reachability.asyncio, "to_thread", never_returns)

    ok, detail, _fix = await probe_tcp(_TARGET, 443, timeout=0.1)
    assert ok is False
    assert "超时" in detail


async def test_port_refused_blames_the_network_not_dns(monkeypatch):
    monkeypatch.setattr(reachability, "_resolve", lambda host, port: _INFOS)
    monkeypatch.setattr(reachability, "_connect", lambda infos, timeout: False)

    ok, detail, fix = await probe_tcp(_TARGET, 443)
    assert ok is False
    assert "端口连不上" in detail
    assert "解析" not in detail
    assert "网络可达" in fix


@pytest.mark.parametrize("resolve", [_no_record, _resolver_down])
async def test_no_message_ever_carries_a_hostname(resolve, monkeypatch):
    """未认证接口：目标名与对照名都不能出现在给读者的文字里。"""
    monkeypatch.setattr(reachability, "_resolve", resolve)

    ok, detail, fix = await probe_tcp(_TARGET, 443)
    assert ok is False
    assert _TARGET not in detail + fix
    assert reachability._CONTROL_HOST not in detail + fix
