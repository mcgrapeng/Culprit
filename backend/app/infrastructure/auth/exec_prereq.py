"""kubeconfig 里 exec 插件的登录前预检。

**这个模块曾经自己逐行扫 kubeconfig 找 `command:`，那份实现被换掉了。**
原因有两个，一个是产品层面的，一个是安全层面的。

产品层面：逐行扫认不出 YAML 的折叠标量（`command: >-` 换行写路径），
也认不出锚点/别名（`command: *a`）。这两种写法在 kubeconfig 里都合法，
而 Kubernetes SDK 用的是真正的 YAML 解析 —— 于是预检看到的东西和 SDK
实际会执行的东西不是同一个。

安全层面更要紧：**旧扫描器把 `auth-provider.config.cmd-path` 整块漏掉了。**
那是 kubectl 早就废弃、但 SDK 至今仍会执行的另一条命令执行路径（见
`kubernetes.config.kube_config._refresh_credentials_with_cmd_path`）。
一个安全检查漏掉了一条和它要堵的洞形状完全一样的路，那它就不是检查。

所以解析和判定都搬到了 `app.infrastructure.auth.exec_policy`：
**用 YAML 解析一次，SDK 看到的和我们看到的的是同一份命令。**
本模块保留是为了不改动调用方的 import 路径。
"""
from __future__ import annotations

from app.infrastructure.auth.exec_policy import check_exec_prereqs

__all__ = ["check_exec_prereqs"]
