"""来源闸（CSRF）：v1 的状态变更请求不能由外部页面触发。

**这个文件守的洞。** `/api/v1` 上有一批**没有请求体**的状态变更：

    POST /auth/logout
    POST /ai/providers/{id}/default | enable | disable | test

浏览器把它们当简单请求发 —— 不发预检、不问 CORS，直接送到服务端并带上
`SameSite=Strict` 的会话 cookie。SameSite 挡的是跨站；**同站**（兄弟子域、
同主机另一个端口）它一律放行。

**测试用真实 ASGI 栈**，不用纯函数直调：中间件顺序（它必须在内、不在 CORS
外）与 403 的响应形状只有过一遍栈才算验证过。
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app.infrastructure.web.origin_check import OriginCheckMiddleware


@pytest.fixture()
def client() -> TestClient:
    app = FastAPI()

    @app.post("/api/v1/auth/logout")
    async def _logout() -> dict:
        return {"ok": True}

    @app.get("/api/v1/pods")
    async def _pods() -> dict:
        return {"ok": True}

    @app.post("/mcp")
    async def _mcp() -> dict:
        return {"ok": True}

    app.add_middleware(OriginCheckMiddleware)
    return TestClient(app)


# ── 放行的四种合法形态 ────────────────────────────────────────────────────
def test_no_origin_is_allowed(client: TestClient):
    """非浏览器客户端（curl / 脚本 / API_TOKEN 用户）不发 Origin —— 不适用。"""
    assert client.post("/api/v1/auth/logout").status_code == 200


def test_same_origin_by_host_is_allowed(client: TestClient):
    r = client.post(
        "/api/v1/auth/logout",
        headers={"origin": "http://testserver", "sec-fetch-site": "same-origin"},
    )
    assert r.status_code == 200


def test_a_proxy_rewriting_host_is_still_allowed(client: TestClient):
    """vite 的 `changeOrigin: true` / nginx 把 Host 改成后端端口，Origin 不变。

    实测：Host=`127.0.0.1:18991`、Origin=`http://127.0.0.1:4173`。按 Host 同源
    判会把开发形态与整套 e2e 全部 403 —— `Sec-Fetch-Site` 是浏览器按文档源
    算的，代理改写 Host 骗不了它。
    """
    r = client.post(
        "/api/v1/auth/logout",
        headers={
            "host": "127.0.0.1:18991",
            "origin": "http://127.0.0.1:4173",
            "sec-fetch-site": "same-origin",
        },
    )
    assert r.status_code == 200


def test_an_operator_allowed_origin_passes(client: TestClient, monkeypatch):
    """前端从另一个源提供是受支持的部署 —— 运维显式配了就不能被误伤。"""
    from app.infrastructure.config import settings as settings_mod

    s = settings_mod.get_settings()
    monkeypatch.setattr(s, "cors_origins", "https://console.example.com", raising=False)
    r = client.post(
        "/api/v1/auth/logout",
        headers={
            "origin": "https://console.example.com",
            "sec-fetch-site": "cross-site",
        },
    )
    assert r.status_code == 200


# ── 拒绝的两种攻击形态 ────────────────────────────────────────────────────
@pytest.mark.parametrize("site", ["same-site", "cross-site", "none"])
def test_a_foreign_page_triggering_a_state_change_is_refused(client: TestClient, site: str):
    """同站兄弟子域被 XSS 之后：登出读者、换掉正在用的模型、触发付费调用。"""
    r = client.post(
        "/api/v1/auth/logout",
        headers={
            "origin": "http://evil.example",
            "sec-fetch-site": site,
        },
    )
    assert r.status_code == 403
    assert "来源" in r.json()["detail"]


def test_a_same_site_sibling_host_is_refused(client: TestClient):
    """`SameSite=Strict` 放行的正是这一类 —— 这道闸要挡的就是它。"""
    r = client.post(
        "/api/v1/auth/logout",
        headers={
            "origin": "http://evil.culprit.example.com",
            "host": "culprit.example.com",
            "sec-fetch-site": "same-site",
        },
    )
    assert r.status_code == 403


def test_an_old_browser_without_sec_fetch_site_falls_back_to_origin(client: TestClient):
    """没有 `Sec-Fetch-Site` 的老浏览器：退回 Origin 判据（尽力而为档）。"""
    assert client.post(
        "/api/v1/auth/logout", headers={"origin": "http://evil.example"},
    ).status_code == 403
    assert client.post(
        "/api/v1/auth/logout", headers={"origin": "http://testserver"},
    ).status_code == 200


# ── 闸只管状态变更 ───────────────────────────────────────────────────────
def test_reads_are_never_gated(client: TestClient):
    """产品只读：GET 拿不到写能力，不设这道闸。"""
    r = client.get("/api/v1/pods", headers={"origin": "http://evil.example"})
    assert r.status_code == 200


def test_paths_outside_v1_are_not_gated(client: TestClient):
    """`/mcp` 有自己的 Origin 校验；静态资源与 SPA 回退不归这道闸。"""
    r = client.post("/mcp", headers={"origin": "http://evil.example"})
    assert r.status_code == 200


def test_a_similar_prefix_is_not_v1(client: TestClient):
    """`/api/v1x` 不是 `/api/v1` —— 前缀比较要带分隔符。"""
    app = FastAPI()

    @app.post("/api/v1x/thing")
    async def _thing() -> dict:
        return {"ok": True}

    app.add_middleware(OriginCheckMiddleware)
    c = TestClient(app)
    assert c.post(
        "/api/v1x/thing", headers={"origin": "http://evil.example"},
    ).status_code == 200
