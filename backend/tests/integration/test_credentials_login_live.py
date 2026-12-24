"""集群凭证登录的完整链路：登录表单 → 会话 → 读节点。

「API Server 地址 + Token」这一种登录方式，unit 测试（`test_auth_credentials_plugin.py`）
把 `_probe` 换成一个桩，于是只验证了「合成的 kubeconfig 长什么样」。
**真正的问题在后面**：合成出来那份凭据能不能被真集群接受，登录完拿到的会话
能不能真的读到资源。中间任何一环不对，用户看到的都是「登录成功，然后什么都没有」，
而那正是这一格登录方式的全部价值。

所以这里不 mock 任何一环：真的起 uvicorn、真的发 HTTP、真的带 cookie，后端拿
合成的 kubeconfig 去请求一个真的 HTTP 服务（一个只会说 Kubernetes JSON 的假
apiserver），并且那个假 apiserver 只认这一个 token —— 少带 or 带错都回 401。
"""
from __future__ import annotations

import json
import socket
import threading
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi import FastAPI

from app.infrastructure.config.settings import get_settings

TOKEN = "sa-token-xyz"

VERSION = {
    "buildDate": "2026-01-01T00:00:00Z",
    "compiler": "gc",
    "gitCommit": "abc",
    "gitTreeState": "clean",
    "gitVersion": "v1.30.0",
    "goVersion": "go1.22",
    "major": "1",
    "minor": "30",
    "platform": "linux/amd64",
}

NODE_LIST = {
    "kind": "NodeList",
    "apiVersion": "v1",
    "metadata": {"resourceVersion": "1"},
    "items": [
        {
            "metadata": {
                "name": "node-a",
                "creationTimestamp": "2026-01-01T00:00:00Z",
                "labels": {"node-role.kubernetes.io/control-plane": ""},
            },
            "spec": {},
            "status": {
                "conditions": [{"type": "Ready", "status": "True"}],
                "capacity": {"cpu": "4", "memory": "8Gi", "pods": "110"},
                "allocatable": {"cpu": "4", "memory": "8Gi", "pods": "110"},
                # 真实 apiserver 会把 nodeInfo 的全部字段填满，SDK 的模型
                # 对其中几个是必填的（缺一个就是 ValidationError）。
                "nodeInfo": {
                    "architecture": "amd64",
                    "bootID": "boot-1",
                    "containerRuntimeVersion": "containerd://1.7.0",
                    "kernelVersion": "6.8.0",
                    "kubeProxyVersion": "v1.30.0",
                    "kubeletVersion": "v1.30.0",
                    "machineID": "machine-1",
                    "operatingSystem": "linux",
                    "osImage": "Ubuntu 24.04",
                    "systemUUID": "uuid-1",
                },
            },
        }
    ],
}

POD_LIST = {
    "kind": "PodList",
    "apiVersion": "v1",
    "metadata": {"resourceVersion": "1"},
    "items": [
        {
            "metadata": {
                "name": "p1",
                "namespace": "default",
                "creationTimestamp": "2026-01-01T00:00:00Z",
            },
            "spec": {"nodeName": "node-a", "containers": [{"name": "c", "image": "nginx"}]},
            "status": {
                "phase": "Running",
                "podIP": "10.0.0.5",
                "containerStatuses": [
                    {
                        "name": "c",
                        "image": "nginx",
                        # imageID 在 SDK 里是必填的；真实 apiserver 总是会给。
                        "imageID": "docker://sha256:abc",
                        "ready": True,
                        "restartCount": 0,
                        "state": {"running": {"startedAt": "2026-01-01T00:00:00Z"}},
                    }
                ],
            },
        }
    ],
}


class _FakeApiServer(BaseHTTPRequestHandler):
    """只认 `Bearer <TOKEN>` 的最小 apiserver。"""

    hits: list[tuple[str, str]] = []  # (path, Authorization)

    def do_GET(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler 的命名
        auth = self.headers.get("Authorization", "")
        type(self).hits.append((self.path, auth))
        if auth != f"Bearer {TOKEN}":
            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/version"):
            body = VERSION
        elif self.path.startswith("/api/v1/nodes"):
            body = NODE_LIST
        elif self.path.startswith("/api/v1/pods"):
            body = POD_LIST
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args) -> None:  # 测试输出保持干净
        pass


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _serve(app: FastAPI, port: int):
    import uvicorn

    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(200):
        if server.started:
            return server
        threading.Event().wait(0.05)
    server.should_exit = True
    raise RuntimeError("uvicorn did not start")


class _Client:
    """带 cookie 的极简 HTTP 客户端 —— 登录会发 Set-Cookie，后面每个请求要带上。"""

    def __init__(self, port: int) -> None:
        self._base = f"http://127.0.0.1:{port}"
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar())
        )

    def post(self, path: str, payload: dict):
        return self._send(
            urllib.request.Request(
                self._base + path,
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
        )

    def get(self, path: str):
        return self._send(urllib.request.Request(self._base + path))

    def _send(self, req):
        try:
            with self._opener.open(req, timeout=15) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            body = e.read()[:600].decode(errors="replace")
            try:
                return e.code, json.loads(body)
            except json.JSONDecodeError:
                return e.code, body


@pytest.fixture
def live(monkeypatch):
    """真 uvicorn + 真假 apiserver，登录方式只配 `credentials`。"""
    _FakeApiServer.hits = []
    api = ThreadingHTTPServer(("127.0.0.1", 0), _FakeApiServer)
    threading.Thread(target=api.serve_forever, daemon=True).start()
    api_url = f"http://127.0.0.1:{api.server_address[1]}"

    # 明文 http：这台测试的假 apiserver 没有 TLS。生产走 https 的路径由
    # `test_auth_credentials_plugin.py` 里的裸 http 闸与 insecure 开关覆盖。
    #
    # 用环境变量而不是 monkeypatch 一个 Settings 实例：`get_settings` 被各模块
    # 按名字 import 过（`from ... import get_settings`），换函数对象只能换掉
    # 一部分模块手上的那份，剩下的仍读旧值。env + 清缓存对所有模块一致。
    monkeypatch.setenv("AUTH_PROVIDERS", "credentials")
    monkeypatch.setenv("CREDENTIALS_ALLOW_HTTP", "true")
    get_settings.cache_clear()

    from app.infrastructure.auth import session as session_store
    from app.main import create_app

    session_store._sessions.clear()
    app = create_app()
    port = _free_port()
    server = _serve(app, port)
    try:
        yield port, api_url
    finally:
        server.should_exit = True
        session_store._sessions.clear()
        api.shutdown()
        api.server_close()
        # 客户端池是进程级单例：这里缓存的 (session, 127.0.0.1:port) 会在
        # `test_stale_context_live` 那个「池里没有坏 context」的断言里现形。
        from app.infrastructure.k8s.client.pool import get_pool

        get_pool().reload()
        get_settings.cache_clear()


def test_server_token_login_reaches_the_cluster(live):
    """这一格登录方式的正经用法：地址 + token，然后真的读到节点。"""
    port, api_url = live
    c = _Client(port)

    status, body = c.post(
        "/api/v1/auth/login",
        {
            "provider": "credentials",
            "fields": {"server": api_url, "bearer_token": TOKEN},
        },
    )
    assert status == 200, body
    assert body["ok"] is True
    clusters = body["kube_clusters"]
    assert len(clusters) == 1, clusters
    context = clusters[0]

    status, body = c.post("/api/v1/auth/cluster", {"cluster": context})
    assert status == 200, body

    status, nodes = c.get(f"/api/v1/nodes?context={context}")
    assert status == 200, nodes
    assert [n["name"] for n in nodes] == ["node-a"]
    # Pod 计数来自同一个会话的 Pod 读 —— 两条链都得通。
    assert nodes[0]["pod_count"] == 1

    # 假 apiserver 认的就是表单里那个 token：登录 probe、读节点都带着它。
    assert _FakeApiServer.hits, "apiserver 一次都没被请求到"
    assert all(auth == f"Bearer {TOKEN}" for _p, auth in _FakeApiServer.hits), (
        f"有请求没带 token: {_FakeApiServer.hits}"
    )
    paths = [p for p, _a in _FakeApiServer.hits]
    assert any(p.startswith("/version") for p in paths), paths
    assert any(p.startswith("/api/v1/nodes") for p in paths), paths


def test_a_wrong_token_fails_at_login_not_silently(live):
    """token 不对要在登录那一刻 401，而不是放进去之后每个页面都空着。"""
    port, api_url = live
    c = _Client(port)

    status, body = c.post(
        "/api/v1/auth/login",
        {
            "provider": "credentials",
            "fields": {"server": api_url, "bearer_token": "not-the-token"},
        },
    )
    assert status == 401, body
    assert body["detail"]["code"] == "invalid_credentials"

    # 失败不留会话：紧接着读节点应当是 401（未登录），不是 200 空列表。
    status, _ = c.get("/api/v1/nodes")
    assert status == 401


def test_the_login_page_offers_this_method(live):
    """登录页那一格必须真的存在 —— 前端的 tab 是按 /auth/status 的 providers 画的。"""
    port, _api_url = live
    status, body = _Client(port).get("/api/v1/auth/status")
    assert status == 200
    ids = [p["id"] for p in body["providers"]]
    assert "credentials" in ids, body
    fields = {f["name"] for f in body["providers"][ids.index("credentials")]["fields"]}
    assert {"kubeconfig", "server", "bearer_token", "cluster_user", "cluster_password"} <= fields


def test_a_pasted_kubeconfig_reaches_the_cluster_too(live):
    """同一格里的另一种填法：粘贴 kubeconfig，走的也是同一条会话链。"""
    port, api_url = live
    c = _Client(port)

    kubeconfig = (
        "apiVersion: v1\nkind: Config\n"
        "clusters:\n- cluster:\n"
        f"    server: {api_url}\n  name: prod\n"
        f"users:\n- name: u\n  user:\n    token: {TOKEN}\n"
        "contexts:\n- context:\n    cluster: prod\n    user: u\n  name: admin@prod\n"
        "current-context: admin@prod\n"
    )
    status, body = c.post(
        "/api/v1/auth/login",
        {"provider": "credentials", "fields": {"kubeconfig": kubeconfig}},
    )
    assert status == 200, body
    assert body["kube_clusters"] == ["admin@prod"]

    assert c.post("/api/v1/auth/cluster", {"cluster": "admin@prod"})[0] == 200
    status, nodes = c.get("/api/v1/nodes?context=admin%40prod")
    assert status == 200, nodes
    assert [n["name"] for n in nodes] == ["node-a"]
