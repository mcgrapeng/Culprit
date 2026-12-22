"""本机 HTTP 桥：状态码与响应体要原样到 Kubernetes SDK，写请求到不了会话。

分三层钉：
  1. 纯解析 —— 会话里回来的那条 HTTP 响应怎么拆；
  2. 桥本身 —— 只认一个 Bearer、只放行 GET、通道坏了要 502 而不是假 200；
  3. 真 SDK —— 用合成出来的 kubeconfig 让 `kubernetes` SDK 走一遍桥。
"""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from culprit_auth_jumpserver.bridge import (
    BridgeError,
    BridgeSession,
    parse_http_response,
    synth_kubeconfig,
)

TOKEN = "bridge-secret-token"


class StubChannel:
    def __init__(self, responder=None) -> None:
        self.calls: list[str] = []
        self.closed = False
        self.responder = responder or (lambda path: (200, {"content-type": "application/json"}, b"{}"))

    def request(self, path: str, *, timeout: float = 60.0):
        self.calls.append(path)
        return self.responder(path)

    def close(self) -> None:
        self.closed = True


def test_parse_http_response_splits_status_headers_and_body():
    raw = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}"
    status, headers, body = parse_http_response(raw)
    assert status == 200
    assert headers["content-type"] == "application/json"
    assert body == b"{}"


def test_content_length_trims_trailing_bytes():
    raw = b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 5\r\n\r\nhelloEXTRA"
    _status, _headers, body = parse_http_response(raw)
    assert body == b"hello"


def test_chunked_responses_are_dechunked():
    raw = (
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Type: application/json\r\n\r\n"
        b"4\r\n{\"a\"\r\n2\r\n:1\r\n1\r\n}\r\n0\r\n\r\n"
    )
    status, _headers, body = parse_http_response(raw)
    assert status == 200
    assert body == b'{"a":1}'


def test_a_response_without_a_body_keeps_its_status():
    raw = b"HTTP/1.1 204 No Content\r\nContent-Length: 0\r\n\r\n"
    status, _headers, body = parse_http_response(raw)
    assert status == 204
    assert body == b""


def test_garbage_is_a_bridge_error_not_a_fake_status():
    with pytest.raises(BridgeError):
        parse_http_response(b"not http at all")
    with pytest.raises(BridgeError):
        parse_http_response(b"HTTP/1.1 200 OK\r\n")  # 没有头体分隔


def test_synth_kubeconfig_round_trips_through_the_kubernetes_sdk(tmp_path: Path):
    from kubernetes import client, config

    yaml, context = synth_kubeconfig("http://127.0.0.1:41234", TOKEN, "prod-cluster")
    path = tmp_path / "kubeconfig.yaml"
    path.write_bytes(yaml)

    contexts, current = config.list_kube_config_contexts(config_file=str(path))
    assert [c["name"] for c in contexts] == ["prod-cluster"]
    assert current["name"] == "prod-cluster"
    assert current["context"]["cluster"] == "culprit-jumpserver"

    cfg = client.Configuration()
    config.load_kube_config(config_file=str(path), context=context, client_configuration=cfg)
    assert cfg.host == "http://127.0.0.1:41234"
    assert cfg.api_key["BearerToken"] == f"Bearer {TOKEN}"


def test_a_context_name_with_quotes_cannot_forge_yaml_keys(tmp_path: Path):
    yaml, context = synth_kubeconfig("http://127.0.0.1:1", TOKEN, 'x"\nusers: []\n#')
    path = tmp_path / "kubeconfig.yaml"
    path.write_bytes(yaml)
    from kubernetes import config
    contexts, current = config.list_kube_config_contexts(config_file=str(path))
    assert [c["name"] for c in contexts] == [context]
    assert current["name"] == context


# ── 桥本身 ───────────────────────────────────────────────────────────

@pytest.fixture()
def bridge():
    channel = StubChannel()
    session = BridgeSession(channel, TOKEN)
    port = session.start()
    try:
        yield session, channel, port
    finally:
        session.close()


def test_the_bridge_forwards_a_get_and_passes_status_and_content_type_through(bridge):
    session, channel, port = bridge

    def responder(path: str):
        if path == "/api/v1/namespaces":
            return 200, {"content-type": "application/json"}, json.dumps({"items": []}).encode()
        return 403, {"content-type": "application/json"}, b'{"kind":"Status","code":403,"message":"forbidden"}'

    channel.responder = responder
    with httpx.Client(base_url=f"http://127.0.0.1:{port}") as http:
        ok = http.get("/api/v1/namespaces", headers={"Authorization": f"Bearer {TOKEN}"})
        assert ok.status_code == 200
        assert ok.headers["content-type"].startswith("application/json")
        assert ok.json() == {"items": []}

        denied = http.get(
            "/api/v1/namespaces/x/pods", headers={"Authorization": f"Bearer {TOKEN}"},
        )
        assert denied.status_code == 403
        assert denied.json()["code"] == 403
    assert channel.calls == ["/api/v1/namespaces", "/api/v1/namespaces/x/pods"]


def test_the_bridge_refuses_requests_without_its_bearer(bridge):
    _session, channel, port = bridge
    with httpx.Client(base_url=f"http://127.0.0.1:{port}") as http:
        assert http.get("/api/v1/namespaces").status_code == 401
        assert http.get(
            "/api/v1/namespaces", headers={"Authorization": "Bearer wrong"},
        ).status_code == 401
    assert channel.calls == []


def test_the_bridge_never_forwards_a_write_method(bridge):
    _session, channel, port = bridge
    with httpx.Client(base_url=f"http://127.0.0.1:{port}") as http:
        headers = {"Authorization": f"Bearer {TOKEN}"}
        for method in ("post", "put", "patch", "delete"):
            resp = http.request(
                method.upper(), "/api/v1/namespaces/default/pods/x", headers=headers, json={},
            )
            assert resp.status_code == 405
    assert channel.calls == []


def test_a_broken_channel_is_a_502_not_an_empty_cluster(bridge):
    _session, channel, port = bridge

    def responder(_path: str):
        raise BridgeError("KoKo 会话已结束")

    channel.responder = responder
    with httpx.Client(base_url=f"http://127.0.0.1:{port}") as http:
        resp = http.get("/api/v1/namespaces", headers={"Authorization": f"Bearer {TOKEN}"})
        assert resp.status_code == 502
        assert "KoKo 会话已结束" in resp.json()["message"]


def test_the_real_kubernetes_sdk_reads_through_the_bridge(tmp_path: Path):
    import kubernetes
    from kubernetes import client, config

    def responder(path: str):
        if path == "/api/v1/namespaces":
            body = {"kind": "NamespaceList", "apiVersion": "v1", "items": [
                {"metadata": {"name": "prod", "uid": "u1"}},
            ]}
            return 200, {"content-type": "application/json"}, json.dumps(body).encode()
        return 403, {"content-type": "application/json"}, json.dumps({
            "kind": "Status", "apiVersion": "v1", "status": "Failure",
            "message": "pods is forbidden", "reason": "Forbidden", "code": 403,
        }).encode()

    channel = StubChannel(responder)
    session = BridgeSession(channel, TOKEN)
    port = session.start()
    try:
        yaml, context = synth_kubeconfig(f"http://127.0.0.1:{port}", TOKEN, "prod")
        path = tmp_path / "kubeconfig.yaml"
        path.write_bytes(yaml)
        cfg = client.Configuration()
        config.load_kube_config(config_file=str(path), context=context, client_configuration=cfg)
        api = client.CoreV1Api(client.ApiClient(configuration=cfg))

        namespaces = api.list_namespace()
        assert [n.metadata.name for n in namespaces.items] == ["prod"]

        with pytest.raises(kubernetes.client.exceptions.ApiException) as ei:
            api.list_namespaced_pod(namespace="prod")
        assert ei.value.status == 403
        assert ei.value.reason == "Forbidden"
    finally:
        session.close()


# ── 会话里的那条命令（框协议） ──────────────────────────────────────

def _fake_shell(monkeypatch, responder):
    """把 ShellChannel 的 SSH 打开换成一个按框作答的假 shell。"""
    import asyncio
    import base64
    import re

    from culprit_auth_jumpserver.bridge import ShellChannel

    class FakeChan:
        def __init__(self) -> None:
            self.queue: asyncio.Queue = asyncio.Queue()

        async def read(self, _n: int) -> bytes:
            return await self.queue.get()

        def write(self, data: bytes) -> None:
            cmd = data.decode()
            if "printf OK" in cmd:
                rid = re.search(r"__CULPRIT_S%s__\\n' ([0-9a-f]+)", cmd).group(1)
                self.queue.put_nowait(
                    f"\n__CULPRIT_S{rid}__\nOK\n__CULPRIT_E{rid}__\n".encode(),
                )
                return
            rid = re.search(r"__CULPRIT_S%s__\\n' ([0-9a-f]+)", cmd).group(1)
            raw = responder(cmd)
            blob = base64.b64encode(raw)
            self.queue.put_nowait(b"\n__CULPRIT_S" + rid.encode() + b"__\n" + blob
                                  + b"\n__CULPRIT_E" + rid.encode() + b"__\n")

        def close(self) -> None:
            self.queue.put_nowait(b"")

    async def fake_open(self) -> None:
        self._chan = FakeChan()
        self._loop.create_task(self._pump())

    monkeypatch.setattr(ShellChannel, "_open", fake_open)
    return ShellChannel(host="h", port=1, username="JMS-x", password="y")


def test_the_session_command_goes_through_kokos_proxy_with_the_bearer(monkeypatch):
    seen: list[str] = []

    def responder(cmd: str) -> bytes:
        seen.append(cmd)
        return (
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 12\r\n\r\n{\"items\":[]}"
        )

    channel = _fake_shell(monkeypatch, responder)
    channel.start()
    try:
        status, headers, body = channel.request("/api/v1/namespaces?limit=5")
    finally:
        channel.close()
    assert (status, body) == (200, b'{"items":[]}')
    assert headers["content-type"] == "application/json"
    cmd = seen[0]
    assert "openssl s_client -quiet -connect \"${KUBECTL_CLUSTER#https://}\"" in cmd
    assert 'printf \'GET %s HTTP/1.1\\r\\nHost: 127.0.0.1\\r\\nAuthorization: Bearer %s' in cmd
    assert "'/api/v1/namespaces?limit=5' \"$KUBECTL_TOKEN\"" in cmd
    assert "| base64 -w0" in cmd


def test_a_path_with_a_quote_is_refused_before_it_reaches_the_shell(monkeypatch):
    channel = _fake_shell(monkeypatch, lambda cmd: b"HTTP/1.1 200 OK\r\n\r\n")
    channel.start()
    try:
        with pytest.raises(BridgeError):
            channel.request("/api/v1/x'; rm -rf /")
    finally:
        channel.close()
