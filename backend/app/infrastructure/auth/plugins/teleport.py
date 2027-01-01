"""Teleport 插件：每个登录会话一个独立 tsh 状态（`$TELEPORT_HOME` + `$KUBECONFIG`）。

设计要点：
- 凭证完全 per-session：会话目录 0700，TELEPORT_HOME/KUBECONFIG 都指向会话
  目录的子路径；不同会话之间互不污染，K8s 客户端池按 session_dir 加载。
- 复用原 `teleport.py` 的子进程/PTY 工程：`_run_with_pty` 带超时排水、
  MFA 提示快速失败（无 OTP 时 20s、有 OTP 时 60s）、OTM 输出分类。
- RBAC 探测与 Teleport 无关，且所有用户都是开发者、看到相同页面，需求上不需要，
  随旧 `rbac.py` 一并删除。
- 启动期自动登录（`startup_login_if_configured`）退役：会话驱动后由前端
  `/auth/login` + `create_session` 接管。
"""
from __future__ import annotations

import asyncio
import os
try:
    import pty
except ImportError:  # pragma: no cover - Windows Python has no stdlib pty
    pty = None  # type: ignore[assignment]
import re
import shutil
from pathlib import Path
from typing import Mapping

from app.infrastructure.config.env_file import persist_setting
from app.infrastructure.config.settings import get_settings
from app.infrastructure.logging import get_logger
from app.infrastructure.auth.plugins.base import (
    AuthError,
    Check,
    FormField,
    Identity,
    Kubeconfig,
)
from app.infrastructure.net.reachability import probe_tcp, resolver_works

log = get_logger("auth.teleport")

#: How long `tsh login` may take. With a one-time code in hand it has to wait
#: for a human to type it, so it gets the long budget; without one it gets the
#: short one, because the only thing it is waiting for is an MFA prompt the
#: user cannot answer yet.
_LOGIN_TIMEOUT = 60.0
_MFA_FAIL_FAST_TIMEOUT = 20.0


# ── 二进制检测 ──────────────────────────────────────────────────────────


def tsh_available(binary: str = "tsh") -> bool:
    return shutil.which(binary) is not None


#: 服务进程的 PATH 里没有 tsh 时，再去这些常见安装目录找一找。找到了只需把
#: TSH_BINARY 指过去（一键准备能代劳），找不到才真的要装。
_TSH_CANDIDATE_DIRS: tuple[str, ...] = (
    "~/.local/bin", "/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/opt/bin",
)


def _find_tsh() -> str:
    """An executable tsh outside PATH, or "" when there is none to point at."""
    for d in _TSH_CANDIDATE_DIRS:
        p = Path(d).expanduser() / "tsh"
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return ""


_PROXY_SHAPE = re.compile(
    r"^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)*(\:[0-9]{1,5})?$"
)


def _normalize_proxy(raw: str) -> str:
    """The proxy address a reader typed / pasted, or AuthError saying why not.

    Accepts `proxy.example.com:443`, `proxy.example.com`, and the `https://…`
    URL copied out of a browser (scheme and trailing slash dropped). Anything
    with a path, space or odd characters is refused — this value goes straight
    into `.env` and becomes `tsh --proxy=`.
    """
    value = raw.strip()
    for prefix in ("https://", "http://"):
        if value.lower().startswith(prefix):
            value = value[len(prefix):]
    value = value.rstrip("/").strip()
    if not value or not _PROXY_SHAPE.match(value):
        raise AuthError(
            "invalid_proxy",
            "代理地址应形如 proxy.example.com:443（不带路径）",
        )
    host, _, port_s = value.partition(":")
    if port_s and not (0 < int(port_s) < 65536):
        raise AuthError("invalid_proxy", "代理端口应在 1–65535 之间")
    return f"{host.lower()}:{port_s}" if port_s else host.lower()


# ── 子进程 + PTY 工具（自 teleport.py 原样迁入） ─────────────────────────


def _resolve_binary(name: str) -> str:
    """The absolute path of `name`, resolved the way `shutil.which` does.

    `create_subprocess_exec` with a bare name lets the C library walk PATH
    itself (`execvp`). That walk and `shutil.which` disagree on one thing that
    matters: a directory on PATH that the process **cannot read**. `which`
    skips it and keeps looking; `execvp` gets `EACCES`/`EPERM` from the
    kernel and fails the whole call — so the preflight check says "tsh is
    installed" (it was found in a later PATH entry) and the spawn that
    follows dies with `PermissionError`.

    That is not a sandbox quirk to shrug at: any deployment whose PATH has a
    root-owned or mode-700 entry ahead of the real binary hits it. Resolving
    the path ourselves and handing the child an absolute path sidesteps the
    library's PATH walk entirely.

    Returns `name` unchanged when it is not on PATH — the caller's own
    "not installed" error path stays the one that reports it.
    """
    if os.sep in name:
        return name
    return shutil.which(name) or name


async def _run(cmd: list[str], *, stdin: bytes | None = None,
               env: dict[str, str] | None = None,
               timeout: float = 60.0) -> tuple[int, str, str]:
    """Run a subprocess with optional stdin payload and env override.

    Returns (rc, stdout, stderr). stdout/stderr are decoded as utf-8 with errors
    replaced so unexpected bytes from the proxy don't crash parsing.
    """
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    proc = await asyncio.create_subprocess_exec(
        _resolve_binary(cmd[0]),
        *cmd[1:],
        stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=full_env,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(
            proc.communicate(stdin), timeout=timeout,
        )
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return (124, "", "timeout")
    return (
        proc.returncode or 0,
        stdout_b.decode("utf-8", "replace"),
        stderr_b.decode("utf-8", "replace"),
    )


def _is_mfa_prompt(text: str) -> bool:
    """True when tsh stopped to ask for a second factor.

    Includes the security-key wording: a WebAuthn-only account gets "Tap your
    security key" rather than an OTP prompt, and without these keywords that
    login was reported as a wrong username/password instead of "MFA required".
    """
    low = text.lower()
    return any(
        k in low
        for k in (
            "otp", "mfa", "two-factor", "2fa", "totp",
            "webauthn", "security key", "security-key",
        )
    )


_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _tsh_error(text: str) -> str:
    """The ERROR line tsh printed, if any.

    tsh prints its OTP prompt before it resolves the target cluster, so a
    failed login can contain "Enter an OTP code" AND then fail for an
    unrelated reason. The error line is the only trustworthy signal:
    classifying by the presence of an MFA prompt mislabels every failure as
    "wrong one-time code".
    """
    for line in reversed(text.splitlines()):
        stripped = _ANSI.sub("", line).strip()
        if "ERROR:" in stripped:
            return stripped.split("ERROR:", 1)[1].strip()
    return ""


def _is_otp_rejected(text: str) -> bool:
    """True when tsh's error says the one-time code itself was refused."""
    low = text.lower()
    return bool(
        re.search(r"(invalid|incorrect|wrong|expired|already used)[^\n]{0,40}"
                  r"(otp|one[- ]?time|code|token)", low)
        or re.search(r"(otp|one[- ]?time|code|token)[^\n]{0,40}"
                     r"(invalid|incorrect|wrong|expired)", low)
    )


#: Go wraps **every** resolve-phase failure as ``lookup <host>: <reason>``
#: (``net.DNSError``), whatever the reason — ``no such host``, ``server
#: misbehaving``, ``i/o timeout``, ``no answer``… Enumerating reasons therefore
#: silently misses the ones nobody thought of (``lookup host: no answer`` is a
#: resolve failure no keyword list contains, and it used to fall through to
#: "wrong password"). The shape is the reliable signal; the keywords below
#: cover the non-Go phrasings.
#:
#: The shape is exactly ``net.DNSError.Error()`` (go1.27.3) —
#: ``"lookup " + Name`` + optional ``" on " + Server`` + ``": " + Err`` — so the
#: colon is required and the optional ``on <server>`` clause is allowed:
#:
#: - the colon is what separates a resolve error from any other sentence that
#:   happens to contain "lookup" (``dial tcp: lookup failed, no route to host``
#:   is a routing fault; blaming the resolver sends the reader to the wrong
#:   place);
#: - the optional clause matters in the other direction: ``lookup h on
#:   10.0.0.1:53: no such host`` IS a resolve failure, and a regex that
#:   demands the colon right after the host misses it — which drops a network
#:   fault into "wrong password", the worst outcome available.
_GO_LOOKUP_RE = re.compile(r"lookup\s+\S+(?:\s+on\s+\S+)?:\s", re.I)

_DNS_KEYWORDS = (
    "no such host", "could not resolve", "server misbehaving",
    "no servers could be reached", "temporary failure in name resolution",
)

#: Failing to reach an address that *did* resolve.
_REACH_KEYWORDS = (
    "dial tcp", "i/o timeout", "connection refused", "connection reset",
    "network is unreachable", "no route to host", "proxyconnect",
    "tls handshake timeout", "context deadline exceeded",
)


def _is_dns_failure(text: str) -> bool:
    """True when tsh failed at RESOLUTION — as opposed to failing to reach an
    address it did resolve.

    Which *kind* of resolve failure it was can only be settled by a control
    lookup, so this only decides "resolution was the stage" and leaves the
    verdict to ``_unreachable_message``.
    """
    low = text.lower()
    return bool(_GO_LOOKUP_RE.search(low)) or any(k in low for k in _DNS_KEYWORDS)


def _is_network_failure(text: str) -> bool:
    """True when tsh failed to REACH the proxy — not a credential problem.

    A DNS failure or an unreachable proxy is a precondition the reader fixes on
    the server, not a wrong username, password or cluster name — reporting it
    as `invalid_credentials` made people re-type a correct password while the
    real fault was the network.

    ``_is_dns_failure`` is included rather than its keywords: a resolve
    failure the keyword list does not name is still a network failure, and
    falling through to `invalid_credentials` is the worst outcome available.
    """
    low = text.lower()
    return _is_dns_failure(text) or any(k in low for k in _REACH_KEYWORDS)


async def _unreachable_message(text: str) -> str:
    """The reader-facing sentence for "tsh could not reach the proxy".

    `no such host` on its own is ambiguous: it covers "this name has no
    record" and "the resolver is unusable". Telling the second one to go check
    the VPN sends the reader down the wrong path for hours (2026-12-24: a
    server whose resolver was blocked by its sandbox, while the proxy was
    perfectly reachable from outside). So a resolve failure is confirmed
    against a control name before the sentence blames anything — the same
    check `net.reachability.probe_tcp` makes for the preflight panel.

    tsh's own words never reach the caller: they carry the internal hostname
    and paths, and this endpoint is unauthenticated.
    """
    if not _is_dns_failure(text):
        return (
            "连不上 Teleport 服务器：到代理的网络连接失败。"
            "请先确认这台服务器已连接公司内网 / VPN，再重试。"
        )
    if await resolver_works():
        return (
            "连不上 Teleport 服务器：解析器本身正常（公网域名能解析），"
            "只是代理域名解析不出来。"
            "请先确认这台服务器已连接公司内网 / VPN、内网 DNS 已生效，再重试。"
        )
    return (
        "连不上 Teleport 服务器：连公网域名也解析不出来，"
        "是这台服务器的 DNS 解析器不可用，或它访问不到公网 DNS —— "
        "与内网 / VPN 无关。"
        "请先确认服务进程自己的网络与 DNS 可用（沙箱 / 防火墙 / 解析器配置），"
        "必要时换到沙箱外重启它，再重试。"
    )


# tsh asks for the one-time code with wording that varies by release
# ("Enter an OTP code", "Enter your one-time password (OTP)"). Match the code
# wording only — a bare "MFA" also shows up in "MFA required" notices that
# print BEFORE the password prompt, and matching those would push the code
# into the password slot.
_OTP_PROMPT_RE = re.compile(
    r"\b(otp|totp|one[\s-]?time)\b"
    r"|\b(mfa|2fa)\b[^\n]{0,40}\b(code|token)\b",
    re.I,
)


def _is_otp_ask(text: str) -> bool:
    """True when tsh is actively prompting for a one-time code right now.

    Stricter than ``_OTP_PROMPT_RE``: tsh also prints banner notices like
    "Cluster requires OTP" BEFORE asking for the password. Only a line that
    asks for the code and ends with ':' (after ANSI stripping) counts as an
    interactive prompt, so ``stop_on_otp_prompt`` never kills a password
    prompt on a mere banner notice.
    """
    clean = _ANSI.sub("", text)
    return any(
        _OTP_PROMPT_RE.search(line) and line.strip().endswith(":")
        for line in clean.splitlines()
    )


def _write_line(fd: int, line: bytes) -> bool:
    """Write one line to the PTY master. False when the child is already gone.

    A child that exits before we write leaves the PTY slave closed, and the
    write raises EIO. That is routine, not exceptional: the caller's exit-code
    handling decides the answer, and letting the OSError escape would skip the
    output drain and surface as a 500 instead of "wrong code".
    """
    try:
        os.write(fd, line + b"\n")
        return True
    except OSError:
        return False


async def _run_with_pty(cmd: list[str], lines: list[bytes], *,
                        env: dict[str, str] | None = None,
                        timeout: float = 60.0,
                        stop_on_otp_prompt: bool = False) -> tuple[int, str, str]:
    """Like `_run`, but connects the child's stdin to a real PTY and feeds
    input lines through the master fd.

    `tsh login --auth=local` checks `isatty(stdin)` and bails on a plain pipe
    with "cannot perform password login without a terminal". Attaching a PTY
    slave as the child's stdin makes `isatty(0)` true from its POV.

    The first line (the password) is written right away. Any later line (the
    one-time code) is written only once the child actually asks for a code.
    Feeding it blind on a timer races the prompt: the bytes can arrive before
    the prompt exists, and a prompt that discards typeahead then consumes the
    code as the password — which surfaces as a mysterious "wrong code".

    The master fd stays open for the lifetime of the child: closing it early
    races the child's read() — by the time tsh drains the buffer and reaches
    its next stdin read, the slave may already have hit HUP.

    Returns (rc, stdout, stderr).
    """
    if pty is None:
        raise AuthError(
            "teleport_unsupported_platform",
            "Teleport interactive PTY login is not supported on this platform (stdlib 'pty' module unavailable)",
        )
    master_fd, slave_fd = pty.openpty()
    full_env = os.environ.copy()
    if env:
        full_env.update(env)

    loop = asyncio.get_event_loop()
    try:
        try:
            proc = await asyncio.create_subprocess_exec(
                _resolve_binary(cmd[0]),
                *cmd[1:],
                stdin=slave_fd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=full_env,
            )
        finally:
            # Always close the slave fd from the parent — child inherited
            # its own copy via fork().
            try:
                os.close(slave_fd)
            except OSError:
                pass

        out: list[str] = []
        err: list[str] = []

        async def _drain(stream: asyncio.StreamReader, sink: list[str]) -> None:
            while True:
                chunk = await stream.read(4096)
                if not chunk:
                    return
                sink.append(chunk.decode("utf-8", "replace"))

        out_task = asyncio.create_task(_drain(proc.stdout, out))
        err_task = asyncio.create_task(_drain(proc.stderr, err))

        deadline = loop.time() + timeout
        pending = list(lines)
        if pending:
            _write_line(master_fd, pending.pop(0))
        otp_fed = False
        while loop.time() <= deadline:
            if proc.returncode is not None:
                # 子进程已经退出（比如密码错 / DNS 不通），不会再有下一个提示。
                # 不能看 pending 是否为空：填了验证码时 pending 里还剩一项，
                # 等它就会硬等到整个 60 秒超时，界面上就是“一直登录中…”。
                break
            combined = "".join(out) + "".join(err)
            asking_otp = _is_otp_ask(combined)
            if stop_on_otp_prompt and asking_otp:
                # 表单没给一次性码：一看到真正的验证码提问就停，不必干等 timeout。
                # 返回非零退出码让上层走 _is_mfa_prompt 分支。
                o, e = "".join(out), "".join(err)
                proc.kill()
                for t in (out_task, err_task):
                    t.cancel()
                return (1, o, e)
            if pending and not otp_fed and asking_otp:
                _write_line(master_fd, pending.pop(0))
                otp_fed = True
                continue
            await asyncio.sleep(0.1)

        timed_out = False
        # `asyncio.wait` leaves what it waits on alone when the timeout
        # expires; `wait_for` cancels it. Re-gathering those cancelled tasks
        # raises CancelledError — a BaseException that escapes the login
        # handler and turns the MFA path into a 500.
        _done, still_running = await asyncio.wait(
            {out_task, err_task},
            timeout=max(0.5, deadline - loop.time()),
        )
        if still_running:
            timed_out = True
            proc.kill()
            # The child is dead now, so the drains reach EOF and finish on
            # their own. What they collected is what tells the caller why
            # the child never answered.
            await asyncio.wait(still_running, timeout=5)
        rc = await proc.wait()
        if timed_out:
            return (124, "".join(out), "".join(err) or "timeout")
        return (
            rc or 0,
            "".join(out),
            "".join(err),
        )
    finally:
        try:
            os.close(master_fd)
        except OSError:
            pass


def _proxy_to_cluster(proxy: str) -> str:
    """Strip the `:port` (and any path) off a proxy URL to get the cluster name.

    `tsh login <cluster>` wants the bare cluster name (matches the proxy's
    hostname for self-hosted setups), not the full proxy URL like
    `host.example.com:443`. Falling back to the proxy string if no host
    can be parsed keeps the error informative rather than silent.
    """
    from urllib.parse import urlparse
    parsed = urlparse(proxy if "://" in proxy else f"//{proxy}")
    host = parsed.hostname
    if host:
        return host
    return proxy.split(":")[0]


# ── 迁移后的私有辅助 ────────────────────────────────────────────────────


async def _list_kube_clusters(env: dict[str, str]) -> list[str]:
    """Return the K8s cluster names `tsh kube ls -f json` reports for the
    current tsh session.

    An empty list means the command succeeded and the account genuinely has
    zero K8s clusters. A failure (`tsh` missing, non-zero exit, unparsable
    output) raises AuthError("unavailable") — flattening it to [] made the
    login route report "no clusters" with no error, and the reader landed in
    an empty console instead of a retryable login-page error.

    `env` injects the per-session `TELEPORT_HOME` + `KUBECONFIG` so this
    reads the calling session's tsh state, not whatever's on the host.
    """
    s = get_settings()
    if not tsh_available(s.tsh_binary):
        raise AuthError("unavailable", "服务端没有可用的 Teleport 客户端（tsh）")
    rc, out, err = await _run(
        [s.tsh_binary, "kube", "ls", "-f", "json"],
        env=env,
        timeout=15.0,
    )
    if rc != 0:
        log.warning("tsh.kube.ls.failed", rc=rc, stderr=err.strip())
        raise AuthError("unavailable", "无法列出可访问的集群，请稍后重试")
    # tsh kube ls -f json emits a JSON array; tolerate trailing junk by
    # scanning from the first '[' to the matching ']'.
    start = out.find("[")
    end = out.rfind("]")
    if start < 0 or end < 0 or end <= start:
        log.warning("tsh.kube.ls.unparsable", stdout=out.strip()[:200])
        raise AuthError("unavailable", "无法解析集群列表，请稍后重试")
    try:
        import json
        rows = json.loads(out[start:end + 1])
    except Exception as e:
        log.warning("tsh.kube.ls.parse_failed", error=str(e))
        raise AuthError("unavailable", "无法解析集群列表，请稍后重试") from None
    names: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        # Teleport 18 emits `kube_cluster_name` (the K8s cluster) and
        # `cluster_name` (the Teleport cluster). Both have appeared across
        # versions — prefer the K8s one when present.
        name = row.get("kube_cluster_name") or row.get("name") or row.get("cluster_name")
        if isinstance(name, str) and name:
            names.append(name)
    return names


def _current_context(session_dir: Path) -> str | None:
    """Read `current-context` from the per-session kubeconfig. Returns
    `None` if the file is missing or unparseable — caller falls back to
    the cluster name the user asked for.
    """
    path = session_dir / "kubeconfig.yaml"
    if not path.exists():
        return None
    try:
        from kubernetes import config as _kconfig
        _, active = _kconfig.list_kube_config_contexts(config_file=str(path))
    except Exception:
        return None
    if isinstance(active, dict):
        name = active.get("name")
        return name if isinstance(name, str) and name else None
    return None


# ── 插件主体 ────────────────────────────────────────────────────────────


class TeleportPlugin:
    id = "teleport"
    label = "Teleport"

    def form_fields(self) -> list[FormField]:
        return [
            FormField(
                name="password",
                label="密码",
                type="password",
                hint="你的 Teleport 账号密码",
            ),
            FormField(
                name="otp",
                label="MFA 一次性码（6 位 TOTP）",
                type="otp",
                required=False,
                hint="账号开了 MFA 才需要；从认证器 App 里取当前的 6 位码",
            ),
            FormField(
                name="identity_file",
                label="Teleport identity file（SSO 部署用）",
                type="textarea",
                required=False,
                advanced=True,
                hint=(
                    "集群用 OIDC / SAML / GitHub 登录时填：在你自己机器上跑 "
                    "`tsh login --format=file -o identity.tar`，把那个文件的内容"
                    "整份粘进来。填了它就不需要密码，Culprit 也不会跑 `tsh login`"
                    "（浏览器仪式一次都不发生）。"
                ),
            ),
        ]

    #: 会话目录里 identity file 的固定名字。
    _IDENTITY_NAME = "identity.tar"

    @classmethod
    def _identity_path(cls, session_dir: Path) -> Path:
        return session_dir / cls._IDENTITY_NAME

    @classmethod
    def _env(cls, session_dir: Path) -> dict[str, str]:
        # Absolute paths on purpose: `tsh kube login` copies TELEPORT_HOME
        # into the kubeconfig's exec credential block, and the Kubernetes SDK
        # runs that exec with CWD = the kubeconfig's own directory. A relative
        # path resolves against the wrong directory, tsh finds no profile
        # ("Having problems with relogin"), and every API call answers 403.
        base = session_dir.resolve()
        env = {
            "TELEPORT_HOME": str(base / "tsh"),
            "KUBECONFIG": str(base / "kubeconfig.yaml"),
            # The host's Teleport identity must not leak into a session login.
            # TELEPORT_KUBE_CLUSTER makes tsh log into that Kubernetes cluster
            # by name — the value people have exported is a kubeconfig
            # *context* name ("<proxy>-<cluster>"), not a registered cluster
            # name, so the login dies with "Kubernetes cluster ... is not
            # registered in this Teleport cluster". The session picks its
            # cluster explicitly (positional arg / `tsh kube login`).
            "TELEPORT_KUBE_CLUSTER": "",
            "TELEPORT_CLUSTER": "",
            # 不继承宿主 shell 里的代理（尤其 agent 沙箱注入的临时本地代理：
            # 那个端口早已关闭，tsh 会报 proxyconnect connection refused）。
            "http_proxy": "",
            "https_proxy": "",
            "all_proxy": "",
            "HTTP_PROXY": "",
            "HTTPS_PROXY": "",
            "ALL_PROXY": "",
        }
        # identity file 存在时让 tsh 用它 —— `$TELEPORT_IDENTITY_FILE` 是 tsh
        # 自己认的变量，等价于全局 `-i`，所以 `_list_kube_clusters`（一个模块级
        # 函数，只收 env）不用改签名。
        #
        # 走环境变量而不是在每个命令行拼 `-i`：调用点有 4 处，漏一处的症状是
        # 「Not logged in」—— 一句指向读者 SSO 的错，而真因是缺的那个 flag。
        ident = cls._identity_path(session_dir)
        if ident.is_file():
            env["TELEPORT_IDENTITY_FILE"] = str(ident)
        return env

    async def login(self, username: str, fields: Mapping[str, str], session_dir: Path) -> Identity:
        s = get_settings()
        if not s.teleport_proxy:
            raise AuthError("unavailable", "服务端未配置 Teleport")
        if not tsh_available(s.tsh_binary):
            # 不回显 TSH_BINARY：它是运维的服务端配置，而这条消息会回到
            # 未认证的登录调用方。
            raise AuthError("unavailable", "服务端没有可用的 Teleport 客户端（tsh）")
        password = fields.get("password", "")
        otp = fields.get("otp", "")
        identity_raw = fields.get("identity_file", "")

        # ── identity file：SSO 部署唯一走得通的路 ──────────────────────
        #
        # **必须在下面的 `auth_mode` 闸之前。** 那道闸的理由是「oidc/saml 要
        # 浏览器交互，PTY 里的两行输入答不了」—— 而 identity file 恰恰消掉了
        # 浏览器仪式。所以它不是绕过那道闸，是那道闸的前提不成立了。
        #
        # `--headless` 不是替代方案（RFD 105）：私钥只在内存、证书 1 分钟 TTL、
        # **每个** tsh 请求都要一次 WebAuthn 批准。Culprit 一次登录要调 4 次 tsh
        # （login / kube ls / kube login / logout）= 4 次浏览器审批，且证书活不过
        # 读者在登录页上选集群的时间。identity file 是唯一能跨请求存活的。
        if identity_raw.strip():
            path = self._identity_path(session_dir)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                # 0600：这是读者自己的长期凭证，不是缓存。
                path.write_text(identity_raw, encoding="utf-8")
                path.chmod(0o600)
            except OSError as e:
                log.warning("tsh.identity.write_failed", error=str(e))
                raise AuthError(
                    "invalid_credentials",
                    "无法保存 identity file，请重试",
                ) from None
            # 之后每个 tsh 调用都从 `_env()` 拿到 `$TELEPORT_IDENTITY_FILE`，
            # **不跑 `tsh login`** —— 浏览器仪式一次都不发生。
            return Identity(username=username, extra={"proxy": s.teleport_proxy})
        if "identity_file" in fields and not identity_raw.strip():
            # 表单交了一个空的 identity file 框：既不是「用 identity file」，也不
            # 该静默回落到密码 —— 那会让读者以为 SSO 走通了，实际去跑密码登录。
            raise AuthError("invalid_credentials", "identity file 是空的")

        # Culprit drives `tsh login --auth=<TELEPORT_AUTH>` with a password (and
        # an optional TOTP code) over a PTY. Any other flow (oidc, saml, github,
        # webauthn-only, …) starts a browser/device ceremony that a pipe of two
        # lines cannot answer — so refusing it here says why, instead of
        # letting tsh stall until the timeout and reporting a wrong password.
        #
        # With an identity file this is never reached (see above), which is the
        # only way an SSO cluster gets in.
        auth_mode = s.teleport_auth.strip().lower()
        if auth_mode not in ("local", "password"):
            raise AuthError(
                "unavailable",
                "Culprit 的 Teleport 登录只支持 local/password（密码 + 可选 TOTP）；"
                f"当前 TELEPORT_AUTH={s.teleport_auth!r} 需要浏览器交互，"
                "请把 TELEPORT_AUTH 改为 local（或 password），或改用其他认证插件。",
            )
        if not password:
            raise AuthError("invalid_credentials", "用户名或密码错误")
        if otp and not (otp.isdigit() and otp.isascii()):
            # `otp.encode("ascii")` below used to raise UnicodeEncodeError on a
            # non-ASCII code (full-width digits included — `isdigit()` is true
            # for them), which escaped as a 500 from an unauthenticated
            # endpoint. The one-time code is ASCII digits by definition.
            raise AuthError("invalid_credentials", "一次性码只能是数字")
        # `tsh login <cluster>` wants the Teleport cluster name. Only fall back to
        # the proxy hostname when the operator did not name one explicitly —
        # on multi-cluster proxies the hostname is often not the cluster.
        cluster = s.teleport_cluster.strip() or _proxy_to_cluster(s.teleport_proxy)
        cmd = [s.tsh_binary, "login", f"--proxy={s.teleport_proxy}",
               f"--auth={auth_mode}", f"--user={username}"]
        if otp:
            # preferred_local_mfa=webauthn proxies otherwise start a security-key
            # ceremony and the piped TOTP code is never consumed (surfaces as bad_otp).
            cmd.append("--mfa-mode=otp")
        cmd.append(cluster)
        if s.teleport_insecure:
            cmd.append("--insecure")
        lines = [password.encode("utf-8")] + ([otp.encode("ascii")] if otp else [])
        run_timeout = _LOGIN_TIMEOUT if otp else _MFA_FAIL_FAST_TIMEOUT
        rc, out, err = await _run_with_pty(
            cmd, lines, env=self._env(session_dir), timeout=run_timeout,
            stop_on_otp_prompt=not otp,
        )
        if rc != 0:
            # Log what tsh actually said: "bad code" and "we never got a code
            # into the prompt" look identical from the outside.
            log.warning("tsh.login.rejected", rc=rc,
                        stdout=out.strip()[:400], stderr=err.strip()[:400])
            text = f"{out}\n{err}"
            error = _tsh_error(text)
            if _is_network_failure(text):
                # 网络/前置条件问题，不是密码错：让读者去查内网/VPN，
                # 不要把 tsh 原文（含内部域名、路径）回给未认证调用方。
                raise AuthError("teleport_unreachable", await _unreachable_message(text))
            if error and not _is_otp_rejected(error):
                # A real tsh failure (unknown cluster, TLS problem, …) — do
                # not blame the one-time code for it.
                #
                # tsh's own words stay in the log above. This endpoint is
                # unauthenticated, and its body reaches whoever typed the
                # username: tsh errors carry file paths, proxy names and
                # cluster names that have no business being handed out.
                raise AuthError(
                    "invalid_credentials",
                    "登录失败：请检查用户名、密码与集群配置",
                )
            if _is_mfa_prompt(text):
                if otp:
                    raise AuthError("bad_otp", "一次性码错误或已过期，请重试")
                raise AuthError("mfa_required", "该集群要求 MFA，请输入一次性码后重新登录")
            raise AuthError("invalid_credentials", "用户名或密码错误")
        return Identity(username=username, extra={"proxy": s.teleport_proxy})

    async def list_clusters(self, identity: Identity, session_dir: Path) -> list[str]:
        return await _list_kube_clusters(self._env(session_dir))

    async def acquire(self, identity: Identity, cluster: str, session_dir: Path) -> Kubeconfig:
        s = get_settings()
        rc, _out, err = await _run_with_pty(
            [s.tsh_binary, "kube", "login", cluster], [],
            env=self._env(session_dir), timeout=30.0)
        if rc != 0:
            log.warning("tsh.kube.login.failed", rc=rc, stderr=err.strip())
            raise AuthError("invalid_credentials", "kube login 失败，请重新登录后再试")
        path = session_dir / "kubeconfig.yaml"
        return Kubeconfig(yaml=path.read_bytes(), context=_current_context(session_dir) or cluster)

    async def logout(self, identity: Identity, session_dir: Path) -> None:
        s = get_settings()
        try:
            await _run_with_pty([s.tsh_binary, "logout"], [], env=self._env(session_dir), timeout=10.0)
        except Exception:
            pass

    async def preflight(self, params: Mapping[str, str] | None = None) -> list[Check]:
        """登录前的前置检查：登录页在表单上方展示。

        `detail` 不写主机名：这是未认证接口，内部代理地址不进响应；
        `fix` 说人话，告诉读者下一步做什么。
        """
        s = get_settings()
        checks: list[Check] = []

        tsh_ok = tsh_available(s.tsh_binary)
        # 只在用默认的 "tsh" 时去常见目录找：运维已经指名道姓配了 TSH_BINARY
        # 却找不到，那是他把路径填错了 —— 页面不该悄悄改成另一个二进制。
        tsh_found = "" if tsh_ok else (_find_tsh() if s.tsh_binary == "tsh" else "")
        checks.append(Check(
            key="tsh_installed",
            ok=tsh_ok,
            label="服务端已安装 tsh",
            detail="" if tsh_ok else (
                "tsh 不在服务进程的 PATH 里" if tsh_found
                else "服务端找不到 tsh"
            ),
            fix="" if tsh_ok else (
                "一键把 TSH_BINARY 指向服务器上已找到的 tsh" if tsh_found
                else "在运行 Culprit 的服务器上安装 Teleport 客户端（tsh），并确认它在 PATH 里"
            ),
            fixable=bool(tsh_found),
        ))

        proxy = (s.teleport_proxy or "").strip()
        proxy_ok = bool(proxy)
        checks.append(Check(
            key="proxy_configured",
            ok=proxy_ok,
            label="已配置 Teleport 代理",
            detail="" if proxy_ok else "TELEPORT_PROXY 为空",
            fix="" if proxy_ok else "在下面填上代理地址（如 proxy.example.com:443），再点一键完成前置准备",
            fixable=not proxy_ok,
        ))

        mode = (s.teleport_auth or "").strip().lower()
        mode_ok = mode in ("local", "password")
        checks.append(Check(
            key="auth_mode",
            ok=mode_ok,
            label="认证方式为账号密码（local / password）",
            detail="" if mode_ok else f"TELEPORT_AUTH={s.teleport_auth}",
            fix="" if mode_ok else "Culprit 只能驱动密码登录；一键把 TELEPORT_AUTH 改为 local",
            fixable=not mode_ok,
        ))

        if proxy_ok:
            # detail / fix 都由探测给出：解析失败分「这个名字没有记录」与「解析器
            # 不可用」两种，下一步完全不同，不能再一律说成「去连内网 / VPN」。
            reachable, detail, fix = await _probe_proxy(proxy)
            checks.append(Check(
                key="proxy_reachable",
                ok=reachable,
                label="服务器能连上 Teleport 代理",
                detail=detail,
                fix=fix,
            ))
        return checks

    async def prepare(self, params: Mapping[str, str] | None = None) -> list[Check]:
        """一键补齐能自动完成的前置项，并返回补完之后的检查结果。

        **只补缺，不覆盖**：代理已配就不动它，认证方式已经是 local /
        password 也不动。能自动做的只有三件：

        - tsh 不在 PATH 里但本机找得到 → 把 TSH_BINARY 指过去；
        - TELEPORT_PROXY 为空且面板里填了代理地址 → 写进 .env；
        - TELEPORT_AUTH 不是 local / password → 改回 local。

        剩下的（tsh 根本不存在、代理连不上）不是页面能修的，重新检查后会
        继续作为不可自动修的失败项显示。
        """
        params = params or {}
        s = get_settings()

        if not tsh_available(s.tsh_binary) and s.tsh_binary == "tsh":
            found = _find_tsh()
            if found:
                persist_setting("TSH_BINARY", found)
                log.info("teleport.prepare.tsh_binary_set")
                s = get_settings()

        if not (s.teleport_proxy or "").strip():
            requested = (params.get("proxy") or "").strip()
            if requested:
                persist_setting("TELEPORT_PROXY", _normalize_proxy(requested))
                log.info("teleport.prepare.proxy_set")
                s = get_settings()

        if (s.teleport_auth or "").strip().lower() not in ("local", "password"):
            persist_setting("TELEPORT_AUTH", "local")
            log.info("teleport.prepare.auth_mode_set")

        return await self.preflight()


async def _probe_proxy(proxy: str, *, timeout: float = 3.0) -> tuple[bool, str, str]:
    """Best-effort reachability probe for the configured Teleport proxy.

    Returns ``(ok, detail, fix)``. Never leaks the hostname: both strings are
    generic. The resolve/connect work lives in ``net.reachability`` so the
    Teleport proxy and the credentials plugin's API Server get the same
    wording — and the same distinction between "this name has no record" and
    "the resolver itself is unusable".
    """
    host, _, port_s = proxy.partition(":")
    host = host.strip()
    port = int(port_s) if port_s.isdigit() else 443
    if not host:
        return (
            False,
            "代理地址为空",
            "在下面填上代理地址（如 proxy.example.com:443），再点一键完成前置准备",
        )
    return await probe_tcp(host, port, timeout=timeout)
