"""`metrics.k8s.io` 的读取。

放在这里而不是 `adapter.py`：那个文件已经装着连接池、日志流、pods /
services / workloads / ingress / pvc / hpa 的列表读取。资源用量是第八件
事 —— 塞进 adapter 会让它越过自己的上限（见 `snapshot.py` 的模块文档：
同样的理由，检查器快照读也没塞进去）。

## 为什么读不到不是错误

`metrics.k8s.io` 由 **metrics-server** 提供。集群没装它（绝大多数自建
集群）、被 RBAC 裁掉、或用户没有读权限时，这个 API 组要么**根本不存在**
（404），要么被拒（403）。

那不是「这次请求失败了」—— 它是**「这份集群没有可用的用量数据」**这个
事实。页面据此显示「读不到」并说明为什么，而不是一个空白图表；更不该把
整个页面的其余部分拖成 500。

所以本模块的每个方法**永远返回一个值**：`readable=False` + `reason`。

## 为什么限额不来自 metrics.k8s.io

metrics.k8s.io 只给 **usage**（现在用了多少），不给 **limits**
（最多能用多少）。限额在 Pod 自己的 `spec.containers[].resources.limits`，
可分配量在 Node 的 `status.allocatable`。

所以这里要两次读：一次读 metrics（用量），一次读 Pod / Node 对象
（限额与分母）。**限额读不到 → 百分比是 None，不是 0** —— 「没有限额」
与「限额是 0」是两件事。
"""
from __future__ import annotations

from typing import Optional

from fastapi.concurrency import run_in_threadpool
from kubernetes.client.exceptions import ApiException

#: metrics.k8s.io 的 API 组与版本。
_METRICS_GROUP = "metrics.k8s.io"
_METRICS_VERSION = "v1beta1"


class MetricsUnavailable(Exception):
    """metrics API 读不到。

    带一句给页面看的中文原因。**不是** HTTP 错误 —— 路由把它转成
    `readable=False` 的正常响应。
    """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class MetricsReader:
    """读 `metrics.k8s.io` 的用量。

    `adapter` 是调用方自己 —— 用它的 `list_pods` / `list_nodes` 拿限额与
    分母（那两个方法已经把「读不到」的分支处理对了）。`pool` /
    `session_token` / `kubeconfig_path` / `timeout` 用于 metrics 自己的读。
    """

    def __init__(
        self, adapter, pool, session_token: str, kubeconfig_path,
        timeout: float,
    ):
        self._adapter = adapter
        self._pool = pool
        self._session_token = session_token
        self._kubeconfig_path = kubeconfig_path
        self._timeout = timeout

    # ── 底层读 ──────────────────────────────────────────────
    async def _list(
        self, cluster: Optional[str], plural: str, namespace: Optional[str] = None,
    ) -> list[dict]:
        """读一份 metrics 列表。读不到 → `MetricsUnavailable`。

        404 = 这个 API 组不存在（metrics-server 没装）；403 = 权限不足。
        两者都是「读不到」，但原因不同，页面要能说清是哪一种。
        """
        from kubernetes import client as k8s_client

        api, _ = self._pool.get_api(
            k8s_client.CustomObjectsApi, self._session_token,
            self._kubeconfig_path, cluster,
        )
        kw: dict = {"_request_timeout": self._timeout}
        try:
            if namespace:
                result = await run_in_threadpool(
                    lambda: api.list_namespaced_custom_object(
                        group=_METRICS_GROUP, version=_METRICS_VERSION,
                        plural=plural, namespace=namespace, **kw,
                    )
                )
            else:
                result = await run_in_threadpool(
                    lambda: api.list_cluster_custom_object(
                        group=_METRICS_GROUP, version=_METRICS_VERSION,
                        plural=plural, **kw,
                    )
                )
        except ApiException as e:
            if e.status == 404:
                raise MetricsUnavailable(
                    "集群未安装 metrics-server（或未启用 metrics.k8s.io），"
                    "读不到资源用量"
                ) from e
            if e.status == 403:
                raise MetricsUnavailable(
                    "当前凭证没有读取 metrics.k8s.io 的权限"
                ) from e
            if e.status == 401:
                raise MetricsUnavailable("集群拒绝了当前凭证") from e
            raise
        return list(result.get("items") or [])

    # ── 限额 / 分母 ─────────────────────────────────────────
    async def _pod_limits(
        self, cluster: Optional[str], namespace: Optional[str], pod_name: str,
    ) -> dict[str, tuple[float | None, int | None]]:
        """一个 Pod 各容器的 (CPU 限额核, 内存限额字节)。

        限额在 Pod 对象的 `spec.containers[].resources.limits` —— **不在
        `Pod` 实体里**（那个实体不带资源规格），也不在 metrics.k8s.io 里
        （它只给用量）。所以这里直接读一次 Pod 对象。

        读不到 → 空 dict（那不是「没有限额」，是「没读到」）。
        """
        from app.domain.services.quantity import (
            parse_cpu_cores,
            parse_memory_bytes,
        )

        if not namespace or namespace == "_all":
            return {}
        try:
            api, _ = self._pool.get(
                self._session_token, self._kubeconfig_path, cluster,
            )
            obj = await run_in_threadpool(
                lambda: api.read_namespaced_pod(
                    name=pod_name, namespace=namespace,
                    _request_timeout=self._timeout,
                )
            )
        except Exception:  # noqa: BLE001 — 限额读不到不该拖垮用量
            return {}
        out: dict[str, tuple[float | None, int | None]] = {}
        for c in getattr(obj.spec, "containers", None) or []:
            limits = ((getattr(c, "resources", None) or {}).get("limits") or {})
            out[c.name] = (
                parse_cpu_cores(limits.get("cpu")),
                parse_memory_bytes(limits.get("memory")),
            )
        return out

    async def _node_allocatable(
        self, cluster: Optional[str], node_name: str,
    ) -> tuple[float | None, int | None]:
        """一个节点的 (CPU 可分配核, 内存可分配字节)。读不到 → (None, None)。"""
        from app.domain.services.quantity import (
            parse_cpu_cores,
            parse_memory_bytes,
        )

        try:
            nodes = await self._adapter.list_nodes(cluster)
        except Exception:  # noqa: BLE001 — 分母读不到不该拖垮用量
            return None, None
        for node in nodes:
            if node.name == node_name:
                return (
                    parse_cpu_cores(node.cpu_allocatable),
                    parse_memory_bytes(node.memory_allocatable),
                )
        return None, None

    async def _all_node_allocatable(
        self, cluster: Optional[str],
    ) -> tuple[dict[str, tuple[float | None, int | None]], int | None]:
        """所有节点的 (CPU 可分配, 内存可分配)，外加节点总数。

        节点总数读不到 → None（不是 0）。
        """
        from app.domain.services.quantity import (
            parse_cpu_cores,
            parse_memory_bytes,
        )

        try:
            nodes = await self._adapter.list_nodes(cluster)
        except Exception:  # noqa: BLE001
            return {}, None
        alloc: dict[str, tuple[float | None, int | None]] = {}
        for node in nodes:
            alloc[node.name] = (
                parse_cpu_cores(node.cpu_allocatable),
                parse_memory_bytes(node.memory_allocatable),
            )
        return alloc, len(nodes)

    # ── 对外 ────────────────────────────────────────────────
    async def read_node(self, cluster: Optional[str], name: str):
        """读一个节点的用量。读不到时返回一个 `readable=False` 的实体。"""
        from app.domain.entities.metrics import NodeMetrics, ResourceUsage
        from app.infrastructure.k8s.mapper.metrics import map_node_metrics

        try:
            items = await self._list(cluster, "nodes")
        except MetricsUnavailable as e:
            return NodeMetrics(
                node_name=name, usage=ResourceUsage(), readable=False, reason=e.reason,
            )
        for item in items:
            if (item.get("metadata") or {}).get("name") == name:
                cpu_alloc, mem_alloc = await self._node_allocatable(cluster, name)
                mapped = map_node_metrics({
                    **item,
                    "_allocatable": (cpu_alloc, mem_alloc),
                })
                return mapped
        # metrics API 读到了，但这个节点没上报 —— 那是「它没数据」，
        # 不是「读不到整个 API」。
        return NodeMetrics(
            node_name=name,
            usage=ResourceUsage(),
            readable=False,
            reason="该节点没有上报资源用量",
        )

    async def read_pod(
        self, cluster: Optional[str], namespace: Optional[str], name: str,
    ):
        """读一个 Pod 的容器用量。读不到时 `readable=False`。"""
        from app.domain.entities.metrics import PodMetrics
        from app.infrastructure.k8s.mapper.metrics import map_pod_metrics

        ns = None if (not namespace or namespace == "_all") else namespace
        try:
            items = await self._list(cluster, "pods", ns)
        except MetricsUnavailable as e:
            return PodMetrics(
                name=name, namespace=namespace or "", readable=False, reason=e.reason,
            )
        limits = await self._pod_limits(cluster, ns, name)
        for item in items:
            meta = item.get("metadata") or {}
            if meta.get("name") == name and meta.get("namespace") == namespace:
                return map_pod_metrics({**item, "_limits_by_container": limits})
        return PodMetrics(
            name=name,
            namespace=namespace or "",
            readable=False,
            reason="该 Pod 没有上报资源用量",
        )

    async def read(self, cluster: Optional[str], namespace: Optional[str]):
        """读一份集群级快照：节点用量 + 汇总。

        返回 `ClusterMetricsSnapshot`（本模块内定义），**永远有值**。
        """
        from app.infrastructure.k8s.mapper.metrics import map_node_metrics
        from app.infrastructure.k8s.mapper.metrics import summarize_cluster
        from app.domain.entities.metrics import ClusterMetricsSnapshot

        try:
            items = await self._list(cluster, "nodes")
        except MetricsUnavailable as e:
            return ClusterMetricsSnapshot(
                readable=False, reason=e.reason, nodes=(), summary=None,
            )
        alloc, nodes_total = await self._all_node_allocatable(cluster)
        node_metrics = []
        for item in items:
            name = (item.get("metadata") or {}).get("name") or ""
            cpu_alloc, mem_alloc = alloc.get(name, (None, None))
            node_metrics.append(map_node_metrics({
                **item, "_allocatable": (cpu_alloc, mem_alloc),
            }))
        return ClusterMetricsSnapshot(
            readable=True,
            reason=None,
            nodes=tuple(node_metrics),
            summary=summarize_cluster(node_metrics, nodes_total=nodes_total),
        )
