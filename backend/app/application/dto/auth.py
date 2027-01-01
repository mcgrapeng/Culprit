"""Auth DTOs for the plugin-backed login flow (T7).

Login is driven by a pluggable provider (`token` / `teleport` / future
adapters). The frontend asks `/auth/status` for the active provider's
form fields, posts `{username, fields}` to `/auth/login`, picks a cluster
via `/auth/cluster`, and reads the kubeconfig the per-session pool wrote
under `session.dir/kubeconfig.yaml`.

Error mapping (see `routes/auth.py`):
  invalid_credentials → 401  {code, message}
  mfa_required        → 401  {code, message}
  bad_otp             → 401  {code, message}
  unavailable         → 503
  rate-limited        → 429
"""
from __future__ import annotations

import unicodedata
from typing import Annotated

from pydantic import BaseModel, Field, field_validator


class LoginIn(BaseModel):
    """Login payload: username + dynamic form fields from the active provider."""

    # plugins with uses_username=False (e.g. kubeconfig credentials) receive ""
    username: str = Field(default="", max_length=128)
    # **个数**有上限（一个表单最多 6 个字段）—— 这是这一层真正生效的闸：
    # 没有它，100 个小字段能凑出一个绕过逐值限制的请求体。
    # 逐值上限与 `BodyLimitMiddleware` 的 256 KiB 同一个数；整体请求体先被
    # 那一道卡住（在读进内存之前），所以逐值这一条是纵深，不是主闸。
    fields: dict[str, Annotated[str, Field(max_length=262_144)]] = Field(
        default_factory=dict, max_length=16,
    )
    #: 第一步选中的登录方式 id（多种方式并存时必填）。
    provider: str | None = None


class LoginOut(BaseModel):
    """Login response: success flag + kube clusters available after auth."""

    ok: bool
    kube_clusters: list[str] = []
    message: str = ""
    # Set when enumeration FAILED, as opposed to genuinely finding zero
    # clusters. The two must not be conflated: an empty list with no error
    # means "this account has no cluster", and the UI may proceed on the host
    # kubeconfig. An empty list *with* this set means "we could not ask" —
    # proceeding would silently show the server's own admin cluster to a user
    # who believes they are looking at their own.
    clusters_error: str | None = None
    # Who this session belongs to.
    #
    # The frontend keys its saved cluster selection on this: a cluster choice
    # is a property of the IDENTITY, not of the browser. Without it, the next
    # person to use the same browser inherits a cluster their session cannot
    # resolve (409 on every page).
    username: str | None = None


class ClusterSelectIn(BaseModel):
    """Pick a K8s cluster to log into.

    The name is whatever the active plugin lists. Teleport reports Kubernetes
    cluster names; the credentials plugin reports kubeconfig **context** names — and
    kubectl's default context name is `user@cluster`, EKS contexts are ARNs
    (`arn:aws:eks:…:cluster/name`), and JumpServer asset names are often
    Chinese. A whitelist of `A-Za-z0-9._-` rejected every one of those, so
    direct mode could log in and then never select a cluster: 422 here, and
    every data route answering 409 「尚未选择集群」.

    What must still stay out: whitespace and control characters (the name is
    logged and handed to a subprocess as an argument), and a leading `-`,
    which `tsh kube login <name>` would read as an option.
    """

    cluster: str = Field(min_length=1, max_length=253)

    @field_validator("cluster")
    @classmethod
    def _no_whitespace_control_or_leading_dash(cls, v: str) -> str:
        if v.startswith("-"):
            raise ValueError("cluster name must not start with '-'")
        # `C` 类盖住控制字符（Cc：C0 / DEL / C1）以及格式与代理项（Cf 如 RLO\u202e、
        # 零宽空格；Cs 孤立代理项）—— 它们会被写进日志并当作 argv 传给子进程。
        if any(ch.isspace() or unicodedata.category(ch)[0] == "C" for ch in v):
            raise ValueError("cluster name must not contain whitespace or control characters")
        return v


class ProviderFieldOut(BaseModel):
    """One form field the frontend should render."""

    name: str
    label: str
    type: str
    required: bool = True
    hint: str = ""
    advanced: bool = False


class ProviderInfoOut(BaseModel):
    """Active provider metadata for the login page."""

    id: str
    label: str
    uses_username: bool = True
    fields: list[ProviderFieldOut]


class SessionInfoOut(BaseModel):
    """Per-session info returned in /auth/status when the caller is logged in."""

    username: str


class PreflightCheckOut(BaseModel):
    """One precondition check before a login form."""

    key: str
    ok: bool
    label: str
    detail: str = ""
    fix: str = ""
    #: `prepare()` 能把这一项自动补齐 —— 登录页据此渲染「一键完成前置准备」。
    fixable: bool = False


class PreflightIn(BaseModel):
    """登录前置检查 / 一键准备的请求体。

    `params` 是表单上下文：集群凭据传 `server` / `kubeconfig`，Teleport 传
    `proxy`（代理地址缺失时在面板里填的那个）。都是可选键。
    """

    provider: str | None = None
    # 个数有上限（面板只传 server / kubeconfig / proxy 三个键）；逐值上限与
    # `BodyLimitMiddleware` 的 256 KiB 同一个数，整体请求体先被那一道卡住。
    params: dict[str, Annotated[str, Field(max_length=262_144)]] = Field(
        default_factory=dict, max_length=16,
    )


class PreflightOut(BaseModel):
    provider: str
    ready: bool
    checks: list[PreflightCheckOut] = []


class StatusOut(BaseModel):
    """Public status: tells the frontend whether/how to show a login form."""

    # True when an auth provider is registered (kept as a top-level bool for
    # the frontend's "configured?" check; the provider details live under
    # `provider`).
    configured: bool
    provider: ProviderInfoOut | None = None
    #: 这台部署提供的全部登录方式（登录页先让读者选一种，再给表单）。
    providers: list[ProviderInfoOut] = []
    # True when the server demands authentication. False in open mode.
    auth_required: bool
    #: 这台部署**显式**允许无鉴权运行（`ALLOW_OPEN_MODE=true` 且没配任何
    #: 认证方式）。前端据此显示「开放模式」的进入按钮 —— 不能再靠
    #: `auth_required === false` 推：没有认证配置现在不等于开放，而是
    #: 拒绝所有请求。
    open_mode: bool = False
    #: 既没配认证方式、也没显式开开放模式 —— **每个请求都会被 401**。
    #: 运维忘了配 `AUTH_PROVIDER` 时就是这个状态，登录页得说清楚。
    auth_unconfigured: bool = False
    # True when THIS HTTP caller has a valid session (cookie or bearer).
    client_session: bool
    # Session info (only populated when client_session=True).
    session: SessionInfoOut | None = None
