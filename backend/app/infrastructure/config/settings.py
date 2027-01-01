"""Application settings (pydantic-settings)."""
import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.infrastructure.config.env import ENV_FILE_ENV_VAR, sanitize_host_identity

# BEFORE any Settings can exist: pydantic-settings reads the process
# environment when a Settings is constructed, and get_settings() is
# lru_cached — so a stale exported TELEPORT_KUBE_CLUSTER would be baked into
# the first Settings, and popping it afterwards cannot undo that.
#: The host identity variables that were present when this module loaded.
REMOVED_HOST_IDENTITY: list[str] = sanitize_host_identity()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Same source as env_file.py: the container points this at the data
        # volume so preflight settings survive a read-only root filesystem.
        env_file=os.environ.get(ENV_FILE_ENV_VAR) or ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "culprit"
    log_level: str = "INFO"

    # K8s / kubeconfig
    kubeconfig_path: str = ""
    k8s_request_timeout: int = 15

    # Teleport tsh (optional). The username is now a per-session login field
    # (not a server-wide setting), so only the proxy / auth / cluster knobs
    # remain. Leave empty to use a host-bound kubeconfig (in-cluster config,
    # or env KUBECONFIG).
    teleport_proxy: str = ""           # e.g. "proxy.example.com:443"
    teleport_auth: str = "local"       # local | password | oidc | ...
    teleport_cluster: str = ""         # e.g. "cluster-name"
    teleport_insecure: bool = False
    tsh_binary: str = "tsh"

    # API access. When set, every /api/v1 route (except /auth/status and
    # /auth/login) requires either this bearer token or a session cookie
    # issued by /auth/login.
    #
    # **「没配认证」不再等于「开放」**：要开放必须显式 `ALLOW_OPEN_MODE=1`。
    # 从前它是个隐式的兜底 —— 忘了配 `AUTH_PROVIDER` 就等于把 API 交给
    # 任何匿名调用方，而那是最容易犯的错。现在缺配置时 API 拒绝所有请求
    # （fail closed），启动日志说清该设什么。
    api_token: str = ""
    #: 显式允许无鉴权运行（本地开发 / 可信内网）。设为 true 且没有配置任何
    #: 认证方式时，API 回退到共享 dev 会话（`is_open_mode()`）。默认 false。
    allow_open_mode: bool = False
    session_ttl_seconds: int = 43200  # 12h

    # Reverse proxies that are allowed to set X-Forwarded-For. Empty (the
    # default) means the header is ignored and every request is attributed to
    # the proxy's own IP — which makes the login rate limiter one shared bucket
    # for the whole user base. Set it to the LB/ingress subnet (e.g. "10.0.0.0/8")
    # in any deployment that sits behind a proxy. Never "*": that lets anyone
    # spoof their source IP and bypass the limiter.
    trusted_proxy_ips: str = ""

    # 活跃认证插件 id（见 infrastructure/auth/plugins/REGISTRY）。空 = 开发开放模式。
    auth_provider: str = ""
    #: 登录页提供哪几种登录方式（逗号分隔，按顺序）。留空时退回单个 AUTH_PROVIDER。
    auth_providers: str = ""
    #: 一个**单文件**认证插件的路径（`.py`，实现 `AuthPlugin`）。
    #:
    #: 不用打包、不用 pip、不用改主仓库 —— README 承诺的「写一个文件就能接一种
    #: 登录方式」就是这一行。空 = 不加载。
    #:
    #: 加载失败（路径不存在 / 语法错 / import 抛异常）只记 warning，**不拖垮登录
    #: 页** —— 一个配错的文件不该让其它登录方式一起消失。
    auth_plugin_file: str = ""

    # `credentials` 插件：用户自己填 API Server 地址。默认只收 https ——
    # 明文 http 会把 Bearer Token / 账号密码裸奔在链路上，只在隔离的实验环境
    # 才显式打开。
    credentials_allow_http: bool = False

    # `credentials` 插件：**私网地址段**（RFC1918 / loopback / CGNAT）允许连吗。
    #
    # 默认 true。这个插件的**正常用法就是连内网集群** —— 文档里那个例子是
    # `https://10.0.0.5:6443`，SSH 隧道插件的隧道另一端也在内网。把私网段
    # 默认关掉等于把产品的主要用法关掉。
    #
    # 那么登录页未认证这件事靠什么兜？靠**云 metadata 与 link-local 无条件挡**
    # （见 `app/infrastructure/net/target_guard.py`）：那些地址上没有集群，
    # 它们的全部意义就是拿实例凭证。真正要防的是「拿凭证」，不是「连内网」。
    #
    # 想收紧的部署可以设成 false：那时只有公网地址能作为 API Server。
    #
    # 注意 AI provider 的 api_base 不受这个开关管 —— 它的目标本来就是内网
    # 模型服务（见 `ai_allow_insecure_api_base` 那一段）。
    credentials_allow_private_network: bool = True

    # `credentials` 插件：kubeconfig 里 exec 凭证插件的**绝对路径**允许落在
    # 哪些目录里（逗号分隔）。
    #
    # kubeconfig 里的 exec 块是服务端要执行的程序 —— 而 kubeconfig 通常来自
    # 浏览器表单，所以「谁决定服务端跑什么」必须收在运维手里。插件**名**由
    # 内置白名单管（aws / gke-gcloud-auth-plugin / kubelogin / tsh …），这里
    # 管的是**位置**：绝对路径只有在这些目录里才放行，否则 `/tmp/...`、`/bin/sh`
    # 这类路径就绕开了 PATH 的约束。
    #
    # 留空 = 只接受插件名（服务端从 PATH 找）。装了插件但路径不在白名单目录
    # 的部署，把目录加进来即可。
    credentials_exec_bin_dirs: str = ""

    # AI provider 的 api_base 默认必须是 https（loopback 除外）。打开这个开关
    # 等于接受「API key 和日志原文明文过网」—— 只在模型前面确实没有 TLS 监听
    # 的实验环境用。
    ai_allow_insecure_api_base: bool = False
    # 模型服务**没有鉴权**（内网 vLLM / LiteLLM proxy / one-api 关掉鉴权）时
    # 打开它，AI provider 才能不填 API Key 保存。
    #
    # 这是**部署**的属性，不是 provider 的属性 —— 所以它是运维开关而不是表单
    # 字段：读者填不填 key 是「这个模型要不要 key」，而「本机模型服务认不认
    # key」只有部署的人知道。
    #
    # 默认关：关着的时候，一个远端 provider 漏填 key 仍然会被拒（那把 key 会
    # 花钱）；打开后，漏填 key 会一路保存成功，然后每次调用都 401。
    #
    # 不影响 `ollama` / `bedrock` / `vertex_ai` / `sagemaker` —— 它们本来就没有
    # 「API Key」这种东西（见 `entities/ai.py` 的 `_KEYLESS_PROVIDERS`）。
    ai_allow_keyless_provider: bool = False
    # 单次模型调用的读超时（秒）。默认 45s 要在浏览器 90s 放弃之前先返回。
    # 推理型模型首字延迟长，可调大；它同时是第一帧之前的总时长上限。
    ai_llm_timeout_seconds: int = 45

    # Database
    #
    # **数据目录锚在包根（`backend/app/data/`），不是仓库根（`backend/data/`）。**
    #
    # 2026-12-11 的「one process, one port」改造（a1c3c4b9）把它从「跟着工作
    # 目录走」改成「跟着包走」：从仓库根跑后端时不再凭空长出第二棵 data/ 树。
    # `settings.py` 在 `backend/app/infrastructure/config/`，所以
    # `parents[2]` 是 `backend/app`。
    #
    # **别「修正」成 `parents[3]`。** 那样会指回 `backend/data/` —— 那是改造
    # 之前的残留目录，里面是一份**不再被读**的旧库（一条 vLLM 模型配置已于
    # 2026-12-14 迁进活跃库）。两个库并存时，读到哪一份取决于这一行
    # —— 而「读不到自己刚配的模型」是那种极难自查的问题。
    #
    # 数据库与主密钥（`.secret_key`）都在这个目录里，且**不进版本库**
    # （见 backend/tests/unit/test_runtime_data_not_tracked.py）。
    database_url: str = f"sqlite+aiosqlite:///{Path(__file__).resolve().parents[2] / 'data' / 'app.db'}"
    # 逗号分隔的允许来源。留空 = 只答同源请求：前端走 vite 代理
    # （相对路径 /api/v1），浏览器只看到一个源，本来就不需要 CORS。
    # 前端部署在别的源上时才需要显式设置。
    cors_origins: str = ""
    # 可选的来源正则，默认空。以前这里默认放行任意端口的
    # localhost/127.0.0.1 —— 端口不影响 SameSite 的"站点"判定，
    # 所以 localhost:9999 上的页面能带着会话 cookie 读走整个控制台。
    # 需要时再显式打开。
    cors_origin_regex: str = ""

    # ── 历史日志后端（可选） ──────────────────────────────────────────
    #
    # **默认空 = 没有历史日志后端**，行为与从来没有这个功能时逐字相同：
    # 只读当前实例的日志 + `--previous`。
    #
    # 打开它需要两个东西：一个 URL 和一个「确实有东西在里面」的约定。
    # 只配 URL 不配字段名的话，查询会返回零条 —— 而零条看起来像
    # 「这个 Pod 从来没出过错」，那是关于集群的一句假事实。所以下面
    # 那三个字段名是有默认值的（VictoriaLogs 的官方约定），配 URL 就够。
    #
    # 这个开关**不改变只读立场**：历史日志后端是读的，而且它连集群都不
    # 需要碰 —— 它自己有数据。
    history_log_backend: str = ""        # "victorialogs" | ""（关）
    history_log_url: str = ""            # e.g. "http://victoria-logs:9428"
    # Kubernetes 日志的字段名（VictoriaLogs 的官方约定）。改了要三处一起
    # 改 —— 采集端写进来的名字和这里查的名字必须一致。
    history_log_namespace_field: str = "kubernetes.namespace"
    history_log_pod_field: str = "kubernetes.pod.name"
    history_log_container_field: str = "kubernetes.container.name"
    # trace id 所在的独立字段（OTel 集群常把 trace id 放独立字段，正文里
    # 没有）。留空 = 不猜，`trace:` 回落正文子串并由 `trace_match` 如实
    # 报出；填了就走精确字段匹配。
    history_log_trace_field: str = ""

    # Cache TTLs (seconds). 0 disables.
    cache_ttl_pods: int = 5
    # 日志跟随：距上次产出多久以内算「还在写」，保持 2 秒轮询。
    # 慢日志的 Pod 会被这个值判成安静，尾巴于是旧了；调大它即可。
    log_stream_active_window: float = 30.0
    cache_ttl_nodes: int = 30
    cache_ttl_events: int = 10
    cache_ttl_namespaces: int = 60

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def trusted_proxy_list(self) -> list[str]:
        """For `ProxyHeadersMiddleware.forwarded_allow_ips`.

        `*` is dropped rather than forwarded: uvicorn treats it as "trust
        every peer", which lets any caller spoof `X-Forwarded-For` and makes
        the loopback check in the auth preflight gate meaningless.
        """
        out = []
        for entry in self.trusted_proxy_ips.split(","):
            item = entry.strip()
            if not item or item == "*":
                continue
            out.append(item)
        return out

    @property
    def credentials_exec_bin_dir_list(self) -> list[str]:
        """Directories an absolute exec-plugin path may live in."""
        return [d.strip() for d in self.credentials_exec_bin_dirs.split(",") if d.strip()]

    @property
    def history_log_configured(self) -> bool:
        """历史日志后端是否被开启。

        两个都要有：只给一个名字（没 URL）或者只给 URL（没名字）都不是
        「开启」—— 前者没有地方查，后者不知道该用哪个适配器。
        """
        return bool(self.history_log_backend and self.history_log_url)

    @property
    def teleport_configured(self) -> bool:
        # Per-session username replaced the global `teleport_user`; "configured"
        # now means the proxy endpoint is set.
        return bool(self.teleport_proxy)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def is_open_mode() -> bool:
    """True only when the operator **explicitly** allowed unauthenticated use.

    Open mode needs BOTH: no auth provider configured AND
    ``ALLOW_OPEN_MODE=true``. "I forgot to configure authentication" no longer
    means "the API is open to anyone" — an unconfigured deployment now fails
    closed (every request is refused) and the startup log says what to set.

    In open mode the API falls back to the dev session (no real auth proof).
    When a provider or `api_token` is set the caller must present a valid
    session cookie (or, if `api_token` is set, a matching Bearer header —
    handled in `require_auth`).
    """
    s = get_settings()
    if not s.allow_open_mode:
        return False
    return not (
        (s.auth_provider or "").strip()
        or (s.auth_providers or "").strip()
        or (s.api_token or "").strip()
    )


def auth_configured() -> bool:
    """Any auth method configured (provider plugin or static API token)."""
    s = get_settings()
    return bool(
        (s.auth_provider or "").strip()
        or (s.auth_providers or "").strip()
        or (s.api_token or "").strip()
    )
