"""登录 / 前置检查 DTO 的字段契约。

这两个模型在**未认证**的端点上收请求体，所以它们的字段个数与长度上限是
契约的一部分，不是实现细节：

- `fields` / `params` 原来是裸 `dict[str, str]` —— 个数与长度都没有上限。整体
  请求体由 `BodyLimitMiddleware` 卡在 256 KiB（在读进内存之前），但「个数」
  那一维中间件管不了：100 个小字段能凑出一个绕过逐值限制的请求体。
- `PreflightIn.params` 原来写的是 `= {}`（可变默认值）。Pydantic v2 对它做了
  深拷贝所以没出事，但这是那种「靠框架兜着」的写法；`default_factory` 才是
  契约本身。
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.application.dto.auth import LoginIn, PreflightIn


# ── LoginIn.fields ───────────────────────────────────────────────────────

def test_a_normal_login_payload_is_accepted():
    m = LoginIn(username="alice", fields={"password": "hunter2", "otp": "123456"})
    assert m.fields == {"password": "hunter2", "otp": "123456"}


def test_login_fields_default_to_an_empty_dict_per_instance():
    """`default_factory`，不是共享的可变默认值。"""
    a = LoginIn()
    b = LoginIn()
    assert a.fields == {} and b.fields == {}
    assert a.fields is not b.fields


def test_login_rejects_more_than_sixteen_fields():
    """个数上限：一个登录表单最多 6 个字段。"""
    with pytest.raises(ValidationError):
        LoginIn(fields={f"k{i}": "v" for i in range(17)})


def test_login_accepts_exactly_sixteen_fields():
    LoginIn(fields={f"k{i}": "v" for i in range(16)})


def test_login_rejects_an_oversized_field_value():
    with pytest.raises(ValidationError):
        LoginIn(fields={"kubeconfig": "x" * 262_145})


def test_login_accepts_a_kubeconfig_at_the_cap():
    """真实的多 context kubeconfig 也就几 KB —— 上限不该卡在正常输入上。"""
    LoginIn(fields={"kubeconfig": "x" * 262_144})


def test_login_username_is_still_bounded():
    with pytest.raises(ValidationError):
        LoginIn(username="u" * 129)


# ── PreflightIn.params ───────────────────────────────────────────────────

def test_a_normal_preflight_payload_is_accepted():
    m = PreflightIn(provider="credentials", params={"server": "https://10.0.0.5:6443"})
    assert m.params == {"server": "https://10.0.0.5:6443"}


def test_preflight_params_default_to_an_empty_dict_per_instance():
    a = PreflightIn()
    b = PreflightIn()
    assert a.params == {} and b.params == {}
    assert a.params is not b.params


def test_preflight_rejects_more_than_sixteen_params():
    """面板只传 server / kubeconfig / proxy 三个键。"""
    with pytest.raises(ValidationError):
        PreflightIn(params={f"k{i}": "v" for i in range(17)})


def test_preflight_rejects_an_oversized_param_value():
    with pytest.raises(ValidationError):
        PreflightIn(params={"kubeconfig": "x" * 262_145})
