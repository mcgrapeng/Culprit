"""MCP 工具清单 —— 只读，且每个工具带自己的权限码。

## 工具与 HTTP 路由是同一套能力

每个工具背后就是一个既有的 use case，权限码也与对应路由一字不差
（`list_pods` ↔ `pods.read`，`run_checks` ↔ `checks.read`）。所以「谁能
在界面上看什么」与「谁能让 agent 读到什么」是同一份定义，不会出现「界面
不给看、MCP 给读」这种旁门。

## 没有写工具，也不会有

这个仓库的只读立场是产品边界（`tests/unit/test_architecture.py` 里有一
条守卫扫 `backend/app` 里有没有写动词的 K8s 调用）。工具表里全是 `list_*`
/ `get_*` / `run_checks` / `read_*`，而测试会**按名字**再查一遍 —— 以后
有人往这里加一个 `delete_pod`，测试先红。

## 每一条都要说清「读不到 ≠ 没有」

工具的返回形状直接来自 DTO，其中的 `None` 保持 `None`。这里不做任何
「缺字段补默认值」的事 —— 那正是仓库里那条最硬的纪律。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from app.application.use_cases.access import AccessUseCases
from app.application.use_cases.checks import ChecksUseCases
from app.application.use_cases.dashboard import DashboardUseCases
from app.application.use_cases.events import EventUseCases
from app.application.use_cases.logs import LogUseCases
from app.application.use_cases.namespaces import NamespaceUseCases
from app.application.use_cases.nodes import NodeUseCases
from app.application.use_cases.pods import MAX_LIMIT, PodUseCases
from app.application.use_cases.services import ServiceUseCases
from app.application.use_cases.workloads import WorkloadUseCases
from app.domain.services.log_redact import prepare_evidence
from app.domain.value_objects.primitives import ResourceRef

#: 给工具用的参数模式片段 —— 它们在每个 list 工具里都一样。
_COMMON_PROPS: dict[str, Any] = {
    "context": {
        "type": "string",
        "description": "kubeconfig context name (the cluster to read). Omit for current.",
    },
    "namespace": {
        "type": "string",
        "description": "namespace name, or omit for all namespaces",
    },
}


@dataclass
class McpToolbox:
    """一次请求里能用的 use case 集合。

    它们由路由的 `Depends(...)` 造好（等价于 HTTP 路由拿到的那一份），
    这样会话 / kubeconfig / 权限都跟浏览器走同一条路。
    """

    pods: PodUseCases
    services: ServiceUseCases
    workloads: WorkloadUseCases
    access: AccessUseCases
    checks: ChecksUseCases
    events: EventUseCases
    nodes: NodeUseCases
    namespaces: NamespaceUseCases
    logs: LogUseCases
    dashboard: DashboardUseCases


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    permission: str
    input_schema: dict[str, Any]
    handler: Callable[[McpToolbox, dict[str, Any]], Awaitable[dict[str, Any]]]

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            # 只读：客户端据此决定要不要先征求用户同意。这个端点上全是只读，
            # 所以这个 hint 是一致的，不是逐工具编的。
            "annotations": {"readOnlyHint": True},
        }


def _schema(props: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    """一个 object 模式的 inputSchema。

    `additionalProperties: False` 是故意的：传错参数名就说错，而不是被
    静默丢掉然后回答一个「看起来对但用的是默认值」的结果。
    """
    return {
        "type": "object",
        "properties": props,
        "required": required or [],
        "additionalProperties": False,
    }


def _arg_str(args: dict[str, Any], key: str) -> str | None:
    v = args.get(key)
    if v is None:
        return None
    if not isinstance(v, str):
        raise ValueError(f"{key} must be a string")
    return v or None


def _arg_int(args: dict[str, Any], key: str, default: int | None = None) -> int | None:
    v = args.get(key)
    if v is None:
        return default
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError(f"{key} must be an integer")
    return v


# ── the tools ────────────────────────────────────────────────────────────


async def _list_pods(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    out = await tb.pods.list_pods(
        _arg_str(args, "context"), _arg_str(args, "namespace"),
        _arg_str(args, "status") or "all",
        _arg_str(args, "search"), _arg_str(args, "label_selector"),
        attention=bool(args.get("attention", False)),
        sort=_arg_str(args, "sort") or "name",
        dir=_arg_str(args, "dir") or "asc",
        limit=_arg_int(args, "limit"), offset=_arg_int(args, "offset", 0) or 0,
    )
    return out.model_dump()


async def _get_pod(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    namespace = _arg_str(args, "namespace")
    name = _arg_str(args, "name")
    if not namespace or not name:
        raise ValueError("namespace and name are required")
    out = await tb.pods.get_pod(
        ResourceRef(cluster=_arg_str(args, "context") or "",
                    namespace=namespace, kind="Pod", name=name)
    )
    return out.model_dump()


async def _list_workloads(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    out = await tb.workloads.list_workloads(
        _arg_str(args, "context"), _arg_str(args, "namespace"),
        kind=_arg_str(args, "kind") or "Deployment",
        status=_arg_str(args, "status"), search=_arg_str(args, "search"),
        sort=_arg_str(args, "sort") or "name", dir=_arg_str(args, "dir") or "asc",
    )
    return out.model_dump()


async def _list_services(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    out = await tb.services.list_services(
        _arg_str(args, "context"), _arg_str(args, "namespace"),
        status=_arg_str(args, "status"), search=_arg_str(args, "search"),
        sort=_arg_str(args, "sort") or "name", dir=_arg_str(args, "dir") or "asc",
    )
    return out.model_dump()


async def _list_ingresses(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    out = await tb.access.list_ingresses(
        _arg_str(args, "context"), _arg_str(args, "namespace"),
        status=_arg_str(args, "status"), search=_arg_str(args, "search"),
    )
    return out.model_dump()


async def _list_pvcs(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    out = await tb.access.list_pvcs(
        _arg_str(args, "context"), _arg_str(args, "namespace"),
        status=_arg_str(args, "status"), search=_arg_str(args, "search"),
    )
    return out.model_dump()


async def _list_hpas(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    out = await tb.access.list_hpas(
        _arg_str(args, "context"), _arg_str(args, "namespace"),
        status=_arg_str(args, "status"), search=_arg_str(args, "search"),
    )
    return out.model_dump()


async def _run_checks(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    out = await tb.checks.list_checks(
        _arg_str(args, "context"), _arg_str(args, "namespace"),
        status=_arg_str(args, "status") or "all",
        search=_arg_str(args, "search"),
        sort=_arg_str(args, "sort") or "severity",
        dir=_arg_str(args, "dir") or "asc",
    )
    return out.model_dump()


async def _list_events(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    limit = _arg_int(args, "limit", 200) or 200
    out = await tb.events.list_events(
        _arg_str(args, "context"), _arg_str(args, "namespace"),
        _arg_str(args, "involved"), max(1, min(limit, 1000)),
    )
    return {"items": [e.model_dump() for e in out], "total": len(out)}


async def _list_nodes(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    out = await tb.nodes.list_nodes(_arg_str(args, "context"))
    return {"items": [n.model_dump() for n in out], "total": len(out)}


async def _list_namespaces(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    out = await tb.namespaces.list_namespaces(_arg_str(args, "context"))
    return {"items": [n.model_dump() for n in out], "total": len(out)}


async def _cluster_overview(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    out = await tb.dashboard.build(
        _arg_str(args, "context"), _arg_str(args, "namespace"),
    )
    return out.model_dump()


async def _read_pod_logs(tb: McpToolbox, args: dict[str, Any]) -> dict[str, Any]:
    """读一个 Pod 的日志 —— **发出前在服务端脱敏**，并回报遮蔽了几处。

    MCP 的这条工具与 `POST /ai/analyze` 是同一条纪律：日志离开后端之前，
    疑似凭据必须已经被替掉。脱敏在这里做，不是「交给客户端自己做」——
    客户端能改，那等于没做。
    """
    namespace = _arg_str(args, "namespace")
    name = _arg_str(args, "name")
    if not namespace or not name:
        raise ValueError("namespace and name are required")
    tail = max(10, min(_arg_int(args, "tail_lines", 200) or 200, 2000))
    raw = await tb.logs.read_history(
        ResourceRef(cluster=_arg_str(args, "context") or "",
                    namespace=namespace, kind="Pod", name=name),
        _arg_str(args, "container"), tail,
        since=_arg_str(args, "since"),
        previous=bool(args.get("previous", False)),
    )
    lines = [e.content for e in raw]
    prepared = prepare_evidence(lines)
    return {
        "namespace": namespace,
        "name": name,
        "container": _arg_str(args, "container"),
        "total": len(raw),
        "redacted_count": prepared.redacted_count,
        "items": [
            {
                "timestamp": entry.timestamp,
                # 遮蔽后的那一行 —— 不是原文。
                "content": masked,
                "container": entry.container,
                "severity": entry.severity,
            }
            for entry, masked in zip(raw, prepared.log_lines)
        ],
    }


_NS_STATUS = {
    "status": {
        "type": "string",
        "description": "all | error | warning | ok, or a specific issue id",
    },
    "search": {"type": "string", "description": "substring filter"},
    "sort": {"type": "string", "description": "sort key (tool-specific)"},
    "dir": {"type": "string", "description": "asc | desc"},
}


TOOLS: tuple[Tool, ...] = (
    Tool(
        "cluster_overview",
        "Cluster rollup: pod counts by phase, verdict buckets, warning events, "
        "nodes ready/total, namespaces count. Counters that could not be read "
        "are null, not zero.",
        "pods.read",
        _schema({**_COMMON_PROPS, "namespace": {
            "type": "string", "description": "namespace name, or omit for the whole cluster",
        }}),
        _cluster_overview,
    ),
    Tool(
        "list_pods",
        "List pods with the backend's verdict (tone, issue, unreadable fields) "
        "and facet counts. Use status=error|warning|ok to filter by verdict.",
        "pods.read",
        _schema({
            **_COMMON_PROPS, **_NS_STATUS,
            "label_selector": {"type": "string", "description": "k=v,k2=v2"},
            "attention": {"type": "boolean", "description": "only pods needing attention"},
            "limit": {"type": "integer", "description": f"page size (max {MAX_LIMIT})"},
            "offset": {"type": "integer", "description": "page offset"},
        }),
        _list_pods,
    ),
    Tool(
        "get_pod",
        "One pod by namespace and name, with its verdict and unreadable fields.",
        "pods.read",
        _schema({
            "context": _COMMON_PROPS["context"],
            "namespace": _COMMON_PROPS["namespace"],
            "name": {"type": "string", "description": "pod name"},
        }, ["namespace", "name"]),
        _get_pod,
    ),
    Tool(
        "list_workloads",
        "List Deployment / StatefulSet / DaemonSet / ReplicaSet with replica "
        "counts and verdict. kind defaults to Deployment.",
        "workloads.read",
        _schema({
            **_COMMON_PROPS, **_NS_STATUS,
            "kind": {
                "type": "string",
                "enum": ["Deployment", "StatefulSet", "DaemonSet", "ReplicaSet"],
                "description": "which workload kind",
            },
        }),
        _list_workloads,
    ),
    Tool(
        "list_services",
        "List Services with endpoint counts and verdict (no_endpoints, "
        "endpoints_unreadable, ...).",
        "services.read",
        _schema({**_COMMON_PROPS, **_NS_STATUS}),
        _list_services,
    ),
    Tool(
        "list_ingresses",
        "List Ingresses with ingress address, class, hosts and verdict "
        "(no_load_balancer, no_class, no_hosts).",
        "ingresses.read",
        _schema({**_COMMON_PROPS, **_NS_STATUS}),
        _list_ingresses,
    ),
    Tool(
        "list_pvcs",
        "List PersistentVolumeClaims with phase and verdict (pending, lost, "
        "unknown_phase). An empty phase means unreadable, not Pending.",
        "pvcs.read",
        _schema({**_COMMON_PROPS, **_NS_STATUS}),
        _list_pvcs,
    ),
    Tool(
        "list_hpas",
        "List HorizontalPodAutoscalers with replica counts and verdict "
        "(metrics_unavailable, at_max_replicas, ...).",
        "hpas.read",
        _schema({**_COMMON_PROPS, **_NS_STATUS}),
        _list_hpas,
    ),
    Tool(
        "run_checks",
        "Run the deterministic checker library and return findings "
        "(severity, rule id, resource, message) plus the full rule catalogue "
        "and how many objects were checked.",
        "checks.read",
        _schema({**_COMMON_PROPS, **_NS_STATUS}),
        _run_checks,
    ),
    Tool(
        "list_events",
        "List Kubernetes events, newest first, optionally filtered by "
        "involved object name.",
        "events.read",
        _schema({
            **_COMMON_PROPS,
            "involved": {"type": "string", "description": "involved object name"},
            "limit": {"type": "integer", "description": "max events (<= 1000)"},
        }),
        _list_events,
    ),
    Tool(
        "list_nodes",
        "List cluster nodes with readiness, conditions, pressure flags and "
        "verdict. Unreadable dimensions are null.",
        "nodes.read",
        _schema({"context": _COMMON_PROPS["context"]}),
        _list_nodes,
    ),
    Tool(
        "list_namespaces",
        "List namespaces.",
        "namespaces.read",
        _schema({"context": _COMMON_PROPS["context"]}),
        _list_namespaces,
    ),
    Tool(
        "read_pod_logs",
        "Read a pod's log lines (optionally a previous instance). Suspected "
        "credentials are masked server-side before the lines leave the "
        "backend; redacted_count reports how many.",
        "pods.logs",
        _schema({
            "context": _COMMON_PROPS["context"],
            "namespace": _COMMON_PROPS["namespace"],
            "name": {"type": "string", "description": "pod name"},
            "container": {"type": "string", "description": "container name"},
            "tail_lines": {"type": "integer", "description": "lines to read"},
            "since": {"type": "string", "description": "ISO time or 5m / 1h / 7d"},
            "previous": {"type": "boolean", "description": "previous instance"},
        }, ["namespace", "name"]),
        _read_pod_logs,
    ),
)

TOOLS_BY_NAME: dict[str, Tool] = {t.name: t for t in TOOLS}
