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


# ── `until`：kubelet 没有 untilSeconds，所以是逐行裁剪 ──────────────


def test_until_cuts_lines_newer_than_the_upper_bound() -> None:
    api = _Api(logs=(
        "2026-10-21T10:00:01.000Z inside\n"
        "2026-10-21T10:00:05.000Z after\n"
        "2026-10-21T10:00:03.000Z boundary\n"
    ))
    entries = asyncio.run(_repo(api).read_logs(
        REF, "app", 100, None, until="2026-10-21T10:00:03Z"))
    # boundary 本身属于窗口（cutoff 是上界，不是排除点）
    assert [e.content for e in entries] == ["inside", "boundary"]


def test_no_until_keeps_every_line() -> None:
    api = _Api(logs="2026-10-21T10:00:05.000Z later\n")
    entries = asyncio.run(_repo(api).read_logs(REF, "app", 100, None))
    assert [e.content for e in entries] == ["later"]


def test_until_is_not_sent_to_the_apiserver() -> None:
    """kubelet 只认 sinceSeconds —— 不得把 until 塞进 SDK 参数。"""
    api = _Api()
    asyncio.run(_repo(api).read_logs(
        REF, "app", 100, None, until="2026-10-21T10:00:03Z"))
    assert api.calls
    assert not any("until" in k for k in api.calls[0])


def test_an_unparseable_until_raises_before_calling_the_sdk() -> None:
    api = _Api()
    with pytest.raises(ValueError):
        asyncio.run(_repo(api).read_logs(REF, "app", 100, None, until="not-a-time"))
    assert api.calls == []


def test_a_line_without_a_timestamp_is_kept_under_until() -> None:
    """没有时间戳的行不能因为 until 而静默消失 —— 保留而不是假装知道它的时间。"""
    api = _Api(logs="plain unstructured line\n")
    entries = asyncio.run(_repo(api).read_logs(
        REF, "app", 100, None, until="2026-10-21T10:00:03Z"))
    assert [e.content for e in entries] == ["plain unstructured line"]


def test_until_excludes_a_line_one_millisecond_after_the_upper_bound() -> None:
    """上界包含等于 cutoff 的行，严格晚于它的行被丢掉。"""
    api = _Api(logs=(
        "2026-10-21T10:00:02.999Z before\n"
        "2026-10-21T10:00:03.000Z boundary\n"
        "2026-10-21T10:00:03.001Z just-after\n"
    ))
    entries = asyncio.run(_repo(api).read_logs(
        REF, "app", 100, None, until="2026-10-21T10:00:03Z"))
    assert [e.content for e in entries] == ["before", "boundary"]


# ── 切行：只认 `\n`，`\r` 的覆盖写是内容 ─────────────────────────────


def test_a_progress_bar_is_one_line_not_a_pile_of_unstamped_fragments() -> None:
    """`10%\\r20%\\r30%` 是**一行**（覆盖写），不是三行。

    按 `\\r` 切开时：片段各自没有时间戳 → `parse_log_line` 回落到 `now`
    → 流式去重键每轮都变 → 同一片段每 2 秒重复上屏。前端 `logFormat.ts`
    只按 `\\n` 切，两端必须一致。
    """
    api = _Api(logs=(
        "2026-10-21T10:00:01.000Z downloading 10%\r20%\r30%\n"
        "2026-10-21T10:00:02.000Z done\n"
    ))
    entries = asyncio.run(_repo(api).read_logs(REF, "app", 100, None))
    assert len(entries) == 2
    assert entries[0].content == "downloading 10%\r20%\r30%"
    # 时间戳属于这一行 —— 不是回落到「读它的那一刻」。
    assert entries[0].timestamp == "2026-10-21T10:00:01.000Z"
    assert entries[1].content == "done"


def test_a_form_feed_inside_a_line_does_not_split_it() -> None:
    api = _Api(logs="2026-10-21T10:00:01.000Z a\x0cb\x85c\u2028d\n")
    entries = asyncio.run(_repo(api).read_logs(REF, "app", 100, None))
    assert [e.content for e in entries] == ["a\x0cb\x85c\u2028d"]
