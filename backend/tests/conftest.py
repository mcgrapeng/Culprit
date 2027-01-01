"""Shared test fixtures.

The app's Settings read `backend/.env` (env_file). Real deployment values
there leak into tests that assert "unconfigured" behaviour — and one of
them even spawned a real `tsh login` against the production proxy. Force
the auth-related settings to empty for every test; individual tests may
re-set env vars as needed (monkeypatch.setenv wins over env_file).

**Why `env_file` is neutralised, not just the keys.** Emptying a key in
`os.environ` is not enough: `Settings` is built by pydantic-settings from
`env_file=".env"`, so any key the developer has in `backend/.env` that this
fixture does not name keeps its real value. That is how `AUTH_PROVIDERS`
(singular `AUTH_PROVIDER` was in the list, plural was not) turned every
unauthenticated integration test into a 401 on any machine with a populated
`.env`, while a clean checkout passed 48/48 — a leak that only failed on the
developer's own box. Pointing `env_file` at a path that does not exist makes
"unconfigured" mean the same thing everywhere; tests that need a value set
it explicitly, and they still win over the (now absent) file.

Also clears the in-memory session store between tests: T6 wires
`current_session()` into the dependency tree, so any HTTP integration test
that hits an auth-guarded route ends up registering the dev session in the
global `_sessions` dict. `test_auth_session` then sees leftover state and
its eviction assertions fail.
"""
from __future__ import annotations

import pytest

from app.infrastructure.auth import session as sess
from app.infrastructure.config import settings as settings_module
from app.infrastructure.config.settings import get_settings

_ENV_LEAK_VARS = (
    "TELEPORT_PROXY",
    "TELEPORT_USER",
    "TELEPORT_CLUSTER",
    "TELEPORT_AUTH",
    "TELEPORT_AUTOLOGIN_PASSWORD",
    "AUTH_PROVIDER",
    "AUTH_PROVIDERS",
    "API_TOKEN",
    # **开放模式要显式开启**：测试默认就把它开起来（与以前「没配认证
    # = 开放」的测试行为对齐），要测「没配认证 = 拒绝」的用例自己清掉它。
    "ALLOW_OPEN_MODE",
)

# The developer's own proxy (ALL_PROXY=socks5://…) leaks in the other
# direction: importing litellm builds an httpx client that honours it and
# dies with "socksio is not installed" before a single assertion runs.
# Tests must see a proxy-free environment.
_PROXY_LEAK_VARS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "SOCKS_PROXY",
    "socks_proxy",
)


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch, tmp_path):
    # Point the session store at a per-test directory. SESSIONS_ROOT normally
    # resolves to backend/app/data/sessions — the SAME directory the running
    # server uses. A test that writes a session kubeconfig (a fake one, with
    # a 127.0.0.1:1 server) therefore replaced the live server's kubeconfig
    # and the running app started offering a phantom cluster that timed out on
    # every query. Isolating the root here closes that for every test, not
    # just the ones that remember to.
    monkeypatch.setattr(sess, "SESSIONS_ROOT", tmp_path / "sessions")
    # 登录前置准备的 `persist_setting` 会写「当前 cwd 下的 .env」—— 测试的 cwd
    # 就是 backend/，不隔离的话一次 prepare 就改掉了开发机上的真 .env。
    from app.infrastructure.config import env_file

    monkeypatch.setattr(env_file, "env_file_path", lambda: tmp_path / ".env")
    # 容器里这个变量把 `.env` 指到数据卷；宿主 shell 里若残留它，测试会读/写
    # 到别的文件而不是上面的 tmp_path。
    monkeypatch.delenv("CULPRIT_ENV_FILE", raising=False)
    # 不让 `Settings` 读开发机的 backend/.env（见模块 docstring）：只清名单里的
    # 键不够，名单外的键（`AUTH_PROVIDERS` 就是这么漏的）会带着真值进测试。
    # 指向一个不存在的路径 = 「没配置」，而测试自己 setenv 的值照旧生效。
    monkeypatch.setitem(
        settings_module.Settings.model_config, "env_file", str(tmp_path / "no-such.env"),
    )
    for var in _ENV_LEAK_VARS:
        monkeypatch.setenv(var, "")
    # 测试统一在开放模式下运行（除专门测 fail-closed 的用例）。
    monkeypatch.setenv("ALLOW_OPEN_MODE", "true")
    # `persist_setting` 直接写 os.environ（绕过 monkeypatch），所以这些键要
    # 先登记到 monkeypatch 里，teardown 才会把测试里写进去的值抹掉。
    for var in (
        "TSH_BINARY",
        "CREDENTIALS_ALLOW_HTTP",
        "CREDENTIALS_ALLOW_PRIVATE_NETWORK",
        "CREDENTIALS_EXEC_BIN_DIRS",
    ):
        monkeypatch.delenv(var, raising=False)
    for var in _PROXY_LEAK_VARS:
        monkeypatch.delenv(var, raising=False)
    # The developer's own ~/.kube/config must not leak into tests either: the
    # cluster-list route reads the host kubeconfig, and on a machine where that
    # file is unreadable (sandbox, restricted home) every test that builds the
    # app fails with PermissionError instead of the "no cluster configured"
    # answer it was written for. A nonexistent path = unconfigured; tests that
    # need a kubeconfig set KUBECONFIG themselves.
    monkeypatch.setenv("KUBECONFIG", str(tmp_path / "no-such-kubeconfig.yaml"))
    monkeypatch.delenv("TELEPORT_AUTOLOGIN_PASSWORD", raising=False)
    get_settings.cache_clear()
    sess._sessions.clear()
    # The model-call budget is per-process state too: a test that spends it
    # would otherwise make the next test see a 429 it never asked for.
    from app.interface.api.v1.routes import ai as ai_routes

    ai_routes._ai_calls.clear()
    ai_routes._provider_calls.clear()
    # The login rate limiter is per-process state as well — and it counts
    # FAILED attempts. A test that fails a login on purpose would otherwise
    # make the next test see a 429 it never asked for, from an IP that is the
    # test client. Clear it with the rest of the process state.
    from app.interface.api.v1.routes import auth as auth_routes

    auth_routes._failures.clear()
    # The preflight limiter is per-process state too, and it counts ATTEMPTS
    # (there is no "failed preflight" to count). A test that spends the budget
    # would otherwise make the next test see a 429 it never asked for.
    auth_routes._pf_calls.clear()
    yield
    get_settings.cache_clear()
    sess._sessions.clear()
    ai_routes._ai_calls.clear()
    ai_routes._provider_calls.clear()
    auth_routes._failures.clear()
    auth_routes._pf_calls.clear()


@pytest.fixture(scope="session", autouse=True)
def _database_schema():
    """Create the SQL schema once per test session.

    `create_all` is idempotent and the engine is disposed right after, so no
    connection leaks out of this fixture's event loop into a test's.
    """
    import asyncio
    from pathlib import Path

    from app.infrastructure.persistence.db import get_engine
    from app.infrastructure.persistence.models.orm import Base

    if get_settings().database_url.startswith("sqlite"):
        Path("data").mkdir(parents=True, exist_ok=True)

    async def _create() -> None:
        engine = get_engine()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(_create())
    yield
