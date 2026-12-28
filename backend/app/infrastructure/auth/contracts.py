"""AuthPlugin 契约：认证 + 集群凭证产出。K8s 访问层只认 kubeconfig。

放在 `plugins` 包**外面**，因为 `exec_policy` / `exec_prereq` 需要这些类型，
而 `plugins/__init__.py` 在导入时会拉起 `credentials.py`，后者又导入
`exec_policy` —— 从 `plugins.base` 导入会触发整条链路，循环导入直接报错
（`import app.infrastructure.auth.exec_prereq` 曾失败）。`plugins/base.py`
保留同名重新导出，调用方的 import 路径不变。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Protocol


@dataclass(frozen=True)
class FormField:
    name: str
    label: str
    # "text" | "password" | "otp" | "textarea" | "checkbox"
    type: str = "text"
    required: bool = True
    #: One line under the label, for fields whose shape is not obvious from
    #: the label alone ("三选一" forms). Empty means the frontend shows none.
    hint: str = ""
    #: 主输入框之外的高级/备用字段：前端默认收起，放进「高级设置」或按 MFA
    #: 错误码按需展开，而不是一上来把全部可选项摊给读者。
    advanced: bool = False


@dataclass(frozen=True)
class Identity:
    username: str
    extra: dict[str, str] = field(default_factory=dict)


class AuthError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Kubeconfig:
    yaml: bytes
    context: str


@dataclass(frozen=True)
class Check:
    """One precondition check a login page shows before the form.

    `ok=False` means the reader cannot log in yet and `fix` says what to do.
    `detail` is a short honest state (no hostnames / paths); `fix` is the
    action sentence.

    `fixable=True` means the plugin's `prepare()` can repair this item on the
    server (fill in a missing setting, flip an allow switch, point at an
    existing binary). The login page turns that into one「一键完成前置准备」
    button. A failing check with `fixable=False` needs a human on the server.
    """

    key: str
    ok: bool
    label: str
    detail: str = ""
    fix: str = ""
    fixable: bool = False


class AuthPlugin(Protocol):
    id: str
    label: str
    #: 登录表单是否需要「用户名」这一项。集群凭据（kubeconfig / Token）本身
    #: 就是身份，不需要用户再声明一个名字；设为 False 的插件前端不画用户名框。
    uses_username: bool = True

    def form_fields(self) -> list[FormField]: ...

    async def login(self, username: str, fields: Mapping[str, str], session_dir: Path) -> Identity: ...

    async def list_clusters(self, identity: Identity, session_dir: Path) -> list[str]: ...

    async def acquire(self, identity: Identity, cluster: str, session_dir: Path) -> Kubeconfig: ...

    async def logout(self, identity: Identity, session_dir: Path) -> None: ...

    # 下面两个是可选的：插件实现了，登录页就多一块「前置检查」面板。
    #
    # async def preflight(self, params: Mapping[str, str] | None = None) -> list[Check]: ...
    # async def prepare(self, params: Mapping[str, str] | None = None) -> list[Check]: ...
