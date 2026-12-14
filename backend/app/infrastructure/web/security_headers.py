"""安全响应头。

**这个产品自己托管前端**（`app/infrastructure/web/spa.py` 把 `frontend/dist`
挂在同一个进程上），所以响应头是这里的事，而不是部署时的另一件事。

**为什么要有。**

- **`frame-ancestors 'none'`** —— 没有它，这个控制台可以被嵌进任意页面，
  读者点一下就完成一次操作（点击劫持）。控制台是只读的，但「让读者在
  别的页面的 iframe 里点一下」这件事本身就不该发生。
- **CSP** —— 产品里两处渲染不可信文本：日志（`v-html`，有转义）和 AI 答案
  （树形解析，无 HTML 字符串）。CSP 是第三道保险：即便哪天有人改错了转义，
  页面也不能加载外部脚本。
- **`X-Content-Type-Options: nosniff`** —— 免得浏览器把某个响应猜成
  别的类型。
- **`Referrer-Policy`** —— 页面里的路径带着集群名（namespace、pod 名），
  读者点一个外链时不该把这些带过去。

**CSP 里为什么有 `'unsafe-inline'`。** 前端有两处内联：`index.html` 里那段
启动降级样式，和按钮上的 `onclick="window.location.reload()"`。脚本侧不给
`'unsafe-inline'`，样式侧给 —— 因为 Vue 的 `:style` 绑定走的是 DOM 属性，
不经过 CSSOM 的内联样式检查，拦不住也不需要拦。

**`connect-src 'self'` 是有意收紧的。** 浏览器只需要跟自己的源说话：
API、SSE 日志流、静态资源。模型请求是**服务端**发出去的，不是浏览器 ——
所以浏览器的 `connect-src` 不需要放行任何外部地址。
"""
from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send


#: The Content-Security-Policy. Read it top to bottom as the list of things
#: the page is allowed to do.
CONTENT_SECURITY_POLICY = "; ".join([
    # Nothing may be embedded: no frames, no plugins, no worker from another
    # origin. `frame-ancestors` is the clickjacking half.
    "default-src 'self'",
    "frame-ancestors 'none'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    # Scripts: only our own files. The one inline handler in index.html is a
    # page reload button — it is the reason `script-src` has no
    # 'unsafe-inline' but the style side does.
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    # Images and fonts: our own files plus data: (the UI draws a few inline
    # SVG data URIs).
    "img-src 'self' data:",
    "font-src 'self'",
    # The browser only talks to this server: the API, the SSE log stream and
    # the static assets. The model request is made by the SERVER, not the
    # browser, so nothing external has to be reachable from here.
    "connect-src 'self'",
    "worker-src 'self' blob:",
    "manifest-src 'self'",
])

#: The headers, as name → value. Kept as a dict so a test can assert on the
#: exact set rather than on "some header was present".
SECURITY_HEADERS: dict[str, str] = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    # Clickjacking. `frame-ancestors` in the CSP covers modern browsers; this
    # is the header older ones still read.
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    # The paths in this console carry cluster names (namespace, pod name). A
    # reader clicking an external link should not hand those to the other
    # site.
    "Referrer-Policy": "strict-origin-when-cross-origin",
    # Do not let a browser guess a download's type from its content.
    "X-Download-Options": "noopen",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class SecurityHeadersMiddleware:
    """Add the security headers to every response.

    A plain ASGI middleware rather than a Starlette `BaseHTTPMiddleware`: the
    latter buffers the response body, and this one has to sit in front of the
    static file mount and the SSE stream without changing either of them.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                existing = {k.lower() for k, _ in headers}
                # The dict is read here, not captured at import: a module
                # level copy would not see a change to the source, and a
                # test that removes a header to check the guard would then
                # be testing nothing.
                for name, value in SECURITY_HEADERS.items():
                    key = name.lower().encode("latin-1")
                    if key not in existing:
                        headers.append((key, value.encode("latin-1")))
            await send(message)

        await self.app(scope, receive, send_with_headers)
