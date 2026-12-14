"""每个响应都要带安全头。

**这个产品自己托管前端**（`app/infrastructure/web/spa.py`），所以响应头是
这里的事，不是部署时的另一件事。

CSP 是第三道保险：产品里有两处渲染不可信文本 —— 日志（`v-html`，靠转义）
和 AI 答案（树形解析，没有 HTML 字符串）。即便哪天有人改错了转义，页面也
不能加载外部脚本。

`frame-ancestors 'none'` / `X-Frame-Options: DENY` 是点击劫持那一半：这个
控制台可以被嵌进任意页面，读者点一下就完成一次操作。

最后一节是「守卫本身能红」：把某个头去掉，确认断言真的会失败。
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

from app.infrastructure.web.security_headers import (
    SECURITY_HEADERS,
    SecurityHeadersMiddleware,
)
from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


def _headers(response) -> dict[str, str]:
    return {k.lower(): v for k, v in response.headers.items()}


def test_the_api_responses_carry_the_security_headers(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    headers = _headers(response)
    for name in (
        "content-security-policy",
        "x-frame-options",
        "x-content-type-options",
        "referrer-policy",
    ):
        assert name in headers, f"{name} missing"


def test_the_clickjacking_headers_are_present(client):
    headers = _headers(client.get("/healthz"))
    assert headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in headers["content-security-policy"]


def test_the_csp_does_not_allow_inline_scripts(client):
    """脚本侧不给 'unsafe-inline'。

    给样式侧给了，是因为 `index.html` 里那段启动降级样式是内联的
    `<style>`；脚本侧没有内联脚本 —— 降级按钮的处理器被挪到了
    `public/boot-reload.js`（同源文件，`'self'` 放行）。

    这是「为什么那按钮不写成 `onclick=`」的答案：内联属性会被这条策略
    挡住，而它恰恰是界面没加载起来时读者唯一能按的按钮。
    """
    csp = _headers(client.get("/healthz"))["content-security-policy"]
    script_src = [part for part in csp.split(";") if part.strip().startswith("script-src")]
    assert script_src, csp
    assert "'unsafe-inline'" not in script_src[0]
    assert "'self'" in script_src[0]


def test_the_csp_does_not_need_external_origins(client):
    """浏览器只需要跟自己的源说话。

    模型请求是**服务端**发出去的，不是浏览器 —— 所以 `connect-src` 不需要
    放行任何外部地址。
    """
    csp = _headers(client.get("/healthz"))["content-security-policy"]
    connect_src = [part for part in csp.split(";") if part.strip().startswith("connect-src")]
    assert connect_src, csp
    assert "'self'" in connect_src[0]
    assert "http://" not in connect_src[0]
    assert "https://" not in connect_src[0]


def test_the_middleware_does_not_overwrite_a_header_the_app_set():
    """A route that sets its own header keeps it."""
    app_ = FastAPI()

    @app_.get("/x")
    def _x(response: Response):
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        return {"ok": True}

    app_.add_middleware(SecurityHeadersMiddleware)
    client_ = TestClient(app_)
    headers = _headers(client_.get("/x"))
    assert headers["x-frame-options"] == "SAMEORIGIN"
    # The others are still added.
    assert "content-security-policy" in headers


def test_the_guard_would_catch_a_real_violation(monkeypatch):
    """把某个头去掉，确认断言真的会失败。

    不靠「我读了一遍字典觉得它对」—— 让它面对一个已知的坏样本。
    """
    app_ = FastAPI()

    @app_.get("/x")
    def _x():
        return {"ok": True}

    app_.add_middleware(SecurityHeadersMiddleware)
    client_ = TestClient(app_)
    headers = _headers(client_.get("/x"))
    assert "content-security-policy" in headers

    # 去掉这个头 → 断言失败。
    monkeypatch.delitem(SECURITY_HEADERS, "Content-Security-Policy")
    headers2 = _headers(client_.get("/x"))
    assert "content-security-policy" not in headers2
