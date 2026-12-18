"""MCP 的 JSON-RPC 2.0 信封 —— 纯函数，不碰 FastAPI。

## 为什么手写而不是引 SDK

官方 `mcp` 包要进 `requirements.txt`（CI 只装那一份），而 MCP 的 Streamable
HTTP 传输在这里只用到三条：`initialize` 协商、`tools/list`、`tools/call`。
为这三条给默认安装引入一串传递依赖，代价与收益不成比例 —— 仓库对历史日志
后端也做过同一个选择（走普通 HTTP，不装客户端库）。

## 版本协商

客户端在 `initialize` 里报它支持的最新版本。服务端回自己要用那个版本：
**双方共同支持的最新一个**。一个都不认 → 回自己的最新版，由客户端决定
要不要断开（规范要求客户端断）。

`MCP-Protocol-Version` 请求头只在**后续**请求上出现；没带时规范说按
`2025-03-26` 理解（向后兼容的默认值）。

## 错误分两档

- **协议级错误**（JSON-RPC error）：请求本身坏了 —— JSON 解析不了、方法
  不认识、参数缺了必填项。这由 `error_response` 产出。
- **工具执行错误**（result 里 `isError: true`）：工具跑起来之后失败了
  （没有权限、pod 不存在）。**必须放在 result 里**，否则模型看不到发生过
  错误，也就无法自我修正 —— 这是规范特别强调的一条。
"""
from __future__ import annotations

import json
from typing import Any

#: 本服务端支持的协议版本，从新到旧。
SUPPORTED_VERSIONS: tuple[str, ...] = ("2025-11-25", "2025-06-18", "2025-03-26")

#: 客户端没带 `MCP-Protocol-Version` 头时的假定版本（规范指定的向后兼容值）。
DEFAULT_VERSION = "2025-03-26"

# JSON-RPC 2.0 的错误码。只列这里真会用到的几个。
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

#: JSON-RPC 通知（没有 `id`）在本端点只认这一类：会话已初始化。
NOTIFICATION_METHODS = frozenset({"notifications/initialized", "notifications/cancelled"})


def negotiate_version(client_requested: str | None) -> str:
    """选一个双方都支持的协议版本。

    客户端报的是它支持的最新版。我们选「它报的那些里我们没听过的」以外的
    最高一个 —— 实际上因为版本表只有三项，这里等价于：报的在表里就用它，
    不在就回我们的最新版。
    """
    if client_requested and client_requested in SUPPORTED_VERSIONS:
        return client_requested
    return SUPPORTED_VERSIONS[0]


def header_version_supported(header_value: str | None) -> bool:
    """`MCP-Protocol-Version` 头是否可接受。

    没带 → 可接受（规范说是 2025-03-26）。带了但不在表里 → 400。
    """
    if not header_value:
        return True
    return header_value in SUPPORTED_VERSIONS


def parse_message(raw: bytes | str) -> dict[str, Any] | None:
    """把请求体解析成一条 JSON-RPC 消息；坏 JSON 返回 None。

    规范说一次 POST 只带**一条**消息（不是批量数组）。批量请求是 2025 年
    早期版本的东西，现在不合法 —— 收到数组就当解析失败，比「猜它是批量」
    诚实。
    """
    try:
        data = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("jsonrpc") != "2.0":
        return None
    return data


def is_notification(msg: dict[str, Any]) -> bool:
    """没有 `id` 的是通知 —— 服务端不回响应体（HTTP 202）。"""
    return "id" not in msg and str(msg.get("method", "")).startswith("notifications/")


def result_response(msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def error_response(
    msg_id: Any, code: int, message: str, data: Any = None,
) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": err}


def tool_result(structured: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
    """把一个工具结果包成 MCP 的 `CallToolResult`。

    两份一起给：`content` 是模型读的那份文本（JSON 字符串），
    `structuredContent` 是程序读的结构化版本。只给文本，接入方就得再解析
    一遍自己刚拿到的东西。
    """
    return {
        "content": [
            {"type": "text", "text": json.dumps(structured, ensure_ascii=False, sort_keys=True)},
        ],
        "structuredContent": structured,
        "isError": is_error,
    }


def tool_error(code: str, message: str) -> dict[str, Any]:
    """工具执行失败的结果（**不是**协议级错误，理由见模块文档）。"""
    return tool_result({"error": {"code": code, "message": message}}, is_error=True)
