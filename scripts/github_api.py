#!/usr/bin/env python3
"""The GitHub HTTP calls the attachment tooling needs.

Three things here are not obvious and cost time to get right, so they are
gathered in one place rather than spread across the scripts that use them.

**The CA store.** Some Python installs ship one that does not cover
GitHub. The fallback is certifi's bundle, not turning verification off --
the same fallback `build-intro-video.py` uses.

**Redirects.** The attachment URL redirects to S3 with a signed query
string. urllib's own redirect handling copies every header onto the new
request, Authorization included, and S3 refuses a presigned request that
also carries one -- "Only one auth mechanism allowed", HTTP 400. So
redirects are followed here, and the token stays behind when the hop
leaves GitHub.

**Who is asking.** GitHub keeps serving an attachment to the account that
uploaded it, even after the attachment is retired. A request carrying the
token therefore always answers "here it is", for an attachment no reader
can reach. `public_get` asks the question that matters: can anyone fetch
this?
"""
from __future__ import annotations

import functools
import json
import os
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Stop urllib from following redirects on its own.

    Its own redirect handling copies every header onto the new request,
    Authorization included.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@functools.lru_cache(maxsize=1)
def opener() -> urllib.request.OpenerDirector:
    """An opener that uses certifi's CA bundle and follows no redirects."""
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    return urllib.request.build_opener(
        NoRedirect, urllib.request.HTTPSHandler(context=ctx)
    )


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


def request(url: str, tok: str, *, data: bytes | None = None,
            method: str = "GET", content_type: str | None = None,
            req: urllib.request.Request | None = None) -> tuple:
    """One authenticated HTTP call. Returns (status, headers, body).

    A redirect that leaves GitHub is followed without the token. Pass `req`
    to send a request built by the caller; the token is added to it.
    """
    if req is None:
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        if content_type:
            req.add_header("Content-Type", content_type)
    req.add_header("Authorization", f"token {tok}")

    for _ in range(5):
        try:
            with opener().open(req, timeout=600) as resp:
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


def json_api(url: str, tok: str) -> dict:
    """GET a GitHub JSON endpoint, or fail loudly."""
    status, _, body = request(url, tok)
    if status != 200:
        raise SystemExit(f"GET {url} -> HTTP {status}: {body[:200]!r}")
    return json.loads(body)


def public_get(url: str, follow: bool = True) -> tuple[int, bytes]:
    """Fetch an attachment as anyone sees it -- no token.

    While the attachment lives this answers 302 (a redirect to the signed
    S3 URL); once it is gone it answers 404.
    """
    try:
        with opener().open(urllib.request.Request(url), timeout=600) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        location = (exc.headers or {}).get("Location")
        if follow and exc.code in (301, 302, 303, 307, 308) and location:
            return public_get(location, follow=False)
        return exc.code, exc.read()
    except urllib.error.URLError:
        return -1, b""
