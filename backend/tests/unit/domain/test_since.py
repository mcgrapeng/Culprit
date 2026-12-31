"""`since` 时间窗解析：短格式（5m / 1h / 7d）与 ISO 8601 → 秒数。

解析器住在 domain，用例层要在并发读 Pod 之前用它拒绝坏输入（见
`app/domain/services/since.py` 的模块文档）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.domain.services.since import since_to_seconds


@pytest.mark.parametrize(
    ("since", "expected"),
    [
        ("5s", 5),
        ("15m", 15 * 60),
        ("3h", 3 * 3600),
        ("7d", 7 * 86400),
        (" 1d ", 86400),
        ("\t5m\n", 300),
    ],
)
def test_short_forms_are_converted_to_seconds(since, expected):
    assert since_to_seconds(since) == expected


def test_an_iso_timestamp_becomes_a_delta_from_now():
    iso = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    # 容忍 ±10 秒的时钟抖动
    assert 1700 <= since_to_seconds(iso) <= 1900


def test_a_naive_iso_timestamp_is_read_as_utc():
    iso = (datetime.now(timezone.utc) - timedelta(hours=2)).replace(
        tzinfo=None).isoformat()
    assert 7100 <= since_to_seconds(iso) <= 7300


@pytest.mark.parametrize("since", ["not a time", "", "   ", "-5m", "5", "5w"])
def test_input_that_cannot_be_parsed_raises(since):
    """不能默默降级成「since 0」—— 那是错误的时间窗。"""
    with pytest.raises(ValueError):
        since_to_seconds(since)


@pytest.mark.parametrize("since", ["0s", "0m", "0h", "0d"])
def test_a_zero_short_form_raises(since):
    """比旧实现更严的一条：kubelet 拒绝 sinceSeconds=0。

    放它过去就等于「没有时间窗」—— 读者以为在看「最近 0 秒」，实际拿到
    全部日志。所以这里必须抛，而不是返回 0。
    """
    with pytest.raises(ValueError):
        since_to_seconds(since)


@pytest.mark.parametrize("since", ["99999999999999999999d", "9999999999999999999999999s"])
def test_a_window_too_large_for_since_seconds_raises(since):
    """超出 int64 的窗口在这里被拒，不让它走到 apiserver。

    到了 apiserver 那一步，它会回 400 ApiException，而聚合路的 gather_pods
    把它记成「这个 Pod 读不到」—— 又一次把输入错误说成了集群事实。
    """
    with pytest.raises(ValueError):
        since_to_seconds(since)


def test_a_future_since_is_refused_not_silently_rewritten():
    """`since` 指向未来 —— 窗口里不可能有任何行。

    此前 `max(1, ...)` 把负秒数压成 1 秒：一个不可能有日志的窗口被悄悄
    改写成「最近 1 秒」，读者拿到的结果看起来像这个窗口下的真实答案。
    """
    with pytest.raises(ValueError):
        since_to_seconds("2099-01-01T00:00:00Z")


def test_a_window_at_the_int64_boundary_is_still_accepted():
    """上界本身是合法值：不是「太大就拒」，是「超出 int64 才拒」。"""
    assert since_to_seconds("106751991167300d") > 0


# ── `until` 上界 ────────────────────────────────────────────────


from app.domain.services.since import (  # noqa: E402
    normalize_until,
    since_cutoff,
    until_to_datetime,
)


def test_until_short_form_means_n_back_from_now():
    base = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    assert until_to_datetime("5m", now=base) == base - timedelta(minutes=5)
    assert until_to_datetime(" 2h ", now=base) == base - timedelta(hours=2)


def test_until_iso_is_that_instant_in_utc():
    assert until_to_datetime("2026-01-01T00:00:00Z") == datetime(
        2026, 1, 1, tzinfo=timezone.utc)
    # 带偏移的 ISO 归一成同一个绝对时刻
    assert until_to_datetime("2026-01-01T08:00:00+08:00") == datetime(
        2026, 1, 1, tzinfo=timezone.utc)


def test_until_naive_iso_is_read_as_utc():
    assert until_to_datetime("2026-01-01T00:00:00") == datetime(
        2026, 1, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize("until", ["0s", "0m", "0h", "0d"])
def test_a_zero_until_raises(until):
    with pytest.raises(ValueError, match="until"):
        until_to_datetime(until)


@pytest.mark.parametrize(
    "until",
    ["not a time", "", "   ", "-5m", "5", "5w", "99999999999999999999d"],
)
def test_a_bad_or_out_of_range_until_raises(until):
    with pytest.raises(ValueError):
        until_to_datetime(until)


def test_normalize_until_is_utc_with_z():
    assert normalize_until("2026-01-01T08:00:00+08:00") == "2026-01-01T00:00:00Z"


def test_since_cutoff_uses_the_same_short_form_rule():
    base = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    assert since_cutoff("5m", now=base) == base - timedelta(minutes=5)


# ── 历史检索的上界是**闭区间** ─────────────────────────────────────────
#
# `until` 的契约（`ports/historical_logs.py`）写的是「含」：adapter 的
# apiserver 路径与 use case 的 stream 都是 `moment > cutoff` 才丢一行。
# VictorianLogs 的 `/select/logsql/query` 是 `[start, end)` —— 它的 `end`
# 是开区间（官方文档）。两边差一个端点，同一段窗口在历史页少一行。


def test_exclusive_end_moves_the_boundary_past_the_last_millisecond():
    from app.domain.services.log_window import exclusive_end

    assert exclusive_end("2026-12-12T11:00:00Z") == "2026-12-12T11:00:00.000001Z"
    # 毫秒形状也保留毫秒精度 —— 产品里的时间戳都是毫秒。
    assert exclusive_end("2026-12-12T11:00:00.123Z") == "2026-12-12T11:00:00.123001Z"


def test_exclusive_end_leaves_an_unparseable_string_alone():
    """认不出的上界原样送出，让后端报错 —— 不在这里编一个时间。"""
    from app.domain.services.log_window import exclusive_end

    assert exclusive_end("yesterday-ish") == "yesterday-ish"


def test_an_ununtil_ed_window_ends_at_now_and_is_still_exclusive():
    """没给 `until` 时，窗口结束于「现在」—— 同样按含转成 VL 的 end。"""
    from app.domain.services.log_window import exclusive_end, narrow_window

    win = narrow_window("2026-12-12T10:00:00Z", None)
    end = exclusive_end(win["end"])
    # win["end"] 是 now 的 ISO；+1µs 之后一定严格晚于它。
    assert datetime.fromisoformat(end.replace("Z", "+00:00")) > datetime.fromisoformat(
        win["end"].replace("Z", "+00:00"))
