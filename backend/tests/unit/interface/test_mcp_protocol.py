"""MCP 协议层的纯函数 —— 版本协商、信封解析、错误分档。"""
from __future__ import annotations

import json

import pytest

from app.interface.api.mcp import protocol


class TestVersionNegotiation:
    def test_a_supported_version_is_echoed_back(self):
        assert protocol.negotiate_version("2025-06-18") == "2025-06-18"

    def test_the_latest_supported_version_is_echoed_back(self):
        assert protocol.negotiate_version("2025-11-25") == "2025-11-25"

    def test_an_unknown_version_falls_back_to_ours(self):
        # 客户端报一个我们不认识的新版本 —— 回我们的最新版，由它决定接不接。
        assert protocol.negotiate_version("2099-01-01") == protocol.SUPPORTED_VERSIONS[0]

    def test_none_falls_back_to_ours(self):
        assert protocol.negotiate_version(None) == protocol.SUPPORTED_VERSIONS[0]


class TestHeaderVersion:
    def test_no_header_is_accepted(self):
        # 规范：没带 MCP-Protocol-Version 时按向后兼容的默认值理解。
        assert protocol.header_version_supported(None) is True

    def test_a_supported_header_is_accepted(self):
        assert protocol.header_version_supported("2025-11-25") is True

    def test_an_unsupported_header_is_refused(self):
        assert protocol.header_version_supported("1999-01-01") is False


class TestParseMessage:
    def test_a_valid_request_parses(self):
        msg = protocol.parse_message(b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}')
        assert msg is not None
        assert msg["method"] == "tools/list"

    def test_bad_json_returns_none(self):
        assert protocol.parse_message(b"{nope") is None

    def test_missing_jsonrpc_version_returns_none(self):
        assert protocol.parse_message(b'{"id":1,"method":"tools/list"}') is None

    def test_wrong_jsonrpc_version_returns_none(self):
        assert protocol.parse_message(b'{"jsonrpc":"1.0","id":1,"method":"x"}') is None

    def test_a_batch_array_is_not_a_message(self):
        # 一次 POST 一条消息 —— 数组是早期版本的批量，现在不合法。
        assert protocol.parse_message(b'[{"jsonrpc":"2.0","id":1,"method":"x"}]') is None

    def test_non_object_json_returns_none(self):
        assert protocol.parse_message(b'"hello"') is None


class TestEnvelopes:
    def test_a_result_envelope_carries_the_id(self):
        r = protocol.result_response(7, {"ok": True})
        assert r == {"jsonrpc": "2.0", "id": 7, "result": {"ok": True}}

    def test_an_error_envelope_carries_code_and_message(self):
        e = protocol.error_response(7, protocol.METHOD_NOT_FOUND, "nope")
        assert e["error"]["code"] == protocol.METHOD_NOT_FOUND
        assert e["error"]["message"] == "nope"
        assert "data" not in e["error"]

    def test_an_error_envelope_may_carry_data(self):
        e = protocol.error_response(None, protocol.INVALID_PARAMS, "x", {"field": "name"})
        assert e["error"]["data"] == {"field": "name"}
        assert e["id"] is None


class TestToolResult:
    def test_a_tool_result_carries_text_and_structured_content(self):
        res = protocol.tool_result({"total": 1})
        assert res["isError"] is False
        assert res["structuredContent"] == {"total": 1}
        # 两份都给了：content 是模型读的，structuredContent 是程序读的。
        assert json.loads(res["content"][0]["text"]) == {"total": 1}

    def test_a_tool_error_has_is_error_true(self):
        res = protocol.tool_error("forbidden", "missing permission: pods.logs")
        assert res["isError"] is True
        assert res["structuredContent"]["error"]["code"] == "forbidden"
        assert "pods.logs" in res["structuredContent"]["error"]["message"]

    def test_a_tool_error_is_not_a_protocol_error(self):
        """工具失败必须在 result 里 isError —— 模型要能看见。

        协议级 error 模型看不到，它就无法自我修正（规范特别强调的一条）。
        """
        res = protocol.tool_error("invalid_arguments", "name is required")
        assert "result" not in res  # 这不是 result_response 的产物
        assert res["isError"] is True


class TestNotifications:
    def test_a_notification_has_no_id(self):
        msg = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        assert protocol.is_notification(msg) is True

    def test_a_request_with_an_id_is_not_a_notification(self):
        msg = {"jsonrpc": "2.0", "id": 1, "method": "notifications/initialized"}
        assert protocol.is_notification(msg) is False

    def test_a_plain_method_is_not_a_notification(self):
        assert protocol.is_notification({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) is False
