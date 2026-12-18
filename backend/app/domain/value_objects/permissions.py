"""Permission catalog — the capability vocabulary the whole app agrees on.

Codes are stable strings (`resource.action`) stored verbatim in role rows,
so renaming one is a data migration, not a refactor. The catalog below is the
single place that says which codes exist; anything outside it is rejected at
the use-case boundary (a typo in a role definition must not become a
permission that silently grants nothing).

The catalog is deliberately about *Culprit's own* capabilities, not the
K8s RBAC of the cluster behind it: those two are unrelated. A cluster role
decides what a user can see in Kubernetes; a Culprit permission decides
which parts of the console they may use at all.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Permission:
    """One capability the console can gate."""

    code: str
    name: str
    description: str = ""


PERMISSIONS: tuple[Permission, ...] = (
    Permission("clusters.read", "查看集群", "浏览可用集群与上下文"),
    Permission("namespaces.read", "查看命名空间", "列出命名空间"),
    Permission("pods.read", "查看 Pod", "查看 Pod 列表与详情"),
    Permission("pods.logs", "查看日志", "读取与流式读取 Pod 日志"),
    Permission("nodes.read", "查看节点", "列出集群节点"),
    # Service：与 nodes.read 同一档的只读能力。单独一个权限码而不是归进
    # pods.read —— 它们背后是不同的 K8s 资源（Service / Endpoints），而
    # 角色可以只给看 Pod 不给看 Service。
    Permission("services.read", "查看服务", "列出 Service 与它的就绪地址"),
    # 工作负载（Deployment / StatefulSet / DaemonSet / ReplicaSet）：与
    # services.read 同一档的只读能力。单独一个权限码 —— 它们背后是
    # AppsV1 的四个资源，而不是 Pod；角色可以只看 Pod 不给看 Deployment。
    Permission("workloads.read", "查看工作负载", "列出 Deployment / StatefulSet / DaemonSet / ReplicaSet"),
    # Ingress / PVC / HPA：与其它只读资源同一档。三个独立权限码 ——
    # 它们背后是三个不同的 API 组与三个不同的问题（域名打不开 / 卷绑不上 /
    # 扩不上去），而角色可以只给看其中一个。
    Permission("ingresses.read", "查看 Ingress", "列出 Ingress 与它的入口地址"),
    Permission("pvcs.read", "查看 PVC", "列出 PersistentVolumeClaim 与绑定状态"),
    Permission("hpas.read", "查看 HPA", "列出 HorizontalPodAutoscaler 与当前副本"),
    # 检查器：确定性规则集的发现清单。单独一个权限码 —— 它背后不是某个
    # K8s 资源，而是一组跨资源的规则（容器写法、selector、废弃 API、
    # NetworkPolicy 缺失）。角色可以给看 Pod 但不让跑这些规则。
    Permission("checks.read", "查看检查器发现", "跑确定性检查器并查看发现清单"),
    Permission("events.read", "查看事件", "列出 Kubernetes 事件"),
    # 时间线：把事件、发布（ReplicaSet revision）与容器启动时间对齐到
    # 一条轴。单独一个权限码 —— 它不是某个 K8s 资源，而是几个来源的
    # 合并视图（同 checks.read 那一档的理由）。
    Permission("timeline.read", "查看变更时间线", "把事件、发布与容器启动对齐到一条时间轴"),
    # 证据包：导出一次排查的现场（判定、资源、事件、日志、发现）。单独一个
    # 权限码 —— 它跨好几个资源，是合并导出（同时 checks.read / timeline.read
    # 那一档的理由）。
    #
    # **故意不进 viewer 角色**：包里带日志行，而 viewer 没有 pods.logs
    # （日志是集群读取里敏感的那一半）。给 viewer evidence.export 就是给
    # 了一条绕过 pods.logs 的侧门 —— 导出一份报告就能看到日志。
    Permission("evidence.export", "导出证据包", "把一次排查的判定、资源、事件与日志导成离线报告"),
    Permission("favorites.read", "查看收藏", "读取收藏列表"),
    Permission("favorites.write", "管理收藏", "新增与删除收藏"),
    Permission("ai.use", "使用 AI 解读", "调用 AI 分析日志"),
    Permission("ai.manage", "管理 AI 模型", "增删改 AI provider"),
    Permission("roles.manage", "管理角色", "创建、修改与删除角色"),
    Permission("users.manage", "管理用户", "为用户分配角色"),
)

PERMISSION_CODES: frozenset[str] = frozenset(p.code for p in PERMISSIONS)

ADMIN_ONLY: frozenset[str] = frozenset({"roles.manage", "users.manage"})

# Built-in role names. `admin` is the escape hatch (everything), `user` is
# the default for anyone without an explicit assignment, `viewer` is the
# read-only profile an operator hands to colleagues.
ROLE_ADMIN = "admin"
ROLE_USER = "user"
ROLE_VIEWER = "viewer"

BUILTIN_ROLES: dict[str, tuple[str, ...]] = {
    ROLE_ADMIN: tuple(sorted(PERMISSION_CODES)),
    ROLE_USER: tuple(sorted(c for c in PERMISSION_CODES if c not in ADMIN_ONLY)),
    ROLE_VIEWER: (
        "clusters.read",
        "namespaces.read",
        "pods.read",
        "nodes.read",
        "services.read",
        "workloads.read",
        "ingresses.read",
        "pvcs.read",
        "hpas.read",
        "checks.read",
        "events.read",
        "timeline.read",
        "favorites.read",
    ),
}

#: What a caller may still do while the permission lookup itself is failing.
#:
#: Reading the cluster is already limited by the session's own kubeconfig, so
#: refusing it would only turn a database hiccup into an outage. Everything
#: else — changing where an API key goes, sending log content to a model,
#: managing roles — is a decision nobody can take while the database is down.
#:
#: It is EXACTLY the viewer role, no more: a failure mode that hands out
#: more than the product's own read-only profile is an escalation waiting
#: for a bad afternoon. The viewer's list leaves out `pods.logs` on
#: purpose — log content is the sensitive half of a cluster read.
FALLBACK_READ_ONLY: frozenset[str] = frozenset(BUILTIN_ROLES[ROLE_VIEWER])

# A user with no row in the database (the common case: the auth plugin
# vouches for them, nobody ever assigned them a role) gets the `user` role —
# i.e. today's behaviour. Anything else would silently lock people out of
# their own console the day the feature ships.
DEFAULT_ROLE = ROLE_USER


def is_known_permission(code: str) -> bool:
    return code in PERMISSION_CODES


def builtin_permissions(role_name: str) -> tuple[str, ...]:
    return BUILTIN_ROLES.get(role_name, ())


__all__ = [
    "ADMIN_ONLY",
    "BUILTIN_ROLES",
    "DEFAULT_ROLE",
    "FALLBACK_READ_ONLY",
    "PERMISSIONS",
    "PERMISSION_CODES",
    "ROLE_ADMIN",
    "ROLE_USER",
    "ROLE_VIEWER",
    "Permission",
    "builtin_permissions",
    "is_known_permission",
]
