"""会话生命周期：建目录 0700、过期清理、登出删目录、上限淘汰。"""
from __future__ import annotations

import time

from app.infrastructure.auth import session as sess
from app.infrastructure.auth.plugins.base import Identity


def _ident(name: str = "alice") -> Identity:
    return Identity(username=name)


def test_create_session_makes_private_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(sess, "SESSIONS_ROOT", tmp_path / "sessions")
    s = sess.create_session("token", _ident(), ttl_seconds=60)
    assert s.dir.is_dir()
    assert oct(s.dir.stat().st_mode)[-3:] == "700"
    assert s.kubeconfig_path == s.dir / "kubeconfig.yaml"
    assert sess.get_session(s.token) is not None


def test_expired_session_is_cleaned_on_read(tmp_path, monkeypatch):
    monkeypatch.setattr(sess, "SESSIONS_ROOT", tmp_path / "sessions")
    s = sess.create_session("token", _ident(), ttl_seconds=60)
    sess._sessions[s.token].expires_at = time.monotonic() - 1   # 强制过期
    assert sess.get_session(s.token) is None
    assert not s.dir.exists()


def test_revoke_removes_dir_and_token(tmp_path, monkeypatch):
    monkeypatch.setattr(sess, "SESSIONS_ROOT", tmp_path / "sessions")
    s = sess.create_session("token", _ident(), ttl_seconds=60)
    sess.revoke_session(s.token)
    assert not s.dir.exists()
    assert sess.get_session(s.token) is None


def test_max_sessions_evicts_oldest_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(sess, "SESSIONS_ROOT", tmp_path / "sessions")
    monkeypatch.setattr(sess, "MAX_SESSIONS", 2)
    a = sess.create_session("token", _ident("a"), 60)
    b = sess.create_session("token", _ident("b"), 60)
    c = sess.create_session("token", _ident("c"), 60)
    assert not a.dir.exists()          # 最老的被淘汰且目录删除
    assert sess.get_session(a.token) is None
    assert b.dir.exists() and c.dir.exists()


def test_dev_session_is_shared(tmp_path, monkeypatch):
    monkeypatch.setattr(sess, "SESSIONS_ROOT", tmp_path / "sessions")
    d1, d2 = sess.dev_session(), sess.dev_session()
    assert d1.token == d2.token == "dev"


def test_the_dev_session_is_not_reachable_through_a_cookie(tmp_path, monkeypatch):
    """`get_session` is the cookie path, and the dev session is not a cookie.

    The dev session carries no kubeconfig, so the K8s adapter falls back to
    the HOST kubeconfig for it. A cookie that named it would hand the host's
    cluster to anyone who typed "culprit_session=dev" — the token value is
    not a proof of provenance.
    """
    monkeypatch.setattr(sess, "SESSIONS_ROOT", tmp_path / "sessions")
    dev = sess.dev_session()
    assert sess.get_session(dev.token) is None


def test_evict_hooks_run_outside_the_session_lock(tmp_path, monkeypatch):
    """收尾钩子不能在持有会话锁时跑 —— 钩子会反调 session 自己的函数。

    钩子若在锁内跑，一个反调（`get_session` / `revoke_session` / `create_session`）
    就会在非重入锁上自锁。用另一个线程加超时跑，死锁就 fail 而不是挂住。
    """
    import threading

    from app.infrastructure.auth import session as s

    monkeypatch.setattr(s, "SESSIONS_ROOT", tmp_path / "sessions")
    seen: list[bool] = []

    def hook(_dir) -> None:
        # 钩子在锁外 ⇒ 这里再拿锁不会自锁。
        acquired = s._lock.acquire(timeout=1.0)
        if acquired:
            s._lock.release()
        seen.append(acquired)

    monkeypatch.setattr(s, "_EVICT_HOOKS", [hook])
    session = s.create_session("token", _ident(), ttl_seconds=60)

    done = threading.Event()

    def _revoke() -> None:
        s.revoke_session(session.token)
        done.set()

    t = threading.Thread(target=_revoke, daemon=True)
    t.start()
    assert done.wait(timeout=3.0), "revoke_session deadlocked inside the evict hook"
    assert seen == [True]
    assert not session.dir.exists()


def test_evict_hooks_run_before_the_dir_is_removed(tmp_path, monkeypatch):
    """钩子仍然在 rmtree 之前跑，而且抛异常不会阻止目录删除。"""
    from app.infrastructure.auth import session as s

    monkeypatch.setattr(s, "SESSIONS_ROOT", tmp_path / "sessions")
    dir_seen: list[bool] = []

    def hook(d) -> None:
        dir_seen.append(d.is_dir())
        raise RuntimeError("boom")

    monkeypatch.setattr(s, "_EVICT_HOOKS", [hook])
    session = s.create_session("token", _ident(), ttl_seconds=60)
    s.revoke_session(session.token)
    assert dir_seen == [True]
    assert not session.dir.exists()
