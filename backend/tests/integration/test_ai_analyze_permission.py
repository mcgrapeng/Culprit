"""日志分析接口的权限门。

日志分析会把日志原文发给模型。日志是集群读取里敏感的那一半
（`viewer` 角色被故意排除在 `pods.logs` 之外），所以这个接口需要的
不止是 `ai.use`——它还需要读日志的权限。

只有 `ai.use` 就够的话，一个「有权用模型、但无权读日志」的角色也能
把日志内容送到模型去：日志原文是客户端带过来的，服务端不重读，
于是服务端没有任何机会发现这个人本来读不到那些日志。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.application.use_cases.permissions import PermissionUseCases
from app.domain.entities.permissions import AppUser, Role
from app.interface.api.v1.dependencies import permission_uc
from app.main import app
from tests.fakes import FakePermissionRepo


@pytest.fixture
def repo() -> FakePermissionRepo:
    r = FakePermissionRepo()
    r.seed_builtin_roles()
    return r


@pytest.fixture
def client(repo: FakePermissionRepo):
    uc = PermissionUseCases(repo, cache_ttl=0)
    app.dependency_overrides[permission_uc] = lambda: uc
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_analyze_needs_a_read_permission_not_just_ai_use(client, repo):
    repo.roles[98] = Role(id=98, name="model-only", permissions=("ai.use",))
    repo.users["dev"] = AppUser(id=1, username="dev", roles=("model-only",))
    r = client.post(
        "/api/v1/ai/analyze/default/cache-001",
        json={"provider_id": 1, "log_lines": ["line one"]},
    )
    assert r.status_code == 403
    # 缺的是「读日志 或 读事件」之一 —— 两者都没��就拒。
    assert "pods.logs" in r.json()["detail"]["permission"]


def test_the_event_permission_alone_is_enough_for_the_unified_path(client, repo):
    """只读事件、不读日志的角色，依然能带着事件原文提问。

    `events.read` 在 viewer 角色里，`pods.logs` 不在 —— 事件提问是 viewer
    原本就有的能力，合成一条通路之后不能把它悄悄降级掉。
    """
    repo.roles[95] = Role(id=95, name="event-reader", permissions=("ai.use", "events.read"))
    repo.users["dev"] = AppUser(id=1, username="dev", roles=("event-reader",))
    r = client.post(
        "/api/v1/ai/analyze/default/cache-001",
        json={"provider_id": 1, "question": "这些事件说明什么", "context": "# Events\n- Warning OOMKilled"},
    )
    # 权限过了；再往后是 provider 之类的事（这里没有 provider，所以是
    # 400），但绝不该是 403。
    assert r.status_code != 403


def test_the_cluster_ask_endpoint_is_gone(client, repo):
    """集群级提问已下线 —— 端点不该还在。

    留着它的话，读者还能用一个「快照」问出与仪表盘重复的答案，而那份
    快照的权限口径与仪表盘不一致（旧的那条路是前端拼的）。
    """
    repo.roles[96] = Role(id=96, name="model-only", permissions=("ai.use",))
    repo.users["dev"] = AppUser(id=1, username="dev", roles=("model-only",))
    r = client.post(
        "/api/v1/ai/ask",
        json={"provider_id": 1, "question": "哪个 Pod 在反复重启", "context": "{}"},
    )
    # 404（路由不存在）或 405（路径存在但方法不匹配）都行 —— 要点是
    # **没有这条通路**，而不是「它返回了某个特定的状态码」。
    assert r.status_code in (404, 405)


def test_analyze_is_allowed_with_both_permissions(client, repo):
    repo.roles[97] = Role(id=97, name="analyst", permissions=("ai.use", "pods.logs"))
    repo.users["dev"] = AppUser(id=1, username="dev", roles=("analyst",))
    r = client.post(
        "/api/v1/ai/analyze/default/cache-001",
        json={"provider_id": 1, "log_lines": ["line one"]},
    )
    # 权限过了；再往后是 provider 之类的事（这里没有 provider，
    # 所以是 400），但绝不该是 403。
    assert r.status_code != 403


