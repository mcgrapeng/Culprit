"""状态变更请求的来源闸 —— v1 路由的 CSRF 防线。

**这个文件补的洞。** `/mcp` 早就有 Origin 校验（规范要求，防 DNS rebinding），
而 `/api/v1` 一直没有。v1 上有一批**没有请求体**的状态变更：

    POST /auth/logout
    POST /ai/providers/{id}/default | enable | disable | test

没有请求体就没有 `Content-Type: application/json`，浏览器把它们当**简单请求**
发 —— 不发预检、不问 CORS，直接送到服务端，并带上 `SameSite=Strict` 的会话
cookie。SameSite 挡的是**跨站**；**同站**（同一个 registrable domain 下的另一个
子域，或同主机上的另一个端口）它一律放行。所以一个被 XSS 过的兄弟子域页面
可以让读者：被登出、被换掉正在用的模型、被触发一次模型调用（花钱并发日志
出去）。

**为什么不能只按「Origin 与 Host 同源」判。** 第一版就是这么写的，实测直接
打断两类合法部署：vite 的 dev/preview 代理（`changeOrigin: true` 把 Host
改写成后端端口，而 Origin 仍是浏览器源 —— 实测 Host=`127.0.0.1:18991`、
Origin=`http://127.0.0.1:4173`）和反向代理（nginx 默认也改写 Host）。两者
都是本产品的**正常用法**，e2e 整套跑在 preview 代理后面 —— 按 Host 判会把
它们全部 403。

所以判据是三档（完整决策在 `OriginCheckMiddleware.refused`）：

1. **没有 `Origin`** → 放行。非浏览器客户端（curl、脚本、`API_TOKEN` 用户）
   不发这个头，也不受浏览器自动携带 cookie 的影响，CSRF 对它们不适用。
2. **`Origin` 在运维显式允许的清单里**（`CORS_ORIGINS` /
   `CORS_ORIGIN_REGEX`）或与请求 Host 同源 → 放行。前端从另一个源提供是
   受支持的部署形态，不能在这里被误伤。
3. **其余看 `Sec-Fetch-Site`**：浏览器按**文档源**算出这个头（`same-origin`
   / `same-site` / `cross-site` / `none`），代理改写 Host 骗不了它。
   `same-origin` 放行；`same-site` 与 `cross-site` **拒绝** —— `same-site`
   正是 `SameSite=Strict` 放行、而这道闸要挡的那一类。

第 3 档依赖 `Sec-Fetch-Site`（Chrome 76 / Firefox 90 / Safari 16.4 起）。更老
的浏览器不发它，也就没有第 3 档的保证 —— 那一档是**尽力而为**，现代浏览器
才是保证。

**只管状态变更。** GET / HEAD / OPTIONS 不改任何东西（产品只读，GET 拿不到
写能力），不设这道闸。
"""
from __future__ import annotations

import re

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.infrastructure.config.settings import get_settings

#: 不改状态的动词：这道闸只管会改状态的那些。
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

#: 只覆盖 v1 API。`/mcp` 有自己的 Origin 校验（见 mcp/router.py），静态资源
#: 与 SPA 回退不在这道闸里。
_V1_PREFIX = "/api/v1"

#: `Sec-Fetch-Site` 里表示「这个请求是我们自己的页面发起的」的值。
#: `none` = 用户直接发起（地址栏 / 书签）—— 没有自动携带的 cookie 场景。
_SAME_DOCUMENT = frozenset({"same-origin", "none"})


def _header_map(scope: Scope) -> dict[str, str]:
    return {
        k.decode("latin-1").lower(): v.decode("latin-1")
        for k, v in scope.get("headers", [])
    }


class OriginCheckMiddleware:
    """Refuse a state-changing v1 request that a foreign page triggered."""

    def __init__(self, app: ASGIApp, *, prefix: str = _V1_PREFIX) -> None:
        self.app = app
        self.prefix = prefix

    def _covers(self, path: str) -> bool:
        return path == self.prefix or path.startswith(self.prefix + "/")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope.get("method", "GET").upper() in _SAFE_METHODS:
            await self.app(scope, receive, send)
            return
        if not self._covers(scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        headers = _header_map(scope)
        if self.refused(headers.get("sec-fetch-site"), headers.get("origin"), headers.get("host", "")):
            await JSONResponse(
                status_code=403,
                content={"detail": "请求来源不被允许（跨源状态变更被拒绝）"},
            )(scope, receive, send)
            return
        await self.app(scope, receive, send)

    @staticmethod
    def refused(site: str | None, origin: str | None, host: str) -> bool:
        """Whether this request must be refused. Pure — the whole decision.

        `site` is `Sec-Fetch-Site`, `origin` the `Origin` header (both may be
        absent), `host` the request's `Host`.

        The order matters, and each step exists for one deployment shape:

        1. **No `Origin`** → allow. A non-browser client (curl, a script, an
           `API_TOKEN` user) sends none, and it is not subject to the
           browser's automatic cookie carrying — CSRF does not apply to it.
        2. **`Origin` explicitly allowed by the operator** (`CORS_ORIGINS` /
           `CORS_ORIGIN_REGEX`) → allow. A frontend deliberately served from
           another origin is a supported deployment; refusing it here would
           break it on every state-changing call.
        3. **`Sec-Fetch-Site: same-origin`** → allow. The browser computed this
           from the document's own origin, so a proxy rewriting `Host` (vite's
           `changeOrigin`, nginx's default) cannot fool it.
        4. **Anything else** → refuse. `same-site` is exactly what `SameSite`
           lets through and what this gate exists to stop: a sibling subdomain
           that got XSS'd can make the reader log out, switch the active model
           or trigger a paid model call with the reader's cookie.
        """
        if origin is None:
            return False
        if _origin_allowed(origin, host):
            return False
        return site != "same-origin"


def _origin_allowed(origin: str, host: str) -> bool:
    """Operator-configured origins, plus the request's own host."""
    s = get_settings()
    if origin in s.cors_list:
        return True
    if s.cors_origin_regex:
        try:
            if re.match(s.cors_origin_regex, origin):
                return True
        except re.error:
            pass
    return bool(host) and origin in (f"http://{host}", f"https://{host}")
