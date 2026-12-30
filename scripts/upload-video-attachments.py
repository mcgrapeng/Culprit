#!/usr/bin/env python3
"""Upload the README videos to GitHub's attachment storage and rewrite the URLs.

The README plays its videos from GitHub's *attachment* storage, not from the
repository. That is not a stylistic choice -- it is the only place GitHub
serves an MP4 as ``video/mp4``. A file committed under ``assets/video/`` comes
back as ``application/octet-stream`` with ``Content-Disposition: attachment``,
so a reader who clicks it gets a file download instead of the video.

GitHub documents no API for this, so the URL used to have to be produced by
hand: open a new issue, drop the file on the comment box, copy the URL out of
the description, paste it into three files. This script does that whole
dance, including the parts the web UI hides.

## What it does

For each video in the manifest:

1. Upload the file to ``uploads.github.com/user-attachments/assets``.
2. Anchor it. A freshly uploaded attachment answers ``404`` until something on
   GitHub refers to it. The script opens an issue whose body *is* the
   attachment URL, waits for the attachment to resolve, then closes the issue.
3. Rewrite the old URL with the new one everywhere it appears, and retire the
   attachment it replaced -- see ``retire`` for how that is done.

A URL in the README that the manifest does not know about is adopted rather
than uploaded again: if the bytes it serves match a local video, that is the
video it is, and the manifest learns the URL. That repairs the one failure
mode hand-editing used to have.

A file that already matches the attached copy is skipped, so re-running the
script costs nothing and leaves no extra copy on GitHub's storage.

## Usage

    python3 scripts/upload-video-attachments.py --check
    python3 scripts/upload-video-attachments.py --lang en
    python3 scripts/upload-video-attachments.py --lang en --lang zh

``--check`` reports which videos differ from the ones the README points at,
without uploading anything. It exits 1 when a video is out of date or when the
README names a URL that matches no video.

## Needs

A GitHub token with ``repo`` scope. ``GH_TOKEN`` or ``GITHUB_TOKEN`` in the
environment, or ``gh auth token`` on PATH. The token must be able to write
issues in the repository.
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
import github_api  # noqa: E402  (needs the path above)

REPO = "mcgrapeng/Culprit"
REPO_ROOT = Path(__file__).resolve().parent.parent
VIDEO_DIR = REPO_ROOT / "assets" / "video"
MANIFEST = REPO_ROOT / "scripts" / "video" / "attachments.json"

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
    """The numeric repository id the upload endpoint wants."""
    return github_api.json_api(f"https://api.github.com/repos/{repo_slug()}", tok)["id"]


def upload(path: Path, rid: str, tok: str) -> str:
    """Upload one file and return its attachment URL.

    The endpoint is undocumented; ``gh`` itself uses it for ``--attach``. It
    answers 201 with ``{"url": "https://github.com/user-attachments/assets/..."}``.
    """
    query = (f"?name={urllib.parse.quote(path.name)}"
             f"&content_type=video%2Fmp4"
             f"&repository_id={rid}")
    size = path.stat().st_size
    req = urllib.request.Request(
        f"{UPLOAD_HOST}/user-attachments/assets{query}",
        data=path.read_bytes(),
        method="POST",
    )
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("Content-Type", "application/octet-stream")
    req.add_header("Content-Length", str(size))
    status, _, body = github_api.request("", tok, req=req)
    if status != 201:
        raise SystemExit(
            f"upload of {path.name} -> HTTP {status}: {body[:300]!r}"
        )
    url = json.loads(body)["url"]
    if not url.startswith(ATTACHMENT_PREFIX):
        raise SystemExit(f"unexpected attachment URL: {url}")
    return url


def anchor(url: str, tok: str) -> int:
    """Make the attachment resolvable, then close the issue that anchored it.

    An attachment answers 404 until GitHub has somewhere to point at it, and
    the only thing that points at it is a reference in an issue or a
    comment. The issue is closed, never deleted: closing keeps the
    reference, and deleting it would make the attachment an orphan that
    nothing can reclaim -- see `retire`.
    """
    status, _, body = github_api.request(
        f"https://api.github.com/repos/{repo_slug()}/issues",
        tok,
        data=json.dumps({
            "title": "chore(video): attachment anchor",
            "body": url,
        }).encode(),
        method="POST",
        content_type="application/json",
    )
    if status != 201:
        raise SystemExit(f"creating anchor issue -> HTTP {status}: {body[:300]!r}")
    number = json.loads(body)["number"]

    deadline = time.time() + 120
    resolved = False
    while time.time() < deadline:
        status, _, _ = github_api.request(url, tok)
        if status == 200:
            resolved = True
            break
        time.sleep(3)
    if not resolved:
        raise SystemExit(
            f"attachment {url} did not resolve within 120s; "
            f"anchor issue #{number} is still open"
        )

    github_api.request(
        f"https://api.github.com/repos/{repo_slug()}/issues/{number}",
        tok,
        data=json.dumps({"state": "closed"}).encode(),
        method="PATCH",
        content_type="application/json",
    )
    return number


def retire(url: str, anchor_issue: int, tok: str) -> bool:
    """Kill an attachment by removing the reference that keeps it alive.

    GitHub has no delete endpoint for an attachment, but it does stop
    serving one once nothing refers to it any more -- and editing the
    referring text is how you get there.

    Two rules, both measured. *Editing* the reference away kills the
    attachment; *deleting* the referencing issue does not, and leaves an
    orphan nothing can reclaim. And the edit has to carry new text: one
    that leaves the same words in place is a no-op.

    The edit goes to the original anchor issue, because that is the
    reference GitHub registered.

    Returns True when the attachment stopped being served.
    """
    github_api.request(
        f"https://api.github.com/repos/{repo_slug()}/issues/{anchor_issue}",
        tok,
        data=json.dumps({
            "body": f"(attachment retired {time.time_ns()})"
        }).encode(),
        method="PATCH",
        content_type="application/json",
    )
    deadline = time.time() + 180
    while time.time() < deadline:
        time.sleep(10)
        if not attachment_is_live(url):
            return True
    return False


def attachment_is_live(url: str) -> bool:
    """Whether an attachment can still be fetched by anyone."""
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


READMES = ("README.md", "README.zh-CN.md")
DOC = "assets/video/README.md"


def rewrite_urls(mapping: dict[str, str]) -> list[Path]:
    """Swap every old attachment URL for its new one, everywhere it appears.

    The URL lives in both READMEs and in the video directory's own README.
    All of them are rewritten, and any URL that appears nowhere is reported
    rather than silently dropped -- a stale URL left behind is exactly the
    bug this script exists to prevent.
    """
    changed = []
    for name in (*READMES, DOC):
        path = REPO_ROOT / name
        text = original = path.read_text()
        for old, new in mapping.items():
            text = text.replace(old, new)
        if text != original:
            path.write_text(text)
            changed.append(path)

    # After the swap the old URL must be gone from every file. If one is
    # still there, the replacement did not reach it -- and a stale URL
    # left in the README is exactly the bug this script exists to prevent.
    for old in mapping:
        for name in (*READMES, DOC):
            if old in (REPO_ROOT / name).read_text():
                print(f"  warning: {old} is still in {name} "
                      f"-- the replacement did not reach it")
    return changed


def urls_in_docs() -> dict[str, list[str]]:
    """Every attachment URL that appears in the README files, per file."""
    found = {}
    for name in (*READMES, DOC):
        text = (REPO_ROOT / name).read_text()
        found[name] = re.findall(
            r"https://github\.com/user-attachments/assets/[0-9a-f-]+", text
        )
    return found


def adopt_stray_urls(entries: list[dict], tok: str) -> list[dict]:
    """Fold README URLs that the manifest does not know about back into it.

    A URL can end up in the README without reaching the manifest -- that is
    what hand-editing used to cause. The link is still good, so the script
    adopts it instead of insisting on a new upload: if the bytes it serves
    match a local video, that is the video it is, and the manifest learns
    the URL. A URL that matches nothing is reported and left alone.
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", action="append", default=[],
                    help="only handle this language (en, zh); repeatable")
    ap.add_argument("--check", action="store_true",
                    help="report which videos are out of date; upload nothing")
    ap.add_argument("--yes", action="store_true",
                    help="upload without asking for confirmation")
    args = ap.parse_args()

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

    tok = github_api.token()

    # A URL can be in the README without being in the manifest. Adopt it
    # first, so the comparison below is against what the README actually
    # points at.
    #
    # This works on the whole manifest, not just the selected videos: a
    # URL belonging to another language is still a known URL, and treating
    # it as unknown would either rewrite it or drop it from the manifest.
    manifest = adopt_stray_urls(manifest, tok)
    selected = [e for e in manifest if e["lang"] in wanted] if args.lang \
        else manifest

    stale = []
    for entry in selected:
        local = VIDEO_DIR / entry["file"]
        if not local.exists():
            raise SystemExit(f"missing video file: {local}")
        remote = digest_of_url(entry["url"])
        same = remote == digest_of_file(local)
        print(f"{entry['file']}: "
              + ("up to date" if same else "DIFFERS from the attached copy"))
        if not same:
            stale.append(entry)

    # The manifest and the README have to name the same URLs. A mismatch is
    # what hand-editing used to cause, and it is invisible until a video
    # fails to play. Anything still unaccounted for above was neither live
    # nor a known video, so it needs a human.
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
    # uploading, so write it back before deciding what else to do.
    if manifest != read_manifest():
        MANIFEST.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
        )
        print(f"updated {MANIFEST.relative_to(REPO_ROOT)}")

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
    retired = []
    for entry in stale:
        local = VIDEO_DIR / entry["file"]
        old_url = entry["url"]
        old_anchor = entry.get("anchor_issue")
        print(f"\nuploading {local.name} ({local.stat().st_size} bytes)...")
        new_url = upload(local, rid, tok)
        print(f"  uploaded -> {new_url}")
        number = anchor(new_url, tok)
        print(f"  anchored via issue #{number} (closed)")

        # What S3 serves has to be the file that was sent, not merely
        # something of the same length.
        served = digest_of_url(new_url)
        if served != digest_of_file(local):
            raise SystemExit(
                f"{entry['file']}: the attachment does not serve the bytes "
                f"that were uploaded -- check {new_url} by hand"
            )
        mapping[old_url] = new_url
        entry["anchor_issue"] = number
        if old_anchor:
            retired.append((old_url, old_anchor))

    changed = rewrite_urls(mapping)
    for path in changed:
        print(f"\nupdated {path.relative_to(REPO_ROOT)}")

    # `manifest` may have been rewritten by adopt_stray_urls, so it -- not
    # the copy on disk -- is what gets written back.
    for entry in manifest:
        if entry["url"] in mapping:
            entry["url"] = mapping[entry["url"]]
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    print(f"updated {MANIFEST.relative_to(REPO_ROOT)}")

    # The replaced attachment is no longer referenced by anything. Retire it
    # so it stops being served -- an orphaned attachment that nobody links
    # to cannot be reclaimed by any API.
    for old_url, old_anchor in retired:
        if retire(old_url, old_anchor, tok):
            print(f"retired the replaced attachment {old_url}")
        else:
            print(f"WARNING: {old_url} is no longer referenced but still "
                  f"serves. It can only be removed by GitHub Support:\n"
                  f"  https://support.github.com/contact")
    return 0


if __name__ == "__main__":
    sys.exit(main())
