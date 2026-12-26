"""历史检索的时间窗 —— 解析与收窄，一处实现两处用。

适配器要用它把 `since` / `until` 翻成后端认的绝对时间；用例要用它把
「读者要的窗口比上限宽」这件事告诉读者（`narrowed_from`）。两份实现必然
漂移，所以放在 domain。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

#: 单次历史查询的时间窗上限（秒）。跨月检索通常是「扫全表」—— 那不是
#: 一个只读界面该对别人的日志后端做的事。
MAX_QUERY_WINDOW_SECONDS = 30 * 24 * 3600

_SHORT_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_history_timestamp(raw: str | None, *, now: datetime | None = None) -> datetime | None:
    """ISO 8601 或相对短格式（`5m` / `1h` / `7d`）；认不出返回 None。"""
    if not raw:
        return None
    text = raw.strip()
    now = now or datetime.now(timezone.utc)
    if len(text) >= 2 and text[-1] in _SHORT_UNITS and text[:-1].isdigit():
        try:
            amount = int(text[:-1])
            return now - timedelta(seconds=amount * _SHORT_UNITS[text[-1]])
        except (OverflowError, ValueError):
            # A syntactically valid but astronomically large offset
            # (`999999999999d`, or thousands of digits past Python's int
            # string-conversion limit) cannot be represented as a datetime.
            # Treat it as unparseable rather than letting it become a 500.
            return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def narrow_window(
    since: str | None,
    until: str | None,
    *,
    now: datetime | None = None,
) -> dict[str, str]:
    """把时间窗收窄到上限内，并说明原始的上界是什么。

    返回 `{"start", "end", "narrowed_from"}`：

    - `start` / `end` 送后端的绝对时间（认不出的原样送出，让后端自己处理）；
    - `narrowed_from` 非空 = 读者要的窗口太宽，我们保留了**最近**那一段，
      值是读者原本的起点。
    """
    now = now or datetime.now(timezone.utc)
    start_dt = parse_history_timestamp(since, now=now)
    end_dt = parse_history_timestamp(until, now=now)
    if end_dt is None:
        end_dt = now
    end = _iso(end_dt)
    if start_dt is None:
        return {"start": since or "", "end": end, "narrowed_from": ""}

    start = _iso(start_dt)
    span = (end_dt - start_dt).total_seconds()
    if span <= MAX_QUERY_WINDOW_SECONDS:
        return {"start": start, "end": end, "narrowed_from": ""}
    narrowed_start = end_dt - timedelta(seconds=MAX_QUERY_WINDOW_SECONDS)
    return {
        "start": _iso(narrowed_start),
        "end": end,
        "narrowed_from": start,
    }
