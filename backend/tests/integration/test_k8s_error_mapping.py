"""A Kubernetes failure must not become a bare 500.

The list endpoints used to let `ApiException` escape: an RBAC denial, an
apiserver rate limit or a read timeout became `500 Internal Server Error`
with a plain-text body, and the frontend could only show its generic
"加载失败" — the user could not tell "I lack permission" from "the cluster
is down" from "we are being rate-limited".
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from kubernetes.client.exceptions import ApiException
from urllib3 import HTTPConnectionPool
from urllib3.exceptions import MaxRetryError, ReadTimeoutError

from app.interface.api.v1.dependencies import k8s_repo
from app.main import app


class RaisingK8s:
    """An adapter whose every call fails the same way."""

    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def list_pods(self, *a, **k):
        raise self.exc

    async def list_events(self, *a, **k):
        raise self.exc

    async def list_nodes(self, *a, **k):
        raise self.exc

    async def list_namespaces(self, *a, **k):
        raise self.exc

    async def get_pod(self, *a, **k):
        raise self.exc


@pytest.fixture
def client_for():
    def _make(exc: Exception) -> TestClient:
        app.dependency_overrides[k8s_repo] = lambda: RaisingK8s(exc)
        return TestClient(app)
    yield _make
    app.dependency_overrides.clear()


def _api_exception(status: int, headers: dict | None = None) -> ApiException:
    e = ApiException(status=status, reason="boom")
    e.headers = headers or {}
    return e


def test_an_rbac_denial_is_403_not_500(client_for):
    client = client_for(_api_exception(403))
    r = client.get("/api/v1/pods")
    assert r.status_code == 403, r.text
    assert "权限" in r.json()["detail"]


def test_a_rate_limit_is_429_with_retry_after(client_for):
    client = client_for(_api_exception(429, {"Retry-After": "7"}))
    r = client.get("/api/v1/pods")
    assert r.status_code == 429, r.text
    assert r.headers.get("Retry-After") == "7"


def test_a_read_timeout_is_504(client_for):
    client = client_for(ReadTimeoutError(None, "http://127.0.0.1", "read timed out"))
    r = client.get("/api/v1/pods")
    assert r.status_code == 504, r.text


def test_the_error_the_kubernetes_client_really_raises_is_504(client_for):
    """The class the client produces is not the class the mapping caught.

    urllib3 retries a timed-out read and then raises `MaxRetryError`, which
    is a sibling of `ReadTimeoutError`, not a child. Catching only the child
    left the real failure as a bare 500.
    """
    err = MaxRetryError(
        HTTPConnectionPool(host="127.0.0.1", port=6443),
        "https://127.0.0.1:6443/api/v1/namespaces",
        reason=ReadTimeoutError(None, "http://127.0.0.1", "read timed out"),
    )
    client = client_for(err)
    r = client.get("/api/v1/pods")
    assert r.status_code == 504, r.text


def test_an_apiserver_error_is_502(client_for):
    client = client_for(_api_exception(500))
    r = client.get("/api/v1/pods")
    assert r.status_code == 502, r.text


def test_an_upstream_401_is_403_not_a_lost_culprit_session(client_for):
    """The browser treats every 401 as "session gone" and bounces to login.

    An apiserver rejecting the session's cluster token (401 from K8s) must
    therefore surface as 403, or a wrong target token logs the reader out of
    Culprit instead of showing the failure.
    """
    client = client_for(_api_exception(401))
    for path in ("/api/v1/pods", "/api/v1/pods/default/p"):
        r = client.get(path)
        assert r.status_code == 403, f"{path} -> {r.status_code} {r.text}"


def test_an_upstream_401_says_the_credentials_were_rejected_not_denied(client_for):
    """401 与 403 是两件事，措辞不能混。

    两者都答 403（上游 401 透传成 401 会被浏览器当成「Culprit 会话没了」而
    把人弹回登录页），但读者要做的事完全不同：403 是去要权限，401 是重新
    登录 —— Teleport 证书或 exec 插件的令牌在会话中途过期属于后者。把它
    说成「没有权限」会让人去找权限管理员要一份他本来就有的权限。
    """
    client = client_for(_api_exception(401))
    detail = client.get("/api/v1/pods").json()["detail"]
    assert detail["code"] == "credentials_rejected"
    assert "重新登录" in detail["message"]
    assert "没有权限" not in detail["message"]

    denied = client_for(_api_exception(403)).get("/api/v1/pods").json()["detail"]
    assert "没有权限" in denied


@pytest.mark.parametrize(
    "path", ["/api/v1/pods", "/api/v1/pods/stats", "/api/v1/events", "/api/v1/nodes"],
)
def test_every_list_endpoint_maps_the_failure(client_for, path):
    client = client_for(_api_exception(403))
    r = client.get(path)
    assert r.status_code == 403, f"{path} -> {r.status_code} {r.text}"
