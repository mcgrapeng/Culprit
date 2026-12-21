"""Verify Teleport plugin and auth registry import cleanly without stdlib pty (Windows)."""
from __future__ import annotations

import importlib
import importlib.abc
import sys

import pytest

import app.infrastructure.auth.plugins as auth_plugins_pkg
from app.infrastructure.auth.plugins.base import AuthError


class _BlockPtyFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname == "pty":
            raise ModuleNotFoundError("No module named 'pty'", name="pty")
        return None


def test_import_teleport_plugin_without_pty(monkeypatch):
    """Importing the auth plugin registry must succeed when stdlib pty is absent (Windows)."""
    original_teleport = sys.modules.get("app.infrastructure.auth.plugins.teleport")
    monkeypatch.delitem(sys.modules, "pty", raising=False)
    monkeypatch.delitem(
        sys.modules, "app.infrastructure.auth.plugins.teleport", raising=False
    )
    if original_teleport is not None:
        monkeypatch.setattr(auth_plugins_pkg, "teleport", original_teleport)
    finder = _BlockPtyFinder()
    monkeypatch.setattr(sys, "meta_path", [finder, *sys.meta_path])

    teleport_mod = importlib.import_module("app.infrastructure.auth.plugins.teleport")
    assert teleport_mod.pty is None
    assert hasattr(teleport_mod, "TeleportPlugin")


@pytest.mark.asyncio
async def test_run_with_pty_raises_auth_error_when_pty_unavailable(monkeypatch):
    """Calling _run_with_pty when pty is unavailable raises a clear AuthError."""
    from app.infrastructure.auth.plugins import teleport

    monkeypatch.setattr(teleport, "pty", None)
    with pytest.raises(AuthError) as exc_info:
        await teleport._run_with_pty(["tsh", "login"], [b"password"])

    assert exc_info.value.code == "teleport_unsupported_platform"
    assert "pty" in exc_info.value.message.lower()
