"""JumpServer 深度接入插件（`culprit.auth` 入口点）。

把 JumpServer 的「连接令牌」变成 Culprit 的会话 kubeconfig：

  login           账号 + 密码（+ 一次性码）登录 JumpServer，必要时过登录复核
  list_clusters   `/perms/users/my/assets/?protocols=k8s` —— 你能连的 K8s 资产
  acquire         选账号 → 建连接令牌 → 走完 ACL（理由 / MFA / 登录复核）→
                  SSH 到 KoKo（用户名 `JMS-<令牌 id>`、密码 `<令牌 value>`）→
                  起本机桥 → 合成指向 127.0.0.1 的 kubeconfig
  logout          关桥、关会话

**为什么不是「SSH 转发 TCP」。** 那条路要你自己再填 API Server 地址与
ServiceAccount token，而且「SSH 转发 TCP」在 JumpServer 上还要求 KoKo 打开
`ENABLE_VSCODE_SUPPORT` / `ENABLE_LOCAL_PORT_FORWARD` 并持有 SSH 协议的令牌。
这里走的是 JumpServer 文档里就在支持范围内的用法：**k8s 协议的连接令牌**，
让 KoKo 自己拿 ServiceAccount token 去连集群；凭证从不出现在 Culprit 的磁盘
上，也不经它转发。

**只读。** 桥只放行 GET；其它方法在本机就是 405，永远不会变成会话里的一条命令。
"""
from __future__ import annotations

import asyncio
import re
import secrets
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

from app.infrastructure.auth import session as _session_store
from app.infrastructure.auth.plugins.base import (
    AuthError, FormField, Identity, Kubeconfig,
)
from app.infrastructure.auth.plugins.credentials import _TRUTHY, _validate_server
from app.infrastructure.config.settings import get_settings
from app.infrastructure.logging import get_logger
from app.infrastructure.net.target_guard import (
    TargetPolicy,
    UnsafeTargetError,
    check_target,
)

from .api import (
    JumpServerClient,
    account_alias,
    account_can_connect,
    acl_ready,
    acl_steps,
    new_reason,
)
from .bridge import BridgeSession, ShellChannel, synth_kubeconfig

log = get_logger("auth.jumpserver")

DEFAULT_KOKO_PORT = 2222
#: 登录复核 / 连接复核最多等多久。前端对整个登录请求的预算是 90 秒
#: （`frontend/src/api/endpoints.ts` 的 `{ timeout: 90_000 }`），这里留出余量。
ACL_WAIT_SECONDS = 45.0
ACL_POLL_SECONDS = 2.0


@dataclass
class _Session:
    client: JumpServerClient
    username: str
    url: str = ""
    koko_host: str = ""
    koko_port: int = DEFAULT_KOKO_PORT
    known_hosts: str = ""
    insecure_host_key: bool = False
    reason: str = ""
    otp: str = ""
    k8s_token: str = ""
    assets: dict[str, dict[str, Any]] = field(default_factory=dict)
    bridge: BridgeSession | None = None


#: 会话目录 → 会话状态。插件实例每次调用新建（见 plugins/__init__.py），
#: 所以状态活在这里；生命周期跟着会话（`session.on_evict`）。
_SESSIONS: dict[str, _Session] = {}
_HOOK_REGISTERED = False


def _evict(session_dir: Path) -> None:
    """会话被丢弃时关桥、关 SSH 连接（同步上下文）。"""
    s = _SESSIONS.pop(str(session_dir), None)
    if s is None:
        return
    if s.bridge is not None:
        try:
            s.bridge.close()
        except Exception:  # noqa: BLE001 — 清理不许把删除炸掉
            pass
        s.bridge = None
    # 明文密码只活到登录那一步：客户端为 MFA / 登录确认重试保留过它，
    # 会话结束时连同 HTTP 连接一起释放，不能常驻进程内存。
    try:
        s.client._password = ""
    except Exception:  # noqa: BLE001
        pass
    try:
        import asyncio as _asyncio
        try:
            loop = _asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            loop.create_task(s.client.aclose())
        else:
            _asyncio.run(s.client.aclose())
    except Exception:  # noqa: BLE001 — 清理不许把删除炸掉
        pass


def _register_hook() -> None:
    global _HOOK_REGISTERED
    if _HOOK_REGISTERED:
        return
    _session_store.on_evict(_evict)
    _HOOK_REGISTERED = True


def _checked(value: str) -> bool:
    return value.strip().lower() in _TRUTHY


def _require_session(session_dir: Path) -> _Session:
    s = _SESSIONS.get(str(session_dir))
    if s is None:
        raise AuthError("unavailable", "JumpServer 会话已失效，请重新登录")
    return s


def _clean_text(value: Any) -> str:
    text = "" if value is None else str(value)
    return "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in text)


def _cluster_name(raw: str, taken: set[str]) -> str:
    """集群选择器能收下的名字。

    `ClusterSelectIn` 拒空白、控制字符与前导 `-`（它们会被写进日志并当作
    argv 传给子进程）。JumpServer 的资产名常常带空格或中文 —— 这里把空白
    折成 `-`，重名加序号，剩下的原样保留。
    """
    cleaned = re.sub(r"\s+", "-", _clean_text(raw).strip()).strip("-")[:120]
    if not cleaned:
        cleaned = "jumpserver-k8s"
    name, n = cleaned, 2
    while name in taken:
        name = f"{cleaned}-{n}"
        n += 1
    return name


def _name_assets(assets: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for asset in assets:
        if not isinstance(asset, dict) or not asset.get("id"):
            continue
        name = _cluster_name(str(asset.get("name") or ""), set(out))
        out[name] = asset
    return out


def _pick_account(detail: dict[str, Any]) -> dict[str, Any]:
    """在这个资产上挑一个能连的账号。

    优先有密钥的真实账号（JumpServer 里存着 ServiceAccount token）；退而
    求其次是 `@USER`（同名账号）与 `@INPUT`（读者自己填 token）；`@ANON`
    对 cloud 类资产永远无效（`Anonymous account is not supported`）。
    """
    accounts = [a for a in (detail.get("permed_accounts") or []) if isinstance(a, dict)]
    usable = [
        a for a in accounts
        if account_can_connect(a) and account_alias(a) and account_alias(a) != "@ANON"
    ]
    real = [
        a for a in usable
        if not account_alias(a).startswith("@") and a.get("has_secret")
    ]
    if real:
        return real[0]
    for alias in ("@USER", "@INPUT"):
        for account in usable:
            if account_alias(account) == alias:
                return account
    raise AuthError(
        "invalid_credentials",
        "这个 Kubernetes 资产上没有可连接（connect 权限、且有凭据）的账号："
        "请在 JumpServer 上为该资产授权账号并配置 ServiceAccount token",
    )


def _advance_payload(step: str, session: _Session, token: dict[str, Any]) -> dict[str, Any] | None:
    """走这一步要提交的请求体；走不了就返回 None（调用方给出诚实的报错）。"""
    if step == "reason":
        return {"step": "reason", "reason": session.reason or new_reason()}
    if step == "mfa":
        code = session.otp.strip()
        if not code:
            return None
        acl = token.get("acl") or {}
        methods = [m.get("value") for m in (acl.get("mfa_methods") or []) if isinstance(m, dict)]
        mfa_type = "otp" if "otp" in methods else (methods[0] if methods else "otp")
        return {"step": "mfa", "mfa_type": mfa_type, "mfa_code": code}
    return None


async def _settle_acl(client: JumpServerClient, token: dict[str, Any], session: _Session) -> dict[str, Any]:
    """把连接令牌的 ACL 走完；走不完就如实说为什么。"""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + ACL_WAIT_SECONDS
    token_id = str(token["id"])
    for _ in range(60):
        if acl_ready(token):
            return token
        acl = token.get("acl") or {}
        if acl.get("cancelled"):
            raise AuthError("invalid_credentials", "JumpServer 连接令牌已在 ACL 上被取消")
        requirements = acl.get("requirements") or {}
        ordered = [s for s in acl_steps(token) if requirements.get(s) == "pending"]
        pending = ordered or [s for s, st in requirements.items() if st == "pending"]
        if not pending:
            step = next(iter(acl_steps(token)), "")
            raise AuthError(
                "unavailable",
                f"JumpServer 的连接 ACL 没有通过（停在 {step or '未知步骤'}）：{acl.get('error') or '没有更多信息'}",
            )
        step = pending[0]
        if step == "review":
            # 审批在 JumpServer 网页上做；这里只能等。
            if loop.time() >= deadline:
                raise AuthError(
                    "unavailable",
                    "JumpServer 的连接复核还没有通过：请在 JumpServer 网页上批准后再选一次集群",
                )
            await asyncio.sleep(ACL_POLL_SECONDS)
            token = await client.connection_token(token_id)
            continue
        payload = _advance_payload(step, session, token)
        if payload is None:
            if step == "mfa":
                raise AuthError(
                    "mfa_required",
                    "JumpServer 的连接 ACL 要求二次验证：请填写一次性码后重新登录",
                )
            raise AuthError(
                "unavailable",
                f"JumpServer 的连接 ACL 要求「{step}」步骤，本插件不支持"
                "（人脸 / 在线人脸 / 自动创建账号请在 JumpServer 上调整该资产的登录 ACL）",
            )
        token = await client.advance_acl(token_id, payload)
    raise AuthError("unavailable", "JumpServer 的连接 ACL 没有在限定时间内走完")


def _koko_target(url: str, fields: Mapping[str, str]) -> tuple[str, int]:
    host = (fields.get("koko_host") or "").strip() or (urlparse(url).hostname or "")
    if not host:
        raise AuthError("invalid_credentials", "填不出 KoKo 的 SSH 主机：请填写 JumpServer 地址或 KoKo SSH 主机")
    raw_port = (fields.get("koko_port") or "").strip()
    if not raw_port:
        port = DEFAULT_KOKO_PORT
    else:
        try:
            port = int(raw_port)
        except ValueError:
            port = 0
        if not 1 <= port <= 65535:
            raise AuthError("invalid_credentials", f"KoKo SSH 端口不是一个有效端口：{raw_port}")
    # KoKo 主机是读者填的地址，服务端会去连它 —— 与 API Server 地址同一条
    # 地址闸（挡住云 metadata / link-local；私网由 credentials 的开关决定）。
    # 地址闸只认 http(s) 形状，所以把主机名与端口拼成 https URL 交给它判定
    # （判的是主机，不是真的发请求）。
    try:
        check_target(
            f"https://{host}:{port}",
            policy=TargetPolicy(
                allow_private=get_settings().credentials_allow_private_network,
                label="KoKo SSH 地址",
            ),
        )
    except (UnsafeTargetError, ValueError) as e:
        raise AuthError("invalid_credentials", str(e)) from None
    return host, port


class JumpServerAuthPlugin:
    id = "jumpserver"
    label = "JumpServer（连接令牌）"

    def form_fields(self) -> list[FormField]:
        return [
            FormField(
                name="password", label="密码", type="password",
                hint="你的 JumpServer 账号密码",
            ),
            FormField(
                name="otp", label="MFA 一次性码（6 位 TOTP）", type="otp", required=False,
                hint="账号开了 MFA 才需要；从认证器 App 里取当前的 6 位码",
                advanced=True,
            ),
            FormField(
                name="jumpserver_url", label="JumpServer 地址",
                hint="浏览器里访问的那个地址，如 https://jms.example.com",
            ),
            FormField(
                name="jumpserver_org", label="组织 ID / 名称", required=False,
                hint="多组织部署才填（X-JMS-ORG）；留空按默认组织", advanced=True,
            ),
            FormField(
                name="koko_host", label="KoKo SSH 主机", required=False,
                hint="连接令牌的 SSH 入口；留空则用 JumpServer 地址的主机名", advanced=True,
            ),
            FormField(
                name="koko_port", label="KoKo SSH 端口", required=False,
                hint="默认 2222（跳板机容器的 SSH 端口）", advanced=True,
            ),
            FormField(
                name="known_hosts", label="KoKo 指纹（known_hosts 行）", type="textarea", required=False,
                hint="ssh-keyscan -p <端口> <主机> 的输出；不填必须勾下面那项显式跳过", advanced=True,
            ),
            FormField(
                name="insecure_host_key", label="跳过主机密钥校验（不安全）", type="checkbox", required=False,
                hint="仅当拿不到 known_hosts 行时勾选", advanced=True,
            ),
            FormField(
                name="reason", label="连接理由", required=False,
                hint="写进 JumpServer 审计（连接令牌的 reason 步骤）；留空写「Culprit 只读查看」", advanced=True,
            ),
            FormField(
                name="k8s_token", label="Kubernetes Token", type="password", required=False,
                hint="只有 JumpServer 授权的是「手动输入」账号（@INPUT）时才填：ServiceAccount token", advanced=True,
            ),
        ]

    async def login(self, username: str, fields: Mapping[str, str], session_dir: Path) -> Identity:
        name = (username or "").strip()
        password = fields.get("password") or ""
        if not name or not password:
            raise AuthError("invalid_credentials", "请填写 JumpServer 账号与密码")
        url = _validate_server(fields.get("jumpserver_url") or "")
        client = JumpServerClient(url, org=(fields.get("jumpserver_org") or ""))
        try:
            await client.login(name, password, fields.get("otp") or "")
        except AuthError:
            await client.aclose()
            raise
        except Exception as e:  # noqa: BLE001 — 网络层错误统一口径
            await client.aclose()
            raise AuthError("unavailable", f"连不上 JumpServer：{e}") from e

        _evict(session_dir)
        _register_hook()
        host, port = _koko_target(url, fields)
        _SESSIONS[str(session_dir)] = _Session(
            client=client,
            username=name,
            url=url,
            koko_host=host,
            koko_port=port,
            known_hosts=fields.get("known_hosts") or "",
            insecure_host_key=_checked(fields.get("insecure_host_key") or ""),
            reason=(fields.get("reason") or "").strip(),
            otp=(fields.get("otp") or "").strip(),
            k8s_token=fields.get("k8s_token") or "",
        )
        return Identity(username=name, extra={"jumpserver": url})

    async def list_clusters(self, identity: Identity, session_dir: Path) -> list[str]:
        session = _require_session(session_dir)
        session.assets = _name_assets(await session.client.list_k8s_assets())
        return list(session.assets)

    async def acquire(self, identity: Identity, cluster: str, session_dir: Path) -> Kubeconfig:
        session = _require_session(session_dir)
        asset = session.assets.get(cluster)
        if asset is None:
            session.assets = _name_assets(await session.client.list_k8s_assets())
            asset = session.assets.get(cluster)
        if asset is None:
            raise AuthError("invalid_credentials", f"JumpServer 上没有这个 Kubernetes 资产：{cluster}")

        asset_id = str(asset["id"])
        detail = await session.client.asset_detail(asset_id)
        account = _pick_account(detail)
        alias = account_alias(account)
        token = await session.client.create_connection_token(
            asset_id, alias,
            input_secret=session.k8s_token if alias == "@INPUT" else "",
            input_secret_type="token",
        )
        token = await _settle_acl(session.client, token, session)

        # 先开通道再换掉旧桥：新桥失败时旧桥还在，不会留下一个指向死端口的会话。
        channel = ShellChannel(
            host=session.koko_host,
            port=session.koko_port,
            username=f"JMS-{token['id']}",
            password=str(token["value"]),
            known_hosts=session.known_hosts,
            insecure_host_key=session.insecure_host_key,
        )
        channel.start()
        bridge = BridgeSession(channel, secrets.token_urlsafe(24))
        try:
            port = bridge.start()
        except Exception:
            bridge.close()
            raise
        yaml, context = synth_kubeconfig(f"http://127.0.0.1:{port}", bridge.token, cluster)

        old, session.bridge = session.bridge, bridge
        if old is not None:
            try:
                old.close()
            except Exception:  # noqa: BLE001
                pass
        return Kubeconfig(yaml=yaml, context=context)

    async def logout(self, identity: Identity, session_dir: Path) -> None:
        session = _SESSIONS.pop(str(session_dir), None)
        if session is None:
            return
        if session.bridge is not None:
            try:
                session.bridge.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            await session.client.aclose()
        except Exception:  # noqa: BLE001
            pass
