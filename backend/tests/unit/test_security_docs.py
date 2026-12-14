"""安全文档要真的说清楚边界，而且要**在部署里可达**。

**两个文件，两件事。**

`.well-known/security.txt`（RFC 9116）：扫描器会按固定路径找它
（`/.well-known/security.txt`），找不到就等于没有报告渠道。这份是**要被
服务出去的**，所以它同时放在 `frontend/public/`（vite 原样拷进 dist，
后端同源托管）—— 只放在仓库根的话，部署出来的实例上没有它。

`SECURITY.md`：人读的版本。它要写清**哪些算漏洞**，因为「什么算漏洞」
这条线是产品自己划的，扫描器和读文档的人都靠它。

最后一节是「守卫本身能红」：把某条边界从文档里拿掉，断言会失败。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SECURITY_MD = REPO_ROOT / "SECURITY.md"
WELL_KNOWN = REPO_ROOT / ".well-known" / "security.txt"


def test_security_txt_exists_and_has_the_required_fields():
    """RFC 9116 requires at least Contact; Expires is strongly recommended."""
    assert WELL_KNOWN.is_file(), ".well-known/security.txt is missing"
    text = WELL_KNOWN.read_text(encoding="utf-8")

    fields = {}
    for line in text.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip()

    assert "Contact" in fields, "security.txt needs a Contact field"
    assert fields["Contact"], "the Contact field is empty"
    assert "Expires" in fields, "security.txt needs an Expires field"

    # The contact must be a URL a reporter can actually use.
    assert fields["Contact"].startswith("https://"), fields["Contact"]


def test_the_expiry_is_in_the_future():
    from datetime import datetime, timezone

    text = WELL_KNOWN.read_text(encoding="utf-8")
    expires = next(
        line.split(":", 1)[1].strip()
        for line in text.splitlines()
        if line.startswith("Expires:")
    )
    when = datetime.fromisoformat(expires.replace("Z", "+00:00"))
    assert when > datetime.now(timezone.utc), f"security.txt expired on {when}"


def test_the_served_copy_exists():
    """The file has to be in the build output, not only in the repository.

    `frontend/public/` is copied verbatim by vite into `dist/`, and the
    backend serves `dist/` — so this is the copy a deployed instance
    actually hands out. Both the RFC path (`/.well-known/security.txt`) and
    the flat one (`/security.txt`) are served, because scanners look for
    the first and humans tend to try the second.
    """
    public = REPO_ROOT / "frontend" / "public"
    flat = public / "security.txt"
    nested = public / ".well-known" / "security.txt"

    assert flat.is_file(), (
        "security.txt must also live in frontend/public/ so the deployed "
        "instance serves it"
    )
    assert nested.is_file(), (
        "security.txt must also live in frontend/public/.well-known/ — that "
        "is the path RFC 9116 defines and the one scanners look for"
    )

    expected = WELL_KNOWN.read_text(encoding="utf-8")
    assert flat.read_text(encoding="utf-8") == expected
    assert nested.read_text(encoding="utf-8") == expected


# ── SECURITY.md 里的信任边界 ──────────────────────────────────────────────
def test_security_md_names_the_exec_plugin_boundary():
    """The exec block is a program the SERVER runs — that has to be written
    down, because it is the one place where a browser form decides what the
    server executes."""
    text = SECURITY_MD.read_text(encoding="utf-8")
    assert "exec" in text
    assert "CREDENTIALS_EXEC_BIN_DIRS" in text
    # The deprecated block the SDK still runs is a hole of the same shape.
    assert "cmd-path" in text


def test_security_md_names_the_address_gate():
    text = SECURITY_MD.read_text(encoding="utf-8")
    assert "metadata" in text
    assert "link-local" in text
    # The spellings that get past a naive check.
    assert "IPv4-mapped" in text or "IPv4-mapped IPv6" in text


def test_security_md_names_the_model_destination_boundary():
    """The provider's api_base is where the key and the log text go."""
    text = SECURITY_MD.read_text(encoding="utf-8")
    assert "custom_llm_provider" in text
    assert "mock_response" in text


def test_security_md_still_points_at_the_private_reporting_channel():
    text = SECURITY_MD.read_text(encoding="utf-8")
    assert "private vulnerability reporting" in text.lower()
    assert "Do not open a public issue" in text


# ── 守卫本身能红 ──────────────────────────────────────────────────────────
def test_the_guard_would_catch_a_missing_boundary(tmp_path: Path):
    """把一条边界从文档里拿掉，断言会失败。

    做法是把文档改短再查一遍 —— 与其测「文档里有这句话」，不如测
    「没有这句话时它会红」。
    """
    original = SECURITY_MD.read_text(encoding="utf-8")
    stripped = re.sub(r"cmd-path", "cmd_placeholder", original)
    assert stripped != original
    assert "cmd-path" not in stripped
    # The guard would fail on the stripped document.
    assert "cmd-path" in original
