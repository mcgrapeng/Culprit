"""AuthPlugin 契约（`plugins` 包的公开入口）。

定义已移到 `app.infrastructure.auth.contracts`：让 `exec_policy` 能从
外部模块导入 `AuthError` / `Check`，而不触发本包 `__init__` 对
`credentials` → `exec_policy` 的反向依赖（循环导入）。这里保留同名
重新导出，调用方的 import 路径不变。
"""
from __future__ import annotations

from app.infrastructure.auth.contracts import (
    AuthError,
    AuthPlugin,
    Check,
    FormField,
    Identity,
    Kubeconfig,
)

__all__ = [
    "AuthError",
    "AuthPlugin",
    "Check",
    "FormField",
    "Identity",
    "Kubeconfig",
]
