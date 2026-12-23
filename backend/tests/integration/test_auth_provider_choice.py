"""多种登录方式：/auth/status 列出全部，/auth/login 按提交的 provider 走。"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping

from fastapi.testclient import TestClient

from app.infrastructure.auth.plugins.base import FormField, Identity, Kubeconfig


class _Plugin:
    def __init__(self, pid: str, label: str) -> None:
        self.id = pid
        self.label = label

    def form_fields(self) -> list[FormField]:
        return [FormField(name=f"{self.id}_field", label=self.id)]

    async def login(self, username: str, fields: Mapping[str, str], session_dir: Path) -> Identity:
        return Identity(username=username)

    async def list_clusters(self, identity: Identity, session_dir: Path) -> list[str]:
        return []

    async def acquire(self, identity: Identity, cluster: str, session_dir: Path) -> Kubeconfig:
        return Kubeconfig(yaml=b"x", context=cluster)

    async def logout(self, identity: Identity, session_dir: Path) -> None:
        return None


def _client(monkeypatch, plugins):
    import app.interface.api.v1.routes.auth as auth_route
    monkeypatch.setattr(auth_route, "available_plugins", lambda: plugins)

    def _plugin_for(provider_id=None):
        for p in plugins:
            if p.id == provider_id:
                return p
        if provider_id:
            raise ValueError(f"unknown auth provider: {provider_id!r}")
        return plugins[0] if len(plugins) == 1 else None

    monkeypatch.setattr(auth_route, "plugin_for", _plugin_for)
    from app.main import app
    return TestClient(app)


def test_status_lists_every_offered_method_and_leaves_provider_empty(monkeypatch):
    t, c = _Plugin("teleport", "Teleport"), _Plugin("credentials", "集群凭证")
    client = _client(monkeypatch, [t, c])
    body = client.get("/api/v1/auth/status").json()
    assert [p["id"] for p in body["providers"]] == ["teleport", "credentials"]
    assert [p["label"] for p in body["providers"]] == ["Teleport", "集群凭证"]
    assert body["providers"][0]["fields"][0]["name"] == "teleport_field"
    # 多种并存时不再替读者认定某一种（老前端读 provider 时它必须是空的），
    # 但 configured / auth_required 仍为真。
    assert body["provider"] is None
    assert body["configured"] is True
    assert body["auth_required"] is True


def test_a_single_method_is_still_exposed_as_provider(monkeypatch):
    client = _client(monkeypatch, [_Plugin("teleport", "Teleport")])
    body = client.get("/api/v1/auth/status").json()
    assert body["provider"]["id"] == "teleport"
    assert [p["id"] for p in body["providers"]] == ["teleport"]


def test_login_routes_to_the_chosen_method(monkeypatch):
    t, c = _Plugin("teleport", "Teleport"), _Plugin("credentials", "集群凭证")
    client = _client(monkeypatch, [t, c])
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"credentials_field": "x"}, "provider": "credentials"},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_login_without_a_choice_is_503_when_several_are_offered(monkeypatch):
    client = _client(monkeypatch, [_Plugin("teleport", "Teleport"), _Plugin("credentials", "c")])
    r = client.post("/api/v1/auth/login", json={"username": "alice", "fields": {}})
    assert r.status_code == 503


def test_login_with_an_unknown_provider_is_400(monkeypatch):
    client = _client(monkeypatch, [_Plugin("teleport", "Teleport")])
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {}, "provider": "nope"},
    )
    assert r.status_code == 400


async def test_login_status_exposes_uses_username_and_advanced_and_allows_blank_username(monkeypatch):
    class NoUserPlugin:
        id = "nopass"
        label = "凭据"
        uses_username = False

        def form_fields(self):
            return [
                FormField(name="kubeconfig", label="kubeconfig", type="textarea"),
                FormField(name="otp", label="OTP", type="otp", required=False, advanced=True),
            ]

        async def login(self, username, fields, session_dir):
            assert username == ""
            return Identity(username="kc-owner")

        async def list_clusters(self, identity, session_dir):
            return []

        async def acquire(self, identity, cluster, session_dir):
            return Kubeconfig(yaml=b"x", context=cluster)

        async def logout(self, identity, session_dir):
            return None

    client = _client(monkeypatch, [NoUserPlugin()])
    s = client.get("/api/v1/auth/status").json()
    p = s["providers"][0]
    assert p["uses_username"] is False
    assert p["fields"][0]["advanced"] is False
    assert p["fields"][1]["advanced"] is True

    r = client.post("/api/v1/auth/login", json={"fields": {"kubeconfig": "apiVersion: v1"}, "provider": "nopass"})
    assert r.status_code == 200, r.text
    assert r.json()["username"] == "kc-owner"
