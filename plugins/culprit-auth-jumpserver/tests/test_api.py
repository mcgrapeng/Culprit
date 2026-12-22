"""JumpServer REST 契约：登录（MFA / 登录复核）、分页资产、连接令牌与 ACL。

对着上游源码逐条写：`NeedMoreInfoError` 是 HTTP 200 的响应体，成功登录才给
Bearer，`/tokens/` 的失败是 400。这里用 `httpx.MockTransport` 跑真实的
`JumpServerClient`，不碰网络。
"""
from __future__ import annotations

import json

import httpx
import pytest

from app.infrastructure.auth.plugins.base import AuthError
from culprit_auth_jumpserver.api import (
    JumpServerClient,
    account_alias,
    account_can_connect,
    acl_ready,
    acl_steps,
)

BASE = "https://jms.example.com"


def _client(handler, **kw) -> JumpServerClient:
    return JumpServerClient(BASE, transport=httpx.MockTransport(handler), **kw)


def _json(status: int, body) -> httpx.Response:
    return httpx.Response(status, json=body)


async def test_login_success_sets_the_bearer_and_returns_the_user():
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        assert request.headers["content-type"].startswith("application/json")
        return _json(200, {"token": "abc", "date_expired": "x", "user": {"id": "u1", "username": "alice"}})

    client = _client(handler)
    try:
        user = await client.login("alice", "pw")
        assert user["id"] == "u1"
        assert client._bearer == "abc"
    finally:
        await client.aclose()
    assert seen == [("POST", "/api/v1/authentication/tokens/")]


async def test_a_wrong_password_is_invalid_credentials_with_jumpservers_message():
    def handler(_request: httpx.Request) -> httpx.Response:
        return _json(400, {"error": "password_failed", "msg": "用户名或密码错误"})

    client = _client(handler)
    try:
        with pytest.raises(AuthError) as ei:
            await client.login("alice", "bad")
        assert ei.value.code == "invalid_credentials"
        assert "用户名或密码错误" in ei.value.message
    finally:
        await client.aclose()


async def test_mfa_required_arrives_as_http_200_and_asks_for_the_code():
    def handler(_request: httpx.Request) -> httpx.Response:
        return _json(200, {
            "error": "mfa_required", "msg": "MFA required",
            "data": {"choices": ["otp"], "url": "/api/v1/authentication/mfa/challenge/"},
        })

    client = _client(handler)
    try:
        with pytest.raises(AuthError) as ei:
            await client.login("alice", "pw")
        assert ei.value.code == "mfa_required"
        assert "otp" in ei.value.message
    finally:
        await client.aclose()


async def test_mfa_code_is_posted_to_the_challenge_url_then_login_is_retried():
    calls: list[tuple[str, str, dict]] = []
    state = {"mfa": False}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        calls.append((request.method, request.url.path, body))
        if request.url.path.endswith("/authentication/tokens/"):
            if not state["mfa"]:
                return _json(200, {
                    "error": "mfa_required",
                    "data": {"choices": ["otp"], "url": "/api/v1/authentication/mfa/challenge/"},
                })
            return _json(200, {"token": "tok", "user": {"id": "u1"}})
        if request.url.path.endswith("/mfa/challenge/"):
            state["mfa"] = True
            return _json(200, {"msg": "ok"})
        return _json(404, {"detail": "no"})

    client = _client(handler)
    try:
        user = await client.login("alice", "pw", "123456")
        assert user["id"] == "u1"
        assert client._bearer == "tok"
    finally:
        await client.aclose()
    assert [c[1] for c in calls] == [
        "/api/v1/authentication/tokens/",
        "/api/v1/authentication/mfa/challenge/",
        "/api/v1/authentication/tokens/",
    ]
    assert calls[1][2] == {"type": "otp", "code": "123456"}


async def test_a_wrong_otp_is_bad_otp_not_invalid_credentials():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tokens/"):
            return _json(200, {
                "error": "mfa_required",
                "data": {"choices": ["otp"], "url": "/api/v1/authentication/mfa/challenge/"},
            })
        return _json(401, {"error": "mfa_failed", "msg": "OTP code invalid"})

    client = _client(handler)
    try:
        with pytest.raises(AuthError) as ei:
            await client.login("alice", "pw", "000000")
        assert ei.value.code == "bad_otp"
    finally:
        await client.aclose()


async def test_login_confirm_wait_polls_the_ticket_status_then_logs_in():
    state = {"polls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/login-confirm-ticket/status/"):
            state["polls"] += 1
            if state["polls"] < 2:
                return _json(200, {"error": "login_confirm_wait", "data": {"ticket_id": "t1"}})
            return _json(200, {"msg": "ok"})
        if state["polls"] < 2:
            return _json(200, {"error": "login_confirm_wait", "data": {"ticket_id": "t1"}})
        return _json(200, {"token": "tok", "user": {"id": "u1"}})

    client = _client(handler)
    try:
        user = await client.login("alice", "pw", confirm_wait=5.0, poll=0.001)
        assert user["id"] == "u1"
    finally:
        await client.aclose()
    assert state["polls"] == 2


async def test_login_confirm_that_never_comes_says_to_approve_it_in_jumpserver():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/login-confirm-ticket/status/"):
            return _json(200, {"error": "login_confirm_wait"})
        return _json(200, {"error": "login_confirm_wait", "data": {"ticket_id": "t1"}})

    client = _client(handler)
    try:
        with pytest.raises(AuthError) as ei:
            await client.login("alice", "pw", confirm_wait=0.01, poll=0.001)
        assert ei.value.code == "unavailable"
        assert "批准" in ei.value.message
    finally:
        await client.aclose()


async def test_list_k8s_assets_asks_for_the_k8s_protocol_and_paginates():
    seen: list[httpx.QueryParams] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = httpx.QueryParams(request.url.query.decode())
        seen.append(params)
        offset = int(params.get("offset", "0"))
        if offset == 0:
            return _json(200, {
                "count": 101,
                "results": [{"id": f"a{i}", "name": f"n{i}"} for i in range(100)],
            })
        return _json(200, {"count": 101, "results": [{"id": "a100", "name": "n100"}]})

    client = _client(handler)
    client._bearer = "tok"
    try:
        assets = await client.list_k8s_assets()
        assert len(assets) == 101
    finally:
        await client.aclose()
    assert seen[0]["protocols"] == "k8s"
    assert seen[0]["limit"] == "100" and seen[0]["offset"] == "0"
    assert seen[1]["offset"] == "100"


async def test_authorized_requests_carry_the_bearer_and_relogin_once_on_401():
    state = {"logins": 0, "auth_seen": []}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/authentication/tokens/"):
            state["logins"] += 1
            return _json(200, {"token": f"tok{state['logins']}", "user": {"id": "u1"}})
        state["auth_seen"].append(request.headers.get("authorization"))
        if request.headers.get("authorization") == "Bearer tok1":
            return _json(401, {"detail": "unauthorized"})
        return _json(200, {"results": [], "count": 0})

    client = _client(handler)
    try:
        await client.login("alice", "pw")
        assets = await client.list_k8s_assets()
        assert assets == []
    finally:
        await client.aclose()
    # 第一次用 tok1（401），重登后拿 tok2 重试成功。
    assert state["logins"] == 2
    assert state["auth_seen"][0] == "Bearer tok1"
    assert state["auth_seen"][1] == "Bearer tok2"


async def test_create_connection_token_sends_k8s_protocol_and_web_cli_method():
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/tokens/"):
            return _json(200, {"token": "tok", "user": {"id": "u1"}})
        bodies.append(json.loads(request.content))
        return _json(201, {"id": "t1", "value": "v1", "acl": {"requirements": {}}})

    client = _client(handler)
    try:
        await client.login("alice", "pw")
        token = await client.create_connection_token("asset-1", "acc-uuid")
        assert token["id"] == "t1"
        await client.create_connection_token(
            "asset-1", "@INPUT", input_secret="sa-jwt", input_secret_type="token",
        )
    finally:
        await client.aclose()
    assert bodies[0] == {
        "asset": "asset-1", "account": "acc-uuid",
        "protocol": "k8s", "connect_method": "web_cli",
    }
    assert bodies[1]["account"] == "@INPUT"
    assert bodies[1]["input_secret"] == "sa-jwt"
    assert bodies[1]["input_secret_type"] == "token"


# ── 纯判定 ───────────────────────────────────────────────────────────

def test_acl_ready_requires_every_requirement_passed_and_no_cancel():
    assert acl_ready({"acl": {"requirements": {}}}) is True
    assert acl_ready({"acl": {"requirements": {"reason": "passed"}}}) is True
    assert acl_ready({"acl": {"requirements": {"reason": "pending"}}}) is False
    assert acl_ready({"acl": {"requirements": {"reason": "passed"}, "cancelled": True}}) is False
    assert acl_ready({"acl": {"requirements": {"reason": "passed"}, "error": "x"}}) is False
    assert acl_ready({}) is True


def test_acl_steps_keeps_jumpservers_order():
    assert acl_steps({"acl": {"steps": ["reason", "mfa", "review"]}}) == ["reason", "mfa", "review"]
    assert acl_steps({"acl": {}}) == []


def test_account_alias_is_the_uuid_for_real_accounts_and_the_alias_for_virtual_ones():
    assert account_alias({"id": "uuid-1", "username": "root"}) == "uuid-1"
    assert account_alias({"id": "uuid-2", "alias": "@INPUT"}) == "@INPUT"


def test_account_can_connect_reads_the_bit_choices_field():
    assert account_can_connect({"actions": [{"value": "connect", "label": "Connect"}]}) is True
    assert account_can_connect({"actions": [{"value": "upload"}]}) is False
    assert account_can_connect({"actions": ["connect"]}) is True
    assert account_can_connect({}) is False
