"""请求体上限：在**读进内存之前**拒掉过大的请求。

**为什么这些测试存在。** 仓库里原来没有任何地方限制请求体：FastAPI 走
`await request.body()`，先整体缓冲再交给 Pydantic。于是未认证的 `/auth/*`
上，一个几 MB 的请求体会被完整读进内存，再交给 YAML 解析器。

**最后一节证明「真的没缓冲」。** 只断言 413 是不够的 —— 一个在路由里检查
`len(body)` 的实现也会答 413，只是那时 100 MB 已经在内存里了。所以这里直接
驱动 ASGI 层，看**路由实际拿到了多少字节**：

- 声明长度超限 → 路由根本不被调用（一个字节都没进应用）；
- 分块 / 长度未知 → 路由被调用，但只拿到限额以内的字节，超限那块被掐掉。
"""
from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.types import Message, Send

from app.infrastructure.web.body_limit import (
    AUTH_MAX_BODY_BYTES,
    DEFAULT_MAX_BODY_BYTES,
    BodyLimitMiddleware,
)
from app.main import app


async def _noop_app(scope: Any, receive: Any, send: Any) -> None:
    """ASGIApp-shaped stub: `limit_for` never calls it."""
    return None


# ── 两档限额 ──────────────────────────────────────────────────────────────

def test_auth_paths_get_the_tight_limit():
    m = BodyLimitMiddleware(_noop_app)
    assert m.limit_for("/api/v1/auth/login") == AUTH_MAX_BODY_BYTES
    assert m.limit_for("/api/v1/auth/preflight/check") == AUTH_MAX_BODY_BYTES
    # 精确匹配也算：路径本身没有尾部斜杠。
    assert m.limit_for("/api/v1/auth") == AUTH_MAX_BODY_BYTES


def test_everything_else_gets_the_default_limit():
    m = BodyLimitMiddleware(_noop_app)
    assert m.limit_for("/api/v1/pods") == DEFAULT_MAX_BODY_BYTES
    assert m.limit_for("/mcp") == DEFAULT_MAX_BODY_BYTES
    assert m.limit_for("/healthz") == DEFAULT_MAX_BODY_BYTES


def test_a_path_that_merely_starts_like_auth_is_not_the_auth_surface():
    """/api/v1/authoritative 不是登录面 —— 前缀匹配不带 `/` 边界就会把它
    误判成登录面，给它一个 256 KiB 的限额。"""
    m = BodyLimitMiddleware(_noop_app)
    assert m.limit_for("/api/v1/authoritative") == DEFAULT_MAX_BODY_BYTES
    assert m.limit_for("/api/v1/authx") == DEFAULT_MAX_BODY_BYTES


def test_the_default_limit_is_above_the_largest_body_a_dto_allows():
    """兜底限额不能拒掉一个**合法**的请求。

    `AIAnalyzeIn` 是仓库里最大的请求体：2000 行 × 8000 字符。JSON 转义的最坏
    情况（每个字符都是 `\\uXXXX`，6 字节）约 96 MB —— 限额必须高于它。
    """
    worst_case = 2000 * 8000 * 6
    assert DEFAULT_MAX_BODY_BYTES > worst_case


# ── 拒绝（经真实应用）────────────────────────────────────────────────────

@pytest.fixture
def client():
    return TestClient(app)


def test_an_oversized_auth_body_is_refused_with_413(client):
    big = "x" * (AUTH_MAX_BODY_BYTES + 1)
    r = client.post("/api/v1/auth/login", json={"username": "a", "fields": {"kubeconfig": big}})
    assert r.status_code == 413


def test_a_body_at_the_limit_is_still_read(client):
    """边界：正好等于限额不该被拒。字段值本身的长度上限比整体小，所以这个
    请求会以 422 结束（字段值超长）—— 关键是**不是 413**：它被读完了。"""
    r = client.post("/api/v1/auth/login", content=b"x" * AUTH_MAX_BODY_BYTES,
                    headers={"content-type": "application/json"})
    assert r.status_code != 413


def test_a_normal_login_body_is_untouched(client):
    """一个正常的登录请求体照旧走完。"""
    r = client.post("/api/v1/auth/login", json={"username": "a", "fields": {}})
    # 503（没配认证插件）而不是 413：请求体被完整读到了路由里。
    assert r.status_code == 503


def test_the_413_carries_the_security_headers(client):
    """中间件自己在安全头**里面**：它拒掉的响应也必须带着那些头。"""
    r = client.post("/api/v1/auth/login", content=b"x" * (AUTH_MAX_BODY_BYTES + 1),
                    headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert r.headers["x-frame-options"] == "DENY"
    assert "content-security-policy" in r.headers


def test_the_413_body_is_a_sentence_the_frontend_shows_as_is(client):
    r = client.post("/api/v1/auth/login", content=b"x" * (AUTH_MAX_BODY_BYTES + 1),
                    headers={"content-type": "application/json"})
    assert r.status_code == 413
    # `readApiError` 在 `detail` 是字符串时直接当 message 用。
    assert isinstance(r.json()["detail"], str)
    assert r.json()["detail"]


# ── 真的没缓冲（直接驱动 ASGI）───────────────────────────────────────────

def _scope(headers: list[tuple[bytes, bytes]]) -> dict[str, Any]:
    return {
        "type": "http", "method": "POST", "path": "/api/v1/auth/login",
        "raw_path": b"/api/v1/auth/login", "query_string": b"",
        "headers": headers,
        "scheme": "http", "server": ("127.0.0.1", 8002), "client": ("127.0.0.1", 1),
    }


async def _drive(headers: list[tuple[bytes, bytes]], chunks: list[dict[str, Any]]) -> dict[str, Any]:
    """Run one request through the middleware; report what the route saw.

    The route reads the body to the end, so a middleware that only checks
    *after* buffering shows up as `route_called=True` with every byte
    delivered. What the numbers must show is that it never gets there.
    """
    seen = {"called": False, "bytes": 0, "chunks": 0}
    sent: list[Message] = []
    pending = list(chunks)

    async def route_app(scope: Any, receive: Any, send: Send) -> None:
        seen["called"] = True
        while True:
            message = await receive()
            seen["bytes"] += len(message.get("body", b"") or b"")
            seen["chunks"] += 1
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive() -> dict[str, Any]:
        return pending.pop(0)

    async def send(message: Message) -> None:
        sent.append(message)

    await BodyLimitMiddleware(route_app)(_scope(headers), receive, send)
    return {"route": seen, "sent": sent, "undelivered": len(pending)}


def test_a_declared_length_over_the_limit_never_reaches_the_route():
    """`Content-Length` 超限 → 路由根本不被调用，一个字节都没进应用。

    这就是与「路由里检查 `len(body)`」的区别：后者也会答 413，但那时整个
    请求体已经缓冲在内存里了。
    """
    out = asyncio.run(_drive(
        [(b"content-length", b"100000000"), (b"content-type", b"application/json")],
        [{"type": "http.request", "body": b"x" * (1024 * 1024), "more_body": True}],
    ))
    assert out["route"]["called"] is False, "超限的请求体被送进了应用"
    assert out["route"]["bytes"] == 0
    assert out["sent"][0]["status"] == 413


def test_a_chunked_body_is_cut_off_the_moment_it_goes_over():
    """没有 `Content-Length`（分块传输）时逐块累计。

    路由**会**被调用 —— 流式请求体只能在读的过程中判大小 —— 但它只拿到限额
    以内的字节：超限的那一块不交给它，剩下的块也不再读。
    """
    half = AUTH_MAX_BODY_BYTES // 2
    out = asyncio.run(_drive(
        [(b"transfer-encoding", b"chunked"), (b"content-type", b"application/json")],
        [
            {"type": "http.request", "body": b"x" * half, "more_body": True},
            {"type": "http.request", "body": b"x" * (half + 1), "more_body": True},
            {"type": "http.request", "body": b"x" * 10, "more_body": False},
        ],
    ))
    assert out["route"]["called"] is True
    assert out["route"]["bytes"] <= AUTH_MAX_BODY_BYTES, "路由拿到了超限的字节"
    assert out["route"]["bytes"] < half + half + 1 + 10, "整个请求体都进了应用"
    assert out["undelivered"] == 1, "超限之后还在继续读"
    assert out["sent"][0]["status"] == 413


def test_a_malformed_content_length_is_not_a_free_pass():
    """`Content-Length: abc` 解析不出来时按「未知」处理 —— 逐块累计照旧生效。"""
    out = asyncio.run(_drive(
        [(b"content-length", b"not-a-number")],
        [{"type": "http.request", "body": b"x" * (AUTH_MAX_BODY_BYTES + 1), "more_body": False}],
    ))
    assert out["route"]["bytes"] == 0, "超限的那一块被交给了路由"
    assert out["sent"][0]["status"] == 413


def test_a_body_under_the_limit_reaches_the_route_whole():
    """对照：没超限时路由拿到全部字节，并且答的是它自己的 200。"""
    out = asyncio.run(_drive(
        [(b"content-length", b"12")],
        [
            {"type": "http.request", "body": b"x" * 6, "more_body": True},
            {"type": "http.request", "body": b"x" * 6, "more_body": False},
        ],
    ))
    assert out["route"]["called"] is True
    assert out["route"]["bytes"] == 12
    assert out["sent"][0]["status"] == 200


def test_a_non_http_scope_passes_straight_through():
    """lifespan / websocket 不能被一个「只看请求体」的中间件拦下。"""
    seen: list[str] = []

    async def inner(scope: Any, receive: Any, send: Send) -> None:
        seen.append(scope["type"])

    async def receive() -> dict[str, Any]:
        raise AssertionError("lifespan must not read a body")

    async def send(message: Message) -> None:
        return None

    asyncio.run(BodyLimitMiddleware(inner)({"type": "lifespan"}, receive, send))
    assert seen == ["lifespan"]
