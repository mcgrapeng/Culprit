"""非流式 AI 路由在客户端断开时取消模型调用。

读者点「停止」= abort 浏览器请求。流式路由靠 `sse-starlette` 的断连监听
取消 task group；非流式路由没有那层 —— Starlette 不会因为客户端断开而
取消一个 `async def` handler。没有这段，后端会把模型调用跑到它自己返回
或撞上 45 秒超时，与「停止」的承诺相反。
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from app.interface.api.v1.routes.ai import _abort_on_disconnect


class _FakeRequest:
    """只实现 `is_disconnected` —— helper 用到的那一个方法。"""

    def __init__(self, disconnected: bool = False):
        self.disconnected = disconnected

    async def is_disconnected(self) -> bool:
        return self.disconnected


def test_a_disconnected_client_cancels_the_model_call():
    """断开后跑中的模型调用必须被取消，否则「停止」不停止。"""
    cancelled = False

    async def slow_call():
        nonlocal cancelled
        try:
            await asyncio.sleep(30)
            return "done"
        except asyncio.CancelledError:
            cancelled = True
            raise

    async def run():
        with pytest.raises(HTTPException) as exc:
            await _abort_on_disconnect(_FakeRequest(disconnected=True), slow_call())
        return exc.value

    # 1 秒的轮询间隔 + 一点余量：断开后最多等这么久就该取消。
    exc = asyncio.run(asyncio.wait_for(run(), timeout=5))
    assert exc.status_code == 499
    assert cancelled, "客户端已断开，模型调用却没有被取消"


def test_a_connected_client_gets_the_answer():
    """没有断开时行为不变 —— 正常返回答案。"""

    async def fast_call():
        return "answer"

    result = asyncio.run(
        asyncio.wait_for(
            _abort_on_disconnect(_FakeRequest(disconnected=False), fast_call()),
            timeout=5,
        )
    )
    assert result == "answer"


def test_an_error_in_the_call_propagates_unchanged():
    """模型调用自己抛的错照旧原样抛出（不被 helper 吞掉或改写）。"""

    async def failing_call():
        raise ValueError("provider said no")

    async def run():
        with pytest.raises(ValueError, match="provider said no"):
            await _abort_on_disconnect(_FakeRequest(), failing_call())

    asyncio.run(asyncio.wait_for(run(), timeout=5))
