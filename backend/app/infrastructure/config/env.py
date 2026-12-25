"""Process-level configuration helpers: host identity guard and .env location.

The server is often started from a shell that already holds a Teleport
session, and `tsh login` exports session identity variables into that shell.
``TELEPORT_KUBE_CLUSTER`` is one of those: its value is a kubeconfig *context*
name ("<proxy>-<cluster>"), not a registered Kubernetes cluster name, so
letting it reach `tsh login` makes the command fail with "Kubernetes cluster
... is not registered in this Teleport cluster" — and it is not a Culprit
setting anyway. Clear it at startup; the Teleport plugin also clears it for
every child process it spawns.

``TELEPORT_CLUSTER`` is deliberately NOT cleared here: it is a real deployment
setting (`Settings.teleport_cluster`), and clearing it made environment-based
configuration (Docker / systemd / Kubernetes) silently fall back to the proxy
hostname or a stale `.env` value. The plugin's per-session child env explicitly
sets both variables to "" so a host shell export still cannot affect `tsh`.

This module also owns ``resolve_env_file()``: both Settings and the preflight
writer (`env_file.py`) must agree on where `.env` lives. In the container the
root filesystem is read-only, so `CULPRIT_ENV_FILE` points it at the data
volume. Lives here (importing nothing from the app) to avoid the
settings → env_file → logging → settings import cycle.
"""
from __future__ import annotations

import os
from pathlib import Path

#: The .env file can be moved onto a writable volume (the container's data
#: volume, when the root filesystem is read-only). Default stays the cwd's
#: .env, which is what local development and `scripts/start.sh` use.
ENV_FILE_ENV_VAR = "CULPRIT_ENV_FILE"


def resolve_env_file() -> Path:
    """The `.env` path shared by Settings and the preflight writer."""
    override = os.environ.get(ENV_FILE_ENV_VAR, "").strip()
    return Path(override) if override else Path.cwd() / ".env"

#: Teleport identity variables inherited from the host shell that are not
#: deployment settings. TELEPORT_CLUSTER is intentionally absent: it is read
#: by Settings, and the plugin clears it for child processes.
HOST_IDENTITY_VARS: tuple[str, ...] = ("TELEPORT_KUBE_CLUSTER",)


def sanitize_host_identity() -> list[str]:
    """Remove inherited non-setting Teleport identity vars from this process.

    Returns the names that were actually present, so the caller can log
    them. Safe to call more than once.
    """
    removed: list[str] = []
    for var in HOST_IDENTITY_VARS:
        value = os.environ.pop(var, None)
        # An empty value is as good as unset (tsh treats "" as unset), so it
        # is cleared but not reported — the log line is for real surprises.
        if value:
            removed.append(var)
    return removed
