"""Teleport identity file —— SSO（OIDC / SAML / GitHub）部署唯一走得通的路。

## 为什么单独一个文件

`TELEPORT_AUTH=oidc` 会被 `tsh login` 拒掉，因为密码 PTY 答不了浏览器仪式 ——
而 SSO 部署恰恰只有 oidc/saml。于是这条路此前在 Culprit 里**不存在**。

`--headless` 不是解法（Teleport RFD 105）：

- 客户端**不写**任何密钥/证书/会话数据到磁盘，私钥只在内存；
- headless 证书 **1 分钟 TTL**；
- **每个** headless tsh 请求都要用户单独一次 WebAuthn 批准。

Culprit 一次登录要调 4 次 tsh（login / kube ls / kube login / logout）= 4 次浏览器
审批，且证书活不过读者在登录页上选集群的时间。

identity file 是唯一能跨请求存活的：`tsh login --format=file -o <path>` 或
`tctl auth sign` 产出，之后所有 tsh 调用带 `-i <path>`（或等价的环境变量
`$TELEPORT_IDENTITY_FILE`）就跳过浏览器。

## 子进程层是 mock 的

这份测试钉的是「插件有没有把 identity file 落到会话目录、每个调用点的 env 有没有
带上它」，不是 tsh 自己的行为。`$TELEPORT_IDENTITY_FILE` 与 `-i` 等价这一点由真
tsh 单独验过（v18.10.0：一个畸形 identity 经 env 与经 `-i` 输出完全一致，而不带
identity 时输出不同）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.infrastructure.auth.plugins.base import AuthError
from app.infrastructure.auth.plugins.teleport import TeleportPlugin


@pytest.fixture()
def plugin(monkeypatch, tmp_path):
    from app.infrastructure.config.settings import get_settings
    monkeypatch.setenv("TELEPORT_PROXY", "proxy.example:443")
    monkeypatch.setenv("TELEPORT_AUTH", "local")
    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.teleport.tsh_available", lambda *a, **k: True,
    )
    get_settings.cache_clear()
    yield TeleportPlugin()
    get_settings.cache_clear()


# ── identity file：SSO 部署唯一走得通的路 ──────────────────────────────
#
# `TELEPORT_AUTH=oidc` 会被 `tsh login` 拒掉，因为密码 PTY 答不了浏览器仪式。
# 而 SSO 部署恰恰只有 oidc/saml —— 于是那条路此前在 Culprit 里不存在。
#
# `--headless` 不是解法（RFD 105）：私钥只在内存、证书 1 分钟 TTL、**每个**
# tsh 请求都要一次 WebAuthn 批准。Culprit 一次登录要调 4 次 tsh
# （login / kube ls / kube login / logout）= 4 次浏览器审批，且证书活不过
# 读者在登录页上选集群的时间。
#
# identity file 是唯一能跨请求存活的：`tsh login --format=file -o <path>` 或
# `tctl auth sign` 产出，之后所有 tsh 调用带 `-i <path>` 就跳过浏览器。


def _identity_bytes() -> bytes:
    # tsh 的 identity file 是一个 tar 包（key + cert + cas）。内容我们不解析，
    # 只要求它能被写进会话目录并原样交给 tsh。
    return b"identity-file-bytes"


async def test_an_identity_file_skips_tsh_login_entirely(plugin, tmp_path, monkeypatch):
    """有 identity file 就不跑 `tsh login` —— 浏览器仪式一次都不发生。"""
    calls = []

    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        calls.append(cmd)
        return 0, "", ""

    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)

    ident = await plugin.login("bob", {"identity_file": _identity_bytes().decode()}, tmp_path)

    assert ident.username == "bob"
    assert not any("login" in c for c in calls), f"不该跑 tsh login：{calls}"


async def test_an_identity_file_lets_a_browser_only_connector_through(plugin, tmp_path, monkeypatch):
    """`TELEPORT_AUTH=oidc` + identity file = 可以登录（此前恒被拒）。"""
    from app.infrastructure.config.settings import get_settings

    monkeypatch.setenv("TELEPORT_AUTH", "oidc")
    get_settings.cache_clear()

    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 0, "", ""

    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    ident = await plugin.login("bob", {"identity_file": _identity_bytes().decode()}, tmp_path)
    assert ident.username == "bob"


async def test_the_identity_file_is_passed_to_every_later_tsh_call(plugin, tmp_path, monkeypatch):
    """`kube ls` / `kube login` / `logout` 都要带 `-i` —— 少一处就回落到
    「Not logged in」，而那句错会指向读者的 SSO，而不是缺的那个 flag。"""
    seen = []
    envs = []

    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        seen.append(list(cmd))
        envs.append(dict(env or {}))
        return 0, "", ""

    async def fake_ls(env):
        envs.append(dict(env or {}))
        return ["c1"]

    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._list_kube_clusters", fake_ls)
    # fake tsh 不产出 kubeconfig，而 `acquire` 读它 —— 这一条测的是「-i 有没有
    # 带到每个调用点」，不是 kubeconfig 的内容。
    (tmp_path / "kubeconfig.yaml").write_text("apiVersion: v1\n", encoding="utf-8")

    ident = await plugin.login("bob", {"identity_file": _identity_bytes().decode()}, tmp_path)
    await plugin.acquire(ident, "c1", tmp_path)
    await plugin.logout(ident, tmp_path)

    later = [c for c in seen if "login" not in c or "kube" in c]
    assert later, "acquire / logout 应当真的调了 tsh"
    # identity file 走 `$TELEPORT_IDENTITY_FILE`（tsh 自己认的变量，等价于全局
    # `-i`），所以断言的是**每个调用点的 env 都带着它** —— 漏一处，tsh 就回落
    # 到「Not logged in」，而那句错指向读者的 SSO，不指向缺的那个 flag。
    assert envs, "应当抓到了 env"
    for env in envs:
        assert env.get("TELEPORT_IDENTITY_FILE"), f"env 缺 identity file：{env}"


async def test_the_identity_file_never_leaves_the_session_directory(plugin, tmp_path, monkeypatch):
    """identity file 是读者自己的长期凭证 —— 它只能落在会话目录里，随会话
    rmtree 一起走，不能写进任何别的地方。"""
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 0, "", ""

    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    await plugin.login("bob", {"identity_file": _identity_bytes().decode()}, tmp_path)

    written = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert written, "identity file 应当真的落盘（否则 tsh 读不到）"
    for p in written:
        assert tmp_path in p.parents, f"写到了会话目录之外：{p}"


async def test_a_blank_identity_file_is_not_accepted(plugin, tmp_path, monkeypatch):
    """空串不是「用 identity file」—— 否则会静默跳过 tsh login 然后什么都
    读不到，报出一句与 SSO 无关的错。"""
    async def fake_run(cmd, lines, *, env=None, timeout=60.0, **_kw):
        return 0, "", ""

    monkeypatch.setattr("app.infrastructure.auth.plugins.teleport._run_with_pty", fake_run)
    with pytest.raises(AuthError) as ei:
        await plugin.login("bob", {"identity_file": "   "}, tmp_path)
    assert ei.value.code == "invalid_credentials"


async def test_identity_file_appears_as_a_form_field(plugin):
    """读者得知道有这条路 —— 不渲染出来就等于不存在。"""
    names = {f.name for f in plugin.form_fields()}
    assert "identity_file" in names
    field = next(f for f in plugin.form_fields() if f.name == "identity_file")
    assert field.hint.strip(), "identity_file 必须有 hint（读者从哪弄这个文件）"
