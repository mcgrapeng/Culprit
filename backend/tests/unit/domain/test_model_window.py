"""模型上下文窗口 —— 解析优先级与夹逼。

窗口决定「一次能发多少证据」：填错或探测错都会让请求要么撑爆（provider 回
`context_length` 400），要么白白少发 4 倍证据。三个来源的优先级和兜底都要钉住。
"""
from __future__ import annotations

import pytest

from app.domain.services.model_window import (
    FALLBACK_CONTEXT_WINDOW,
    MAX_CONTEXT_WINDOW,
    MIN_CONTEXT_WINDOW,
    clamp_window,
    resolve_window,
    valid_window,
)


def test_a_configured_window_wins_over_the_detected_one():
    """读者填了就永远以填的为准 —— 探测只是方便，不是权威。"""
    window, source = resolve_window(16_384, 128_000)
    assert (window, source) == (16_384, "manual")


def test_zero_means_not_configured_and_the_detected_window_is_used():
    window, source = resolve_window(0, 128_000)
    assert (window, source) == (128_000, "auto")


def test_no_window_anywhere_falls_back_conservatively():
    """不知道模型能装多少就按 8k —— 保守，胜过一个写死的 32k 字符。"""
    window, source = resolve_window(0, None)
    assert (window, source) == (FALLBACK_CONTEXT_WINDOW, "fallback")


def test_a_detected_window_is_clamped_into_the_valid_range():
    assert clamp_window(1) == MIN_CONTEXT_WINDOW
    assert clamp_window(10**9) == MAX_CONTEXT_WINDOW
    assert clamp_window(None) == FALLBACK_CONTEXT_WINDOW
    assert clamp_window(0) == FALLBACK_CONTEXT_WINDOW


@pytest.mark.parametrize("value", [0, 2_048, 128_000, 2_000_000])
def test_valid_window_accepts_zero_and_the_range(value: int):
    assert valid_window(value) is True


@pytest.mark.parametrize("value", [-1, 1, 2_047, 2_000_001])
def test_valid_window_rejects_everything_else(value: int):
    assert valid_window(value) is False


def test_an_out_of_range_configured_value_is_not_trusted():
    """填了一个不合法的值（绕过表单直调 API 也会被实体拒）—— 这里按探测/兜底算。"""
    assert resolve_window(1, 128_000) == (128_000, "auto")
    assert resolve_window(99_000_000, None) == (FALLBACK_CONTEXT_WINDOW, "fallback")
