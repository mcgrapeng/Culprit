"""`POST /mcp` —— 只读 MCP 服务端（Streamable HTTP，无状态）。

## 端点挂在哪儿

`/mcp`，不是 `/api/v1/mcp`。那是 MCP 规范约定的路径（客户端默认就找它），
而这里的「约定」不是随意的：接入一个客户端时，用户要填的就是这一行 URL。
挂在 API 版本前缀下面会让每一个接入方都要多写一段。

它仍然在 `include_router(v1_router)` 之后、`mount_frontend` 之前注册，所以
SPA 的 `/{full_path:path}` 回退碰不到它。

## 无状态：不发 `Mcp-Session-Id`

规范里 session 是**可选的** —— 服务端不发，客户端就不带。这里确实没有
每会话状态可存：身份来自 cookie 或 Bearer，kubeconfig 来自 session 对象，
两者都在请求里就能解析。为了一个可选的握手段而养一张会话表（还得管过期
和清理）换不来任何东西，所以不发。

## 鉴权是同一个解析器

`current_session` 与 HTTP 路由调用的是同一个函数。所以「谁能让 agent 读
什么」与「谁能在界面上看什么」是同一份定义 —— 不会出现界面不给看、MCP
却给读的旁门。

权限本身不在 Culprit 里分档：它是个自托管单用户工具，读得到什么由集群
自己的 RBAC / Teleport 角色决定。集群拒绝时得到的就是工具执行错误
（`isError: true`）而不是空结果：模型要看得见「被挡住了」，否则它会
把「被挡住」当成「集群里没有」。

## Origin 校验

规范要求：`Origin` 存在且不合法时 403（防 DNS rebinding —— 一个网页可以
让浏览器去连 localhost 上的 MCP 端点）。这里的判据与 CORS 配置同源：
`cors_list` 里的、匹配 `cors_origin_regex` 的，或者与请求 Host 同源的
都放行。没有 Origin 头的（非浏览器客户端）直接放行。
"""
from __future__ import annotations

import inspect
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, params
from fastapi.responses import JSONResponse
from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import RequestError

from app.application.use_cases.access import AccessUseCases
from app.application.use_cases.checks import ChecksUseCases
from app.application.use_cases.dashboard import DashboardUseCases
from app.application.use_cases.events import EventUseCases
from app.application.use_cases.logs import LogUseCases
from app.application.use_cases.namespaces import NamespaceUseCases
from app.application.use_cases.nodes import NodeUseCases
from app.application.use_cases.pods import PodUseCases
from app.application.use_cases.services import ServiceUseCases
from app.application.use_cases.workloads import WorkloadUseCases
from app.infrastructure.auth import session as session_store
from app.infrastructure.config.settings import get_settings, is_open_mode
from app.interface.api.mcp import protocol
from app.interface.api.mcp.tools import TOOLS, TOOLS_BY_NAME, McpToolbox
from app.interface.api.v1.dependencies import (
    access_uc,
    checks_uc,
    dashboard_uc,
    event_uc,
    log_uc,
    namespace_uc,
    node_uc,
    pod_uc,
    service_uc,
    workload_uc,
)

router = APIRouter(tags=["mcp"])

SERVER_NAME = "culprit"


def _version() -> str:
    """The app version, from the one place it is declared (`create_app`)."""
    from app.main import app as _app

    return str(_app.version)


_INSTRUCTIONS = (
    "Culprit is a read-only Kubernetes console. Every tool here is read-only: "
    "there is no restart, scale, delete or apply. Verdicts (tone/issue) are "
    "computed by the backend and are the same ones the UI shows. A field "
    "whose value is null could not be read — it does not mean zero. Log lines "
    "are masked for suspected credentials before they leave the server; "
    "redacted_count says how many places were masked."
)


def _origin_allowed(request: Request) -> bool:
    """Validate the `Origin` header per the MCP security note.

    No Origin header (a non-browser client) is fine. With one, it must be a
    configured CORS origin, match the CORS regex, or be same-origin with the
    request's Host.
    """
    origin = request.headers.get("origin")
    if not origin:
        return True
    s = get_settings()
    if origin in s.cors_list:
        return True
    if s.cors_origin_regex:
        try:
            if re.match(s.cors_origin_regex, origin):
                return True
        except re.error:
            pass
    host = request.headers.get("host", "")
    return bool(host) and origin in (f"http://{host}", f"https://{host}")


def _authenticated(request: Request) -> bool:
    """Mirror of `require_auth`: Bearer token, session cookie, or open mode."""
    s = get_settings()
    import secrets

    header = request.headers.get("authorization", "")
    if s.api_token and secrets.compare_digest(header, f"Bearer {s.api_token}"):
        return True
    if session_store.get_session(request.cookies.get(session_store.COOKIE_NAME)) is not None:
        return True
    return is_open_mode()


def _jsonrpc(payload: dict[str, Any], status: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status, content=payload)


def _toolbox(
    pods: PodUseCases,
    services: ServiceUseCases,
    workloads: WorkloadUseCases,
    access: AccessUseCases,
    checks: ChecksUseCases,
    events: EventUseCases,
    nodes: NodeUseCases,
    namespaces: NamespaceUseCases,
    logs: LogUseCases,
    dashboard: DashboardUseCases,
) -> McpToolbox:
    return McpToolbox(
        pods=pods, services=services, workloads=workloads, access=access,
        checks=checks, events=events, nodes=nodes, namespaces=namespaces,
        logs=logs, dashboard=dashboard,
    )


def _resolve_dependency(fn, request: Request):
    """Resolve a FastAPI dependency function outside the signature.

    The MCP route cannot declare `Depends(pod_uc)` etc. in its signature:
    FastAPI would resolve them BEFORE the handler runs, so `initialize`,
    `tools/list` and `ping` would fail with a plain HTTP 409 whenever no
    cluster is selected, and auth failures would bypass the JSON-RPC error
    envelope. Resolving lazily here keeps the handshake cluster-free while
    still honouring `app.dependency_overrides` in tests.
    """
    target = request.app.dependency_overrides.get(fn, fn)
    sig = inspect.signature(target)
    kwargs: dict[str, Any] = {}
    for name, p in sig.parameters.items():
        if isinstance(p.default, params.Depends):
            kwargs[name] = _resolve_dependency(p.default.dependency, request)
        elif name == "request":
            kwargs[name] = request
        else:
            raise RuntimeError(f"cannot resolve MCP dependency parameter {name!r}")
    return target(**kwargs)


def _toolbox_for(request: Request) -> McpToolbox:
    return _toolbox(
        _resolve_dependency(pod_uc, request),
        _resolve_dependency(service_uc, request),
        _resolve_dependency(workload_uc, request),
        _resolve_dependency(access_uc, request),
        _resolve_dependency(checks_uc, request),
        _resolve_dependency(event_uc, request),
        _resolve_dependency(node_uc, request),
        _resolve_dependency(namespace_uc, request),
        _resolve_dependency(log_uc, request),
        _resolve_dependency(dashboard_uc, request),
    )


@router.post("/mcp", include_in_schema=False)
async def mcp_endpoint(request: Request):
    if not _origin_allowed(request):
        return _jsonrpc(
            protocol.error_response(
                None, protocol.INVALID_REQUEST, "origin not allowed",
            ),
            status=403,
        )
    if not _authenticated(request):
        # 401 with a JSON-RPC error body: a client that speaks MCP should see
        # the protocol shape, and a human curl should see "unauthorized".
        return _jsonrpc(
            protocol.error_response(None, protocol.INVALID_REQUEST, "未认证，请先登录"),
            status=401,
        )
    header_version = request.headers.get("mcp-protocol-version")
    if not protocol.header_version_supported(header_version):
        return _jsonrpc(
            protocol.error_response(
                None, protocol.INVALID_PARAMS,
                f"unsupported MCP-Protocol-Version: {header_version}",
            ),
            status=400,
        )

    raw = await request.body()
    msg = protocol.parse_message(raw)
    if msg is None:
        return _jsonrpc(
            protocol.error_response(None, protocol.PARSE_ERROR, "invalid JSON-RPC 2.0 message"),
            status=400,
        )

    if protocol.is_notification(msg):
        # 202 + empty body: the client knows the notification was accepted.
        return Response(status_code=202)

    msg_id = msg.get("id")
    method = str(msg.get("method") or "")
    params = msg.get("params") or {}
    if not isinstance(params, dict):
        return _jsonrpc(
            protocol.error_response(msg_id, protocol.INVALID_PARAMS, "params must be an object"),
        )

    if method == "initialize":
        requested = params.get("protocolVersion")
        return _jsonrpc(protocol.result_response(msg_id, {
            "protocolVersion": protocol.negotiate_version(
                requested if isinstance(requested, str) else None,
            ),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": _version()},
            "instructions": _INSTRUCTIONS,
        }))

    if method == "ping":
        return _jsonrpc(protocol.result_response(msg_id, {}))

    if method == "tools/list":
        return _jsonrpc(protocol.result_response(msg_id, {
            "tools": [t.describe() for t in TOOLS],
        }))

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return _jsonrpc(protocol.error_response(
                msg_id, protocol.INVALID_PARAMS, "tools/call needs name and arguments",
            ))
        tool = TOOLS_BY_NAME.get(name)
        if tool is None:
            # 「找不到工具」是协议级错误（规范明确说这不该塞进 result）。
            return _jsonrpc(protocol.error_response(
                msg_id, protocol.INVALID_PARAMS, f"unknown tool: {name}",
            ))

        try:
            toolbox = _toolbox_for(request)
            structured = await tool.handler(toolbox, arguments)
        except ValueError as e:
            return _jsonrpc(protocol.result_response(msg_id, protocol.tool_error(
                "invalid_arguments", str(e),
            )))
        except ApiException as e:
            code = "forbidden" if e.status in (401, 403) else (
                "not_found" if e.status == 404 else "api_error"
            )
            return _jsonrpc(protocol.result_response(msg_id, protocol.tool_error(
                code, f"kubernetes API returned {e.status} {e.reason or ''}".strip(),
            )))
        except RequestError:
            return _jsonrpc(protocol.result_response(msg_id, protocol.tool_error(
                "timeout", "kubernetes API did not answer in time",
            )))
        except HTTPException as e:
            # 会话还没选集群（409）、凭证不可用（503）—— 都是工具执行层面的失败。
            return _jsonrpc(protocol.result_response(msg_id, protocol.tool_error(
                "unavailable", str(e.detail),
            )))
        except Exception as e:  # noqa: BLE001 — 一个工具炸了不该让整条连接崩
            return _jsonrpc(protocol.result_response(msg_id, protocol.tool_error(
                "internal_error", f"{type(e).__name__}: {e}",
            )))
        return _jsonrpc(protocol.result_response(msg_id, protocol.tool_result(structured)))

    return _jsonrpc(protocol.error_response(
        msg_id, protocol.METHOD_NOT_FOUND, f"unknown method: {method}",
    ))
