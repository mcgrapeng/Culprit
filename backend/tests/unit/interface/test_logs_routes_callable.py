"""日志路由必须能被直接调用。

FastAPI 的 `Query(default=None)` 是一个**真值**对象，而且没有 `.strip()`。
写成 `= Query(default=None)` 时，直接调用路由函数拿到的不是 `None` 而是那个
`Query` 实例 —— 于是 `until.strip()` 抛 AttributeError。

SSE 那条路由已经踩过一次（`test_logs_sse_termination.py` 直接调用它来驱动
producer）。历史这两条走的是同一个形状，所以这里守住：直接调用时，
`since` / `until` 必须是真正的 `None` 或字符串。

参数一律按关键字传：位置参数在签名新增一项时会静默错位 —— 正是那个
SSE 路由上出过的问题。
"""
import pytest

import app.interface.api.v1.routes.logs as mod


class _FakeUC:
    async def read_history(self, ref, container, tail, since=None, previous=False, **kw):
        return []

    async def search(self, **kw):
        return mod.HistorySearchOut(
            backend="victorialogs", available=True, unavailable_reason="",
            total=0, offset=0, narrowed_from="", has_more=False, trace_match="",
            items=[],
        )


@pytest.mark.asyncio
async def test_read_history_accepts_a_direct_call_without_query_objects():
    """**不传**时间窗：`until` / `since` 必须是 None，不是 Query 实例。

    这是关键：不传才会走默认值，而默认值若写成 `= Query(default=None)` 就是
    一个真值对象 —— `if until and until.strip()` 于是执行 `.strip()` 并抛
    AttributeError。传了实参反而绕开它。
    """
    out = await mod.read_history(
        "ns", "pod",
        context=None, container=None, tail_lines=500,
        previous=False,
        uc=_FakeUC(),
    )
    assert out.total == 0


@pytest.mark.asyncio
async def test_search_history_accepts_a_direct_call_without_query_objects():
    """同一条：历史检索路由，也不传时间窗。"""
    out = await mod.search_history(
        "ns",
        pod=None, container=None, keyword=None, query=None,
        limit=500, offset=0, sort="asc",
        uc=_FakeUC(),
    )
    assert out.total == 0
