"""集群凭证插件：用户从登录表单提供自己的集群凭证，不经过堡垒机。

三种形态（三选一）：
- 粘贴完整 kubeconfig —— 证书、token、exec 插件、basic auth 都能表达
- API Server + Bearer Token
- API Server + 账号密码（basic auth）

隔离与安全：
- 凭证只落在会话目录（0700）里的 ``kubeconfig.yaml``（0600）。不进数据库、
  不进日志、不经任何 API 返回。会话目录在登出 / 孤儿清理时整个删掉。
- **绝不回退到服务端自己的 kubeconfig**：那会让用户以为在看自己的集群，
  实际看到的是运维的 admin 集群。
- 登录时就真连一次 API Server（``/version`` —— ``system:authenticated``
  都能读），凭证错了当场报错，而不是进去之后看到一片 401。
- 用户能填任意地址，后端会替他去请求 —— 所以只收 http/https，拒掉
  link-local 与云 metadata 目标；明文 http 需要运维显式打开。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from pathlib import Path
from typing import Mapping
from urllib.parse import urlparse

from app.infrastructure.auth.plugins.base import (
    AuthError, Check, FormField, Identity, Kubeconfig,
)
from app.infrastructure.auth.exec_policy import (
    KNOWN_EXEC,
    exec_dirs_to_allow,
    exec_prereq_checks,
)
from app.infrastructure.auth.exec_prereq import check_exec_prereqs
from app.infrastructure.config.env_file import persist_setting
from app.infrastructure.config.settings import get_settings
from app.infrastructure.logging import get_logger
from app.infrastructure.net.reachability import probe_tcp
from app.infrastructure.net.target_guard import (
    TargetPolicy,
    UnsafeTargetError,
    check_target,
)

log = get_logger("auth.credentials")

_KUBECONFIG_FILE = "kubeconfig.yaml"

#: 合成 context 名的安全字符：ClusterSelectIn 接受非空白非控制字符且不以
#: '-' 开头（允许 Unicode），所以这里只把可能造成混淆的字符换成 '-'。
_UNSAFE_CONTEXT_CHARS = re.compile(r"[^A-Za-z0-9._@:/-]")

_TRUTHY = frozenset({"1", "true", "on", "yes"})


def _yaml_scalar(value: str) -> str:
    """A YAML-safe scalar. json.dumps emits a double-quoted string, and YAML's
    double-quoted style understands the same escapes (\\" \\\\ \\n \\t \\uXXXX) —
    so a token containing a newline cannot forge extra YAML keys."""
    return json.dumps(value, ensure_ascii=False)


def _context_name(raw: str) -> str:
    """A context name ClusterSelectIn accepts (non-blank, no leading '-')."""
    out = _UNSAFE_CONTEXT_CHARS.sub("-", raw).strip("-")
    if not out or not out[0].isalnum():
        out = f"cluster-{out}" if out else "cluster"
    return out[:120]


def _check_http_allowed(url: str) -> None:
    """The cleartext-http gate: plain http needs the operator's explicit opt-in.

    Shared by the login form and the pasted kubeconfig — a Bearer Token or a
    password crosses the wire in cleartext either way, and the paste path used
    to skip this check while only the form had it.
    """
    try:
        scheme = urlparse(url).scheme.lower()
    except ValueError:
        raise AuthError("invalid_credentials", "地址格式不对（端口或主机名无法解析）") from None
    if scheme == "http" and not get_settings().credentials_allow_http:
        raise AuthError("invalid_credentials", "服务端不允许明文 http，请改用 https")


def _parse_server(raw: str) -> tuple[str, str]:
    """Normalize the API Server address typed into the login form.

    Returns ``(url, "")`` for a complete address, or ``("", reason)`` with a
    reader-facing reason when the input is not a usable address yet.

    The form is a plain text box: a half-typed value ("alice", "10.",
    "not a url") must be reported as *incomplete input*, not handed to DNS
    where it comes back as "the resolver works but this name has no record" —
    a statement about the network that is really a statement about what
    was typed. It also stops a browser-autofilled username from turning into
    a confident DNS diagnosis.
    """
    text = raw.strip()
    if not text:
        return "", "地址还没填"
    if any(ch.isspace() for ch in text):
        return "", "地址里不能有空格"
    has_scheme = "://" in text
    url = text if has_scheme else f"https://{text}"
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return "", "API Server 地址必须是 http(s) 地址"
        host = (parsed.hostname or "").strip()
        port = parsed.port
    except ValueError:
        return "", "地址格式不对（端口或主机名无法解析）"
    if not host:
        return "", "地址里没有主机名"
    bare_host = host.rstrip(".")
    if not bare_host:
        return "", "地址里没有有效的主机名"
    if not has_scheme and ("." not in bare_host and port is None):
        # No scheme, no port, a single label: not a cluster address we can
        # probe — either half-typed or the wrong thing was filled in.
        return "", "地址还没填完整（示例 https://10.0.0.5:6443）"
    return url, ""


def _validate_server(raw: str, *, allow_private: bool | None = None) -> str:
    """The API Server address from the login form.

    Three gates, in order:

    1. it must be a complete http(s) URL (a bare host gets `https://`),
    2. plain http needs the operator's explicit opt-in — the Bearer Token
       or password would otherwise cross the wire in cleartext,
    3. the shared address gate: no cloud metadata, no link-local — and
       private ranges too when `CREDENTIALS_ALLOW_PRIVATE_NETWORK` is off
       (it defaults to on: reaching an internal cluster is this plugin's
       normal use), while metadata / link-local are blocked unconditionally.

    Gate 3 lives in `app.infrastructure.net.target_guard` because the same
    three questions apply to the AI provider's `api_base` and to the
    `server:` inside a pasted kubeconfig — and they were being answered
    three different ways, which is how the pasted-kubeconfig path ended up
    with no gate at all.

    `allow_private` defaults to the operator's setting. The SSH-tunnel
    plugin passes True: its target is an internal API server reached
    *through* the bastion, so a private address is the normal case there
    (and the tunnel's own encryption is what protects it).
    """
    url, input_error = _parse_server(raw)
    if input_error:
        raise AuthError("invalid_credentials", input_error)
    _check_http_allowed(url)
    if allow_private is None:
        allow_private = get_settings().credentials_allow_private_network
    try:
        check_target(
            url,
            policy=TargetPolicy(
                allow_private=allow_private,
                label="API Server 地址",
            ),
        )
    except (UnsafeTargetError, ValueError) as e:
        raise AuthError("invalid_credentials", str(e)) from None
    return url.rstrip("/")


def _check_kubeconfig_url(url: str, *, label: str) -> None:
    """The two gates every URL inside a pasted kubeconfig must pass.

    Both are the same ones the login form applies: the cleartext-http gate
    (a pasted kubeconfig was the way around it), then the shared address gate
    (no cloud metadata, no link-local). A bare host without a scheme is left
    to `check_target`, which refuses anything that is not an http(s) URL.
    """
    _check_http_allowed(url)
    try:
        check_target(
            url,
            policy=TargetPolicy(
                allow_private=get_settings().credentials_allow_private_network,
                label=label,
            ),
        )
    except UnsafeTargetError as e:
        raise AuthError("invalid_credentials", str(e)) from None
    except ValueError:
        raise AuthError("invalid_credentials", "kubeconfig 里的地址格式不对（端口或主机名无法解析）") from None


def _validate_kubeconfig_servers(kubeconfig_text: str) -> None:
    """Check every URL in a pasted kubeconfig the SDK will contact.

    The pasted kubeconfig used to skip the address gate entirely — the
    form path was checked and the paste path was not, so pasting a
    kubeconfig was the easy way around. A kubeconfig is a list of
    clusters, and the SDK will contact whichever one the session selects,
    so every one of them has to pass.

    The `users[].user.auth-provider.config.idp-issuer-url` entries are gated
    too: an OIDC auth-provider makes the SDK fetch
    `{idp-issuer-url}/.well-known/openid-configuration` when the id-token
    expires — with `verify_ssl=False` unless an idp CA is configured — so it
    is a second user-chosen address the server will request.

    `clusters[].cluster.proxy-url` is a third one: the SDK hands it to the
    REST client as the HTTP proxy (`kube_config.py` sets `self.proxy`), so a
    pasted kubeconfig can route the apiserver request through any address.

    The text is parsed the same way the SDK parses it (see
    `app.infrastructure.auth.exec_policy` for why that matters), and the
    raw file is still written verbatim — this only decides whether the
    login is allowed to proceed.
    """
    import yaml

    try:
        doc = yaml.safe_load(kubeconfig_text)
    except Exception:  # noqa: BLE001 — an unparsable kubeconfig is rejected later
        return
    if not isinstance(doc, dict):
        return

    targets: list[tuple[str, str]] = []
    for cluster in doc.get("clusters") or []:
        if not isinstance(cluster, dict):
            continue
        body = cluster.get("cluster")
        if not isinstance(body, dict):
            continue
        server = body.get("server")
        if isinstance(server, str) and server.strip():
            targets.append((server.strip(), "kubeconfig 里的 API Server 地址"))
        proxy_url = body.get("proxy-url")
        if isinstance(proxy_url, str) and proxy_url.strip():
            targets.append((proxy_url.strip(), "kubeconfig 里的代理地址"))

    for user in doc.get("users") or []:
        if not isinstance(user, dict):
            continue
        block = user.get("user")
        if not isinstance(block, dict):
            continue
        provider = block.get("auth-provider")
        if not isinstance(provider, dict):
            continue
        config = provider.get("config")
        if not isinstance(config, dict):
            continue
        issuer = config.get("idp-issuer-url")
        if isinstance(issuer, str) and issuer.strip():
            targets.append((issuer.strip(), "kubeconfig 里的 OIDC issuer 地址"))

    for url, label in targets:
        _check_kubeconfig_url(url, label=label)
    _reject_kubeconfig_file_refs(doc)


#: File-reference keys whose content the SDK reads from the SERVER's filesystem
#: and uses as a credential — `tokenFile` is sent as the Bearer token,
#: `client-certificate` / `client-key` are loaded as TLS material,
#: `certificate-authority` / `idp-certificate-authority` are read as CA files.
#: A pasted kubeconfig comes from an unauthenticated browser form: pointing one
#: of these at `/etc/passwd` (or any readable secret) and `server:` at an
#: attacker's host turns the login probe into an arbitrary file read whose
#: content is sent to the attacker. Inline `*-data` fields carry the same
#: credential without touching the server's disk and are the supported form.
_FILE_REF_FIELDS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("user", "tokenFile", ("token",)),
    ("user", "client-certificate", ("client-certificate-data",)),
    ("user", "client-key", ("client-key-data",)),
    ("cluster", "certificate-authority", ("certificate-authority-data",)),
    ("auth-provider", "idp-certificate-authority", ("idp-certificate-authority-data",)),
)


def _reject_kubeconfig_file_refs(doc: dict) -> None:
    """Refuse pasted kubeconfigs that reference files on the server.

    `None` data fields are not enough to skip: the SDK's `FileOrData` prefers
    `<key>-data` when present, so a file path is only a risk when the inline
    alternative is absent. Reject the reference with a reader-facing message
    that names the inline field to use instead.
    """
    def check(block: dict, kind: str) -> None:
        for scope, key, data_keys in _FILE_REF_FIELDS:
            if scope != kind:
                continue
            if key not in block or block.get(key) in (None, ""):
                continue
            if any(isinstance(block.get(d), str) and block.get(d).strip() for d in data_keys):
                continue
            raise AuthError(
                "invalid_credentials",
                f"kubeconfig 里 {key} 会读取服务端本地文件，已拒绝；"
                f"请改用内联的 {data_keys[0]} 字段",
            )

    for user in doc.get("users") or []:
        if not isinstance(user, dict):
            continue
        block = user.get("user")
        if not isinstance(block, dict):
            continue
        check(block, "user")
        provider = block.get("auth-provider")
        if isinstance(provider, dict) and isinstance(provider.get("config"), dict):
            check(provider["config"], "auth-provider")

    for cluster in doc.get("clusters") or []:
        if not isinstance(cluster, dict):
            continue
        body = cluster.get("cluster")
        if isinstance(body, dict):
            check(body, "cluster")


def _synth_kubeconfig(
    server: str, *, token: str, user: str, password: str, insecure: bool,
    tls_server_name: str = "", context_name: str = "",
) -> tuple[bytes, str]:
    """A one-context kubeconfig for the API-Server forms.

    `tls_server_name` keeps certificate verification honest when the
    connection lands somewhere other than the URL host (the SSH tunnel's
    127.0.0.1): the client verifies the cert against the real name.
    `context_name` names the context after the thing the reader thinks in
    (the target cluster) when the server URL is machinery like 127.0.0.1.
    """
    name = context_name or _context_name(urlparse(server).netloc)
    cluster, user_name = "culprit-credentials", "culprit-credentials"
    lines = [
        "apiVersion: v1",
        "kind: Config",
        "clusters:",
        "- cluster:",
        f"    server: {_yaml_scalar(server)}",
    ]
    if insecure:
        lines.append("    insecure-skip-tls-verify: true")
    elif tls_server_name:
        lines.append(f"    tls-server-name: {_yaml_scalar(tls_server_name)}")
    lines += [f"  name: {cluster}", "users:", f"- name: {user_name}", "  user:"]
    if token:
        lines.append(f"    token: {_yaml_scalar(token)}")
    else:
        lines.append(f"    username: {_yaml_scalar(user)}")
        lines.append(f"    password: {_yaml_scalar(password)}")
    lines += [
        "contexts:",
        "- context:",
        f"    cluster: {cluster}",
        f"    user: {user_name}",
        f"  name: {name}",
        f"current-context: {name}",
    ]
    return ("\n".join(lines) + "\n").encode(), name


def _write_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.chmod(path, 0o600)


def _contexts(path: Path) -> tuple[list[str], str | None]:
    """Context names + the current one, parsed from the file itself.

    Deliberately not the SDK's ``list_kube_config_contexts``: that helper
    raises ConfigException when the file has no ``current-context``, which is a
    perfectly usable kubeconfig — the caller just picks the first context. The
    probe below still loads it through the SDK, so a malformed cluster/user
    reference fails there rather than here.
    """
    import yaml

    try:
        doc = yaml.safe_load(path.read_text())
    except Exception as exc:  # noqa: BLE001 — any parse failure is one outcome
        raise ValueError("unparsable kubeconfig") from exc
    if not isinstance(doc, dict):
        raise ValueError("kubeconfig is not a mapping")
    names = [
        c["name"]
        for c in (doc.get("contexts") or [])
        if isinstance(c, dict) and isinstance(c.get("name"), str) and c["name"]
    ]
    current = doc.get("current-context")
    return names, current if current in names else None


def _probe(path: Path, context: str) -> None:
    """Blocking: load the kubeconfig and read ``/version``.

    Uses a private ``Configuration``/``ApiClient`` instead of the SDK's
    process-global default: ``load_kube_config`` without
    ``client_configuration`` calls ``Configuration.set_default``, so two
    concurrent logins could probe each other's host/token and the last
    caller's credentials would stay installed process-wide.
    """
    from kubernetes import client, config as _kconfig

    cfg = client.Configuration()
    _kconfig.load_kube_config(
        config_file=str(path), context=context, client_configuration=cfg,
    )
    api_client = client.ApiClient(configuration=cfg)
    try:
        client.VersionApi(api_client).get_code(
            _request_timeout=get_settings().k8s_request_timeout,
        )
    finally:
        api_client.close()


def _classify(exc: Exception) -> AuthError:
    from kubernetes.client.exceptions import ApiException
    from kubernetes.config.config_exception import ConfigException

    if isinstance(exc, ApiException) and exc.status in (401, 403):
        return AuthError("invalid_credentials", "凭证无效，或没有访问该集群的权限")
    if isinstance(exc, ConfigException):
        return AuthError("invalid_credentials", "kubeconfig 无法解析或缺少可用凭证")
    # Connection refused / TLS / DNS / timeout: the address or the network is
    # wrong, not necessarily the secret. `unavailable` maps to 503, which the
    # login page renders as a retryable failure rather than "wrong password".
    return AuthError("unavailable", "连不上 API Server，请检查地址与网络")


class CredentialsPlugin:
    id = "credentials"
    label = "集群凭证"
    uses_username = False

    def form_fields(self) -> list[FormField]:
        return [
            FormField(
                name="kubeconfig", label="kubeconfig", type="textarea",
                required=False,
                hint="三选一：粘贴完整 kubeconfig；或填 API Server + Token；或 API Server + 账号密码",
            ),
            FormField(
                name="server", label="API Server 地址", type="text", required=False,
                hint="如 https://10.0.0.5:6443",
            ),
            # Named `bearer_token`, not `token`: the frontend keys its own field
            # labels by name, and `token` reads like the console's own access
            # token — a different thing entirely.
            FormField(
                name="bearer_token", label="Bearer Token", type="password", required=False,
                hint="ServiceAccount 的 token",
            ),
            FormField(
                name="cluster_user", label="集群账号", type="text", required=False,
                hint="有账号密码时填这个",
            ),
            FormField(
                name="cluster_password", label="集群密码", type="password", required=False,
                hint="有账号密码时填这个",
            ),
            FormField(
                name="insecure", label="跳过 TLS 证书校验", type="checkbox",
                required=False, hint="自签证书的集群才需要勾选",
            ),
        ]

    async def login(self, username: str, fields: Mapping[str, str], session_dir: Path) -> Identity:
        raw_kubeconfig = fields.get("kubeconfig") or ""
        kubeconfig = raw_kubeconfig.strip()
        server = (fields.get("server") or "").strip()
        token = (fields.get("bearer_token") or "").strip()
        cluster_user = (fields.get("cluster_user") or "").strip()
        cluster_password = fields.get("cluster_password") or ""
        insecure = (fields.get("insecure") or "").strip().lower() in _TRUTHY

        if kubeconfig and (server or token or cluster_user or cluster_password):
            raise AuthError("invalid_credentials", "kubeconfig 与 API Server 方式只能选一种")

        path = session_dir / _KUBECONFIG_FILE
        if kubeconfig:
            # The pasted kubeconfig's `server:` entries are checked BEFORE it
            # is written: the SDK will contact whichever cluster the session
            # selects, so a kubeconfig pointing at a metadata endpoint is the
            # same attack as typing that endpoint into the form — and the
            # form path is gated. Both paths now go through the same gate.
            _validate_kubeconfig_servers(raw_kubeconfig)
            # Written verbatim: the user's YAML is the credential, and rewriting
            # it (even just whitespace) is a way to get it subtly wrong.
            _write_private(path, raw_kubeconfig.encode())
        elif server:
            if token and (cluster_user or cluster_password):
                raise AuthError("invalid_credentials", "Token 与账号密码只能选一种")
            if not token and not (cluster_user and cluster_password):
                raise AuthError("invalid_credentials", "填了 API Server 就必须同时给 Token，或账号 + 密码")
            data, _name = _synth_kubeconfig(
                _validate_server(server), token=token,
                user=cluster_user, password=cluster_password, insecure=insecure,
            )
            _write_private(path, data)
        else:
            raise AuthError(
                "invalid_credentials",
                "请粘贴 kubeconfig，或填写 API Server + Token / 账号密码",
            )

        try:
            names, current = _contexts(path)
        except Exception as exc:
            log.warning("credentials.contexts.failed", error=type(exc).__name__)
            raise AuthError("invalid_credentials", "kubeconfig 无法解析") from None
        if not names:
            raise AuthError("invalid_credentials", "kubeconfig 里没有可用的 context")

        # exec 凭据（EKS / GKE / AKS / Teleport）登录前先预检：缺的插件按名字
        # 报安装指引，而不是让读者看一个 SDK 原始异常。相对路径在这里拦下 ——
        # SDK 用 kubeconfig 目录当 CWD，相对路径会指错地方。
        if kubeconfig:
            check_exec_prereqs(raw_kubeconfig)

        try:
            await asyncio.to_thread(_probe, path, current or names[0])
        except AuthError:
            raise
        except Exception as exc:
            # The message must not carry the exception text: a kubeconfig parse
            # error can quote the file, and this endpoint is unauthenticated.
            log.warning("credentials.probe.failed", error=type(exc).__name__)
            raise _classify(exc) from None
        identity_name = (username or "").strip()
        if not identity_name:
            # kubeconfig 本身就是身份，表单不问「用户名」；用 context / 主机名
            # 给这个会话一个可读的名字（顶栏与收藏夹归属用它）。
            identity_name = (current or names[0]) if kubeconfig else urlparse(server).netloc
        return Identity(username=identity_name)

    async def list_clusters(self, identity: Identity, session_dir: Path) -> list[str]:
        path = session_dir / _KUBECONFIG_FILE
        if not path.exists():
            raise AuthError("unavailable", "会话凭证已失效，请重新登录")
        try:
            names, _current = _contexts(path)
        except Exception:
            raise AuthError("unavailable", "读取会话 kubeconfig 失败") from None
        return names

    async def acquire(self, identity: Identity, cluster: str, session_dir: Path) -> Kubeconfig:
        path = session_dir / _KUBECONFIG_FILE
        if not path.exists():
            raise AuthError("unavailable", "会话凭证已失效，请重新登录")
        try:
            names, _current = _contexts(path)
        except Exception:
            raise AuthError("unavailable", "读取会话 kubeconfig 失败") from None
        if cluster not in names:
            raise AuthError("invalid_credentials", "该 kubeconfig 里没有这个 context")
        return Kubeconfig(yaml=path.read_bytes(), context=cluster)

    async def logout(self, identity: Identity, session_dir: Path) -> None:
        # The session directory (and the kubeconfig in it) is removed by the
        # session store; nothing of ours lives outside it.
        return None

    async def preflight(self, params: Mapping[str, str] | None = None) -> list[Check]:
        """登录前的前置检查（集群凭据）。

        分两层：
        - 不依赖输入的服务端开关和可用插件 —— 永远出现；
        - 依赖表单内容的检查：读者填了 API Server 地址 / 粘贴了 kubeconfig
          才做 —— 地址过不过安全策略、端口通不通、明文 http 允不允许、
          kubeconfig 用到的 exec 插件在不在。
        未认证接口：不回显读者填的任何秘密，消息里只说事实。
        """
        params = params or {}
        s = get_settings()
        checks: list[Check] = []

        private_ok = s.credentials_allow_private_network
        checks.append(Check(
            key="private_network",
            ok=private_ok,
            label="服务端允许连接内网 / 私网集群",
            detail="" if private_ok else "CREDENTIALS_ALLOW_PRIVATE_NETWORK 已关闭",
            fix="" if private_ok else "内网地址的集群会被拒绝；一键打开这个开关即可",
            fixable=not private_ok,
        ))

        installed = _installed_exec_plugins()
        checks.append(Check(
            key="exec_plugins",
            ok=True,
            label="服务端可用的 exec 凭据插件",
            detail=(
                "、".join(installed) if installed
                else "未安装（只用 Token / 证书的集群不需要）"
            ),
        ))

        kubeconfig_text = (params.get("kubeconfig") or "").strip()
        server_input = (params.get("server") or "").strip()
        target_url = server_input or _server_from_kubeconfig(kubeconfig_text)
        input_error = ""
        if server_input:
            # 读者在表单里敲到一半的值（或自动填充塞进来的用户名）不是网络事实：
            # 先按输入格式说清楚，不交给 DNS 去报「解析器正常但这个域名没有记录」。
            url, input_error = _parse_server(server_input)
        elif target_url:
            url = target_url if "://" in target_url else f"https://{target_url}"
        else:
            url = ""
        if input_error:
            checks.append(Check(
                key="api_server_reachable",
                ok=False,
                label="服务器能连上 API Server",
                detail=input_error,
                fix="检查 API Server 地址（示例 https://10.0.0.5:6443），再重新检查",
            ))
        elif url:
            try:
                scheme = urlparse(url).scheme.lower()
            except ValueError:
                scheme = ""
            if scheme == "http":
                http_ok = s.credentials_allow_http
                checks.append(Check(
                    key="plain_http",
                    ok=http_ok,
                    label="服务端允许明文 http 的集群",
                    detail="" if http_ok else "CREDENTIALS_ALLOW_HTTP 已关闭",
                    fix="" if http_ok else (
                        "明文 http 会以未加密方式发送 Token / 密码，只在可信的内网里打开"
                    ),
                    fixable=not http_ok,
                ))

            # detail / fix 都由探测给出（与 Teleport 代理同一套措辞）。
            policy_ok, policy_msg = True, ""
            try:
                check_target(
                    url,
                    policy=TargetPolicy(
                        allow_private=s.credentials_allow_private_network,
                        label="API Server 地址",
                    ),
                )
            except (UnsafeTargetError, ValueError) as e:
                policy_ok, policy_msg = False, str(e)

            if not policy_ok or (scheme == "http" and not s.credentials_allow_http):
                checks.append(Check(
                    key="api_server_reachable",
                    ok=False,
                    label="服务器能连上 API Server",
                    detail=policy_msg or "地址被安全策略拦下（明文 http 未允许）",
                    fix="先完成上面的前置准备，再重新检查",
                ))
            else:
                # detail / fix 都由探测给出（与 Teleport 代理同一套措辞）。
                reachable, detail, fix = await _probe_api_server(url)
                checks.append(Check(
                    key="api_server_reachable",
                    ok=reachable,
                    label="服务器能连上 API Server",
                    detail=detail,
                    fix=fix,
                ))

        if kubeconfig_text:
            checks.extend(exec_prereq_checks(kubeconfig_text))
        return checks

    async def prepare(self, params: Mapping[str, str] | None = None) -> list[Check]:
        """一键补齐集群凭据登录能自动完成的前置项，返回做完后的检查结果。

        - CREDENTIALS_ALLOW_PRIVATE_NETWORK 关闭 → 打开；
        - 表单用到了明文 http 且 CREDENTIALS_ALLOW_HTTP 关闭 → 打开；
        - kubeconfig 里绝对路径的 exec 插件文件存在可执行、只是目录不在
          CREDENTIALS_EXEC_BIN_DIRS → 把那个目录加进允许列表。

        只补缺：不替读者改 kubeconfig，也不装任何二进制。
        """
        params = params or {}
        s = get_settings()

        if not s.credentials_allow_private_network:
            persist_setting("CREDENTIALS_ALLOW_PRIVATE_NETWORK", "true")
            log.info("credentials.prepare.private_network_on")
            s = get_settings()

        kubeconfig_text = (params.get("kubeconfig") or "").strip()
        server_input = (params.get("server") or "").strip()
        target_url = server_input or _server_from_kubeconfig(kubeconfig_text)
        if target_url.lower().startswith("http://") and not s.credentials_allow_http:
            persist_setting("CREDENTIALS_ALLOW_HTTP", "true")
            log.info("credentials.prepare.plain_http_on")
            s = get_settings()

        if kubeconfig_text:
            wanted = exec_dirs_to_allow(kubeconfig_text)
            existing = list(s.credentials_exec_bin_dir_list)
            merged = existing + [d for d in wanted if d not in existing]
            if len(merged) > len(existing):
                persist_setting("CREDENTIALS_EXEC_BIN_DIRS", ",".join(merged))
                log.info("credentials.prepare.exec_bin_dirs", added=len(merged) - len(existing))

        return await self.preflight(params)


def _installed_exec_plugins() -> list[str]:
    """Known cloud credential plugins found on this server's PATH."""
    return [cmd for cmd in sorted(KNOWN_EXEC) if shutil.which(cmd)]


def _server_from_kubeconfig(text: str) -> str:
    """The API server URL the kubeconfig's current (or first) context talks to."""
    if not text:
        return ""
    import yaml

    try:
        doc = yaml.safe_load(text)
    except Exception:  # noqa: BLE001 — an unparsable kubeconfig just has no URL
        return ""
    if not isinstance(doc, dict):
        return ""
    clusters = {
        c.get("name"): c.get("cluster")
        for c in (doc.get("clusters") or [])
        if isinstance(c, dict) and isinstance(c.get("cluster"), dict)
    }
    contexts = {
        c.get("name"): c.get("context")
        for c in (doc.get("contexts") or [])
        if isinstance(c, dict) and isinstance(c.get("context"), dict)
    }
    current = doc.get("current-context")
    ctx = contexts.get(current) if isinstance(current, str) else None
    if ctx is None and contexts:
        ctx = next(iter(contexts.values()))
    cluster_name = (ctx or {}).get("cluster")
    body = clusters.get(cluster_name) if isinstance(cluster_name, str) else None
    server = (body or {}).get("server")
    return server.strip() if isinstance(server, str) else ""


async def _probe_api_server(url: str, *, timeout: float = 3.0) -> tuple[bool, str, str]:
    """Best-effort TCP reachability probe for the API Server address.

    Returns ``(ok, detail, fix)``; the strings never carry the address. The
    resolve/connect work is shared with the Teleport proxy probe.
    """
    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        if not host:
            return False, "地址里没有主机名", "检查 API Server 地址是否写完整（含主机名）"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        return False, "地址格式不对（端口或主机名无法解析）", "检查 API Server 地址（示例 https://10.0.0.5:6443）"
    return await probe_tcp(host, port, timeout=timeout)
