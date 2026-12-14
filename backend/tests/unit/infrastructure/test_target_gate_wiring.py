"""三处「用户说去哪，服务端就去哪」都真的过了那道门。

`test_target_guard.py` 守的是**规则本身**。这个文件守的是**接线**：规则
写得再好，只要有一处调用点没接上，那处就是洞。

三处入口：

1. `credentials` 插件的表单（API Server 地址），
2. `credentials` 插件的粘贴 kubeconfig（里面的 `server:`），
3. AI provider 的 `api_base`。

第 2 条曾经**完全没接** —— 表单那条路有闸，粘贴那条路没有，于是粘贴一份
kubeconfig 就是绕过闸的办法。而第 3 条带着 API key 和集群日志原文，是三处
里后果最重的一处。

所以这个文件的断言方式是**行为**，不是「某个函数被调用了」：真的走一遍登录
或 provider 保存，看请求有没有被挡下来。
"""
from __future__ import annotations

import pytest

from app.infrastructure.auth.plugins.base import AuthError
from app.infrastructure.auth.plugins.credentials import CredentialsPlugin

#: A kubeconfig whose only cluster points at the cloud metadata endpoint.
METADATA_KUBECONFIG = """apiVersion: v1
kind: Config
clusters:
- cluster:
    server: https://169.254.169.254
  name: c
users:
- name: u
  user:
    token: t
contexts:
- context:
    cluster: c
    user: u
  name: ctx
current-context: ctx
"""

#: The same, spelled the way that gets past a naive string check.
MAPPED_METADATA_KUBECONFIG = METADATA_KUBECONFIG.replace(
    "https://169.254.169.254", "https://[::ffff:169.254.169.254]"
)

#: A kubeconfig pointing at a metadata endpoint by name.
NAMED_METADATA_KUBECONFIG = METADATA_KUBECONFIG.replace(
    "https://169.254.169.254", "https://metadata.google.internal"
)


@pytest.fixture
def plugin() -> CredentialsPlugin:
    return CredentialsPlugin()


@pytest.fixture
def probed(monkeypatch):
    """Stub the network probe; return the dict it records into."""
    seen: dict[str, object] = {}

    def fake(path, context):
        seen["path"] = path
        seen["context"] = context

    monkeypatch.setattr(
        "app.infrastructure.auth.plugins.credentials._probe", fake
    )
    return seen


@pytest.fixture
def session_dir(tmp_path):
    d = tmp_path / "sess"
    d.mkdir(mode=0o700)
    return d


def _fields(**over: str) -> dict[str, str]:
    base = {
        "kubeconfig": "", "server": "", "bearer_token": "",
        "cluster_user": "", "cluster_password": "", "insecure": "",
    }
    base.update(over)
    return base


# ── 1) 表单 ───────────────────────────────────────────────────────────────
@pytest.mark.parametrize("server", [
    "169.254.169.254",
    "https://169.254.169.254",
    "https://[::ffff:169.254.169.254]",
    "https://metadata.google.internal",
    "https://metadata.google.internal.",
])
async def test_the_form_refuses_a_metadata_address(plugin, probed, session_dir, server):
    with pytest.raises(AuthError) as e:
        await plugin.login("alice", _fields(server=server, bearer_token="t"), session_dir)
    assert e.value.code == "invalid_credentials"
    # 没有探测发生：请求在出门之前就被挡下了。
    assert probed == {}


# ── 2) 粘贴的 kubeconfig ─────────────────────────────────────────────────
@pytest.mark.parametrize("kubeconfig", [
    METADATA_KUBECONFIG,
    MAPPED_METADATA_KUBECONFIG,
    NAMED_METADATA_KUBECONFIG,
])
async def test_a_pasted_kubeconfig_cannot_reach_a_metadata_address(
    plugin, probed, session_dir, kubeconfig
):
    """粘贴这条路曾经完全没有闸 —— 表单有，粘贴没有。

    kubeconfig 是一串集群，SDK 会去连用户选中的那一个。所以里面每一个
    `server:` 都得过闸，不只是 current-context 那一个。
    """
    with pytest.raises(AuthError) as e:
        await plugin.login("alice", _fields(kubeconfig=kubeconfig), session_dir)
    assert e.value.code == "invalid_credentials"
    assert probed == {}


async def test_a_pasted_kubeconfig_with_a_normal_cluster_still_works(
    plugin, probed, session_dir
):
    """闸没有把正常用法挡掉 —— 内部集群是这个插件的正当用途。"""
    kubeconfig = METADATA_KUBECONFIG.replace(
        "https://169.254.169.254", "https://10.0.0.5:6443"
    )
    identity = await plugin.login("alice", _fields(kubeconfig=kubeconfig), session_dir)
    assert identity.username == "alice"
    assert probed["context"] == "ctx"


# ── 3) AI provider 的 api_base ───────────────────────────────────────────
@pytest.mark.parametrize("api_base", [
    "https://169.254.169.254/v1",
    "https://[::ffff:169.254.169.254]/v1",
    "https://metadata.google.internal/v1",
    "https://metadata.google.internal./v1",
])
async def test_an_ai_provider_cannot_point_at_a_metadata_endpoint(api_base):
    """api_base 是 API key 和集群日志原文投递出去的地方。

    这次改的是**网关**（域层的 `check_literal`），不是接线 —— 所以断言在
    实体那一层。接线本身由 `test_ai_address_gate_is_wired` 覆盖。
    """
    from app.domain.entities.ai import AIProviderConfig

    cfg = AIProviderConfig(
        id=1, name="x", provider="openai", model="gpt-4o",
        api_key="k", api_base=api_base,
    )
    with pytest.raises(ValueError):
        cfg.validate()


async def test_the_ai_address_gate_is_wired(monkeypatch):
    """接线本身：provider 保存时，那道 DNS 闸真的会跑。

    域层只看地址本身，解析那一步在基础设施层、由组合根注入。少了注入，
    一个解析到 metadata 的**域名**就会溜过去 —— 而那是域层看不见的。
    """
    from app.application.use_cases.ai import AIUseCases
    from app.domain.entities.ai import AIProviderConfig

    calls: list[str] = []

    def checker(api_base: str) -> None:
        calls.append(api_base)
        raise ValueError("resolved to a metadata endpoint")

    class Repo:
        async def list_providers(self): return []
        async def get_provider(self, i): return None
        async def add_provider(self, c): return c
        async def update_provider(self, c): return c
        async def remove_provider(self, i): return True
        async def set_default(self, i): return None
        async def enable_provider(self, i): return None
        async def disable_provider(self, i): return None

    uc = AIUseCases(Repo(), address_checker=checker)
    cfg = AIProviderConfig(
        id=None, name="x", provider="openai", model="gpt-4o",
        api_key="k", api_base="https://internal.example/v1",
    )
    with pytest.raises(ValueError):
        await uc.upsert_provider(cfg)
    assert calls == ["https://internal.example/v1"]


async def test_an_ai_provider_may_still_point_at_an_internal_model_server():
    """内网模型服务照常能用 —— 这是自托管产品的常态，不是漏洞。

    闸要挡的是「拿凭证」（metadata），不是「连内网」。
    """
    from app.domain.entities.ai import AIProviderConfig

    cfg = AIProviderConfig(
        id=1, name="local vllm", provider="openai", model="qwen3",
        api_key="k", api_base="https://10.0.0.9:8000/v1",
    )
    cfg.validate()  # 不抛
