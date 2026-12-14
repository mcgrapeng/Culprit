"""密钥掩码只给能管模型的人。

**为什么掩码也算凭证。** 掩码是 `sk-a***b3cd` —— 头四个字符和尾四个字符。
对一把 OpenAI key 来说，头四个是 `sk-p` 这种固定前缀，尾四个是随机但
**固定**的四个字符：知道它就等于知道了这把 key 的一个稳定指纹。拿它去
比对别的系统里这把 key 的掩码，可以确认「那边也是这把」。

所以 `ai.use`（能调用模型，但管不了模型）不该拿到它。`ai.manage` 需要它
—— 设置页要显示当前配的是哪把 key，编辑表单也要靠它认出「这个值是掩码
而不是新 key」。

**列表本身仍然要 `ai.use`。** AI 面板靠它找当前启用的模型；那是「用模型」
的一部分，不是「管模型」的一部分。分的是**字段**，不是整条路由。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.application.use_cases.permissions import PermissionUseCases
from app.domain.entities.ai import AIProviderConfig
from app.domain.entities.permissions import AppUser, Role
from app.interface.api.v1.dependencies import ai_repo, permission_uc
from app.main import app
from tests.fakes import FakePermissionRepo


class _OneProviderRepo:
    """A store with exactly one provider that has a key."""

    def __init__(self):
        self.rows = {
            1: AIProviderConfig(
                id=1, name="Prod", provider="openai", model="gpt-4o",
                api_key="sk-abcdefgh1234", api_base="https://api.openai.com/v1",
            ),
        }

    async def list_providers(self):
        return list(self.rows.values())

    async def get_provider(self, pid):
        return self.rows.get(pid)

    async def add_provider(self, cfg):
        self.rows[cfg.id or 1] = cfg
        return cfg

    async def update_provider(self, cfg):
        self.rows[cfg.id] = cfg
        return cfg

    async def remove_provider(self, pid):
        return True

    async def set_default(self, pid):
        return self.rows[pid]

    async def enable_provider(self, pid):
        return self.rows[pid]

    async def disable_provider(self, pid):
        return self.rows[pid]


@pytest.fixture
def repo() -> FakePermissionRepo:
    r = FakePermissionRepo()
    r.seed_builtin_roles()
    return r


@pytest.fixture
def client(repo: FakePermissionRepo):
    uc = PermissionUseCases(repo, cache_ttl=0)
    app.dependency_overrides[permission_uc] = lambda: uc
    app.dependency_overrides[ai_repo] = lambda: _OneProviderRepo()
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_a_caller_who_may_use_the_model_does_not_get_the_mask(client, repo):
    repo.roles[96] = Role(id=96, name="model-only", permissions=("ai.use",))
    repo.users["dev"] = AppUser(id=1, username="dev", roles=("model-only",))

    r = client.get("/api/v1/ai/providers")

    assert r.status_code == 200, r.text
    body = r.json()
    # The list itself is readable — the AI panel needs it.
    assert body, "the provider list must still be readable with ai.use"
    # But the masked key is not in it.
    assert body[0]["api_key_masked"] == ""


def test_a_caller_who_may_manage_the_models_gets_the_mask(client, repo):
    repo.roles[95] = Role(
        id=95, name="model-admin", permissions=("ai.use", "ai.manage")
    )
    repo.users["dev"] = AppUser(id=1, username="dev", roles=("model-admin",))

    r = client.get("/api/v1/ai/providers")

    assert r.status_code == 200, r.text
    masked = r.json()[0]["api_key_masked"]
    assert masked, "a caller with ai.manage must see the mask"
    assert masked == "sk-a***1234"


def test_the_mask_never_carries_the_whole_key(client, repo):
    """Sanity: the mask is a mask, in every role."""
    repo.roles[94] = Role(id=94, name="admin", permissions=("ai.use", "ai.manage"))
    repo.users["dev"] = AppUser(id=1, username="dev", roles=("admin",))

    r = client.get("/api/v1/ai/providers")

    masked = r.json()[0]["api_key_masked"]
    assert "sk-abcdefgh1234" not in masked
    assert masked.count("*") == 3


def test_the_route_still_needs_ai_use(client, repo):
    """分的是字段，不是整条路由 —— 但 `ai.use` 仍然是读列表的前提。"""
    repo.roles[93] = Role(id=93, name="no-ai", permissions=("pods.read",))
    repo.users["dev"] = AppUser(id=1, username="dev", roles=("no-ai",))

    r = client.get("/api/v1/ai/providers")

    assert r.status_code == 403
    assert r.json()["detail"]["permission"] == "ai.use"
