"""资源数量的解析 —— 核 / 字节。

`metrics.k8s.io` 与 `resources.limits` 用的不是同一套单位：前者给纳核
（`123456789n`），后者给毫核（`500m`）或纯数字（`2`）。而内存两边都是
字节或带单位的字符串（`128Mi`）。

**解析不出来必须是 None，不是 0。** 0 说的是「这个容器用了 0 核」，
那是关于容器的事实；None 说的是「没读到」。
"""
from __future__ import annotations

import pytest

from app.domain.services.quantity import parse_cpu_cores, parse_memory_bytes


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2", 2.0),
        ("0.5", 0.5),
        ("500m", 0.5),
        ("100m", 0.1),
        ("123456789n", 0.123456789),
        ("1500000n", 0.0015),
        ("1500u", 0.0015),
        ("  2  ", 2.0),
    ],
)
def test_cpu_quantities_parse_to_cores(raw: str, expected: float):
    assert parse_cpu_cores(raw) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("128Mi", 128 * 1024**2),
        ("1Gi", 1024**3),
        ("1Ki", 1024),
        ("1Ti", 1024**4),
        ("1k", 1000),
        ("1M", 1_000_000),
        ("1G", 1_000_000_000),
        ("1073741824", 1073741824),
    ],
)
def test_memory_quantities_parse_to_bytes(raw: str, expected: int):
    assert parse_memory_bytes(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "abc", "12x", "m", "Mi"])
def test_unreadable_quantities_are_none_not_zero(raw):
    """读不到 → None。0 是一句关于资源的事实，读不到不是。"""
    assert parse_cpu_cores(raw) is None
    assert parse_memory_bytes(raw) is None


def test_a_cpu_limit_of_zero_is_a_real_zero_not_unreadable():
    """`0` 是合法限额（容器被限死），它与「读不到」必须能分开。"""
    assert parse_cpu_cores("0") == 0.0
    assert parse_memory_bytes("0") == 0
