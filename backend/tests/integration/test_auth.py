"""Tests for the plugin-backed auth routes (T7).

Covers the dynamic-form login flow, /auth/cluster selection, status shape,
error code mapping (invalid_credentials / mfa_required / bad_otp /
unavailable), rate limiting, and `require_auth` policy.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Mapping

import pytest
from starlette.requests import Request

from app.infrastructure.auth.plugins import REGISTRY
from app.infrastructure.auth.plugins.base import AuthError, FormField, Identity, Kubeconfig
from app.infrastructure.config.settings import get_settings


# ── helpers ───────────────────────────────────────────────────────────────
def _fake_request(
    headers: list[tuple[bytes, bytes]] | None = None,
    cookies: dict[str, str] | None = None,
) -> Request:
    raw = list(headers or [])
    if cookies:
        raw.append((b"cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode()))
    scope = {
        "type": "http", "method": "GET", "path": "/api/v1/auth/status",
        "query_string": b"", "headers": raw, "scheme": "http",
        "server": ("127.0.0.1", 80), "client": ("127.0.0.1", 1),
    }
    return Request(scope)


class FakeTokenPlugin:
    """Minimal plugin the test suite can drive without `tsh` or real auth."""

    id = "token"
    label = "访问令牌"

    def __init__(self, fields: list[FormField] | None = None, *, raise_on_login: Exception | None = None, raise_on_acquire: Exception | None = None) -> None:
        self._fields = fields or [FormField(name="token", label="访问令牌", type="password")]
        self._raise = raise_on_login
        self._raise_on_acquire = raise_on_acquire
        self.acquired: list[str] = []
        self.listed_dirs: list[Path] = []

    def form_fields(self) -> list[FormField]:
        return self._fields

    async def login(self, username: str, fields: Mapping[str, str], session_dir: Path) -> Identity:
        if self._raise is not None:
            raise self._raise
        return Identity(username=username)

    async def list_clusters(self, identity: Identity, session_dir: Path) -> list[str]:
        self.listed_dirs.append(session_dir)
        return ["ctx-a", "ctx-b"]

    async def acquire(self, identity: Identity, cluster: str, session_dir: Path) -> Kubeconfig:
        self.acquired.append(cluster)
        if self._raise_on_acquire is not None:
            raise self._raise_on_acquire
        # The kubeconfig's context name is NOT the cluster name — with
        # Teleport it is "<proxy>-<cluster>". Returning a different name here
        # is what lets the test prove the route reports the kubeconfig's
        # context and not the name the client asked for.
        return Kubeconfig(
            yaml=f"fake:{cluster}\n".encode(), context=f"{cluster}-kubeconfig-context"
        )

    async def logout(self, identity: Identity, session_dir: Path) -> None:
        return None


@pytest.fixture
def fake_plugin(monkeypatch):
    """Install a FakeTokenPlugin as the active plugin for this test.

    We monkeypatch the `plugin_for` symbol where the routes import it,
    not REGISTRY (REGISTRY only holds classes; `create_plugin()` would
    instantiate them fresh each call, dropping any per-instance test
    state like `raise_on_login`).
    """
    plugin = FakeTokenPlugin()
    monkeypatch.setattr(
        "app.interface.api.v1.routes.auth.plugin_for",
        lambda provider_id=None: plugin,
    )
    monkeypatch.setattr(
        "app.interface.api.v1.routes.auth.available_plugins",
        lambda: [plugin],
    )
    yield plugin


@pytest.fixture
def fake_plugin_failing_acquire(monkeypatch):
    """A plugin that authenticates but cannot reach the cluster."""
    plugin = FakeTokenPlugin(
        raise_on_acquire=AuthError("unavailable", "not authorized to access cluster"),
    )
    monkeypatch.setattr(
        "app.interface.api.v1.routes.auth.plugin_for",
        lambda provider_id=None: plugin,
    )
    monkeypatch.setattr(
        "app.interface.api.v1.routes.auth.available_plugins",
        lambda: [plugin],
    )
    yield plugin


# ── /auth/status shape ─────────────────────────────────────────────────────
def test_status_shape(fake_plugin, monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()
    out = _status_via_dependency()
    assert out["configured"] is True
    assert out["provider"]["id"] == "token"
    field_names = [f["name"] for f in out["provider"]["fields"]]
    assert "token" in field_names
    assert out["auth_required"] is True
    assert out["client_session"] is False
    assert out["session"] is None


def test_status_passes_field_hints(fake_plugin, monkeypatch):
    """The login page renders a hint line under a field, so the route has to
    carry the plugin's hint through — not just name/label/type/required."""
    from app.infrastructure.auth.plugins.base import FormField

    fake_plugin._fields = [
        FormField(name="kubeconfig", label="kubeconfig", type="textarea",
                  required=False, hint="三选一"),
    ]
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()
    out = _status_via_dependency()
    assert out["provider"]["fields"][0]["hint"] == "三选一"


def test_status_no_provider(monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "")
    monkeypatch.setenv("API_TOKEN", "")
    get_settings.cache_clear()
    out = _status_via_dependency()
    assert out["configured"] is False
    assert out["provider"] is None
    assert out["auth_required"] is False


def test_a_plugin_whose_form_fields_raise_does_not_take_down_status(monkeypatch):
    """第三方插件的 form_fields() 抛错只丢掉那一种方式，整页不 500。"""
    from fastapi.testclient import TestClient
    from app.main import app

    class Broken:
        id = "broken"
        label = "Broken"
        uses_username = True

        def form_fields(self):
            raise RuntimeError("broken plugin")

    class Good:
        id = "good"
        label = "Good"
        uses_username = True

        def form_fields(self):
            return [FormField(name="token", label="Token", type="password")]

    monkeypatch.setattr(
        "app.interface.api.v1.routes.auth.available_plugins",
        lambda: [Broken(), Good()],
    )
    monkeypatch.setattr(
        "app.interface.api.v1.routes.auth.configured_provider_ids",
        lambda: ["broken", "good"],
    )
    r = TestClient(app).get("/api/v1/auth/status")
    assert r.status_code == 200, r.text
    ids = [p["id"] for p in r.json()["providers"]]
    assert ids == ["good"]


def test_status_client_session_bearer(fake_plugin, monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    monkeypatch.setenv("API_TOKEN", "s3cret")
    get_settings.cache_clear()
    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    r = client.get("/api/v1/auth/status", headers={"authorization": "Bearer s3cret"})
    assert r.status_code == 200
    assert r.json()["client_session"] is True


def _status_via_dependency() -> dict:
    """Call /auth/status through FastAPI (not the raw handler) so deps resolve."""
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app).get("/api/v1/auth/status").json()


# ── Happy path: status → login → cookie → /auth/cluster → logout ─────────
def test_login_and_cluster_flow(fake_plugin, monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)

    # pre-login: status shows provider, no client_session
    s0 = client.get("/api/v1/auth/status").json()
    assert s0["provider"]["id"] == "token"
    assert s0["client_session"] is False

    # login
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert "ctx-a" in body["kube_clusters"]
    assert "culprit_session" in client.cookies

    # post-login status shows session
    s1 = client.get("/api/v1/auth/status").json()
    assert s1["client_session"] is True
    assert s1["session"] == {"username": "alice"}

    # /auth/cluster without cookie → 401 (we wipe cookies on a fresh client)
    bare = TestClient(app)
    r = bare.post("/api/v1/auth/cluster", json={"cluster": "ctx-a"})
    assert r.status_code == 401

    # /auth/cluster with cookie → 200, plugin.acquire called
    r = client.post("/api/v1/auth/cluster", json={"cluster": "ctx-a"})
    assert r.status_code == 200, r.text
    assert fake_plugin.acquired == ["ctx-a"]

    # The response carries BOTH names, and they mean different things:
    #   cluster — the Teleport Kubernetes cluster the user picked
    #   context — the context name in the session kubeconfig, which is what
    #             the API's ?context= expects
    # The UI once used `cluster` for the request parameter and every call
    # answered 409, so the contract is pinned here.
    body = r.json()
    assert body["ok"] is True
    assert body["cluster"] == "ctx-a"
    assert body["context"] == "ctx-a-kubeconfig-context"

    # /auth/kube-clusters reuses list_clusters
    r = client.get("/api/v1/auth/kube-clusters")
    assert r.status_code == 200
    assert r.json() == ["ctx-a", "ctx-b"]

    # logout clears session + cookie
    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 200
    assert r.json() == {"ok": True}

    # post-logout status has no session
    s2 = client.get("/api/v1/auth/status").json()
    assert s2["client_session"] is False
    assert s2["session"] is None


# ── AuthError mapping ─────────────────────────────────────────────────────
def test_auth_error_mfa_required(fake_plugin, monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()
    fake_plugin._raise = AuthError("mfa_required", "需要 MFA")

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "x"}},
    )
    assert r.status_code == 401
    body = r.json()["detail"]
    assert body["code"] == "mfa_required"
    assert "MFA" in body["message"]


def test_auth_error_invalid_credentials(fake_plugin, monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()
    fake_plugin._raise = AuthError("invalid_credentials", "用户名或密码错误")

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "wrong"}},
    )
    assert r.status_code == 401
    body = r.json()["detail"]
    assert body["code"] == "invalid_credentials"
    assert body["message"] == "用户名或密码错误"


def test_auth_error_bad_otp(fake_plugin, monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()
    fake_plugin._raise = AuthError("bad_otp", "一次性码错误")

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "x"}},
    )
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "bad_otp"


def test_auth_error_unavailable(fake_plugin, monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()
    fake_plugin._raise = AuthError("unavailable", "服务端不可用")

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "x"}},
    )
    assert r.status_code == 503


def test_login_no_provider_returns_503(monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "")
    monkeypatch.setenv("API_TOKEN", "")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {}},
    )
    assert r.status_code == 503


def test_cluster_name_whitelist(fake_plugin, monkeypatch):
    """Bad cluster names are rejected at the DTO layer."""
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    # log in first to get a session cookie
    client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "x"}},
    )
    r = client.post("/api/v1/auth/cluster", json={"cluster": "evil; rm -rf /"})
    assert r.status_code == 422


def test_cluster_name_accepts_real_context_names(fake_plugin, monkeypatch):
    """The token plugin lists kubeconfig context names, and those are not
    `A-Za-z0-9._-`: kubectl's default is `user@cluster`, EKS contexts are ARNs.

    The old whitelist rejected both, so direct mode logged in and then could
    never pick a cluster — 422 here, 409 on every data route afterwards.
    """
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "x"}},
    )
    for name in (
        "kubernetes-admin@kubernetes",
        "arn:aws:eks:cn-north-1:123456789012:cluster/prod",
        "kind-kind",
        "gke_my-project_us-central1-a_my-cluster",
        # JumpServer 资产名常常是中文。旧白名只会拒它们 —— 登录完永远选不上集群。
        "生产库-01",
    ):
        r = client.post("/api/v1/auth/cluster", json={"cluster": name})
        assert r.status_code == 200, (name, r.text)
        assert fake_plugin.acquired[-1] == name


def test_cluster_name_rejects_option_injection(fake_plugin, monkeypatch):
    """A leading `-` would be read as a flag by `tsh kube login <name>`."""
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "x"}},
    )
    for name in ("--insecure", "-x", "a b", "a\nb", "a\tb", "\x00x", "a\x9fb"):
        r = client.post("/api/v1/auth/cluster", json={"cluster": name})
        assert r.status_code == 422, (name, r.text)


def test_cluster_select_dto_accepts_unicode_and_rejects_whitespace():
    """DTO 层直接验：中文名过，空白/控制字符/前导 `-` 不过。"""
    import pytest as _pytest
    from pydantic import ValidationError

    from app.application.dto.auth import ClusterSelectIn

    assert ClusterSelectIn(cluster="生产库-01").cluster == "生产库-01"
    for bad in ("a b", "a\nb", "a\tb", "--x", "-x", "", "x" * 254):
        with _pytest.raises(ValidationError):
            ClusterSelectIn(cluster=bad)
    # 控制字符不只 C0 与 DEL：C1（\x80-\x9f）、格式符 Cf（\u202e RLO、\u200b）
    # 与代理项 Cs 也会进日志与 argv。
    for bad in ("a\x9fb", "a\u202eb", "a\u200bb"):
        with _pytest.raises(ValidationError):
            ClusterSelectIn(cluster=bad)


# ── Rate limit (10 failures / 5min / IP) ──────────────────────────────────
def test_login_rate_limited(fake_plugin, monkeypatch):
    """反复失败的登录会被限流 —— 这才是限流器存在的理由。"""
    from app.interface.api.v1.routes import auth as auth_routes
    auth_routes._failures.clear()
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()
    fake_plugin._raise = AuthError("invalid_credentials", "用户名或密码错误")

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    codes = [
        client.post(
            "/api/v1/auth/login",
            json={"username": "alice", "fields": {"token": "wrong"}},
        ).status_code
        for _ in range(11)
    ]
    # The first 10 attempts are answered normally (401); the 11th is refused
    # before the plugin is even asked.
    assert codes[:10] == [401] * 10
    assert codes[10] == 429
    auth_routes._failures.clear()


def test_successful_logins_are_never_rate_limited(fake_plugin, monkeypatch):
    """成功的登录不占预算。

    旧的行为数的是**尝试**，于是正常使用产品也会被锁在门外：一个读者在
    五分钟里登录 11 次，第 11 次拿到 429，而部署里没有任何东西说明为什么。
    猜密码才算猜测，登录成功不是。
    """
    from app.interface.api.v1.routes import auth as auth_routes
    auth_routes._failures.clear()
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    codes = [
        client.post(
            "/api/v1/auth/login",
            json={"username": "alice", "fields": {"token": "right"}},
        ).status_code
        for _ in range(25)
    ]
    assert codes == [200] * 25, codes
    auth_routes._failures.clear()


def test_a_successful_login_clears_the_previous_failures(fake_plugin, monkeypatch):
    """先错几次，再登录成功 —— 预算归零，不会把之前那几次算在读者头上。"""
    from app.interface.api.v1.routes import auth as auth_routes
    auth_routes._failures.clear()
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)

    fake_plugin._raise = AuthError("invalid_credentials", "用户名或密码错误")
    for _ in range(3):
        r = client.post(
            "/api/v1/auth/login",
            json={"username": "alice", "fields": {"token": "wrong"}},
        )
        assert r.status_code == 401

    # The failures are on the books, and the budget is now three deep.
    assert len(auth_routes._failures) == 1
    ip = next(iter(auth_routes._failures))
    assert len(auth_routes._failures[ip]) == 3

    fake_plugin._raise = None
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "right"}},
    )
    assert r.status_code == 200
    # The success wiped them: the reader starts from a clean slate, so three
    # earlier typos do not follow him around for the rest of the window.
    assert ip not in auth_routes._failures
    auth_routes._failures.clear()


# ── require_auth ──────────────────────────────────────────────────────────
from fastapi import HTTPException  # noqa: E402

from app.infrastructure.auth import session as session_store  # noqa: E402
from app.interface.api.v1.dependencies import require_auth  # noqa: E402


def test_require_auth_dev_open(monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "")
    monkeypatch.setenv("API_TOKEN", "")
    get_settings.cache_clear()
    require_auth(_fake_request())  # no provider + no token → pass


def test_require_auth_rejects_when_token_configured(monkeypatch):
    monkeypatch.setenv("API_TOKEN", "s3cret")
    monkeypatch.setenv("AUTH_PROVIDER", "")
    get_settings.cache_clear()
    with pytest.raises(HTTPException) as ei:
        require_auth(_fake_request())
    assert ei.value.status_code == 401


def test_require_auth_accepts_bearer(monkeypatch):
    monkeypatch.setenv("API_TOKEN", "s3cret")
    get_settings.cache_clear()
    require_auth(_fake_request([(b"authorization", b"Bearer s3cret")]))


def test_require_auth_accepts_session_cookie(monkeypatch):
    monkeypatch.setenv("API_TOKEN", "s3cret")
    get_settings.cache_clear()
    s = session_store.create_session("token", Identity(username="alice"), 60)
    require_auth(_fake_request(cookies={"culprit_session": s.token}))


def test_require_auth_rejects_garbage_session(monkeypatch):
    monkeypatch.setenv("API_TOKEN", "s3cret")
    get_settings.cache_clear()
    with pytest.raises(HTTPException):
        require_auth(_fake_request(cookies={"culprit_session": "nope"}))


# ── /api/v1/clusters (a real protected route) ─────────────────────────────
def test_protected_route_401_without_session(monkeypatch):
    monkeypatch.setenv("API_TOKEN", "s3cret")
    monkeypatch.setenv("AUTH_PROVIDER", "")
    get_settings.cache_clear()
    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    assert client.get("/api/v1/clusters").status_code == 401


# ── A session with no cluster of its own ──────────────────────────────────
def test_session_without_a_cluster_does_not_read_the_host_kubeconfig(
    fake_plugin, monkeypatch, tmp_path,
):
    """The host kubeconfig is the OPERATOR's cluster.

    A session that has logged in but not yet picked a cluster has no
    kubeconfig of its own. Falling back to the host's would hand that user
    the operator's clusters — the exact failure the four-names contract in
    docs/design/teleport-names.md exists to prevent.
    """
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    # A synthetic "host" kubeconfig, so the assertion does not depend on
    # whatever kubeconfig the machine running the tests happens to carry.
    host = tmp_path / "host-kubeconfig.yaml"
    host.write_text(
        "apiVersion: v1\nkind: Config\ncurrent-context: operator-cluster\n"
        "clusters:\n- name: operator-cluster\n  cluster:\n"
        "    server: https://operator.example\n"
        "contexts:\n- name: operator-cluster\n"
        "  context: {cluster: operator-cluster, user: operator-cluster}\n"
        "users:\n- name: operator-cluster\n  user: {token: operator-token}\n"
    )
    monkeypatch.setenv("KUBECONFIG", str(host))

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )

    r = client.get("/api/v1/clusters")
    assert r.status_code == 409, r.text
    assert "operator-cluster" not in r.text


def test_failed_cluster_acquisition_revokes_the_session(
    fake_plugin_failing_acquire, monkeypatch,
):
    """A session that could not reach a cluster must not stay alive for 12
    hours looking logged in — it has no kubeconfig, so every data route
    would fail on it anyway."""
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )

    r = client.post("/api/v1/auth/cluster", json={"cluster": "ctx-a"})
    assert r.status_code in (401, 403, 503), r.text

    # The session is gone: the cookie no longer authenticates anything.
    r = client.get("/api/v1/clusters")
    assert r.status_code == 401, r.text


def test_a_failed_cluster_selection_does_not_tear_down_the_shared_dev_session(
    fake_plugin_failing_acquire, monkeypatch,
):
    """The dev session backs every Bearer/open-mode caller.

    Revoking it because ONE of them picked a cluster that failed would log
    all of them out at once — and would close the shared ApiClient out from
    under their in-flight requests.
    """
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    monkeypatch.setenv("API_TOKEN", "s3cret")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.infrastructure.auth import session as session_store
    from app.main import app
    client = TestClient(app)
    # A cookie session, so the route's cookie guard lets the request in …
    client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    # … and the Bearer header, which is what makes the route resolve the
    # SHARED dev session instead of the cookie's own.
    dev = session_store.dev_session()

    r = client.post(
        "/api/v1/auth/cluster",
        json={"cluster": "ctx-a"},
        headers={"authorization": "Bearer s3cret"},
    )
    assert r.status_code in (401, 403, 503), r.text

    # The same object: not revoked, not recreated.
    assert session_store.dev_session() is dev


def test_a_cookie_naming_the_dev_session_does_not_authenticate(
    fake_plugin, monkeypatch,
):
    """`culprit_session=dev` must not be a way in.

    The dev session has no kubeconfig of its own, so the K8s adapter falls
    back to the HOST kubeconfig for it — a cookie naming it would hand the
    host's cluster to anyone who typed the name.
    """
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    monkeypatch.setenv("API_TOKEN", "s3cret")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.infrastructure.auth import session as session_store
    from app.main import app
    client = TestClient(app)

    # The shared session exists (some Bearer caller made it).
    session_store.dev_session()
    client.cookies.set(session_store.COOKIE_NAME, session_store.DEV_TOKEN)

    r = client.get("/api/v1/clusters")
    assert r.status_code == 401, r.text


# ── A second login replaces the first session ─────────────────────────────
def test_a_second_login_revokes_the_previous_session(fake_plugin, monkeypatch):
    """登出之后再登录：旧会话必须**真的**死掉。

    浏览器重新登录时会带上**上一个会话的 cookie**。新 cookie 落地之后，
    旧 cookie 在浏览器里就没了 —— 但旧会话本身还活着：它的 kubeconfig
    还在磁盘上，它的缓存读还是热的，它会活到 TTL（12 小时）才被回收。

    也就是说：一个浏览器上可能同时挂着两个**活的**会话。这不是理论上的
    洁癖问题 —— 读者登出之后「重新登录」，如果旧会话还活着，那么下一次
    谁用这台机器就继承了它。

    所以新登录成功之后，前一个会话必须被撤销。
    """
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.infrastructure.auth import session as session_store
    from app.main import app

    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text
    first_token = client.cookies.get(session_store.COOKIE_NAME)
    assert first_token is not None
    assert session_store.get_session(first_token) is not None

    # Log in again — the browser still carries the first cookie.
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text
    second_token = client.cookies.get(session_store.COOKIE_NAME)
    assert second_token is not None
    assert second_token != first_token

    # The old session is gone server-side, not just unreachable from the
    # browser: it would otherwise hold a live kubeconfig on disk until its
    # 12-hour TTL.
    assert session_store.get_session(first_token) is None
    # The new one is alive.
    assert session_store.get_session(second_token) is not None


def test_a_failed_login_does_not_take_the_working_session_down(fake_plugin, monkeypatch):
    """失败的登录不能把**正在用**的会话一起弄掉。

    顺序很重要：旧会话是在新登录**成功之后**才撤销的。反过来的话，一次
    打错的密码就会把读者正在用的会话也打死 —— 他明明没做错什么。
    """
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.infrastructure.auth import session as session_store
    from app.main import app

    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text
    first_token = client.cookies.get(session_store.COOKIE_NAME)

    # A failed attempt, carrying the same cookie.
    fake_plugin._raise = AuthError("invalid_credentials", "凭据不对")
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "wrong"}},
    )
    assert r.status_code == 401, r.text

    # The working session survived.
    assert session_store.get_session(first_token) is not None
    s = client.get("/api/v1/auth/status").json()
    assert s["client_session"] is True


def test_logout_invalidates_the_session_scope(fake_plugin, monkeypatch):
    """登出必须把这个会话的**缓存读**一起丢掉。

    缓存键里带着会话 token（`<scope>|<cluster>|…`）。会话没了而缓存还留着，
    那个槽就一直占着，装着上一个人的 Pod 名字，直到 TTL 到期。

    会话的死法是 `revoke_session` —— 撤销会触发注册的清理钩子，钩子把
    这个会话的 scope 从 TTL 缓存里摘掉（`main._release_session_resources`）。
    这条测试钉的是**行为**（登出之后缓存没了），不是某一行代码的位置。
    """
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.application.use_cases import pods as pods_uc
    from app.infrastructure.auth import session as session_store
    from app.main import app

    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text
    token = client.cookies.get(session_store.COOKIE_NAME)
    assert token is not None

    # Something cached under this session's scope. The key is the one the
    # pods use case builds: `<scope>|<cluster>|<namespace>|<search>|<labels>`.
    key = pods_uc._list_key(token, "ctx-a", None, None, None)
    cache = pods_uc._cache_for(key)
    cache._value = ["a secret pod"]
    cache._expires_at = time.monotonic() + 300

    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 200
    assert r.json() == {"ok": True}

    # The snapshot is gone: the next person on this browser cannot read it.
    assert pods_uc._cache_for(key)._value is None


def test_a_second_login_invalidates_the_previous_session_scope(fake_plugin, monkeypatch):
    """换会话时，旧会话的缓存读也要丢掉 —— 理由同上。

    旧会话没了，但它的缓存还热着；而新会话的 scope 是**另一个** token，
    所以那份缓存不会被误读 —— 它只是**留在内存里**，直到 TTL 到期。
    缓存里是别人的 Pod 名字。
    """
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.application.use_cases import pods as pods_uc
    from app.infrastructure.auth import session as session_store
    from app.main import app

    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text
    first_token = client.cookies.get(session_store.COOKIE_NAME)
    assert first_token is not None
    key = pods_uc._list_key(first_token, "ctx-a", None, None, None)
    cache = pods_uc._cache_for(key)
    cache._value = ["a secret pod"]
    cache._expires_at = time.monotonic() + 300

    r = client.post(
        "/api/v1/auth/login",
        json={"username": "bob", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text

    assert pods_uc._cache_for(key)._value is None


def test_cluster_kubeconfig_is_written_owner_only(fake_plugin, monkeypatch):
    """Per-session kubeconfig may hold real credentials; 0600, not umask 0644."""
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.infrastructure.auth import session as session_store
    from app.main import app

    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/auth/cluster", json={"cluster": "ctx-a"})
    assert r.status_code == 200, r.text

    live = [s for s in session_store._sessions.values() if s.provider_id != "dev"]
    assert live, "expected a real session"
    assert (live[0].kubeconfig_path.stat().st_mode & 0o777) == 0o600


def test_login_reports_who_the_session_belongs_to(fake_plugin, monkeypatch):
    """登录响应带**身份** —— 插件认出来的那个，不是输入框里那个。

    前端把集群选择按身份分组：Alice 选的集群在 Bob 的会话里根本不存在
    （他的 kubeconfig 里没有那个 context），留着它，Bob 的每个请求都 409。
    所以「这次登录属于谁」必须是**事实**（插件的判断），而不是读者在
    输入框里的**声明** —— 否则一个人可以领走别人的选择。
    """
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["username"] == "alice"

    # And the status endpoint agrees — it is the server's own record.
    s = client.get("/api/v1/auth/status").json()
    assert s["session"] == {"username": "alice"}


# ── hardening: unknown provider, non-AuthError cleanup, cookie precedence ──
def test_unknown_provider_returns_503_not_500(monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "does-not-exist")
    get_settings.cache_clear()
    try:
        from fastapi.testclient import TestClient
        from app.main import app
        client = TestClient(app)
        r = client.get("/api/v1/auth/status")
        assert r.status_code == 503, r.text
        assert r.json()["detail"]["code"] == "unavailable"
        r = client.post("/api/v1/auth/login", json={"username": "a", "fields": {}})
        assert r.status_code == 503, r.text
    finally:
        get_settings.cache_clear()


def test_login_plugin_crash_revokes_the_new_session_and_returns_500(
    fake_plugin, monkeypatch,
):
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()
    fake_plugin._raise = RuntimeError("plugin bug")
    from fastapi.testclient import TestClient
    from app.infrastructure.auth import session as session_store
    from app.main import app
    before = set(session_store._sessions)
    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 500, r.text
    assert r.json()["detail"]["code"] == "internal_error"
    # No half-created session leaked, and no session cookie was issued.
    assert set(session_store._sessions) == before
    assert session_store.COOKIE_NAME not in client.cookies


def test_acquire_plugin_crash_revokes_the_session_and_allows_relogin(
    fake_plugin, monkeypatch,
):
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()
    from fastapi.testclient import TestClient
    from app.infrastructure.auth import session as session_store
    from app.main import app
    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text
    token = client.cookies.get(session_store.COOKIE_NAME)
    assert token is not None
    fake_plugin._raise_on_acquire = RuntimeError("plugin bug")
    r = client.post("/api/v1/auth/cluster", json={"cluster": "ctx-a"})
    assert r.status_code == 500, r.text
    assert r.json()["detail"]["code"] == "internal_error"
    assert session_store.get_session(token) is None
    # The session's directory is gone too.
    assert client.get("/api/v1/clusters").status_code == 401
    # The user can sign in again.
    fake_plugin._raise_on_acquire = None
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text


def test_bearer_and_cookie_together_target_the_cookie_session(fake_plugin, monkeypatch):
    """A Bearer header must not redirect cookie-endpoint operations to the
    shared dev session (its directory is shared by every open/Bearer caller)."""
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    monkeypatch.setenv("API_TOKEN", "s3cret")
    get_settings.cache_clear()
    from fastapi.testclient import TestClient
    from app.infrastructure.auth import session as session_store
    from app.main import app
    client = TestClient(app)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
    )
    assert r.status_code == 200, r.text
    token = client.cookies.get(session_store.COOKIE_NAME)
    cookie_sess = session_store.get_session(token)
    assert cookie_sess is not None
    dev = session_store.dev_session()
    assert dev.kubeconfig_path.exists() is False

    r = client.post(
        "/api/v1/auth/cluster",
        json={"cluster": "ctx-a"},
        headers={"authorization": "Bearer s3cret"},
    )
    assert r.status_code == 200, r.text
    # Wrote the COOKIE session's kubeconfig, not the shared dev session's.
    assert cookie_sess.kubeconfig_path.exists()
    assert dev.kubeconfig_path.exists() is False

    fake_plugin.listed_dirs.clear()
    r = client.get(
        "/api/v1/auth/kube-clusters",
        headers={"authorization": "Bearer s3cret"},
    )
    assert r.status_code == 200, r.text
    assert fake_plugin.listed_dirs == [cookie_sess.dir]

    # Logout with both credentials still revokes the cookie session, and
    # leaves the shared dev session alive.
    r = client.post("/api/v1/auth/logout", headers={"authorization": "Bearer s3cret"})
    assert r.status_code == 200, r.text
    assert session_store.get_session(token) is None
    assert session_store.dev_session() is dev


def test_stateful_plugin_state_survives_across_requests(monkeypatch):
    """A plugin that stores state on `self` sees the same instance across
    login → list_clusters/acquire → logout route calls."""
    from app.infrastructure.auth import plugins as pmod
    from app.infrastructure.auth.plugins import base as plugin_base

    class StatefulPlugin:
        id = "stateful_route_test"
        label = "stateful"

        def __init__(self) -> None:
            self.session_token = ""

        def form_fields(self):
            return [plugin_base.FormField(name="password", label="pw", type="password")]

        async def login(self, username, fields, session_dir):
            self.session_token = "tok-" + username
            return plugin_base.Identity(username=username)

        async def list_clusters(self, identity, session_dir):
            assert self.session_token == "tok-" + identity.username
            return ["ctx-state"]

        async def acquire(self, identity, cluster, session_dir):
            assert self.session_token == "tok-" + identity.username
            return plugin_base.Kubeconfig(b"state: ok\n", context=cluster)

        async def logout(self, identity, session_dir):
            self.session_token = ""

    monkeypatch.setitem(pmod.REGISTRY, "stateful_route_test", StatefulPlugin)
    monkeypatch.setenv("AUTH_PROVIDER", "stateful_route_test")
    get_settings.cache_clear()
    pmod._reset_plugin_cache()
    try:
        from fastapi.testclient import TestClient
        from app.main import app
        client = TestClient(app)
        r = client.post(
            "/api/v1/auth/login",
            json={"username": "alice", "fields": {"password": "x"}},
        )
        assert r.status_code == 200, r.text
        assert r.json()["kube_clusters"] == ["ctx-state"]
        r = client.post("/api/v1/auth/cluster", json={"cluster": "ctx-state"})
        assert r.status_code == 200, r.text
        r = client.get("/api/v1/auth/kube-clusters")
        assert r.status_code == 200, r.text
        assert r.json() == ["ctx-state"]
        assert pmod.get_plugin("stateful_route_test").session_token == "tok-alice"
        r = client.post("/api/v1/auth/logout")
        assert r.status_code == 200, r.text
        assert pmod.get_plugin("stateful_route_test").session_token == ""
    finally:
        pmod._reset_plugin_cache()
        get_settings.cache_clear()


# ── 会话 Cookie 的属性 ────────────────────────────────────────────────────
#
# 这三个属性没有测试断言过，改坏了不会有任何门禁发现 —— 而它们各自挡的是
# 一类真实的事：`HttpOnly` 挡 XSS 读走 token，`SameSite=Strict` 挡跨站携带，
# `Secure` 挡明文链路上泄漏（反代后面它依赖 uvicorn 看到 https scheme）。

def _login_cookie_header(fake_plugin, monkeypatch, *, base_url: str = "http://testserver") -> str:
    monkeypatch.setenv("AUTH_PROVIDER", "token")
    get_settings.cache_clear()
    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app, base_url=base_url)
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "fields": {"token": "any"}},
        headers={"origin": base_url, "sec-fetch-site": "same-origin"},
    )
    assert r.status_code == 200, r.text
    return r.headers["set-cookie"]


def test_the_session_cookie_is_httponly_and_samesite_strict(fake_plugin, monkeypatch):
    header = _login_cookie_header(fake_plugin, monkeypatch)
    assert "culprit_session=" in header
    assert "HttpOnly" in header
    assert "SameSite=strict" in header.replace("samesite", "SameSite")
    assert "Path=/" in header


def test_the_session_cookie_is_not_secure_over_plain_http(fake_plugin, monkeypatch):
    """明文链路上带 Secure 等于不发 Cookie —— 登录会「成功」但每个请求 401。"""
    header = _login_cookie_header(fake_plugin, monkeypatch)
    assert "Secure" not in header


def test_the_session_cookie_is_secure_over_https(fake_plugin, monkeypatch):
    header = _login_cookie_header(fake_plugin, monkeypatch, base_url="https://console.example")
    assert "Secure" in header


# ── 没配认证配置 = 拒绝，不是开放（C2）────────────────────────────────────
#
# 从前 `AUTH_PROVIDER` 和 `API_TOKEN` 都留空就等于开放模式：运维忘了配，
# API 就交给任何匿名调用方。现在要开放必须显式 `ALLOW_OPEN_MODE=true`。

def test_missing_auth_configuration_refuses_requests(monkeypatch):
    """忘了配认证方式 → 每个 API 请求都是 401，不是静默放行。"""
    monkeypatch.setenv("AUTH_PROVIDER", "")
    monkeypatch.setenv("AUTH_PROVIDERS", "")
    monkeypatch.setenv("API_TOKEN", "")
    monkeypatch.setenv("ALLOW_OPEN_MODE", "false")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.main import app

    r = TestClient(app).get("/api/v1/clusters")
    assert r.status_code == 401, r.text


def test_explicit_open_mode_allows_requests(monkeypatch):
    """显式 ALLOW_OPEN_MODE=true 且没配认证方式 → 放行（本地开发路径）。"""
    monkeypatch.setenv("AUTH_PROVIDER", "")
    monkeypatch.setenv("AUTH_PROVIDERS", "")
    monkeypatch.setenv("API_TOKEN", "")
    monkeypatch.setenv("ALLOW_OPEN_MODE", "true")
    get_settings.cache_clear()

    from fastapi.testclient import TestClient
    from app.main import app

    r = TestClient(app).get("/api/v1/clusters")
    # 鉴权放行了（再看集群会因没有有效 kubeconfig 报 503 —— 那是另一回事）。
    assert r.status_code != 401, r.text


def test_status_says_an_unconfigured_deployment_is_unconfigured(monkeypatch):
    """status 如实报告「没有认证方式也没有开放」—— 登录页据此说清该设什么。"""
    monkeypatch.setenv("AUTH_PROVIDER", "")
    monkeypatch.setenv("AUTH_PROVIDERS", "")
    monkeypatch.setenv("API_TOKEN", "")
    monkeypatch.setenv("ALLOW_OPEN_MODE", "false")
    get_settings.cache_clear()

    out = _status_via_dependency()
    assert out["auth_unconfigured"] is True
    assert out["open_mode"] is False
    # 仍然「要求认证」：服务器拒绝每个请求。若这里报 false，前端会把它当
    # 开放模式，把读者带到一张进不去的空壳。
    assert out["auth_required"] is True


def test_status_reports_open_mode_when_explicitly_enabled(monkeypatch):
    monkeypatch.setenv("AUTH_PROVIDER", "")
    monkeypatch.setenv("AUTH_PROVIDERS", "")
    monkeypatch.setenv("API_TOKEN", "")
    monkeypatch.setenv("ALLOW_OPEN_MODE", "true")
    get_settings.cache_clear()

    out = _status_via_dependency()
    assert out["open_mode"] is True
    assert out["auth_unconfigured"] is False
    assert out["auth_required"] is False
