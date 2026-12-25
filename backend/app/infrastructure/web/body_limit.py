"""请求体大小上限 —— 在**读进内存之前**拒掉过大的请求。

**为什么需要。** 这个仓库里没有任何地方限制请求体：FastAPI 在 `routing.py`
里走 `await request.body()`，也就是**先整体读进内存**再交给 Pydantic 校验。
于是未认证的 `/api/v1/auth/*` 上，一个几 MB 的请求体会被完整缓冲，然后交给
YAML 解析器（登录与前置检查都解析粘贴的 kubeconfig）—— 内存与 CPU 都由调用
方说了算。

**为什么是中间件而不是 DTO 上的 `max_length`。** DTO 的校验发生在缓冲**之后**：
它能拒绝一个 100 MB 的字段，但那时 100 MB 已经在内存里了。真正要挡住的是
「读」这一步，所以闸必须在 ASGI 层，在路由拿到 `receive` 之前。

**两档。**

- `/api/v1/auth/*`（登录前就能调）: 256 KiB。kubeconfig 正常几 KB；与
  `LoginIn` / `PreflightIn` 的逐值 `max_length` 同一个量级，只是这一道换成
  在字节层面、且发生在缓冲之前。
- 其余: 128 MiB 的兜底。它高于任何 DTO 允许的最大请求体（`AIAnalyzeIn` 的
  2000 行 × 8000 字符，加上 JSON 转义的最坏情况约 97 MB），所以不会拒掉一个
  合法的请求 —— 它挡的是「没有上限」这件事本身。

**不解压请求体。** 仓库里没有解压请求体的中间件（`GZipMiddleware` 只压响应），
所以 `Content-Encoding: gzip` 的请求体不会被这里放大 —— 压缩炸弹那条路不存在。

**为什么 413 由这里发。** 超限发生在请求体读到一半的时候：路由还没开始，
响应也还没发出去，所以中间件可以直接答一句 413，不必让路由拿着半个 body
去解析。
"""
from __future__ import annotations

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

#: 全局兜底（见模块 docstring）：高于任何 DTO 允许的最大请求体。
DEFAULT_MAX_BODY_BYTES = 128 * 1024 * 1024
#: 登录前就能调的 `/api/v1/auth/*`。与 `_MAX_PREFLIGHT_PARAM` 同一个量级。
AUTH_MAX_BODY_BYTES = 256 * 1024
AUTH_PATH_PREFIX = "/api/v1/auth"


class _BodyTooLarge(Exception):
    """The body went over its limit while it was being read."""


class BodyLimitMiddleware:
    """Refuse a request whose body is over the limit for its path."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        default_max: int = DEFAULT_MAX_BODY_BYTES,
        auth_max: int = AUTH_MAX_BODY_BYTES,
        auth_prefix: str = AUTH_PATH_PREFIX,
    ) -> None:
        self.app = app
        self.default_max = default_max
        self.auth_max = auth_max
        self.auth_prefix = auth_prefix

    def limit_for(self, path: str) -> int:
        """The byte limit for `path`.

        Exact match or a `/` boundary: `/api/v1/authoritative` is not the auth
        surface, and a prefix test without the boundary would quietly give it
        the tight cap.
        """
        prefix = self.auth_prefix
        if path == prefix or path.startswith(prefix + "/"):
            return self.auth_max
        return self.default_max

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = self.limit_for(scope.get("path", ""))

        # A declared length over the limit is refused without reading a byte —
        # that is the whole point: nothing of the oversized body is buffered.
        declared = _declared_length(scope)
        if declared is not None and declared > limit:
            await _reject(scope, receive, send)
            return

        total = 0
        response_started = False

        async def receive_with_limit() -> Message:
            nonlocal total
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b"") or b"")
                if total > limit:
                    raise _BodyTooLarge
            return message

        async def send_tracking(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive_with_limit, send_tracking)
        except _BodyTooLarge:
            if response_started:
                # Too late to answer: the response is already on the wire.
                raise
            await _reject(scope, receive, send)


def _declared_length(scope: Scope) -> int | None:
    raw = Headers(scope=scope).get("content-length")
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
    # `detail` as a plain string: the same shape FastAPI's HTTPException gives,
    # so the frontend's `readApiError` shows this sentence as it is.
    response = JSONResponse({"detail": "请求体过大"}, status_code=413)
    await response(scope, receive, send)
