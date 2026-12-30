#!/usr/bin/env python3
"""Upload the README videos to GitHub's attachment storage and rewrite the URLs.

The README plays its videos from GitHub's *attachment* storage: that is the
only place GitHub serves an MP4 as ``video/mp4``. A file committed under
``assets/video/`` comes back as ``application/octet-stream`` with
``Content-Disposition: attachment``, so clicking it downloads instead.

GitHub documents no API for this, so the URL used to have to be produced by
hand. This script does that whole dance, including the parts the web UI hides.

## What it does

For each video in the manifest:

1. Upload the file to ``uploads.github.com/user-attachments/assets``.
2. Anchor it. A freshly uploaded attachment answers ``404`` until something on
   GitHub refers to it: the script opens an issue whose body *is* the
   attachment URL, waits for it to resolve, then closes the issue.
3. Rewrite the old URL with the new one everywhere it appears.

Retiring the attachment the new one replaced is **a separate step**, run after
the change is merged: until then master still points at the old URL, so
retiring it early would make that link answer 404 for as long as the PR is
open. Replaced URLs are parked in ``scripts/video/pending-retire.json`` and
``--retire`` takes them down once master stops naming them.

A URL in the README that the manifest does not know about is adopted rather
than uploaded again. A file that already matches the attached copy is skipped.

## Usage

    python3 scripts/upload-video-attachments.py --check
    python3 scripts/upload-video-attachments.py --lang en
    python3 scripts/upload-video-attachments.py --retire   # after merging

``--check`` reports which videos differ from the ones the README points at and
exits 1 when one is out of date or the README names an unknown URL.

## Needs

A GitHub token with ``repo`` scope (``GH_TOKEN``, ``GITHUB_TOKEN``, or
``gh auth token``) that can open issues.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import github_api

REPO = "mcgrapeng/Culprit"
REPO_ROOT = Path(__file__).resolve().parent.parent
VIDEO_DIR = REPO_ROOT / "assets" / "video"
MANIFEST = REPO_ROOT / "scripts" / "video" / "attachments.json"
PENDING = REPO_ROOT / "scripts" / "video" / "pending-retire.json"

UPLOAD_HOST = "https://uploads.github.com"
ATTACHMENT_PREFIX = "https://github.com/user-attachments/assets/"


@functools.lru_cache(maxsize=1)
def repo_slug() -> str:
    """The owner/name of the repository, from the git remote.

    Falls back to the hardcoded slug when the remote is not a GitHub URL,
    so the script still works in a checkout without one.
    """
    try:
        out = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            capture_output=True, text=True, check=True, cwd=REPO_ROOT,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return REPO
    match = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", out)
    return match.group(1) if match else REPO


def repo_id(tok: str) -> str:
    return github_api.json_api(f"https://api.github.com/repos/{repo_slug()}", tok)["id"]


def upload(path: Path, rid: str, tok: str) -> str:
    """Upload one file and return its attachment URL.

    The endpoint is undocumented; ``gh`` uses it for ``--attach``.
    """
    query = (f"?name={urllib.parse.quote(path.name)}"
             f"&content_type=video%2Fmp4&repository_id={rid}")
    req = urllib.request.Request(
        f"{UPLOAD_HOST}/user-attachments/assets{query}",
        data=path.read_bytes(), method="POST",
    )
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("Content-Type", "application/octet-stream")
    req.add_header("Content-Length", str(path.stat().st_size))
    status, _, body = github_api.request("", tok, req=req)
    if status != 201:
        raise SystemExit(
            f"upload of {path.name} -> HTTP {status}: {body[:300]!r}"
        )
    url = json.loads(body)["url"]
    if not url.startswith(ATTACHMENT_PREFIX):
        raise SystemExit(f"unexpected attachment URL: {url}")
    return url


def issue_url(number: int) -> str:
    return f"https://api.github.com/repos/{repo_slug()}/issues/{number}"


def patch_issue(number: int, tok: str, payload: dict) -> None:
    github_api.request(
        issue_url(number), tok,
        data=json.dumps(payload).encode(),
        method="PATCH", content_type="application/json",
    )


def anchor(url: str, tok: str) -> int:
    """Make the attachment resolvable, then close the issue that anchored it.

    An attachment answers 404 until GitHub has somewhere to point at it. The
    issue is closed, never deleted: deleting it would make the attachment an
    orphan nothing can reclaim -- see `retire`.
    """
    status, _, body = github_api.request(
        f"https://api.github.com/repos/{repo_slug()}/issues", tok,
        data=json.dumps({"title": "chore(video): attachment anchor",
                         "body": url}).encode(),
        method="POST", content_type="application/json",
    )
    if status != 201:
        raise SystemExit(f"creating anchor issue -> HTTP {status}: {body[:300]!r}")
    number = json.loads(body)["number"]

    for _ in range(40):
        if github_api.request(url, tok)[0] == 200:
            break
        time.sleep(3)
    else:
        raise SystemExit(
            f"attachment {url} did not resolve within 120s; "
            f"anchor issue #{number} is still open"
        )

    patch_issue(number, tok, {"state": "closed"})
    return number


def retire(url: str, anchor_issue: int, tok: str) -> bool:
    """Stop serving an attachment by dropping the reference that keeps it alive.

    Editing the reference away kills it; deleting the whole issue does not,
    and leaves an orphan nothing can reclaim. A body that comes out identical
    is a no-op. The edit goes to the original anchor issue and drops only
    *this* URL: issue #98 holds both intro videos, so replacing the body
    wholesale would take the other video down with it.
    """
    status, _, body = github_api.request(issue_url(anchor_issue), tok)
    if status != 200:
        print(f"  anchor issue #{anchor_issue} is unreadable (HTTP {status})")
        return False
    text = json.loads(body).get("body") or ""
    if url not in text:
        print(f"  {url} is not in anchor issue #{anchor_issue}; "
              f"nothing that refers to it is left to edit")
        return False
    remaining = "\n".join(
        line for line in text.splitlines() if url not in line
    ).strip()
    if remaining == text.strip():
        # The URL shares a line with something else; cut just the URL out.
        remaining = text.replace(url, "").strip()
    patch_issue(anchor_issue, tok,
                {"body": remaining or f"(attachment retired {time.time_ns()})"})
    for _ in range(18):
        time.sleep(10)
        if not attachment_is_live(url):
            return True
    return False


def attachment_is_live(url: str) -> bool:
    """Whether an attachment can still be fetched by anyone (302 = live)."""
    return github_api.public_get(url, follow=False)[0] == 302


def digest_of_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def digest_of_url(url: str) -> str | None:
    """The sha256 of the bytes the URL serves, or None if it is not live."""
    status, body = github_api.public_get(url)
    if status != 200:
        return None
    return hashlib.sha256(body).hexdigest()


def read_manifest() -> list[dict]:
    return json.loads(MANIFEST.read_text())


def write_manifest(entries: list[dict]) -> None:
    MANIFEST.write_text(
        json.dumps(entries, indent=2, ensure_ascii=False) + "\n"
    )
    print(f"updated {MANIFEST.relative_to(REPO_ROOT)}")


def read_pending() -> list[dict]:
    return json.loads(PENDING.read_text()) if PENDING.exists() else []


def write_pending(items: list[dict]) -> None:
    if not items:
        PENDING.unlink(missing_ok=True)
        return
    PENDING.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n")


READMES = ("README.md", "README.zh-CN.md")
DOC = "assets/video/README.md"


def rewrite_urls(mapping: dict[str, str]) -> list[Path]:
    """Swap every old attachment URL for its new one in all three READMEs."""
    changed = []
    for name in (*READMES, DOC):
        path = REPO_ROOT / name
        text = original = path.read_text()
        for old, new in mapping.items():
            text = text.replace(old, new)
        if text != original:
            path.write_text(text)
            changed.append(path)

    # A stale URL left behind is the bug this script exists to prevent.
    for old in mapping:
        for name in (*READMES, DOC):
            if old in (REPO_ROOT / name).read_text():
                print(f"  warning: {old} is still in {name}")
    return changed


ATTACHMENT_URL_RE = re.compile(
    r"https://github\.com/user-attachments/assets/[0-9a-f-]+")


def urls_in_docs() -> dict[str, list[str]]:
    """Every attachment URL that appears in the README files, per file."""
    return {
        name: ATTACHMENT_URL_RE.findall((REPO_ROOT / name).read_text())
        for name in (*READMES, DOC)
    }


def adopt_stray_urls(entries: list[dict], tok: str) -> list[dict]:
    """Fold README URLs that the manifest does not know about back into it.

    Hand-editing used to leave a URL in the README and not in the manifest.
    If the bytes it serves match a local video, that is the video it is.
    """
    known = {e["url"] for e in entries}
    strays = set()
    for urls in urls_in_docs().values():
        strays.update(u for u in urls if u not in known)
    if not strays:
        return entries

    local_digests = {}
    for entry in entries:
        local = VIDEO_DIR / entry["file"]
        if local.exists():
            local_digests[digest_of_file(local)] = entry["file"]

    for url in sorted(strays):
        digest = digest_of_url(url)
        if digest is None:
            print(f"{url} is in the README but not live and not in the "
                  f"manifest -- leaving it alone")
            continue
        name = local_digests.get(digest)
        if name is None:
            print(f"{url} is in the README but not in the manifest, and it "
                  f"matches no local video -- leaving it alone")
            continue
        for entry in entries:
            if entry["file"] == name:
                print(f"{url} is in the README; adopting it for {name} "
                      f"(replacing the manifest's URL)")
                entry["url"] = url
                break
    return entries


def retire_pending(tok: str) -> int:
    """Retire the attachments that earlier uploads replaced.

    Kept separate from the upload: until the change is merged, master still
    points at the old URL, so retiring it in the same commit would make the
    README on master answer 404 while the PR is open.
    """
    pending = read_pending()
    if not pending:
        print("nothing to retire")
        return 0

    # What counts is what readers are served: master. The working tree would
    # answer "nobody" the moment an upload rewrote the README, before that
    # change merged, while master still pointed at the old URL.
    named = set()
    for name in (*READMES, DOC):
        try:
            text = subprocess.run(
                ["git", "show", f"origin/master:{name}"],
                capture_output=True, text=True, check=True, cwd=REPO_ROOT,
            ).stdout
        except (OSError, subprocess.CalledProcessError):
            text = (REPO_ROOT / name).read_text()
        named.update(ATTACHMENT_URL_RE.findall(text))

    left = []
    for item in pending:
        url = item["url"]
        if url in named:
            print(f"{url} is still named on master -- the change that "
                  f"replaces it has not merged yet; leaving it alone")
            left.append(item)
            continue
        if not attachment_is_live(url):
            print(f"{url} is already gone; dropping it from {PENDING.name}")
            continue
        print(f"retiring {url} (anchor issue #{item.get('anchor_issue')})...")
        if retire(url, item["anchor_issue"], tok):
            print("  retired; it no longer serves")
            continue
        print("  WARNING: still serves. It can only be removed by GitHub "
              "Support:\n    https://support.github.com/contact")
        left.append(item)

    write_pending(left)
    return 1 if left else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", action="append", default=[],
                    help="only handle this language (en, zh); repeatable")
    ap.add_argument("--check", action="store_true",
                    help="report which videos are out of date; upload nothing")
    ap.add_argument("--yes", action="store_true",
                    help="upload without asking for confirmation")
    ap.add_argument("--retire", action="store_true",
                    help="retire what earlier uploads replaced; "
                         "run after the change is merged")
    args = ap.parse_args()

    tok = github_api.token()

    if args.retire:
        return retire_pending(tok)

    manifest = read_manifest()
    if args.lang:
        wanted = set(args.lang)
        unknown = wanted - {e["lang"] for e in manifest}
        if unknown:
            ap.error(f"unknown language(s): {', '.join(sorted(unknown))}")
        selected = [e for e in manifest if e["lang"] in wanted]
    else:
        selected = manifest
    if not selected:
        ap.error("nothing to do")

    # A URL can be in the README without being in the manifest. Adopt first,
    # over the whole manifest: a URL belonging to another language is still
    # known, and treating it as unknown would rewrite or drop it.
    manifest = adopt_stray_urls(manifest, tok)
    selected = [e for e in manifest if e["lang"] in wanted] if args.lang \
        else manifest

    stale = []
    for entry in selected:
        local = VIDEO_DIR / entry["file"]
        if not local.exists():
            raise SystemExit(f"missing video file: {local}")
        same = digest_of_url(entry["url"]) == digest_of_file(local)
        print(f"{entry['file']}: "
              + ("up to date" if same else "DIFFERS from the attached copy"))
        if not same:
            stale.append(entry)

    # The manifest and the README have to name the same URLs; a mismatch is
    # invisible until a video fails to play.
    known = {e["url"] for e in manifest}
    stray = set()
    for name, urls in urls_in_docs().items():
        for url in urls:
            if url not in known:
                stray.add(url)
                print(f"{name}: {url} is not in {MANIFEST.name}")
    if stray:
        print(f"\n{len(stray)} attachment URL(s) in the README could not be "
              f"matched to a video.\nCheck them by hand before publishing.")
        return 1

    if args.check:
        if stale:
            print(f"\n{len(stale)} video(s) out of date:")
            for entry in stale:
                print(f"  {entry['file']}")
            return 1
        print("\nall videos match the attached copies")
        return 0

    # An adopted URL has to reach the manifest even when nothing needs
    # uploading.
    if manifest != read_manifest():
        write_manifest(manifest)

    if not stale:
        print("\nnothing to upload")
        return 0

    if not args.yes:
        names = ", ".join(e["file"] for e in stale)
        answer = input(f"upload {names}? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("aborted")
            return 1

    rid = repo_id(tok)
    mapping = {}
    replaced = []
    for entry in stale:
        local = VIDEO_DIR / entry["file"]
        old_url = entry["url"]
        old_anchor = entry.get("anchor_issue")
        print(f"\nuploading {local.name} ({local.stat().st_size} bytes)...")
        new_url = upload(local, rid, tok)
        print(f"  uploaded -> {new_url}")
        number = anchor(new_url, tok)
        print(f"  anchored via issue #{number} (closed)")

        # What S3 serves has to be the file that was sent.
        if digest_of_url(new_url) != digest_of_file(local):
            raise SystemExit(
                f"{entry['file']}: the attachment does not serve the bytes "
                f"that were uploaded -- check {new_url} by hand"
            )
        mapping[old_url] = new_url
        entry["anchor_issue"] = number
        if old_anchor:
            replaced.append({
                "file": entry["file"],
                "url": old_url,
                "anchor_issue": old_anchor,
            })

    changed = rewrite_urls(mapping)
    for path in changed:
        print(f"\nupdated {path.relative_to(REPO_ROOT)}")

    # `manifest` may have been rewritten by adopt_stray_urls, so it -- not
    # the copy on disk -- is what gets written back.
    for entry in manifest:
        if entry["url"] in mapping:
            entry["url"] = mapping[entry["url"]]
    write_manifest(manifest)

    # Retiring here would break the README on master until this merges.
    if replaced:
        pending = {item["url"]: item for item in read_pending()}
        pending.update({item["url"]: item for item in replaced})
        write_pending([pending[url] for url in sorted(pending)])
        print(f"queued {len(replaced)} attachment(s) for retirement in "
              f"{PENDING.relative_to(REPO_ROOT)}\n"
              f"open a PR; once merged run: python3 "
              f"{Path(__file__).relative_to(REPO_ROOT)} --retire")
    return 0


if __name__ == "__main__":
    sys.exit(main())
