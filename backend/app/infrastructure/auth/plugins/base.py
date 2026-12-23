"""AuthPlugin 契约：认证 + 集群凭证产出。K8s 访问层只认 kubeconfig。"""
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
    """

    key: str
    ok: bool
    label: str
    detail: str = ""
    fix: str = ""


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
