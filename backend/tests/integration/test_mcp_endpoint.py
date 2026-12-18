"""`POST /mcp` —— 只读 MCP 端点的契约。

这里钉住的是**协议面与权限面**，不是每个工具的返回值（那些在各自的用例测试
里已经测过）。四件事必须成立：

1. 握手能成：`initialize` 回协商后的版本、能力、serverInfo；
2. `tools/list` 只列读能力，**一个写动词都没有**；
3. 未授权的工具调用得到 `isError: true` + 明确的 `missing permission`，
   而不是空结果（空结果会让模型说「集群里没有」）；
4. 拖错参数名 / 坏 JSON / 不认识的工具，各自得到对的错误档位。
"""
from __future__ import annotations

import re
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app.application.use_cases.permissions import PermissionUseCases
from app.domain.entities.resources import (
    Container,
    K8sEvent,
    LogEntry,
    Namespace,
    Node,
    Pod,
)
from app.domain.value_objects.permissions import ROLE_VIEWER
from app.domain.value_objects.primitives import LabelSelector, ResourceRef
from app.interface.api.v1.dependencies import k8s_repo, permission_uc
from app.main import app
from tests.fakes import FakePermissionRepo

MCP = "/mcp"
WRITE_VERBS = ("delete", "create", "patch", "replace", "apply", "scale", "restart", "update", "remove", "write")


class FakeK8s:
    """Every list method the tools call, with one healthy object each."""

    def __init__(self) -> None:
        self.pods = [
            Pod(name="p1", namespace="default", phase="Running", node="n1",
                pod_ip="10.0.0.1", age_seconds=60, created_at=None,
                containers=[Container(name="app", image="nginx:1.25", ready=True,
                                      state="running", restart_count=0)]),
        ]
        self.namespaces = [Namespace(name="default", status="Active", labels={}, age_seconds=3600)]
        self.nodes = [Node(name="n1", status="Ready", roles=("worker",),
                           kubelet_version="v1.30", os_image="Ubuntu",
                           cpu_capacity="4", memory_capacity="8Gi",
                           cpu_allocatable="3", memory_allocatable="7Gi",
                           pod_count=1, age_seconds=86400)]
        self.events = [K8sEvent(
            name="e1", namespace="default", type="Warning", reason="BackOff",
            message="oops", involved_kind="Pod", involved_name="p1", count=2,
            first_seen="2024-01-01T00:00:00Z", last_seen="2024-01-01T00:00:00Z",
        )]
        self.log_lines = ["INFO ready", "ERROR token=ghp_abcdefghijklmnopqrstuvwxyz0123456789"]

    async def list_clusters(self): return []
    def current_cluster(self): return "default"
    async def list_namespaces(self, cluster): return self.namespaces
    async def list_pods(self, cluster, namespace, label_selector: LabelSelector, search, status):
        return self.pods
    async def get_pod(self, ref: ResourceRef): return self.pods[0]
    async def list_events(self, cluster, namespace, involved_name, limit): return self.events
    async def list_nodes(self, cluster): return self.nodes
    async def list_services(self, cluster, namespace): return []
    async def list_workloads(self, cluster, namespace, kind): return []
    async def list_ingresses(self, cluster, namespace): return []
    async def list_pvcs(self, cluster, namespace): return []
    async def list_hpas(self, cluster, namespace): return []
    async def read_check_snapshot(self, cluster, namespace):
        from app.domain.entities.checks import ClusterSnapshot

        return ClusterSnapshot()

    async def read_logs(self, ref, container, tail_lines, since, previous=False):
        return [LogEntry(timestamp="", content=l, container=container or "")
                for l in self.log_lines[:tail_lines]]

    def stream_logs(self, ref, container, tail_lines, stop_event=None) -> Iterator[LogEntry]:
        return iter([])


def _repo_with(role: str | None) -> FakePermissionRepo:
    r = FakePermissionRepo()
    r.seed_builtin_roles()
    if role is not None:
        from app.domain.entities.permissions import AppUser

        r.users["dev"] = AppUser(id=1, username="dev", roles=(role,))
    return r


@pytest.fixture
def client():
    k8s = FakeK8s()

    def _override() -> TestClient:
        app.dependency_overrides[k8s_repo] = lambda: k8s
        return TestClient(app)

    app.dependency_overrides[permission_uc] = lambda: PermissionUseCases(
        _repo_with(None), cache_ttl=0,
    )
    yield _override
    app.dependency_overrides.clear()


@pytest.fixture
def viewer_client():
    """A caller holding only the viewer role."""
    k8s = FakeK8s()
    app.dependency_overrides[k8s_repo] = lambda: k8s
    app.dependency_overrides[permission_uc] = lambda: PermissionUseCases(
        _repo_with(ROLE_VIEWER), cache_ttl=0,
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def _rpc(client: TestClient, method: str, params: dict | None = None, **kw):
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    return client.post(MCP, json=body, **kw)


# ── handshake ─────────────────────────────────────────────────────────────
def test_initialize_negotiates_a_supported_protocol_version(client):
    r = _rpc(client(), "initialize", {
        "protocolVersion": "2025-11-25", "capabilities": {},
        "clientInfo": {"name": "t", "version": "1"},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["jsonrpc"] == "2.0"
    result = body["result"]
    assert result["protocolVersion"] in ("2025-11-25", "2025-06-18", "2025-03-26")
    assert "tools" in result["capabilities"]
    assert result["serverInfo"]["name"]
    assert result["serverInfo"]["version"]
    assert "read-only" in result["instructions"].lower()


def test_an_unknown_protocol_version_falls_back_to_the_server_latest(client):
    r = _rpc(client(), "initialize", {"protocolVersion": "1999-01-01"})
    assert r.json()["result"]["protocolVersion"] == "2025-11-25"


def test_an_unsupported_protocol_version_header_is_a_400(client):
    r = client().post(
        MCP,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"MCP-Protocol-Version": "1999-01-01"},
    )
    assert r.status_code == 400


def test_a_notification_gets_202_with_no_body(client):
    r = client().post(MCP, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert r.status_code == 202
    assert r.text == ""


# ── tools/list ────────────────────────────────────────────────────────────
def test_tools_list_returns_tools_with_input_schema(client):
    body = _rpc(client(), "tools/list").json()
    tools = body["result"]["tools"]
    assert len(tools) >= 8
    for t in tools:
        assert t["name"]
        assert t["description"]
        assert t["inputSchema"]["type"] == "object"
        assert "additionalProperties" in t["inputSchema"]


def test_no_tool_name_carries_a_write_verb(client):
    """只读是产品边界 —— 工具清单里一个写动词都没有。"""
    body = _rpc(client(), "tools/list").json()
    names = [t["name"] for t in body["result"]["tools"]]
    for name in names:
        lowered = name.lower()
        for verb in WRITE_VERBS:
            assert verb not in lowered, f"tool {name!r} looks like a write: {verb}"
    # 也不能只有说明里写着写。
    for t in body["result"]["tools"]:
        assert t.get("annotations", {}).get("readOnlyHint") is True


def test_tools_cover_the_read_surface(client):
    names = {t["name"] for t in _rpc(client(), "tools/list").json()["result"]["tools"]}
    for expected in (
        "cluster_overview", "list_pods", "get_pod", "list_workloads",
        "list_services", "list_ingresses", "list_pvcs", "list_hpas",
        "run_checks", "list_events", "list_nodes", "list_namespaces",
        "read_pod_logs",
    ):
        assert expected in names, expected


# ── tools/call: happy path ────────────────────────────────────────────────
def test_calling_a_tool_returns_content_and_structured_content(client):
    r = _rpc(client(), "tools/call", {"name": "list_pods", "arguments": {}})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["isError"] is False
    assert result["content"][0]["type"] == "text"
    assert result["structuredContent"]["total"] == 1
    assert result["structuredContent"]["items"][0]["name"] == "p1"


def test_read_pod_logs_masks_credentials_server_side(client):
    """日志离开后端之前已经遮蔽 —— 这条不能只在界面上做。"""
    r = _rpc(client(), "tools/call", {
        "name": "read_pod_logs",
        "arguments": {"namespace": "default", "name": "p1"},
    })
    result = r.json()["result"]
    assert result["isError"] is False
    structured = result["structuredContent"]
    assert structured["redacted_count"] >= 1
    joined = " ".join(i["content"] for i in structured["items"])
    assert "ghp_" not in joined, "token should have been masked before leaving the server"
    assert "***" in joined


def test_tool_errors_are_reported_inside_the_result(client):
    """缺必填参数 → result 里 isError，不是协议级 error。

    模型要能看见「我参数写错了」才会自己改；协议级错误它看不到。
    """
    r = _rpc(client(), "tools/call", {"name": "get_pod", "arguments": {"namespace": "default"}})
    body = r.json()
    assert "error" not in body
    result = body["result"]
    assert result["isError"] is True
    assert result["structuredContent"]["error"]["code"] == "invalid_arguments"


def test_an_unknown_tool_is_a_protocol_error(client):
    """找不到工具是协议级错误（规范明确要求）—— 那不属于模型能改的事。"""
    body = _rpc(client(), "tools/call", {"name": "no_such_tool", "arguments": {}}).json()
    assert body["error"]["code"] == -32602


def test_an_unknown_method_is_a_protocol_error(client):
    body = _rpc(client(), "nope/whatever").json()
    assert body["error"]["code"] == -32601


def test_bad_json_is_a_parse_error(client):
    r = client().post(MCP, content=b"{not json", headers={"content-type": "application/json"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == -32700


def test_a_batch_array_is_rejected(client):
    """一次 POST 只带一条消息 —— 数组不是合法输入。"""
    r = client().post(MCP, json=[{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}])
    assert r.status_code == 400


# ── permissions ───────────────────────────────────────────────────────────
def test_an_unauthorized_caller_is_denied_inside_the_result(viewer_client):
    """viewer 没有 pods.logs —— 调用要明确拒绝，不是回一个空列表。"""
    body = _rpc(viewer_client, "tools/call", {
        "name": "read_pod_logs",
        "arguments": {"namespace": "default", "name": "p1"},
    }).json()
    result = body["result"]
    assert result["isError"] is True
    err = result["structuredContent"]["error"]
    assert err["code"] == "forbidden"
    assert "pods.logs" in err["message"]


def test_a_viewer_can_still_call_the_tools_it_holds(viewer_client):
    body = _rpc(viewer_client, "tools/call", {"name": "list_pods", "arguments": {}}).json()
    assert body["result"]["isError"] is False


def test_every_tool_declares_a_permission_that_exists():
    """工具的权限码必须是 catalog 里的真码 —— 拼错等于永远拒绝。"""
    from app.domain.value_objects.permissions import PERMISSION_CODES
    from app.interface.api.mcp.tools import TOOLS

    for tool in TOOLS:
        assert tool.permission in PERMISSION_CODES, f"{tool.name} → {tool.permission}"


def test_the_tool_table_has_no_write_permission():
    """没有任何一个工具的权限码是 *.write / *.manage。"""
    from app.interface.api.mcp.tools import TOOLS

    for tool in TOOLS:
        assert not tool.permission.endswith(".write"), tool.name
        assert not tool.permission.endswith(".manage"), tool.name


def test_origin_header_is_validated(client):
    """规范要求：Origin 存在且不合法 → 403（防 DNS rebinding）。"""
    r = client().post(
        MCP,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Origin": "http://evil.example"},
    )
    assert r.status_code == 403


def test_no_origin_header_is_fine(client):
    """非浏览器客户端不带 Origin —— 那不是攻击面。"""
    r = _rpc(client(), "tools/list")
    assert r.status_code == 200


# ── 未认证被挡 ─────────────────────────────────────────────────────────────
def test_an_unauthenticated_caller_is_refused(monkeypatch):
    # `is_open_mode` is imported BY NAME into the router module, so patching the
    # settings module would leave the router's own reference pointing at the
    # original. Patch the reference the router actually calls.
    from app.interface.api.mcp import router as mcp_router

    monkeypatch.setattr(mcp_router, "is_open_mode", lambda: False)
    client = TestClient(app)
    r = _rpc(client, "tools/list")
    assert r.status_code == 401


def test_the_route_is_not_in_the_openapi_schema():
    """`/mcp` 不进 OpenAPI —— it is not an HTTP API surface the SPA calls."""
    from app.main import create_app

    schema = create_app().openapi()
    assert "/mcp" not in schema["paths"]
