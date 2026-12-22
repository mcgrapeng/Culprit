"""JumpServer REST 客户端：登录（MFA / 登录复核）、K8s 资产、连接令牌与 ACL。

每个路径与字段形状都抄自 jumpserver/jumpserver 的 dev 分支源码（2026-12）：

  登录          POST /api/v1/authentication/tokens/
  MFA           POST /api/v1/authentication/mfa/challenge/（要会话 Cookie）
  登录复核       GET  /api/v1/authentication/login-confirm-ticket/status/
  我的资产       GET  /api/v1/perms/users/my/assets/?protocols=k8s
  资产详情       GET  /api/v1/perms/users/my/assets/<id>/
  连接令牌       POST /api/v1/authentication/connection-token/
  ACL 状态/推进  GET|POST /api/v1/authentication/connection-token/<id>/acl/

三条容易写错的契约：

- **`NeedMoreInfoError` 走 HTTP 200。** 「要 MFA」「等登录复核」不是错误状态码，
  而是 200 响应体里的 `{"error": "mfa_required", "data": {...}}`。当成 4xx 处理
  会把「请填一次性码」说成「密码错」。
- **拿 Bearer 之后的变更请求必须带 `Authorization: Bearer`。** DRF 的
  `SessionAuthentication` 会对会话 Cookie 的写请求做 CSRF 校验，失败时它返回
  `None`（不是报错），于是请求变成匿名 → 403；带 Bearer 走
  `AccessTokenAuthentication`，没有 CSRF 这一关。
- **连接令牌的 ACL 要一步一步推。** `acl.requirements` 是
  `{步骤: 'pending'|'passed'}`，`acl.steps` 是顺序；只有全部 `passed` 且
  `cancelled` 为空时令牌才可用（`ConnectionToken.acl_ready`）。
"""
from __future__ import annotations

import asyncio
import secrets
from typing import Any

import httpx

from app.infrastructure.auth.plugins.base import AuthError

PREFIX = "/api/v1"
TOKENS_URL = f"{PREFIX}/authentication/tokens/"
MFA_CHALLENGE_URL = f"{PREFIX}/authentication/mfa/challenge/"
LOGIN_CONFIRM_STATUS_URL = f"{PREFIX}/authentication/login-confirm-ticket/status/"
MY_ASSETS_URL = f"{PREFIX}/perms/users/my/assets/"
CONNECTION_TOKEN_URL = f"{PREFIX}/authentication/connection-token/"

#: JumpServer 的登录失败码里，哪些属于「凭据不对」而不是「服务不可用」。
_BAD_CREDENTIAL_ERRORS = frozenset({
    "password_failed", "user_not_exist", "user_invalid", "user_inactive",
    "user_expired", "password_expired", "backend_not_match", "block_user_login",
    "block_ip_login", "block_global_ip_login", "block_login", "block_mfa",
    "password_decrypt_failed", "only_local_users_are_allowed",
})


def _message(resp: httpx.Response) -> str:
    """JumpServer 错误响应里那句人能读的话。

    四种形状：`{detail}`、`{error, msg}`、DRF 字段错误 `{field: [msg]}`、
    以及 `{"error": "mfa_required", "msg": "MFA required"}`（200 响应体）。
    """
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001 — 非 JSON 响应（网关页等）
        return (resp.text or "").strip()[:240] or f"HTTP {resp.status_code}"
    if isinstance(data, dict):
        for key in ("msg", "detail", "error", "message"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        for key, value in data.items():
            if isinstance(value, list) and value:
                return f"{key}: {value[0]}"
            if isinstance(value, str) and value.strip():
                return f"{key}: {value}"
    return str(data)[:240]


def _json(resp: httpx.Response) -> dict[str, Any]:
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def acl_ready(token: dict[str, Any]) -> bool:
    """令牌是否已经可以拿去做 SSH 登录。

    与 `ConnectionToken.acl_ready` 同一条判据：没有 cancelled/error，且
    `requirements` 里每一项都是 `passed`。`is_active` 也是这么算出来的 ——
    但它只是这个判据的结果，读判据本身不会把「还没过审」误当成「没过」。
    """
    acl = token.get("acl") or {}
    requirements = acl.get("requirements") or {}
    if acl.get("cancelled") or acl.get("error"):
        return False
    return all(state == "passed" for state in requirements.values())


def acl_steps(token: dict[str, Any]) -> list[str]:
    """还要走的 ACL 步骤，按 JumpServer 给的顺序。"""
    acl = token.get("acl") or {}
    return [str(s) for s in (acl.get("steps") or [])]


def account_alias(account: dict[str, Any]) -> str:
    """连接令牌 `account` 字段要的别名。

    `Account.alias`：虚拟账号（`@INPUT` / `@USER` / `@ANON`）就是用户名本身，
    真实账号是它的 UUID —— 不是 username。
    """
    alias = account.get("alias")
    if isinstance(alias, str) and alias:
        return alias
    return str(account.get("id") or "")


def account_can_connect(account: dict[str, Any]) -> bool:
    """账号的权限位里有没有 `connect`。

    `accounts.actions` 序列化成 `[{"value": "connect", "label": ...}, ...]`
    （位字段）。没有 connect 位时 `has_account_permission` 会拒掉令牌创建。
    """
    for item in account.get("actions") or []:
        value = item.get("value") if isinstance(item, dict) else item
        if value == "connect":
            return True
    return False


class JumpServerClient:
    """一个 JumpServer 用户会话（Cookie jar + Bearer）。"""

    def __init__(
        self, base_url: str, *, org: str = "", timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        headers = {"Accept": "application/json"}
        if org.strip():
            # 多组织部署用 X-JMS-ORG 选组织；不填时服务端按默认组织解析。
            headers["X-JMS-ORG"] = org.strip()
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers=headers,
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )
        self._bearer = ""
        self._username = ""
        self._password = ""

    async def aclose(self) -> None:
        await self._http.aclose()

    # ── 登录 ─────────────────────────────────────────────────────────
    async def login(
        self, username: str, password: str, otp: str = "",
        *, confirm_wait: float = 30.0, poll: float = 3.0,
    ) -> dict[str, Any]:
        """登录并拿到 Bearer。返回 JumpServer 的 user 对象。

        依次处理三种 200 响应体：`mfa_required`、`login_confirm_wait`、
        以及成功（`{token, date_expired, user}`）。
        """
        self._username, self._password = username, password
        data = await self._attempt(username, password)
        error = str(data.get("error") or "")
        if error == "mfa_required":
            data = await self._answer_mfa(data, otp)
            error = str(data.get("error") or "")
        if error == "login_confirm_wait":
            await self._wait_login_confirm(confirm_wait, poll)
            data = await self._attempt(username, password)
            error = str(data.get("error") or "")
            if error == "mfa_required":
                data = await self._answer_mfa(data, otp)
                error = str(data.get("error") or "")
        if error:
            raise AuthError("invalid_credentials", _login_error(error, data))
        token = data.get("token")
        if not isinstance(token, str) or not token:
            raise AuthError("unavailable", "JumpServer 没有返回访问令牌（响应不是预期的形状）")
        self._bearer = token
        user = data.get("user")
        return user if isinstance(user, dict) else {}

    async def _attempt(self, username: str, password: str) -> dict[str, Any]:
        """一次 `POST /authentication/tokens/`，返回响应体（200 或 400 都给体）。"""
        resp = await self._http.post(
            TOKENS_URL, json={"username": username, "password": password},
        )
        data = _json(resp)
        if resp.status_code >= 400:
            error = str(data.get("error") or "")
            if error in _BAD_CREDENTIAL_ERRORS or resp.status_code in (400, 401, 403):
                raise AuthError("invalid_credentials", _message(resp))
            raise AuthError("unavailable", _message(resp))
        return data

    async def _answer_mfa(self, data: dict[str, Any], otp: str) -> dict[str, Any]:
        info = data.get("data") if isinstance(data.get("data"), dict) else {}
        choices = [str(c) for c in (info.get("choices") or [])]
        if not otp.strip():
            listed = "、".join(choices) or "未列出方式"
            raise AuthError(
                "mfa_required",
                f"JumpServer 要求二次验证（{listed}）：请填写一次性码后重试",
            )
        kind = "otp" if "otp" in choices else (choices[0] if len(choices) == 1 else "")
        if not kind:
            raise AuthError(
                "mfa_required",
                "JumpServer 要求二次验证，但可用方式里没有一次性码：" + "、".join(choices),
            )
        url = info.get("url")
        path = url if isinstance(url, str) and url.startswith(f"{PREFIX}/") else MFA_CHALLENGE_URL
        resp = await self._http.post(url=path, json={"type": kind, "code": otp.strip()})
        body = _json(resp)
        if resp.status_code >= 400 or body.get("error"):
            raise AuthError("bad_otp", _message(resp) or "一次性码错误")
        # MFA 过了，但 LoginConfirm 可能还在等：再要一次令牌看响应体。
        return await self._attempt(self._username, self._password)

    async def _wait_login_confirm(self, wait: float, poll: float) -> None:
        """等 JumpServer 的登录复核通过（审批在网页上做，这里只轮询）。"""
        deadline = asyncio.get_running_loop().time() + max(wait, 0.0)
        while True:
            resp = await self._http.get(LOGIN_CONFIRM_STATUS_URL)
            data = _json(resp)
            error = str(data.get("error") or "")
            if not error and str(data.get("msg") or "") == "ok":
                return
            if error and error != "login_confirm_wait":
                raise AuthError("invalid_credentials", _message(resp) or "登录复核被拒绝")
            if asyncio.get_running_loop().time() >= deadline:
                raise AuthError(
                    "unavailable",
                    "JumpServer 的登录复核还没有通过：请在 JumpServer 网页上批准后再登录",
                )
            await asyncio.sleep(poll)

    # ── 资产与账号 ───────────────────────────────────────────────────
    async def list_k8s_assets(self) -> list[dict[str, Any]]:
        """`GET /perms/users/my/assets/?protocols=k8s`（带分页）。"""
        out: list[dict[str, Any]] = []
        offset = 0
        limit = 100
        for _ in range(50):  # 上限 5000，超过就停 —— 不无限翻页
            resp = await self._authorized(
                "GET", MY_ASSETS_URL, params={"protocols": "k8s", "limit": limit, "offset": offset},
            )
            if resp.status_code >= 400:
                raise AuthError("unavailable", f"读取 JumpServer 资产失败：{_message(resp)}")
            data = _json(resp)
            results = data.get("results")
            if not isinstance(results, list):
                results = data if isinstance(data, list) else []
            out.extend(item for item in results if isinstance(item, dict))
            if len(results) < limit:
                return out
            offset += limit
        return out

    async def asset_detail(self, asset_id: str) -> dict[str, Any]:
        resp = await self._authorized("GET", f"{MY_ASSETS_URL}{asset_id}/")
        if resp.status_code >= 400:
            raise AuthError("unavailable", f"读取 JumpServer 资产详情失败：{_message(resp)}")
        return _json(resp)

    # ── 连接令牌 ─────────────────────────────────────────────────────
    async def create_connection_token(
        self, asset_id: str, account: str, *,
        protocol: str = "k8s", connect_method: str = "web_cli",
        input_username: str = "", input_secret: str = "", input_secret_type: str = "",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "asset": asset_id,
            "account": account,
            "protocol": protocol,
            "connect_method": connect_method,
        }
        if input_secret:
            payload["input_secret"] = input_secret
            payload["input_secret_type"] = input_secret_type or "token"
            if input_username:
                payload["input_username"] = input_username
        resp = await self._authorized("POST", CONNECTION_TOKEN_URL, json=payload)
        if resp.status_code >= 400:
            raise AuthError("invalid_credentials", f"创建 JumpServer 连接令牌失败：{_message(resp)}")
        token = _json(resp)
        if not token.get("id") or not token.get("value"):
            raise AuthError("unavailable", "JumpServer 没有返回连接令牌（响应不是预期的形状）")
        return token

    async def connection_token(self, token_id: str) -> dict[str, Any]:
        resp = await self._authorized("GET", f"{CONNECTION_TOKEN_URL}{token_id}/acl/")
        if resp.status_code >= 400:
            raise AuthError("unavailable", f"读取连接令牌 ACL 失败：{_message(resp)}")
        return _json(resp)

    async def advance_acl(self, token_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        resp = await self._authorized("POST", f"{CONNECTION_TOKEN_URL}{token_id}/acl/", json=payload)
        if resp.status_code >= 400:
            raise AuthError("invalid_credentials", f"连接令牌 ACL 步骤失败：{_message(resp)}")
        return _json(resp)

    # ── 带 Bearer 的请求（401 时重登一次）───────────────────────────
    async def _authorized(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        if not self._bearer:
            await self._relogin()
        headers = {"Authorization": f"Bearer {self._bearer}"} if self._bearer else {}
        resp = await self._http.request(method, url, headers=headers, **kwargs)
        if resp.status_code == 401:
            await self._relogin()
            headers = {"Authorization": f"Bearer {self._bearer}"} if self._bearer else {}
            resp = await self._http.request(method, url, headers=headers, **kwargs)
        return resp

    async def _relogin(self) -> None:
        """Bearer 过期（默认 1 小时）后重取。

        Django 的会话 Cookie 还活着时，`auth_mfa` 与 `auth_password` 都还在
        会话里，所以重登不需要再给一次性码；会话也过期了就只能让读者重新登录。
        """
        if not self._username:
            raise AuthError("unavailable", "JumpServer 会话已失效，请重新登录")
        data = await self._attempt(self._username, self._password)
        if str(data.get("error") or "") == "login_confirm_wait":
            await self._wait_login_confirm(30.0, 3.0)
            data = await self._attempt(self._username, self._password)
        token = data.get("token")
        if not isinstance(token, str) or not token:
            raise AuthError(
                "unavailable",
                "JumpServer 会话已过期（需要重新验证），请退出后重新登录",
            )
        self._bearer = token


def new_reason(prefix: str = "Culprit 只读查看") -> str:
    """连接令牌 `reason` 步骤的默认理由 —— 审计里要能看出是谁发起的。"""
    return f"{prefix}（{secrets.token_hex(4)}）"


def _login_error(error: str, data: dict[str, Any]) -> str:
    if error in _BAD_CREDENTIAL_ERRORS:
        msg = str(data.get("msg") or "").strip()
        return msg or "JumpServer 用户名或密码错误"
    msg = str(data.get("msg") or "").strip()
    return msg or f"JumpServer 登录失败：{error}"
