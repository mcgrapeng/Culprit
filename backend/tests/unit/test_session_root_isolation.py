"""The test suite must never write into the running server's session directory.

`SESSIONS_ROOT` resolves to `backend/app/data/sessions` — the SAME directory
the live server reads its session kubeconfigs from. A test that writes a
session kubeconfig there replaces the live server's file, and the running app
then offers a phantom cluster (a fake `127.0.0.1:1` server) that times out
on every query. That is what happened: `test_stale_context_live.py` wrote a
fake kubeconfig into the dev session and the console started advertising a
cluster that did not exist.

The isolation is set up once, in conftest's autouse `_isolate_env`. This
module pins the invariant so a future test cannot quietly reintroduce it.
"""
from __future__ import annotations

from pathlib import Path

from app.infrastructure.auth import session as sess


def test_the_session_root_is_redirected_away_from_the_runtime_directory(tmp_path):
    """The fixture must point SESSIONS_ROOT somewhere disposable."""
    runtime_root = sess.PACKAGE_DATA_ROOT / "sessions"
    assert sess.SESSIONS_ROOT != runtime_root, (
        "SESSIONS_ROOT 仍指向运行时的会话目录 —— 测试会污染线上服务的 kubeconfig"
    )
    assert Path(sess.SESSIONS_ROOT).is_relative_to(tmp_path), (
        f"会话目录没有落在临时目录里：{sess.SESSIONS_ROOT}"
    )


def test_the_runtime_session_root_is_never_touched_by_a_session_write():
    """Writing a session kubeconfig must not create anything under the
    runtime root — that is exactly the failure mode we are pinning."""
    runtime_root = sess.PACKAGE_DATA_ROOT / "sessions"
    before = sorted(runtime_root.iterdir()) if runtime_root.is_dir() else []

    directory = sess.SESSIONS_ROOT / "some-token"
    directory.mkdir(mode=0o700, parents=True)
    (directory / "kubeconfig.yaml").write_text("apiVersion: v1\n")

    after = sorted(runtime_root.iterdir()) if runtime_root.is_dir() else []
    assert before == after, (
        "测试往运行时会话目录里写了东西："
        f"{[p.name for p in after if p not in before]}"
    )
