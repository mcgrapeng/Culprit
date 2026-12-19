"""会话死掉时，它占着的资源必须跟着死。

一个会话占着三样东西：私有目录（里面是真实的 kubeconfig）、K8s 客户端池里的
一个 `ApiClient`（拿着那份 kubeconfig 的活凭证）、以及按 `<会话 token>|…`
存的一份缓存读数。

会话自己的死路（`_drop_locked`）会删目录、会跑插件钩子 —— 但客户端池和缓存
都是**按 token 索引**的，那两边不知道会话没了。于是每个超时过期的会话、
每个被 `MAX_SESSIONS` 挤掉的会话，都留下一个还开着的 `ApiClient`（连接池 +
一份已经不该存在的 kubeconfig 的凭证）和一份缓存读数，直到它们各自的 TTL
自己到期。

这个部署就是为「个人电脑上长开着」准备的：会话整天来来去去。所以会话一死，
这些就得跟着走。

回归锁两件事：
1. 会话死 → 池里的客户端被丢掉、缓存被清掉。
2. 共享的 dev 会话（开放模式 / Bearer）**不能**被一起丢掉 —— 它背后是所有
   匿名调用者，掉了就是「仪表盘突然读不到 Pod」，而原因跟读者毫无关系。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.infrastructure.auth import session as session_store
from app.infrastructure.cache.ttl_cache import TTLCache
from app.infrastructure.k8s.client import pool as pool_module

# The hook lives in app.main (the composition root) — importing it is what
# registers it with the session store. That import is the thing under test:
# the wiring between the session store and the app-wide resources.
import app.main  # noqa: F401  (registers the eviction hook)

_KUBECONFIG = """
apiVersion: v1
kind: Config
clusters:
- cluster: {server: https://a.example}
  name: c1
contexts:
- context: {cluster: c1, user: u1}
  name: ctx-a
current-context: ctx-a
users:
- name: u1
  user: {}
"""


@pytest.fixture
def kubeconfig(tmp_path) -> str:
    p = tmp_path / "kubeconfig.yaml"
    p.write_text(_KUBECONFIG)
    return str(p)


@pytest.fixture
def pool(monkeypatch) -> pool_module.KubernetesClientPool:
    """Make the global pool the one this test inspects."""
    p = pool_module.KubernetesClientPool()
    p.initialize()
    monkeypatch.setattr(pool_module, "_pool", p)
    return p


def _clients_for(pool: pool_module.KubernetesClientPool, token: str) -> list:
    return [k for k in pool._clients if k[0] == token]


async def test_a_revoked_session_releases_its_pool_client(pool, kubeconfig):
    """吊销一个会话 → 它的 ApiClient 被丢掉（凭证不活得比会话久）。"""
    session_store._sessions.clear()
    sess = session_store.create_session("token", session_store.Identity(username="alice"), 60)
    pool.get(sess.token, kubeconfig, "ctx-a")
    assert _clients_for(pool, sess.token), "precondition: the session owns a client"

    session_store.revoke_session(sess.token)

    assert _clients_for(pool, sess.token) == [], (
        "the dead session's ApiClient is still open — it holds credentials for a "
        "kubeconfig that no longer exists"
    )


async def test_an_expired_session_releases_its_pool_client(pool, kubeconfig):
    """超时过期的会话走的是另一条路（`sweep_expired`），也必须释放。

    这条路以前完全没有覆盖：吊销是显式的、会走 `post_logout`，而 TTL 过期
    是后台的 —— 一个开了几天的控制台上，它才是常态。
    """
    session_store._sessions.clear()
    sess = session_store.create_session("token", session_store.Identity(username="alice"), -1)
    pool.get(sess.token, kubeconfig, "ctx-a")
    assert _clients_for(pool, sess.token)

    session_store.sweep_expired()

    assert _clients_for(pool, sess.token) == []


async def test_a_session_pushed_out_by_the_cap_releases_its_pool_client(pool, kubeconfig, monkeypatch):
    """会话数超过上限而被挤掉的那一个 → 也必须释放。

    这是会话死的第三条路。前两条（显式吊销、TTL 过期）都有人记得，但这一条
    是**别人**登录时顺带发生的：新建一个会话，发现自己超过 MAX_SESSIONS，
    就把最老的那一个踢掉。被踢掉的那个读者什么都没做，他的客户端却还开着。

    README 里写着「会话占着的东西都随会话一起死」，这句话包含这一条，所以
    这里把它锁住。
    """
    session_store._sessions.clear()
    monkeypatch.setattr(session_store, "MAX_SESSIONS", 2)

    old = session_store.create_session("token", session_store.Identity(username="alice"), 60)
    pool.get(old.token, kubeconfig, "ctx-a")
    assert _clients_for(pool, old.token), "precondition: the session owns a client"

    # Fill the table to the cap, then push it over: the oldest goes.
    session_store.create_session("token", session_store.Identity(username="bob"), 60)
    session_store.create_session("token", session_store.Identity(username="carol"), 60)

    assert old.token not in session_store._sessions, (
        "precondition: the oldest session was pushed out"
    )
    assert _clients_for(pool, old.token) == [], (
        "the pushed-out session's ApiClient is still open — it holds credentials "
        "for a kubeconfig that was deleted with the session"
    )


async def test_a_dead_session_takes_its_cached_reads_with_it():
    """会话死 → 它那份缓存读数跟着清。

    缓存键是 `<会话 token>|…`，所以它不会串到别人的会话上去；但一个死掉的
    会话把自己的答案留在内存里，直到 TTL 自己到期。
    """
    session_store._sessions.clear()
    sess = session_store.create_session("token", session_store.Identity(username="alice"), 60)

    calls = 0

    async def loader() -> str:
        nonlocal calls
        calls += 1
        return "payload"

    cache = TTLCache(f"{sess.token}|ctx|ns", 30.0)
    await cache.get_or_load(loader)
    assert calls == 1

    session_store.revoke_session(sess.token)

    # The snapshot is gone, so the next read goes back to the cluster.
    await cache.get_or_load(loader)
    assert calls == 2, "the dead session's cached snapshot was still served"
    cache.dispose()


async def test_the_shared_dev_session_is_not_dropped(pool, kubeconfig):
    """dev 会话是所有匿名调用者共用的 —— 不能被一起清掉。

    开放模式（没有认证插件）和 Bearer 令牌都走这个合成会话。丢掉它的池条目
    就是把所有在途请求的 ApiClient 从脚下抽走，读者看到的现象是「仪表盘
    突然读不到 Pod」，而原因跟他毫无关系。
    """
    session_store._sessions.clear()
    dev = session_store.dev_session()
    pool.get(dev.token, kubeconfig, "ctx-a")
    assert _clients_for(pool, dev.token), "precondition: the dev session owns a client"

    # The production paths never revoke it (it lives for ten years) — but the
    # hook must be safe if they ever do.
    session_store.revoke_session(dev.token)

    assert _clients_for(pool, dev.token), (
        "the shared dev session's client was dropped — every anonymous caller "
        "loses its ApiClient at once"
    )


async def test_the_release_hook_ignores_the_dev_token_directly(pool, kubeconfig):
    """钩子本身就得认得 dev —— 不能靠「dev 不会被吊销」这种推理兜底。"""
    pool.get(session_store.DEV_TOKEN, kubeconfig, "ctx-a")
    assert _clients_for(pool, session_store.DEV_TOKEN)

    app.main._release_session_resources(Path(session_store.DEV_TOKEN))

    assert _clients_for(pool, session_store.DEV_TOKEN), (
        "the hook dropped the shared dev session's client"
    )
