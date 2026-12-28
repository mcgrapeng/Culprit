"""exec argv 的**值**也要过闸 —— 允许的 flag 名不代表允许的值。

**这个文件守的洞。** `_ARG_RULES` 收的是 flag **名**：`--oidc-issuer-url`、
`--token-cache-dir`、`--proxy` 都在允许列表里，因为插件确实需要它们。但名字
说明不了值指向哪里，而登录端点是**未认证**的 —— 值由提交者决定：

    kubectl oidc-login get-token --oidc-issuer-url=http://169.254.169.254/
    tsh kube credentials --proxy=attacker.example:443
    kubectl oidc-login get-token --token-cache-dir=/etc

三条都是「flag 名合法」的调用，argv 闸全部放行，而服务端会照着做：去连云
metadata（实例凭证就在那儿）、把 token 缓存写进 `/etc`。

**与既有闸的关系。** `test_exec_prereq.py` 守的是「服务端跑什么程序」
（名字 / 位置 / 子命令）；这里守的是「那个程序被指向哪里」。地址那一半复用
`check_target` —— 与 API Server 地址、AI `api_base` 同一道门，所以 link-local
与云 metadata 在任何策略下都过不去。

**最后一节是「守卫本身能红」。** 把每条规则改成坏的样子，确认它真的会拦。
"""
from __future__ import annotations

import pytest

from app.infrastructure.auth.exec_policy import check_exec_prereqs
from app.infrastructure.auth.plugins.base import AuthError


@pytest.fixture(autouse=True)
def _every_plugin_is_installed(monkeypatch):
    """The name/location gates are not what this file is about."""
    monkeypatch.setattr("shutil.which", lambda c: f"/usr/bin/{c}")


def _kc(command: str, args: str) -> str:
    return (
        "users:\n- name: u\n  user:\n    exec:\n"
        f"      command: {command}\n      args: {args}\n"
    )


def _oidc(args: str) -> str:
    return _kc("kubectl", f'["oidc-login", "get-token", {args}]')


# ── URL 值：与 API Server / api_base 同一道地址闸 ─────────────────────────
@pytest.mark.parametrize("value", [
    "http://169.254.169.254/",              # 云 metadata
    "https://169.254.169.254/latest/meta-data/iam/security-credentials/",
    "https://metadata.google.internal/",     # metadata 主机名
    "https://metadata.google.internal./",    # 尾点 —— 同一个主机
    "https://METADATA.GOOGLE.INTERNAL/",     # 大小写
    "https://2852039166/",                   # 169.254.169.254 的十进制拼法
    "https://[::ffff:169.254.169.254]/",     # IPv4-mapped IPv6
    "https://[fe80::1]/",                    # IPv6 link-local
    "file:///etc/passwd",                    # 不是 http(s)
    "169.254.169.254",                       # 没有 scheme
])
def test_a_url_flag_pointing_at_metadata_is_refused(value: str):
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_oidc(f'"--oidc-issuer-url", "{value}"'))
    assert e.value.code == "invalid_credentials"
    assert "--oidc-issuer-url" in e.value.message


def test_the_equals_form_is_gated_too():
    """`--flag=value` 与 `--flag value` 是同一个参数 —— 两半都要过闸。"""
    with pytest.raises(AuthError):
        check_exec_prereqs(_oidc('"--oidc-issuer-url=http://169.254.169.254/"'))


@pytest.mark.parametrize("value", [
    "https://idp.example",
    "https://idp.example/realms/main",
    "http://idp.internal:8080/auth",         # 内网 IdP（自托管常态）
    "https://login.microsoftonline.com/tenant/v2.0",
])
def test_a_legitimate_issuer_url_passes(value: str):
    check_exec_prereqs(_oidc(f'"--oidc-issuer-url", "{value}"'))


def test_the_legitimate_issuer_passes_in_equals_form():
    check_exec_prereqs(_oidc('"--oidc-issuer-url=https://idp.example"'))


# ── 裸主机值：`tsh --proxy` ──────────────────────────────────────────────
@pytest.mark.parametrize("value", [
    "169.254.169.254",
    "metadata.google.internal",
    "http://evil.example",                    # 带 scheme 就是想绕过主机规则
    "evil.example/path",
    "",
])
def test_a_host_flag_pointing_at_metadata_or_a_url_is_refused(value: str):
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_kc("tsh", f'["kube", "credentials", "--proxy", "{value}"]'))
    assert "--proxy" in e.value.message


@pytest.mark.parametrize("value", [
    "proxy.example.com:443",
    "teleport.internal",
    "10.0.0.5:3080",                          # 内网代理
])
def test_a_legitimate_proxy_host_passes(value: str):
    check_exec_prereqs(_kc("tsh", f'["kube", "credentials", "--proxy", "{value}"]'))


# ── 路径值：不让 token 缓存或 CA 读到系统目录 ─────────────────────────────
@pytest.mark.parametrize("flag,value", [
    ("--token-cache-dir", "/etc"),
    ("--token-cache-dir", "/etc/cron.d"),
    ("--token-cache-dir", "/etc/../etc/x"),    # `..` 走出来也是系统目录
    ("--token-cache-dir", "/var/run/x"),
    ("--oidc-ca-file", "/etc/shadow"),
    ("--certificate-authority", "/usr/local/ca.pem"),
    ("--token-cache-dir", "relative/dir"),     # SDK 以 kubeconfig 目录为 cwd
    ("--token-cache-dir", "/proc/self/environ"),
])
def test_a_path_flag_pointing_into_a_system_directory_is_refused(flag: str, value: str):
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_oidc(f'"{flag}", "{value}"'))
    assert flag in e.value.message


@pytest.mark.parametrize("flag,value", [
    ("--token-cache-dir", "/home/op/.cache/oidc"),
    ("--token-cache-dir", "/tmp/oidc-cache"),
    ("--oidc-ca-file", "/opt/idp/ca.pem"),
    ("--certificate-authority", "/mnt/secrets/ca.pem"),
])
def test_a_path_flag_outside_the_system_tree_passes(flag: str, value: str):
    check_exec_prereqs(_oidc(f'"{flag}", "{value}"'))


def test_a_system_prefix_needs_a_separator_boundary():
    """/etcfoo 不是 /etc —— 前缀比较不带分隔符会把它按错误的理由拒掉。"""
    check_exec_prereqs(_oidc('"--token-cache-dir", "/etcfoo/cache"'))


def test_kubelogin_path_flags_are_gated_as_well():
    """规则是按插件配的：kubelogin 的 `--certificate-file` 同样要过。"""
    with pytest.raises(AuthError):
        check_exec_prereqs(
            _kc("kubelogin", '["get-token", "--certificate-file", "/etc/ssl/cert.pem"]')
        )
    check_exec_prereqs(
        _kc("kubelogin", '["get-token", "--certificate-file", "/opt/idp/cert.pem"]')
    )


# ── 监听地址：只在 loopback 上听 ──────────────────────────────────────────
@pytest.mark.parametrize("value", [
    "0.0.0.0:8000",
    "192.168.1.10:8000",
    "169.254.169.254:80",
    "example.com:8000",
    "[::]:8000",
])
def test_a_bind_flag_on_a_non_loopback_address_is_refused(value: str):
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_oidc(f'"--listen-address", "{value}"'))
    assert "--listen-address" in e.value.message


@pytest.mark.parametrize("value", [
    "127.0.0.1:8000",
    "127.0.0.1",
    "[::1]:8000",
])
def test_a_bind_flag_on_loopback_passes(value: str):
    check_exec_prereqs(_oidc(f'"--listen-address", "{value}"'))


# ── 值闸不影响别的 flag ──────────────────────────────────────────────────
def test_flags_without_a_value_gate_are_untouched():
    """`--oidc-client-id` 之类的值不是地址也不是路径 —— 不该被新闸误伤。"""
    check_exec_prereqs(_oidc('"--oidc-client-id", "abc", "--oidc-extra-scope", "openid"'))
    check_exec_prereqs(_oidc('"--username", "op", "--password", "p"'))


def test_an_unknown_flag_is_still_refused():
    with pytest.raises(AuthError) as e:
        check_exec_prereqs(_oidc('"--oidc-issuer-urlx", "https://idp.example"'))
    assert "参数" in e.value.message


# ── 守卫本身能红 ──────────────────────────────────────────────────────────
def test_the_guard_would_catch_a_real_violation(monkeypatch):
    """把规则改成坏的样子，确认闸真的会拦 —— 不是因为它瞎了才通过。

    规则表在 import 时就把 flag 集合拷进了每条 `_ArgRule`，所以改模块常量
    不会让闸失效（那本身是好事）；要证明「是这道闸在拦」，得把规则本身换掉。
    """
    import app.infrastructure.auth.exec_policy as policy

    def without(rule: policy._ArgRule, **dropped) -> policy._ArgRule:
        return policy._ArgRule(
            rule.positionals, rule.value_flags, rule.bool_flags,
            url_flags=frozenset(), host_flags=frozenset(),
            bind_flags=frozenset(), path_flags=frozenset(),
        )

    kubectl = policy._ARG_RULES["kubectl"]

    # 1) URL 值闸被摘掉 → metadata 重新可达。
    with monkeypatch.context() as m:
        m.setattr(policy, "_ARG_RULES", {**policy._ARG_RULES, "kubectl": without(kubectl)})
        check_exec_prereqs(_oidc('"--oidc-issuer-url", "http://169.254.169.254/"'))

    # 2) 路径闸被摘掉 → `/etc` 重新可写。
    with monkeypatch.context() as m:
        m.setattr(policy, "_ARG_RULES", {**policy._ARG_RULES, "kubectl": without(kubectl)})
        check_exec_prereqs(_oidc('"--token-cache-dir", "/etc"'))

    # 3) 监听闸被摘掉 → `0.0.0.0` 重新可听。
    with monkeypatch.context() as m:
        m.setattr(policy, "_ARG_RULES", {**policy._ARG_RULES, "kubectl": without(kubectl)})
        check_exec_prereqs(_oidc('"--listen-address", "0.0.0.0:8000"'))

    # 4) tsh 规则不再标 `--proxy` 为主机值 → 重新指向 metadata。
    with monkeypatch.context() as m:
        bare = policy._ArgRule(
            ("kube", "credentials"), frozenset({"--proxy"}), frozenset(),
        )
        m.setattr(policy, "_ARG_RULES", {**policy._ARG_RULES, "tsh": bare})
        check_exec_prereqs(
            _kc("tsh", '["kube", "credentials", "--proxy", "169.254.169.254"]')
        )

    # 而闸在的时候，四条样本都被拦 —— 上面每一段能放行，正是因为闸被摘了。
    for bad in (
        _oidc('"--oidc-issuer-url", "http://169.254.169.254/"'),
        _oidc('"--token-cache-dir", "/etc"'),
        _oidc('"--listen-address", "0.0.0.0:8000"'),
        _kc("tsh", '["kube", "credentials", "--proxy", "169.254.169.254"]'),
    ):
        with pytest.raises(AuthError):
            check_exec_prereqs(bad)
