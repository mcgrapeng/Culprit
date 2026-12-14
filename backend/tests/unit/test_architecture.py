"""架构边界 —— 以前只写在 CONTRIBUTING.md 和 backend/README.md 里。

那两处都写着「这些规则靠约定和评审强制执行」。约定不是强制执行：README 的
「Architectural rule」和「Read-only rule」两段话从来没被任何东西检查过，而
`backend/app` 里只要有人写一行 `api.delete_namespaced_pod(...)`，CI 全绿。

这个文件把两段话变成断言：

* `domain/` 与 `application/` 不 import `kubernetes` / `litellm`
  —— 六边形架构的端口方向。
* `backend/app` 里没有任何调用变更集群的 Kubernetes API
  —— 只读是产品边界，不是「还没做的功能」。

两条都用 AST 扫，不靠 grep：grep 会把注释里的 `delete_namespaced_pod`
和真的调用混为一谈，而注释恰恰是这个仓库的主要文体。
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "app"
PURE_LAYERS = ("domain", "application")

# kubernetes-python 的写动词前缀。读动词（read_/list_/get_）不在表里。
MUTATING_PREFIXES = ("create", "delete", "patch", "replace", "apply")

# 但前缀本身不够：`str.replace()`、`asyncio.create_task()`、`dict.delete()`
# 都撞得上，而它们在这个仓库里有几十处。真正的 kubernetes-python 方法名都带
# 资源名词 —— `delete_namespaced_pod`、`create_namespaced_deployment`、
# `patch_node_status`。所以要求前缀后面跟着一个资源词。
K8S_RESOURCES = (
    "namespaced",
    "node",
    "pod",
    "deployment",
    "namespace",
    "event",
    "secret",
    "configmap",
    "service",
    "replicationcontroller",
    "daemonset",
    "statefulset",
    "job",
    "cronjob",
    "persistentvolume",
    "clusterrole",
    "rolebinding",
    "custom_object",
    "api",
)


def python_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)


def imported_roots(source: str) -> set[str]:
    """顶层模块名 —— `from kubernetes.client import X` 记 `kubernetes`。"""
    tree = ast.parse(source)
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def called_attributes(source: str) -> list[str]:
    """`x.foo_bar(...)` 的属性名 —— 只收真的被调用的，注释和字符串不算。"""
    tree = ast.parse(source)
    return [
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    ]


def k8s_mutating_calls(source: str) -> list[str]:
    """`api.delete_namespaced_pod(...)` 这类调用。

    两个条件一起成立才算：写动词前缀 **且** 名字里带一个 kubernetes 资源词。
    单看前缀会把 `str.replace()`、`asyncio.create_task()`、`dict.delete()`
    全判成对集群的写操作 —— 第一版就是这么写的，然后在这个仓库里扫出 16 处
    误报（`dashboard.py` 的 `.replace()`、`ttl_cache.py` 的 `create_task`、
    `favorite_repo.py` 的 `.delete()`）。一个永远红的守卫等于没有守卫。
    """
    return [
        name
        for name in called_attributes(source)
        if name.startswith(MUTATING_PREFIXES)
        and any(resource in name for resource in K8S_RESOURCES)
    ]


@pytest.mark.parametrize("layer", PURE_LAYERS)
def test_pure_layers_do_not_import_infrastructure_sdks(layer: str) -> None:
    """`domain/` 和 `application/` 不知道 Kubernetes 和 LLM 的存在。

    要加一个 auth provider、一个 LLM 或一个日志源，是实现 `infrastructure/`
    里的适配器并注册它 —— 别的都不该动。
    """
    offenders: list[str] = []
    for path in python_files(APP / layer):
        leaked = imported_roots(path.read_text(encoding="utf-8")) & {
            "kubernetes",
            "litellm",
        }
        if leaked:
            offenders.append(f"{path.relative_to(APP)} imports {sorted(leaked)}")
    assert offenders == [], "纯层里出现了基础设施 SDK：\n  " + "\n  ".join(offenders)


def test_no_code_path_calls_a_mutating_kubernetes_api() -> None:
    """只读：没有任何代码路径调用变更集群的 API。

    这是产品边界，不是缺口。收藏夹会写，但它写的是 Culprit 自己的库。
    """
    offenders: list[str] = []
    for path in python_files(APP):
        hits = k8s_mutating_calls(path.read_text(encoding="utf-8"))
        if hits:
            offenders.append(f"{path.relative_to(APP)}: {sorted(set(hits))}")
    assert offenders == [], "出现了对集群的写调用：\n  " + "\n  ".join(offenders)


def test_the_scanner_is_not_blind() -> None:
    """扫描器本身要能红 —— 否则上面两条通过只是因为它瞎了。

    这三个样本覆盖了会让守卫失效的三种方式：把写调用写成注释、把读调用
    误判成写、以及一个压根没解析出任何调用。
    """
    # 真写调用：抓得到。
    assert k8s_mutating_calls("api.delete_namespaced_pod(name='x')") == [
        "delete_namespaced_pod"
    ]
    assert k8s_mutating_calls("api.patch_node_status(name='x')") == ["patch_node_status"]
    # 注释里的写调用：不算（grep 会在这里误报）。
    assert k8s_mutating_calls("# api.delete_namespaced_pod(name='x')") == []
    # 读调用：不算。
    assert k8s_mutating_calls("api.read_namespaced_pod(name='x')") == []
    # 撞上写动词前缀、但不是集群写操作的：不算 —— 这四样在这个仓库里是真的有。
    assert k8s_mutating_calls("asyncio.create_task(coro)") == []
    assert k8s_mutating_calls("text.replace('a', 'b')") == []
    assert k8s_mutating_calls("session.delete()") == []
    assert k8s_mutating_calls("use_case.delete_provider(id)") == []
    # import 扫描认得两种写法，且不把相对 import 当成顶层模块。
    assert imported_roots("import kubernetes.client") == {"kubernetes"}
    assert imported_roots("from litellm import acompletion") == {"litellm"}
    assert imported_roots("from .ports import K8sPort") == set()


def test_the_guard_would_catch_a_real_violation(tmp_path: Path) -> None:
    """把一条违规真的放进 `domain/`，确认守卫会红。

    不靠「我读了一遍扫描器觉得它对」—— 而是让扫描器面对一个已知的坏样本。
    """
    bad = tmp_path / "domain" / "leak.py"
    bad.parent.mkdir(parents=True)
    bad.write_text("from kubernetes.client import CoreV1Api\n", encoding="utf-8")
    assert imported_roots(bad.read_text(encoding="utf-8")) & {"kubernetes", "litellm"}
