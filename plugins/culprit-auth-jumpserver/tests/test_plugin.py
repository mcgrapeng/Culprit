"""JumpServer 插件的行为契约：登录、集群名、连接令牌、ACL 与桥的生命周期。

JumpServer REST 与 KoKo 的 SSH 都用替身：这里守的是**编排** —— 哪一步发什么、
什么时候开桥、什么时候关、失败时说哪句实话。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.infrastructure.auth.plugins.base import AuthError, Identity
import culprit_auth_jumpserver as plugin_mod
from culprit_auth_jumpserver import JumpServerAuthPlugin, _SESSIONS


class FakeClient:
    instances: list["FakeClient"] = []

    def __init__(self, base_url: str, *, org: str = "", **_kw) -> None:
        self.base_url = base_url
        self.org = org
        self.closed = False
        self.login_calls: list[tuple[str, str, str]] = []
        self.assets: list[dict] = [
            {"id": "asset-1", "name": "prod k8s"},
        ]
        self.detail: dict = {
            "id": "asset-1",
            "permed_accounts": [
                {"id": "acc-1", "alias": "acc-1", "username": "kube", "has_secret": True,
                 "actions": [{"value": "connect", "label": "Connect"}]},
            ],
        }
        self.token_calls: list[dict] = []
        self.acl_payloads: list[dict] = []
        self.token: dict = {"id": "tok-1", "value": "tok-value", "acl": {"requirements": {}}}
        self.acl_sequence: list[dict] = []
        FakeClient.instances.append(self)

    async def login(self, username: str, password: str, otp: str = "", **_kw) -> dict:
        self.login_calls.append((username, password, otp))
        return {"id": "u1", "username": username}

    async def aclose(self) -> None:
        self.closed = True

    async def list_k8s_assets(self) -> list[dict]:
        return self.assets

    async def asset_detail(self, asset_id: str) -> dict:
        return self.detail

    async def create_connection_token(self, asset_id: str, account: str, **kw) -> dict:
        self.token_calls.append({"asset_id": asset_id, "account": account, **kw})
        return dict(self.token)

    async def connection_token(self, token_id: str) -> dict:
        if self.acl_sequence:
            return self.acl_sequence.pop(0)
        return dict(self.token)

    async def advance_acl(self, token_id: str, payload: dict) -> dict:
        self.acl_payloads.append(payload)
        if self.acl_sequence:
            return self.acl_sequence.pop(0)
        return {"id": token_id, "value": "tok-value", "acl": {"requirements": {}}}


class FakeChannel:
    instances: list["FakeChannel"] = []

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.started = False
        self.closed = False
        FakeChannel.instances.append(self)

    def start(self, timeout: float = 25.0) -> None:
        self.started = True

    def close(self) -> None:
        self.closed = True


class FakeBridge:
    instances: list["FakeBridge"] = []
    next_port = 41000

    def __init__(self, channel, token: str) -> None:
        self.channel = channel
        self.token = token
        self.closed = False
        FakeBridge.instances.append(self)

    def start(self) -> int:
        FakeBridge.next_port += 1
        return FakeBridge.next_port

    def close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def _fakes(monkeypatch):
    FakeClient.instances.clear()
    FakeChannel.instances.clear()
    FakeBridge.instances.clear()
    _SESSIONS.clear()
    monkeypatch.setattr(plugin_mod, "JumpServerClient", FakeClient)
    monkeypatch.setattr(plugin_mod, "ShellChannel", FakeChannel)
    monkeypatch.setattr(plugin_mod, "BridgeSession", FakeBridge)
    monkeypatch.setattr(plugin_mod, "ACL_POLL_SECONDS", 0.001)
    yield
    for s in list(_SESSIONS.values()):
        if s.bridge is not None:
            s.bridge.close()
    _SESSIONS.clear()


GOOD = {
    "password": "pw",
    "jumpserver_url": "https://jms.example.com",
    "known_hosts": "koko.corp ssh-ed25519 AAAA",
    "reason": "排查生产故障",
}


def _plugin() -> JumpServerAuthPlugin:
    return JumpServerAuthPlugin()


async def _logged_in(tmp_path: Path) -> tuple[JumpServerAuthPlugin, Identity]:
    plugin = _plugin()
    ident = await plugin.login("alice", GOOD, tmp_path)
    return plugin, ident


# ── 表单 ─────────────────────────────────────────────────────────────

def test_every_field_carries_a_hint():
    fields = _plugin().form_fields()
    assert fields
    for field in fields:
        assert field.hint.strip(), f"{field.name} 没有 hint"
        assert field.label.strip()


def test_plugin_id_is_stable_because_it_is_written_into_AUTH_PROVIDER():
    assert _plugin().id == "jumpserver"


# ── 登录 ─────────────────────────────────────────────────────────────

async def test_login_requires_a_password_and_a_url(tmp_path: Path):
    plugin = _plugin()
    with pytest.raises(AuthError) as ei:
        await plugin.login("alice", {"jumpserver_url": "https://jms.example.com"}, tmp_path)
    assert ei.value.code == "invalid_credentials"
    with pytest.raises(AuthError):
        await plugin.login("alice", {"password": "pw"}, tmp_path)


async def test_a_non_http_url_is_refused_before_any_request(tmp_path: Path):
    plugin = _plugin()
    with pytest.raises(AuthError) as ei:
        await plugin.login("alice", {**GOOD, "jumpserver_url": "ftp://jms.example.com"}, tmp_path)
    assert ei.value.code == "invalid_credentials"
    assert FakeClient.instances == []


async def test_a_metadata_address_is_refused(tmp_path: Path):
    plugin = _plugin()
    with pytest.raises(AuthError):
        await plugin.login("alice", {**GOOD, "jumpserver_url": "https://169.254.169.254"}, tmp_path)
    assert FakeClient.instances == []


async def test_login_stores_the_session_and_derives_the_koko_target(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    assert ident.username == "alice"
    session = _SESSIONS[str(tmp_path)]
    assert session.client.login_calls == [("alice", "pw", "")]
    assert session.koko_host == "jms.example.com"
    assert session.koko_port == 2222
    assert session.reason == "排查生产故障"


async def test_koko_host_and_port_can_be_given_explicitly(tmp_path: Path):
    plugin = _plugin()
    await plugin.login("alice", {**GOOD, "koko_host": "koko.corp", "koko_port": "2223"}, tmp_path)
    session = _SESSIONS[str(tmp_path)]
    assert (session.koko_host, session.koko_port) == ("koko.corp", 2223)


async def test_a_bad_koko_port_is_refused(tmp_path: Path):
    plugin = _plugin()
    with pytest.raises(AuthError) as ei:
        await plugin.login("alice", {**GOOD, "koko_port": "99999"}, tmp_path)
    assert ei.value.code == "invalid_credentials"


async def test_a_metadata_koko_host_is_refused(tmp_path: Path):
    """KoKo 主机是读者填的地址，服务端会去连它 —— 云 metadata 地址必须拒绝。"""
    plugin = _plugin()
    with pytest.raises(AuthError) as ei:
        await plugin.login(
            "alice", {**GOOD, "koko_host": "169.254.169.254", "koko_port": "2222"}, tmp_path,
        )
    assert ei.value.code == "invalid_credentials"


# ── 集群列表 ─────────────────────────────────────────────────────────

async def test_list_clusters_turns_asset_names_into_selector_safe_names(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    FakeClient.instances[-1].assets = [
        {"id": "a1", "name": "prod k8s"},
        {"id": "a2", "name": "生产 集群"},
        {"id": "a3", "name": "prod   k8s"},
        {"id": "a4", "name": "  -leading"},
    ]
    names = await plugin.list_clusters(ident, tmp_path)
    # 没有空白、没有控制字符、不以 '-' 开头，且互不相同
    assert names == ["prod-k8s", "生产-集群", "prod-k8s-2", "leading"]


# ── 选集群 ───────────────────────────────────────────────────────────

async def test_acquire_mints_a_k8s_web_cli_token_and_points_kubeconfig_at_the_bridge(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    await plugin.list_clusters(ident, tmp_path)

    kubeconfig = await plugin.acquire(ident, "prod-k8s", tmp_path)
    client = FakeClient.instances[-1]
    assert client.token_calls == [
        {"asset_id": "asset-1", "account": "acc-1", "input_secret": "", "input_secret_type": "token"},
    ]

    channel = FakeChannel.instances[-1]
    assert channel.kwargs["username"] == "JMS-tok-1"
    assert channel.kwargs["password"] == "tok-value"
    assert channel.kwargs["host"] == "jms.example.com"
    assert channel.kwargs["port"] == 2222
    assert channel.kwargs["known_hosts"] == "koko.corp ssh-ed25519 AAAA"
    assert channel.started is True

    bridge = FakeBridge.instances[-1]
    assert bridge.channel is channel
    text = kubeconfig.yaml.decode()
    assert f"server: \"http://127.0.0.1:{FakeBridge.next_port}\"" in text
    assert f"token: \"{bridge.token}\"" in text
    assert kubeconfig.context == "prod-k8s"
    assert 'name: "prod-k8s"' in text


async def test_acquire_drives_the_reason_step_before_opening_the_session(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    await plugin.list_clusters(ident, tmp_path)
    client = FakeClient.instances[-1]
    client.token = {"id": "tok-1", "value": "tok-value", "acl": {
        "requirements": {"reason": "pending"}, "steps": ["reason"],
    }}
    client.acl_sequence = [{"id": "tok-1", "value": "tok-value", "acl": {"requirements": {"reason": "passed"}}}]

    await plugin.acquire(ident, "prod-k8s", tmp_path)
    assert client.acl_payloads == [{"step": "reason", "reason": "排查生产故障"}]
    assert FakeChannel.instances  # 走完 ACL 才开 SSH


async def test_the_reason_falls_back_to_a_default_when_left_blank(tmp_path: Path):
    plugin = _plugin()
    ident = await plugin.login("alice", {**GOOD, "reason": ""}, tmp_path)
    await plugin.list_clusters(ident, tmp_path)
    client = FakeClient.instances[-1]
    client.token = {"id": "tok-1", "value": "v", "acl": {"requirements": {"reason": "pending"}}}
    client.acl_sequence = [{"id": "tok-1", "value": "v", "acl": {"requirements": {"reason": "passed"}}}]
    await plugin.acquire(ident, "prod-k8s", tmp_path)
    assert client.acl_payloads[0]["step"] == "reason"
    assert "Culprit" in client.acl_payloads[0]["reason"]


async def test_a_review_step_is_polled_until_jumpserver_approves(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    await plugin.list_clusters(ident, tmp_path)
    client = FakeClient.instances[-1]
    waiting = {"id": "tok-1", "value": "v", "acl": {
        "requirements": {"review": "pending"}, "steps": ["review"], "review_status": "open",
    }}
    approved = {"id": "tok-1", "value": "v", "acl": {
        "requirements": {"review": "passed"}, "steps": ["review"], "review_status": "approved",
    }}
    client.token = waiting
    client.acl_sequence = [dict(waiting), dict(approved)]

    kubeconfig = await plugin.acquire(ident, "prod-k8s", tmp_path)
    assert kubeconfig.context == "prod-k8s"
    assert client.acl_payloads == []  # review 不提交，只能等


async def test_a_face_step_is_refused_with_a_true_message(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    await plugin.list_clusters(ident, tmp_path)
    client = FakeClient.instances[-1]
    client.token = {"id": "tok-1", "value": "v", "acl": {
        "requirements": {"face": "pending"}, "steps": ["face"],
    }}
    with pytest.raises(AuthError) as ei:
        await plugin.acquire(ident, "prod-k8s", tmp_path)
    assert ei.value.code == "unavailable"
    assert "face" in ei.value.message
    assert FakeChannel.instances == []


async def test_an_mfa_acl_step_without_a_code_asks_for_one(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    await plugin.list_clusters(ident, tmp_path)
    client = FakeClient.instances[-1]
    client.token = {"id": "tok-1", "value": "v", "acl": {
        "requirements": {"mfa": "pending"}, "steps": ["mfa"],
        "mfa_methods": [{"value": "otp", "label": "OTP", "challenge_required": True}],
    }}
    with pytest.raises(AuthError) as ei:
        await plugin.acquire(ident, "prod-k8s", tmp_path)
    assert ei.value.code == "mfa_required"


async def test_an_mfa_acl_step_uses_the_code_from_the_login_form(tmp_path: Path):
    plugin = _plugin()
    ident = await plugin.login("alice", {**GOOD, "otp": "654321"}, tmp_path)
    await plugin.list_clusters(ident, tmp_path)
    client = FakeClient.instances[-1]
    client.token = {"id": "tok-1", "value": "v", "acl": {
        "requirements": {"mfa": "pending"}, "steps": ["mfa"],
        "mfa_methods": [{"value": "otp", "label": "OTP", "challenge_required": True}],
    }}
    client.acl_sequence = [{"id": "tok-1", "value": "v", "acl": {"requirements": {"mfa": "passed"}}}]
    await plugin.acquire(ident, "prod-k8s", tmp_path)
    assert client.acl_payloads == [{"step": "mfa", "mfa_type": "otp", "mfa_code": "654321"}]


async def test_an_input_account_sends_the_token_from_the_form(tmp_path: Path):
    plugin = _plugin()
    ident = await plugin.login("alice", {**GOOD, "k8s_token": "sa-jwt"}, tmp_path)
    await plugin.list_clusters(ident, tmp_path)
    client = FakeClient.instances[-1]
    client.detail = {"id": "asset-1", "permed_accounts": [
        {"id": "virt-1", "alias": "@INPUT", "has_secret": False,
         "actions": [{"value": "connect", "label": "Connect"}]},
    ]}
    await plugin.acquire(ident, "prod-k8s", tmp_path)
    assert client.token_calls[0]["account"] == "@INPUT"
    assert client.token_calls[0]["input_secret"] == "sa-jwt"
    assert client.token_calls[0]["input_secret_type"] == "token"


async def test_an_asset_without_a_usable_account_never_opens_a_session(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    await plugin.list_clusters(ident, tmp_path)
    client = FakeClient.instances[-1]
    client.detail = {"id": "asset-1", "permed_accounts": [
        {"id": "acc-1", "alias": "acc-1", "has_secret": True, "actions": [{"value": "upload"}]},
        {"id": "virt-anon", "alias": "@ANON", "actions": [{"value": "connect"}]},
    ]}
    with pytest.raises(AuthError) as ei:
        await plugin.acquire(ident, "prod-k8s", tmp_path)
    assert ei.value.code == "invalid_credentials"
    assert FakeChannel.instances == []


async def test_acquire_closes_the_previous_bridge_when_switching_back(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    await plugin.list_clusters(ident, tmp_path)
    await plugin.acquire(ident, "prod-k8s", tmp_path)
    first = FakeBridge.instances[-1]
    await plugin.acquire(ident, "prod-k8s", tmp_path)
    assert first.closed is True
    assert FakeBridge.instances[-1] is not first


async def test_an_unknown_cluster_is_refused(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    with pytest.raises(AuthError) as ei:
        await plugin.acquire(ident, "nope", tmp_path)
    assert ei.value.code == "invalid_credentials"
    assert FakeChannel.instances == []


# ── 清理 ─────────────────────────────────────────────────────────────

async def test_logout_closes_the_bridge_and_drops_the_session(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    await plugin.list_clusters(ident, tmp_path)
    await plugin.acquire(ident, "prod-k8s", tmp_path)
    bridge = FakeBridge.instances[-1]
    client = FakeClient.instances[-1]

    await plugin.logout(ident, tmp_path)
    assert bridge.closed is True
    assert client.closed is True
    assert str(tmp_path) not in _SESSIONS


async def test_session_eviction_closes_the_bridge(tmp_path: Path):
    plugin, ident = await _logged_in(tmp_path)
    await plugin.list_clusters(ident, tmp_path)
    await plugin.acquire(ident, "prod-k8s", tmp_path)
    bridge = FakeBridge.instances[-1]
    plugin_mod._evict(tmp_path)
    assert bridge.closed is True
    assert str(tmp_path) not in _SESSIONS


async def test_a_missing_session_is_told_so_not_guessed(tmp_path: Path):
    plugin = _plugin()
    ident = Identity(username="alice")
    with pytest.raises(AuthError) as ei:
        await plugin.list_clusters(ident, tmp_path)
    assert ei.value.code == "unavailable"
