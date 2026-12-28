"""Login sessions issued after successful auth.

Every session owns a private ``0700`` directory under ``SESSIONS_ROOT``
holding the kubeconfig produced during `acquire`. Sessions are in-memory:
process restart drops all sessions (users re-login) — acceptable for an
operator console and avoids a persistence layer nobody asked for.
"""
from __future__ import annotations

import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from app.infrastructure.auth.plugins.base import Identity

COOKIE_NAME = "culprit_session"


def bearer_matches(header: str, api_token: str) -> bool:
    """Whether `header` is exactly `Bearer <api_token>` — for any input.

    `secrets.compare_digest` raises `TypeError` on a `str` containing non-ASCII
    characters ("comparing strings with non-ASCII characters is not supported").
    An `Authorization` header is attacker-controlled and h11 accepts arbitrary
    bytes in it, so an unauthenticated caller could make every guarded request
    500 with one header — a traceback per request, and a 500 where the answer
    should have been 401.

    Encoding both sides to bytes first keeps the constant-time comparison and
    removes the exception: a non-ASCII header simply does not match.
    """
    if not api_token:
        return False
    return secrets.compare_digest(
        header.encode("utf-8", "surrogateescape"),
        f"Bearer {api_token}".encode("utf-8"),
    )


# 会话目录必须锚在包根（…/backend/data/sessions），不能随 CWD 漂移：从仓库根
# 起 `python -m app.server` 会把真实 kubeconfig 落到 ./data 而不是 backend/data，
# 备份和权限口径都得跟着变。
#
# 这个常量是「生产路径」的真相，不该被测试改写 —— 所以运行时的可覆盖根
# 另开一个名字（见下），测试断言的是这个。
PACKAGE_DATA_ROOT = Path(__file__).resolve().parents[2] / "data"
SESSIONS_ROOT = PACKAGE_DATA_ROOT / "sessions"
MAX_SESSIONS = 256
DEV_TOKEN = "dev"

_lock = Lock()


@dataclass
class Session:
    token: str
    provider_id: str
    identity: Identity
    dir: Path
    expires_at: float

    @property
    def kubeconfig_path(self) -> Path:
        return self.dir / "kubeconfig.yaml"


# shortcut: 进程内存储。单进程部署（app/server.py 只起一个 worker）下它是
# 共享状态，没问题；起多个 worker 就会变成每进程一份，同一个人的请求落到
# 不同进程会被当成「未登录」。真要多 worker 时挪进 SQLite（数据已经在那儿）。
_sessions: dict[str, Session] = {}

# 会话被丢弃时的收尾钩子（过期 / 吊销 / 淘汰，全部走 _drop）。登录插件在这里登记
# **长驻资源**的清理：SSH 隧道活在会话的生命周期里，而 session.py 不知道插件的
# 存在 —— 插件知道 session，方向只有一边，所以登记动作由插件发起。
#
# 停机清孤儿（`purge_orphans`）**不走** _drop：那时目录早就没有内存里的会话对应，
# 它只把磁盘上的目录 rmtree 掉，不跑钩子（进程要退出了，没有东西需要关）。
_EVICT_HOOKS: list = []  # list[Callable[[Path], None]]


def on_evict(fn) -> None:
    """Register a sync callable run with the session dir when a session dies.

    Runs AFTER the session lock is released — a hook may call back into this
    module (or into anything that does) without deadlocking.
    """
    _EVICT_HOOKS.append(fn)


def _finalize(session_dir: Path | None) -> None:
    """Clean up after a session's in-memory entry is gone. Caller holds no lock.

    Hooks run first (a plugin releases a long-lived resource, e.g. the SSH
    tunnel), then the directory is removed. A hook that raises must not stop
    the directory from being deleted.
    """
    if session_dir is None:
        return
    for fn in _EVICT_HOOKS:
        try:
            fn(session_dir)
        except Exception:  # noqa: BLE001 — 清理钩子不许把删除本身炸掉
            pass
    shutil.rmtree(session_dir, ignore_errors=True)


def _ensure_sessions_root() -> None:
    """Create the session root owner-only, and fix it when it already exists.

    The root is named after nothing sensitive, but every child **is a session
    token** — the cookie value itself. `mkdir(parents=True, exist_ok=True)`
    with no mode leaves it at the process umask (0755 on a normal host), so
    any other local account can `ls` the directory and read a 12-hour session
    token straight off the names, then forge the cookie.

    Each session's own directory is already 0700 (`create_session`); that
    protects the kubeconfig *inside* it, not the token that names it. This is
    the half that was missing. `chmod` also runs when the directory already
    exists, so a root created by an older build is tightened on the next
    login instead of staying world-readable forever.
    """
    SESSIONS_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        SESSIONS_ROOT.chmod(0o700)
    except OSError:
        # A read-only mount or a foreign-owned directory must not stop a
        # login — but it must be said out loud, because the tokens in it are
        # readable by whoever owns it.
        from app.infrastructure.logging import get_logger
        get_logger("auth.session").warning(
            "session.root.chmod_failed", path=str(SESSIONS_ROOT),
        )


def create_session(provider_id: str, identity: Identity, ttl_seconds: int) -> Session:
    _ensure_sessions_root()
    token = secrets.token_urlsafe(32)
    dir_ = SESSIONS_ROOT / token
    dir_.mkdir(mode=0o700)
    s = Session(token=token, provider_id=provider_id, identity=identity,
                dir=dir_, expires_at=time.monotonic() + ttl_seconds)
    evicted: list[Path] = []
    with _lock:
        while len(_sessions) >= MAX_SESSIONS:
            oldest = min(_sessions, key=lambda t: _sessions[t].expires_at)
            dropped = _drop_locked(oldest)
            if dropped is not None:
                evicted.append(dropped.dir)
        _sessions[token] = s
    for d in evicted:
        _finalize(d)
    return s


def get_session(token: str | None) -> Session | None:
    """Resolve a session by its token — the cookie path.

    The dev session is deliberately NOT reachable here. It is the shared
    synthetic identity behind Bearer/open-mode, it has no kubeconfig of its
    own, and the K8s adapter falls back to the HOST kubeconfig for it. A
    cookie that named it would therefore hand the host's cluster credentials
    to anyone who typed "culprit_session=dev" into their browser — the
    token value is not a proof of provenance.
    """
    if not token or token == DEV_TOKEN:
        return None
    expired_dir: Path | None = None
    with _lock:
        s = _sessions.get(token)
        if s is None:
            return None
        if s.expires_at < time.monotonic():
            dropped = _drop_locked(token)
            expired_dir = dropped.dir if dropped is not None else None
        else:
            return s
    _finalize(expired_dir)
    return None


def revoke_session(token: str | None) -> None:
    if not token:
        return
    with _lock:
        dropped = _drop_locked(token)
    _finalize(dropped.dir if dropped is not None else None)


def sweep_expired() -> int:
    now = time.monotonic()
    dead_dirs: list[Path] = []
    with _lock:
        dead = [t for t, s in _sessions.items() if s.expires_at < now]
        for t in dead:
            dropped = _drop_locked(t)
            if dropped is not None:
                dead_dirs.append(dropped.dir)
    for d in dead_dirs:
        _finalize(d)
    return len(dead_dirs)


def purge_orphans() -> int:
    """Delete session dirs with no in-memory Session.

    Sessions live in memory only, so a restart orphans every directory under
    SESSIONS_ROOT — each holding a real kubeconfig with a long-lived token.
    Called on shutdown (all of them are orphans then) and on startup (reap
    whatever a previous run or a crash left behind).

    Single-process only, which is no loss: `_sessions` is per-process, so a
    second worker could never serve another worker's cookie anyway, and its
    startup would reap directories that worker is actively using. Run one
    worker (or put a sticky load balancer in front) if you need more.
    """
    if not SESSIONS_ROOT.is_dir():
        return 0
    with _lock:
        live = {s.dir.resolve() for s in _sessions.values()}
    removed = 0
    for child in SESSIONS_ROOT.iterdir():
        if not child.is_dir():
            continue
        try:
            if child.resolve() in live:
                continue
            shutil.rmtree(child)
            removed += 1
        except OSError:
            pass
    return removed


def dev_session() -> Session:
    with _lock:
        s = _sessions.get(DEV_TOKEN)
        if s is None:
            _ensure_sessions_root()
            dir_ = SESSIONS_ROOT / DEV_TOKEN
            dir_.mkdir(mode=0o700, exist_ok=True)
            s = Session(token=DEV_TOKEN, provider_id="dev",
                        identity=Identity(username="dev"),
                        dir=dir_, expires_at=time.monotonic() + 10 * 365 * 86400)
            _sessions[DEV_TOKEN] = s
        return s


def _drop_locked(token: str) -> Session | None:
    """Pop one session from the in-memory table. Caller holds `_lock`.

    Only forgets the entry; the cleanup (hooks + rmtree) is `_finalize`, which
    every caller runs AFTER releasing the lock — hooks may call back into this
    module and re-entering a non-reentrant lock would deadlock the thread.
    """
    return _sessions.pop(token, None)
