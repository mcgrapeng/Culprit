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
   GitHub refers to it. The script opens a throwaway issue whose body *is* the
   attachment URL, waits for the attachment to resolve, then closes the issue.
   Closing it does not deactivate the attachment -- measured, not assumed.
3. Rewrite the old URL with the new one everywhere it appears.

The old attachment is *not* deleted. GitHub exposes no way to delete one, and
a replaced attachment is inert: nothing links to it any more. Every upload
therefore leaves one unreachable copy behind. The script skips the upload
entirely when the file on disk is byte-identical to what the current URL
serves, so re-running it costs nothing.

A URL in the README that the manifest does not know about is adopted rather
than uploaded again: if the bytes it serves match a local video, that is the
video it is, and the manifest learns the URL. That repairs the one failure
mode hand-editing used to have.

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
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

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


def token() -> str:
    """The GitHub token to authenticate with."""
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    try:
        out = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True, text=True, check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        raise SystemExit(
            "no GitHub token: set GH_TOKEN, or install the gh CLI and run "
            "'gh auth login'"
        )
    value = out.strip()
    if not value:
        raise SystemExit("'gh auth token' returned nothing")
    return value


def repo_id(tok: str) -> str:
    """The numeric repository id the upload endpoint wants."""
    return _json_api(f"https://api.github.com/repos/{repo_slug()}", tok)["id"]


def _request(url: str, tok: str, *, data: bytes | None = None,
             method: str = "GET", content_type: str | None = None) -> tuple:
    """One HTTP call. Returns (status, headers, body)."""
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"token {tok}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    if content_type:
        req.add_header("Content-Type", content_type)
    return _open(req, tok)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Stop urllib from following redirects on its own.

    Its own redirect handling copies every header onto the new request,
    Authorization included.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@functools.lru_cache(maxsize=1)
def _opener() -> urllib.request.OpenerDirector:
    """An opener that uses certifi's CA bundle.

    Some Python installs ship a CA store that does not cover GitHub. The
    fallback is certifi's bundle, not turning verification off -- the same
    fallback `build-intro-video.py` uses.
    """
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    return urllib.request.build_opener(
        _NoRedirect, urllib.request.HTTPSHandler(context=ctx)
    )


def _open(req: urllib.request.Request, tok: str) -> tuple:
    """Perform the request, following redirects with the token kept on GitHub.

    The attachment URL redirects to S3 with a signed query string. The
    token has to stay behind: S3 refuses a presigned request that also
    carries an Authorization header -- "Only one auth mechanism allowed",
    HTTP 400.
    """
    opener = _opener()
    for _ in range(5):
        try:
            with opener.open(req, timeout=600) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as exc:
            location = (exc.headers or {}).get("Location")
            if exc.code in (301, 302, 303, 307, 308) and location:
                nxt = urllib.request.Request(location, method="GET")
                if urllib.parse.urlparse(location).netloc == \
                        urllib.parse.urlparse(req.full_url).netloc:
                    nxt.add_header("Authorization", f"token {tok}")
                req = nxt
                continue
            return exc.code, dict(exc.headers or {}), exc.read()
    raise SystemExit("too many redirects")


def _json_api(url: str, tok: str) -> dict:
    status, _, body = _request(url, tok)
    if status != 200:
        raise SystemExit(f"GET {url} -> HTTP {status}: {body[:200]!r}")
    return json.loads(body)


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
    req.add_header("Authorization", f"token {tok}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("Content-Type", "application/octet-stream")
    req.add_header("Content-Length", str(size))
    status, _, body = _open(req, tok)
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

    An attachment answers 404 until GitHub has somewhere to point at it. The
    only thing that points at it is a reference in an issue or a comment, so
    the script opens an issue whose body is the URL. The issue is closed
    afterwards; a closed issue still references the attachment, and the
    attachment stays fetchable.
    """
    status, _, body = _request(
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
        status, _, _ = _request(url, tok)
        if status == 200:
            resolved = True
            break
        time.sleep(3)
    if not resolved:
        raise SystemExit(
            f"attachment {url} did not resolve within 120s; "
            f"anchor issue #{number} is still open"
        )

    _request(
        f"https://api.github.com/repos/{repo_slug()}/issues/{number}",
        tok,
        data=json.dumps({"state": "closed"}).encode(),
        method="PATCH",
        content_type="application/json",
    )
    return number


def digest_of_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def digest_of_url(url: str, tok: str) -> str | None:
    """The sha256 of the bytes the URL serves, or None if it is not live."""
    status, _, body = _request(url, tok)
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
        digest = digest_of_url(url, tok)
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

    entries = read_manifest()
    if args.lang:
        wanted = set(args.lang)
        unknown = wanted - {e["lang"] for e in entries}
        if unknown:
            ap.error(f"unknown language(s): {', '.join(sorted(unknown))}")
        entries = [e for e in entries if e["lang"] in wanted]
    if not entries:
        ap.error("nothing to do")

    tok = token()

    # A URL can be in the README without being in the manifest. Adopt it
    # first, so the comparison below is against what the README actually
    # points at.
    entries = adopt_stray_urls(entries, tok)

    stale = []
    for entry in entries:
        local = VIDEO_DIR / entry["file"]
        if not local.exists():
            raise SystemExit(f"missing video file: {local}")
        remote = digest_of_url(entry["url"], tok)
        same = remote == digest_of_file(local)
        print(f"{entry['file']}: "
              + ("up to date" if same else "DIFFERS from the attached copy"))
        if not same:
            stale.append(entry)

    # The manifest and the README have to name the same URLs. A mismatch is
    # what hand-editing used to cause, and it is invisible until a video
    # fails to play. Anything still unaccounted for above was neither live
    # nor a known video, so it needs a human.
    known = {e["url"] for e in entries}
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
    if entries != read_manifest():
        MANIFEST.write_text(
            json.dumps(entries, indent=2, ensure_ascii=False) + "\n"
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
    for entry in stale:
        local = VIDEO_DIR / entry["file"]
        print(f"\nuploading {local.name} ({local.stat().st_size} bytes)...")
        new_url = upload(local, rid, tok)
        print(f"  uploaded -> {new_url}")
        number = anchor(new_url, tok)
        print(f"  anchored via issue #{number} (closed)")

        # What S3 serves has to be the file that was sent, not merely
        # something of the same length.
        served = digest_of_url(new_url, tok)
        if served != digest_of_file(local):
            raise SystemExit(
                f"{entry['file']}: the attachment does not serve the bytes "
                f"that were uploaded -- check {new_url} by hand"
            )
        mapping[entry["url"]] = new_url

    changed = rewrite_urls(mapping)
    for path in changed:
        print(f"\nupdated {path.relative_to(REPO_ROOT)}")

    # `entries` may have been rewritten by adopt_stray_urls, so it -- not the
    # copy on disk -- is what gets written back.
    for entry in entries:
        if entry["url"] in mapping:
            entry["url"] = mapping[entry["url"]]
    MANIFEST.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n")
    print(f"updated {MANIFEST.relative_to(REPO_ROOT)}")

    print("\nThe old attachments are still on GitHub's storage and cannot be "
          "deleted;\nthey are no longer referenced by anything.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
