"""`since` 必须真的变成 apiserver 的 `since_seconds` —— 否则时间窗是装饰。

聚合路与单 Pod 路都在这个 adapter 上结束；两端都已经测过「since 传到了
read_logs」，而这一层是最后一段：从这里漏掉，前面全对也是一条死路。
"""
from __future__ import annotations

import asyncio

import pytest
from kubernetes.client import CoreV1Api

from app.domain.value_objects.primitives import ResourceRef
from app.infrastructure.k8s import adapter as adapter_mod
from tests.unit.infrastructure.test_logs_previous import _Api, _repo

REF = ResourceRef(cluster="c", namespace="ns", kind="Pod", name="p")


def test_the_sdk_still_accepts_since_seconds() -> None:
    """键名写错不会报错 —— SDK 会把它吞掉或让整条路 500。

    所以这条断言对着**真实的** SDK 签名，SDK 改名就会红（同 previous 那条）。
    """
    import inspect

    assert "since_seconds" in inspect.signature(
        CoreV1Api.read_namespaced_pod_log).parameters


def test_since_reaches_the_apiserver_as_since_seconds() -> None:
    api = _Api()
    asyncio.run(_repo(api).read_logs(REF, "app", 100, "5m"))
    assert api.calls, "SDK 一次都没被叫到"
    assert api.calls[0].get("since_seconds") == 300


def test_no_window_means_no_since_seconds_key() -> None:
    """不传窗口时不传这个键 —— 「没传」才证明窗口真的由读者控制。"""
    api = _Api()
    asyncio.run(_repo(api).read_logs(REF, "app", 100, None))
    assert api.calls
    assert "since_seconds" not in api.calls[0]


def test_an_empty_since_is_the_same_as_no_window() -> None:
    """`?since=` 与「没给」同义：两条路（单 Pod / 聚合）的答案必须一致。"""
    api = _Api()
    asyncio.run(_repo(api).read_logs(REF, "app", 100, ""))
    assert "since_seconds" not in api.calls[0]


def test_an_unparseable_since_raises_before_calling_the_sdk() -> None:
    api = _Api()
    with pytest.raises(ValueError):
        asyncio.run(_repo(api).read_logs(REF, "app", 100, "not-a-time"))
    assert api.calls == []
