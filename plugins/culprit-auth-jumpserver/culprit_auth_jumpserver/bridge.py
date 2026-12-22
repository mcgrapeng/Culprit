"""到 KoKo k8s 会话的回路：本机 HTTP 桥 ↔ SSH PTY ↔ 会话内的 kubectl 代理。

为什么不是一条普通的 SSH 隧道
----------------------------
JumpServer 的 k8s 资产没有可拿的 kubeconfig。KoKo 在会话里自己跑
`kubectl proxy --unix-socket`，kubeconfig 落在它自己的 tmpfs 上，ServiceAccount
token 也在它自己手里；客户端够不着那个 unix socket，也拿不到 token。

但**会话里**的 shell 有一个已经认证好的 HTTP 入口：KoKo 导出的
`KUBECTL_CLUSTER`（`https://127.0.0.1:5002`，它的内网反向代理）配
`KUBECTL_TOKEN`（Bearer）。所以这里把每条 Kubernetes API「读」请求变成会话里
的一条命令：

    printf 'GET %s HTTP/1.1\\r\\n…' '<path>' "$KUBECTL_TOKEN" \\
      | openssl s_client -quiet -connect "${KUBECTL_CLUSTER#https://}" 2>/dev/null \\
      | base64 -w0

- `base64 -w0` 是为了过 PTY 的行规程：输出里没有控制字符，也不会被 `onlcr`
  改成 CRLF；
- `openssl s_client` 送回来的是**原样**的 HTTP 状态行、响应头与响应体 —— 403 /
  404 / 400 在 Culprit 里是「没权限 / 不存在 / 读不到」的分界，压成一句报错就
  是关于集群的假话；
- 只读：桥只转发 GET，其余方法在本机直接 405，永远不到会话里。
"""
from __future__ import annotations

import asyncio
import base64
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from app.infrastructure.auth.plugins.base import AuthError


class BridgeError(RuntimeError):
    """桥自己坏了（会话断了 / 回应不完整）—— 不是集群给的答复。"""


# ── HTTP 响应解析（纯函数，单测直接钉）─────────────────────────────────

def parse_http_response(raw: bytes) -> tuple[int, dict[str, str], bytes]:
    """把会话里那一条 HTTP 响应拆成 (status, headers, body)。"""
    head, sep, body = raw.partition(b"\r\n\r\n")
    if not sep:
        raise BridgeError("会话里回来的不是完整 HTTP 响应")
    lines = head.split(b"\r\n")
    parts = lines[0].split(None, 2)
    if len(parts) < 2 or not parts[0].startswith(b"HTTP/"):
        raise BridgeError(f"会话里回来的不是 HTTP 响应：{lines[0][:80]!r}")
    try:
        status = int(parts[1])
    except ValueError as e:
        raise BridgeError(f"HTTP 状态行无法解析：{lines[0][:80]!r}") from e
    headers: dict[str, str] = {}
    for line in lines[1:]:
        name, _, value = line.partition(b":")
        if name:
            headers[name.decode("latin-1").strip().lower()] = value.decode("latin-1").strip()
    if "chunked" in headers.get("transfer-encoding", "").lower():
        body = _dechunk(body)
    elif "content-length" in headers:
        try:
            body = body[: int(headers["content-length"])]
        except ValueError:
            pass
    return status, headers, body


def _dechunk(body: bytes) -> bytes:
    out = bytearray()
    i = 0
    while True:
        j = body.find(b"\r\n", i)
        if j < 0:
            break
        try:
            size = int(body[i:j].split(b";", 1)[0].strip(), 16)
        except ValueError:
            break
        if size == 0:
            break
        out += body[j + 2: j + 2 + size]
        i = j + 2 + size + 2
    return bytes(out)


# ── SSH PTY 通道 ─────────────────────────────────────────────────────

class ShellChannel:
    """一个 KoKo k8s 会话的 PTY shell，按「框」收发命令。

    连接与读写跑在自己的线程和事件循环里：kubernetes SDK 是同步的，在
    线程池线程里调用 —— 用 `run_coroutine_threadsafe` 把请求投过来，同步等
    结果。所有请求串行（一把锁），因为这条流只有一个 shell。
    """

    def __init__(
        self, *, host: str, port: int, username: str, password: str,
        known_hosts: str = "", insecure_host_key: bool = False,
        timeout: float = 15.0,
    ) -> None:
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._known_hosts = known_hosts
        self._insecure = insecure_host_key
        self._timeout = timeout
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._buf = bytearray()
        self._pending: tuple[bytes, bytes, asyncio.Future[bytes]] | None = None
        self._conn: Any = None
        self._chan: Any = None
        self._start_error: AuthError | None = None
        self._closed = False

    # ── 生命周期 ─────────────────────────────────────────────────────
    def start(self, timeout: float = 25.0) -> None:
        self._thread = threading.Thread(
            target=self._thread_main, name="jumpserver-shell", daemon=True,
        )
        self._thread.start()
        if not self._ready.wait(timeout):
            raise AuthError("unavailable", "KoKo 的 Kubernetes 会话没有在限定时间内就绪")
        if self._start_error is not None:
            raise self._start_error

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        try:
            loop.run_until_complete(self._open())
        except AuthError as e:
            self._start_error = e
            self._ready.set()
            loop.close()
            return
        except Exception as e:  # noqa: BLE001 — 启动失败也要让等待的一侧知道
            self._start_error = AuthError("unavailable", f"KoKo 会话启动失败：{e}")
            self._ready.set()
            loop.close()
            return
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.close()

    async def _open(self) -> None:
        try:
            import asyncssh
        except ImportError as e:  # pragma: no cover - 取决于部署环境
            raise AuthError("unavailable", "服务端未安装 asyncssh（pip install asyncssh）") from e

        known_hosts_arg = None
        if not self._insecure:
            if not self._known_hosts.strip():
                raise AuthError(
                    "invalid_credentials",
                    "请填写 KoKo 主机指纹（known_hosts 行），或显式勾选跳过主机密钥校验",
                )
            try:
                known_hosts_arg = asyncssh.import_known_hosts(self._known_hosts)
            except Exception:  # noqa: BLE001 — 解析器异常族谱随版本变化
                raise AuthError("invalid_credentials", "known_hosts 行无法解析，请检查格式") from None

        kwargs = {
            "username": self._username,
            "port": self._port,
            "password": self._password,
            "known_hosts": known_hosts_arg,
            # 只用连接令牌登录：不读本机 ssh-agent、不送任何密钥。
            "agent_path": None,
            "client_keys": None,
            "preferred_auth": "password,keyboard-interactive",
            "connect_timeout": self._timeout,
            "login_timeout": self._timeout,
        }
        try:
            self._conn = await asyncssh.connect(self._host, **kwargs)
        except getattr(asyncssh, "HostKeyNotVerifiable", ()):
            raise AuthError("invalid_credentials", "KoKo 主机指纹不匹配（请核对 known_hosts 行）") from None
        except getattr(asyncssh, "PermissionDenied", ()):
            raise AuthError(
                "invalid_credentials",
                "JumpServer 拒绝了连接令牌（KoKo 的 SSH 登录被拒绝）",
            ) from None
        except OSError as e:
            raise AuthError("unavailable", f"连不上 KoKo 的 SSH：{e}") from e
        except Exception as e:  # noqa: BLE001
            raise AuthError("unavailable", f"KoKo 的 SSH 连接失败：{e}") from e

        try:
            self._chan, _session = await self._conn.create_session(
                asyncssh.SSHClientSession,
                request_pty=True,
                term_type="xterm",
                term_size=(200, 50),
                encoding=None,
            )
        except Exception as e:  # noqa: BLE001
            self.close()
            raise AuthError("unavailable", f"打开 KoKo 会话失败：{e}") from e

        # 关回显与 onlcr：不关的话我们发过去的命令行会被回显（里面有标记与
        # 路径），输出里的换行也会变成 \r\n。
        self._chan.write(b"stty -echo -onlcr 2>/dev/null; export PS1= PS2=\n")
        self._loop.create_task(self._pump())
        await asyncio.sleep(0.4)
        try:
            probe = await self._roundtrip("printf OK", 10.0)
        except Exception as e:  # noqa: BLE001
            self.close()
            raise AuthError("unavailable", f"KoKo 的 Kubernetes 会话没有响应：{e}") from e
        if b"OK" not in probe:
            self.close()
            raise AuthError(
                "unavailable",
                "KoKo 的 Kubernetes 会话返回了意料之外的内容 —— 可能被命令过滤规则拦下了",
            )

    def close(self) -> None:
        """关闭通道（同步：会话丢弃钩子在同步上下文里跑）。

        asyncssh 的 `close()` 是同步的「发起关闭」，不用 await；这一步必须能
        在同步上下文里做完 —— 和 `ssh_tunnel._Tunnel.close()` 同一条口径。
        """
        self._closed = True
        chan, conn = self._chan, self._conn
        self._chan = self._conn = None
        for target in (chan, conn):
            if target is not None:
                try:
                    target.close()
                except Exception:  # noqa: BLE001
                    pass
        on_own_thread = threading.current_thread() is self._thread
        loop = self._loop
        if not on_own_thread and loop is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:  # noqa: BLE001
                pass
        if not on_own_thread and self._thread is not None:
            self._thread.join(timeout=3.0)

    # ── 收发 ─────────────────────────────────────────────────────────
    async def _pump(self) -> None:
        while True:
            try:
                data = await self._chan.read(1 << 16)
            except Exception:  # noqa: BLE001 — 连接断了
                data = b""
            if not data:
                self._fail_pending("KoKo 会话已结束")
                return
            self._buf.extend(data)
            self._settle()

    def _settle(self) -> None:
        pending = self._pending
        if pending is None:
            return
        start, end, fut = pending
        idx = self._buf.find(end)
        if idx < 0:
            return
        chunk = bytes(self._buf[:idx])
        del self._buf[: idx + len(end)]
        self._pending = None
        s = chunk.find(start)
        if s < 0:
            if not fut.done():
                fut.set_exception(BridgeError("会话回的框不完整（找不到起始标记）"))
            return
        if not fut.done():
            fut.set_result(chunk[s + len(start):])

    def _fail_pending(self, message: str) -> None:
        pending = self._pending
        self._pending = None
        if pending is not None and not pending[2].done():
            pending[2].set_exception(BridgeError(message))

    async def _roundtrip(self, cmd_body: str, timeout: float) -> bytes:
        loop = asyncio.get_running_loop()
        rid = secrets.token_hex(8)
        start = f"\n__CULPRIT_S{rid}__\n".encode()
        end = f"\n__CULPRIT_E{rid}__\n".encode()
        fut: asyncio.Future[bytes] = loop.create_future()
        self._pending = (start, end, fut)
        # 标记用 printf 的 \n 转义写：字面换行会把命令行在 canonical 模式下截断。
        line = (
            f"printf '\\n__CULPRIT_S%s__\\n' {rid}; {cmd_body}; "
            f"printf '\\n__CULPRIT_E%s__\\n' {rid}\n"
        )
        try:
            self._chan.write(line.encode())
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError as e:
            raise BridgeError("会话里的请求超时") from e
        finally:
            if self._pending is not None and self._pending[2] is fut:
                self._pending = None

    # ── 同步入口：一个 GET ───────────────────────────────────────────
    def request(self, path: str, *, timeout: float = 60.0) -> tuple[int, dict[str, str], bytes]:
        """把一个 Kubernetes API GET 送到会话里，返回 (status, headers, body)。"""
        loop = self._loop
        if self._closed or loop is None:
            raise BridgeError("KoKo 会话已关闭，请重新登录")
        if any(ch in path for ch in "'\n\r\x00"):
            raise BridgeError("非法的请求路径")
        with self._lock:
            try:
                future = asyncio.run_coroutine_threadsafe(self._http_get(path, timeout), loop)
                return future.result(timeout + 10.0)
            except BridgeError:
                raise
            except Exception as e:  # noqa: BLE001
                raise BridgeError(f"会话请求失败：{e}") from e

    async def _http_get(self, path: str, timeout: float) -> tuple[int, dict[str, str], bytes]:
        pipeline = (
            f"printf 'GET %s HTTP/1.1\\r\\nHost: 127.0.0.1\\r\\n"
            f"Authorization: Bearer %s\\r\\nConnection: close\\r\\n\\r\\n' '{path}' \"$KUBECTL_TOKEN\" "
            f"| openssl s_client -quiet -connect \"${{KUBECTL_CLUSTER#https://}}\" 2>/dev/null "
            f"| base64 -w0"
        )
        raw = await self._roundtrip(pipeline, timeout)
        text = raw.strip()
        if not text:
            raise BridgeError(
                "会话里的 kubectl 代理没有回应（KUBECTL_CLUSTER / KUBECTL_TOKEN 不在这个 shell 里）",
            )
        try:
            payload = base64.b64decode(text, validate=True)
        except Exception as e:  # noqa: BLE001
            raise BridgeError("会话回来的内容不是 base64 —— 通道失步") from e
        return parse_http_response(payload)


# ── 本机 HTTP 桥 ─────────────────────────────────────────────────────

class _BridgeHandler(BaseHTTPRequestHandler):
    """把本机的 Kubernetes API 读请求转给会话里的 shell。只放行 GET。"""

    protocol_version = "HTTP/1.1"
    server_version = "culprit-jumpserver-bridge"

    def log_message(self, *args: Any) -> None:  # noqa: D401 — 不往 stderr 写日志
        return

    def _send(self, status: int, ctype: str, body: bytes, *, close: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if close:
            self.send_header("Connection", "close")
        self.end_headers()
        if body:
            self.wfile.write(body)
        if close:
            self.close_connection = True

    def _status_body(self, code: int, message: str) -> bytes:
        return json.dumps({
            "kind": "Status", "apiVersion": "v1", "status": "Failure",
            "message": message, "code": code,
        }).encode()

    def _drain_body(self) -> None:
        """把请求体读掉再回错误 —— 否则 keep-alive 的下一条请求会被请求体污染。"""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > 0:
            self.rfile.read(length)

    def _not_allowed(self) -> None:
        # 只读：桥这一侧就把写请求挡住，它永远不会变成会话里的一条命令。
        self._drain_body()
        self._send(
            405, "application/json", self._status_body(405, "method not allowed"), close=True,
        )

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _not_allowed

    def do_GET(self) -> None:
        expected = f"Bearer {self.server.bridge_token}"  # type: ignore[attr-defined]
        if self.headers.get("Authorization", "") != expected:
            self._send(401, "application/json", self._status_body(401, "unauthorized"))
            return
        try:
            status, headers, body = self.server.channel.request(self.path)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001 — 桥坏了要如实说，不能假装集群答了
            self._send(502, "application/json", self._status_body(502, str(exc)))
            return
        ctype = headers.get("content-type") or "application/json"
        self._send(status, ctype, body)


class BridgeSession:
    """一条会话的全部：PTY 通道 + 本机 HTTP 桥。"""

    def __init__(self, channel: ShellChannel, token: str) -> None:
        self._channel = channel
        #: kubeconfig 里写的 Bearer：桥只认这一个令牌，别的本机进程不能借道。
        self.token = token
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> int:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _BridgeHandler)
        server.daemon_threads = True
        server.bridge_token = self.token  # type: ignore[attr-defined]
        server.channel = self._channel  # type: ignore[attr-defined]
        thread = threading.Thread(target=server.serve_forever, name="jumpserver-bridge", daemon=True)
        thread.start()
        self._server, self._thread = server, thread
        return int(server.server_address[1])

    def close(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:  # noqa: BLE001
                pass
        try:
            self._channel.close()
        except Exception:  # noqa: BLE001
            pass


# ── kubeconfig ───────────────────────────────────────────────────────

def _yaml_scalar(value: str) -> str:
    # json.dumps 给的是 YAML 双引号标量能直接吃的转义，令牌里的换行没法伪造键。
    return json.dumps(value, ensure_ascii=False)


def synth_kubeconfig(server: str, token: str, context: str) -> tuple[bytes, str]:
    """指向本机桥的单 context kubeconfig。

    context 名就是集群选择器里的那个名字 —— 两处不一致就会「选了却 409」。
    """
    lines = [
        "apiVersion: v1",
        "kind: Config",
        "clusters:",
        "- cluster:",
        f"    server: {_yaml_scalar(server)}",
        "  name: culprit-jumpserver",
        "users:",
        "- name: culprit-jumpserver",
        "  user:",
        f"    token: {_yaml_scalar(token)}",
        "contexts:",
        "- context:",
        "    cluster: culprit-jumpserver",
        "    user: culprit-jumpserver",
        f"  name: {_yaml_scalar(context)}",
        f"current-context: {_yaml_scalar(context)}",
    ]
    return ("\n".join(lines) + "\n").encode(), context
