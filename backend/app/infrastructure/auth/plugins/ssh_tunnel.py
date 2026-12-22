"""SSH 隧道型堡垒机插件：经跳板机把目标 API Server 转发到本机端口。

不同公司的接入方式不同，而「有一台能登的跳板机」是最常见的一种：网络只对
堡垒机开放，人登上去才能碰集群。这个插件把那条人走的路变成会话走的路 ——
SSH 本地端口转发（开源的 asyncssh，兼容任意 SSH 跳板机，包括 JumpServer），
kubeconfig 指向 127.0.0.1 上的转发端口。

安全口径（与 credentials 插件同一条线）：
- 堡垒机主机密钥**默认必须校验**（填 known_hosts 行）；拿不到就显式勾跳过。
- 私钥只进内存（asyncssh 直接吃 PEM），不落盘；会话目录里只有 kubeconfig。
- 隧道生命周期跟着会话走：过期 / 吊销 / 重启即断（session.on_evict）。
- 目标地址过 SSRF 闸（复用 credentials 的策略）：link-local 与云 metadata
  不许进隧道。
"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping
from urllib.parse import urlparse

from app.infrastructure.auth.plugins.base import AuthError, FormField, Identity, Kubeconfig
from app.infrastructure.auth.plugins.credentials import (
    _TRUTHY,
    _synth_kubeconfig,
    _validate_server,
)
from app.infrastructure.logging import get_logger

log = get_logger("auth.ssh_tunnel")

# 每个会话一条隧道。插件实例现在按 provider 进程级缓存（见 plugins/__init__.py），
# 但隧道本身是**按会话目录**分别保存的 —— 两个会话用同一个实例也互不串线，
# 键与 session.py 的丢弃钩子一一对上。
_TUNNELS: dict[str, "_Tunnel"] = {}
_HOOK_REGISTERED = False


class _Tunnel:
    """一条活着的转发：asyncssh 连接 + 本地端口转发句柄。"""

    def __init__(self, conn, forward, *, target: str, token: str, insecure_tls: bool) -> None:
        self.conn = conn
        self.forward = forward
        self.target = target
        self.token = token
        self.insecure_tls = insecure_tls

    @property
    def port(self) -> int:
        return self.forward.get_port()

    def close(self) -> None:
        # asyncssh 的 close() 是「发起关闭」的同步调用，不 await 也能收尾；
        # 这里必须同步 —— 会话丢弃钩子运行在同步上下文里。
        try:
            self.forward.close()
        finally:
            self.conn.close()


def _close_tunnel(session_dir: Path) -> None:
    t = _TUNNELS.pop(str(session_dir), None)
    if t is not None:
        try:
            t.close()
        except Exception:  # noqa: BLE001 — 清理不许把删除炸掉
            pass


def _register_hook() -> None:
    global _HOOK_REGISTERED
    if _HOOK_REGISTERED:
        return
    from app.infrastructure.auth import session as _session
    _session.on_evict(_close_tunnel)
    _HOOK_REGISTERED = True


def _checked(value: str) -> bool:
    return value.strip().lower() in _TRUTHY


def _host_port(raw: str, default_port: int) -> tuple[str, int]:
    raw = raw.strip()
    if not raw:
        return "", default_port
    if ":" in raw:
        host, _, port = raw.rpartition(":")
        try:
            return host.strip(), int(port)
        except ValueError:
            return raw, default_port
    return raw, default_port


class SshTunnelPlugin:
    id = "ssh_tunnel"
    label = "堡垒机（SSH 隧道）"

    def form_fields(self) -> list[FormField]:
        return [
            FormField(name="bastion_host", label="堡垒机地址",
                      hint="host 或 host:port（SSH 默认 22）"),
            FormField(name="bastion_user", label="堡垒机用户名",
                      hint="SSH 登录用的账号"),
            FormField(name="bastion_key", label="堡垒机私钥（PEM）", type="textarea", required=False,
                      hint="与密码二选一；只进内存，不落盘"),
            FormField(name="bastion_password", label="堡垒机密码", type="password", required=False,
                      hint="与私钥二选一"),
            FormField(name="known_hosts", label="堡垒机指纹（known_hosts 行）", type="textarea", required=False,
                      hint="ssh-keyscan <host> 的输出；不填则必须勾选下面的跳过项"),
            FormField(name="insecure_host_key", label="跳过主机密钥校验（不安全）", type="checkbox", required=False,
                      hint="仅当拿不到 known_hosts 行时勾选"),
            FormField(name="target_server", label="集群 API Server",
                      hint="如 https://10.0.0.5:6443 —— 隧道的另一端"),
            FormField(name="api_token", label="API Server Bearer Token", type="password",
                      hint="隧道只通网络，API 认证仍需要"),
            FormField(name="insecure_tls", label="跳过 API Server 的 TLS 校验", type="checkbox", required=False,
                      hint="流量已由 SSH 隧道加密时可勾选；不勾则按目标主机名校验证书"),
        ]

    async def login(self, username: str, fields: Mapping[str, str], session_dir: Path) -> Identity:
        host, port = _host_port(fields.get("bastion_host", ""), 22)
        user = fields.get("bastion_user", "").strip()
        token = fields.get("api_token", "")
        target = _validate_target(fields.get("target_server", ""))
        if not host or not user or not token:
            raise AuthError("invalid_credentials", "请填写堡垒机地址、用户名、API Server 与令牌")
        key = fields.get("bastion_key", "").strip()
        password = fields.get("bastion_password", "")
        if not key and not password:
            raise AuthError("invalid_credentials", "私钥与密码至少填一项")
        known_hosts = fields.get("known_hosts", "").strip()
        if not known_hosts and not _checked(fields.get("insecure_host_key", "")):
            raise AuthError(
                "invalid_credentials",
                "请填写堡垒机指纹（known_hosts 行），或显式勾选跳过主机密钥校验",
            )

        dest = urlparse(target)
        conn, forward = await _open_tunnel(
            host=host, port=port, user=user, key=key, password=password,
            known_hosts=known_hosts,
            insecure_host_key=_checked(fields.get("insecure_host_key", "")),
            dest_host=dest.hostname or "",
            dest_port=dest.port or (80 if dest.scheme == "http" else 443),
        )
        tunnel = _Tunnel(
            conn, forward, target=target, token=token,
            insecure_tls=_checked(fields.get("insecure_tls", "")),
        )
        try:
            _register_hook()
        except Exception:
            # 钩子没挂上就不能把隧道存进表里——否则会话结束时没人关它。
            tunnel.close()
            raise
        # 同一个 session_dir 若已有旧隧道（如直接调用插件层重登），先关旧的再覆盖，
        # 避免旧 SSH 连接与本地端口变成无人认领的孤儿。
        _close_tunnel(session_dir)
        _TUNNELS[str(session_dir)] = tunnel
        return Identity(username=username, extra={"bastion": f"{user}@{host}", "target": target})

    async def list_clusters(self, identity: Identity, session_dir: Path) -> list[str]:
        t = _TUNNELS.get(str(session_dir))
        return [urlparse(t.target).netloc] if t else []

    async def acquire(self, identity: Identity, cluster: str, session_dir: Path) -> Kubeconfig:
        t = _TUNNELS.get(str(session_dir))
        if t is None:
            # 隧道随会话死过一次（过期 / 重启）：拿到的 kubeconfig 会指向一个
            # 没人听的端口。直说，让读者重新登录，不要给他一份假的凭证。
            raise AuthError("unavailable", "隧道已失效，请重新登录")
        expected = urlparse(t.target).netloc
        if cluster != expected:
            raise AuthError("invalid_credentials", "该隧道只能访问目标集群")
        target = urlparse(t.target)
        scheme = target.scheme or "https"
        # 隧道这端是 127.0.0.1，证书校验按真实主机名（tls-server-name）——
        # 不校验必须由读者显式勾选，不默认降级。明文 http 目标是 operator
        # 用 CREDENTIALS_ALLOW_HTTP 显式放行的；kubeconfig 的 scheme 必须
        # 跟着目标走，不能写死 https，否则隧道到了明文 API Server 上会
        # 直接 TLS 握手失败。
        tls_name = (target.hostname or "") if scheme == "https" else ""
        yaml, ctx = _synth_kubeconfig(
            f"{scheme}://127.0.0.1:{t.port}",
            token=t.token, user="", password="", insecure=t.insecure_tls,
            tls_server_name=tls_name,
            # context 名跟读者脑子里的那个名字走（目标集群），不是
            # 127.0.0.1:43210 —— 集群选择器拿的就是 list_clusters 的名字。
            context_name=target.netloc,
        )
        return Kubeconfig(yaml=yaml, context=ctx)

    async def logout(self, identity: Identity, session_dir: Path) -> None:
        _close_tunnel(session_dir)


def _validate_target(server: str) -> str:
    # 同 credentials 的 SSRF 闸：link-local / 云 metadata 不许进隧道。
    #
    # 隧道的另一端就是集群的 API Server，它在内网（10.x / 192.168.x），
    # 而且流量由 SSH 隧道本身加密。所以这一处显式放行私网段，不依赖
    # CREDENTIALS_ALLOW_PRIVATE_NETWORK —— 隧道插件的用途就是内网集群，
    # 拿全局开关去管它会让运维多一个要记住的例外。
    return _validate_server(server, allow_private=True)


async def _open_tunnel(
    *, host: str, port: int, user: str, key: str, password: str,
    known_hosts: str, insecure_host_key: bool,
    dest_host: str, dest_port: int,
):
    try:
        import asyncssh
    except ImportError as e:  # pragma: no cover - 取决于部署环境
        raise AuthError("unavailable", "服务端未安装 asyncssh（pip install asyncssh）") from e

    known_hosts_arg = None
    if not insecure_host_key:
        # The form field is ssh-keyscan OUTPUT (one or more known_hosts lines),
        # not a filename. asyncssh treats a plain str as a path to read, so
        # handing it the pasted line made every verified login fail with
        # "No such file or directory: '<host> ssh-ed25519 ...'". Parse it as
        # known_hosts DATA instead.
        try:
            known_hosts_arg = asyncssh.import_known_hosts(known_hosts)
        except Exception as e:  # noqa: BLE001 — parser error types vary
            log.warning("ssh.known_hosts.parse_failed", error=type(e).__name__)
            raise AuthError("invalid_credentials", "known_hosts 行无法解析，请检查格式") from None

    kwargs: dict = {
        "username": user,
        "port": port,
        # None = 不校验；asyncssh 默认拒绝未知主机密钥，所以这里必须显式。
        "known_hosts": known_hosts_arg,
    }
    if key:
        try:
            kwargs["client_keys"] = [asyncssh.import_private_key(key)]
        except Exception as e:  # noqa: BLE001 — 各版本异常类型不一，统一口径
            raise AuthError("invalid_credentials", f"私钥无法解析：{e}") from e
    if password:
        kwargs["password"] = password

    try:
        conn = await asyncssh.connect(host, **kwargs)
    except getattr(asyncssh, "HostKeyNotVerifiable", ()):
        raise AuthError("invalid_credentials", "堡垒机指纹不匹配（请核对 known_hosts 行）") from None
    except getattr(asyncssh, "PermissionDenied", ()):
        raise AuthError("invalid_credentials", "堡垒机登录被拒绝") from None
    except OSError as e:
        raise AuthError("unavailable", f"无法连接堡垒机：{e}") from e
    except Exception as e:  # noqa: BLE001 — asyncssh 的错误族谱随版本变化
        raise AuthError("unavailable", f"堡垒机连接失败：{e}") from e

    try:
        forward = await conn.forward_local_port("127.0.0.1", 0, dest_host, dest_port)
    except Exception as e:  # noqa: BLE001
        conn.close()
        raise AuthError("unavailable", f"建立转发失败：{e}") from e
    return conn, forward
