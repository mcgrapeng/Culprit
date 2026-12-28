"""检查器快照的读取 —— 一次读齐，喂给纯函数规则。

放在这里而不是 `adapter.py`：那个文件已经装着连接池、日志流、pods /
services / workloads / ingress / pvc / hpa 的列表读取。快照读取是第七件
事 —— 塞进 adapter 会让它越过自己的上限，也会让「列表读的是什么」与
「快照读的是什么」混成一份。

## 复用 adapter 的 `list_*`，不重写一遍

第一版这里自己调 `map_services_batch(...)`，**忘了读 Endpoints** ——
`endpoint_count` 于是取到默认值 0，真实集群上立刻多出 258 条
`service.no_ready_endpoints` 假发现。那条默认值 0 的注释写得清清楚楚
（「漏填时得到的是不知道」），只是这里漏了那一步。

所以现在：pod / service / ingress / pvc / hpa / node / namespace 全部走
adapter 自己的 `list_*`（它们已经把 Endpoints 计数、读不到的分支、403
的分类都处理对了），这里只补 adapter 没有的那三样（workload 的 pod
template 事实、PDB、NetworkPolicy、discovery）。

## 失败时的语义

- **主资源读不到就往上抛**（adapter 的 `list_*` 本来就是这样）。一份缺了
  workload 的快照会跑出一堆「没有工作负载可查」的规则 —— 那比失败更难查。
- **PDB / NetworkPolicy / discovery 读不到不报错、留空。** 它们背后是几个
  集群里可能没装的 API；缺了只会少几条规则，不会把已有的规则说错。
  `deprecated_api_served` 例外：读不到就是 `None`（不是空 tuple），那是
  被规则看到的事实。
"""
from __future__ import annotations

from typing import Optional

from fastapi.concurrency import run_in_threadpool


class SnapshotReader:
    """`read_check_snapshot` 的实现。

    `adapter` 是调用方自己 —— 用它的 `list_*` 而不是重写一遍语义（见模块
    文档里那次 258 条假发现的记录）。`pool` / `session_token` /
    `kubeconfig_path` / `timeout` 用于那三个 adapter 没有的读。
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

    async def read_check_snapshot(
        self, cluster: Optional[str], namespace: Optional[str],
    ):
        from kubernetes import client as k8s_client

        from app.domain.entities.checks import ClusterSnapshot
        from app.infrastructure.k8s.mapper.check_mappers import (
            filter_deprecated_served,
            map_netpol_facts,
            map_pdb_facts,
            map_workload_facts,
        )

        kw: dict = {"_request_timeout": self._timeout}
        ns = None if (not namespace or namespace == "_all") else namespace

        workloads = await self._workload_facts(cluster, ns, kw)

        # 既有 list_* —— 语义（含 Endpoints 计数与读不到的三种分支）已经在
        # 那里被测过，这里不重写。
        from app.domain.value_objects.primitives import LabelSelector

        pods = await self._adapter.list_pods(
            cluster, ns, LabelSelector(), None, None)
        services = await self._adapter.list_services(cluster, ns)
        pvcs = await self._adapter.list_pvcs(cluster, ns)
        ingresses = await self._adapter.list_ingresses(cluster, ns)
        hpas = await self._adapter.list_hpas(cluster, ns)
        nodes = await self._adapter.list_nodes(cluster)
        # 命名空间读不到（Teleport 角色裁剪 → `list_namespaces` 抛 403）不能
        # 让整块检查器失败：没有一条规则读 `snap.namespaces`（规则都从 pods /
        # services 自己推命名空间），它只进 `scope_total` 的计数。所以这里
        # 降级成「这一类没检查到任何对象」—— 计数是「检查了多少个对象」，
        # 0 就是 0，不是关于集群的断言。
        try:
            namespaces = await self._adapter.list_namespaces(cluster)
        except Exception:  # noqa: BLE001 — 读不到不该拖垮整块快照
            namespaces = []

        pdbs, pdbs_readable = await self._pdbs(cluster, kw)
        netpols, netpols_readable = await self._netpols(cluster, kw)
        served = await self._served_api_versions(cluster, kw)

        return ClusterSnapshot(
            workloads=tuple(workloads),
            pods=tuple(pods),
            services=tuple(services),
            ingresses=tuple(ingresses),
            pvcs=tuple(pvcs),
            hpas=tuple(hpas),
            pdbs=tuple(pdbs),
            network_policies=tuple(netpols),
            pdbs_readable=pdbs_readable,
            netpols_readable=netpols_readable,
            namespaces=tuple(namespaces),
            nodes=tuple(nodes),
            deprecated_api_served=filter_deprecated_served(served),
        )

    async def _workload_facts(self, cluster, ns, kw) -> list:
        """四个 kind 的 pod template 事实 —— adapter 没有这一读。"""
        from kubernetes import client as k8s_client

        from app.infrastructure.k8s.mapper.check_mappers import map_workload_facts

        apps, _ = self._pool.get_api(
            k8s_client.AppsV1Api, self._session_token,
            self._kubeconfig_path, cluster)
        methods = {
            "Deployment": (apps.list_deployment_for_all_namespaces,
                           apps.list_namespaced_deployment),
            "StatefulSet": (apps.list_stateful_set_for_all_namespaces,
                            apps.list_namespaced_stateful_set),
            "DaemonSet": (apps.list_daemon_set_for_all_namespaces,
                          apps.list_namespaced_daemon_set),
            "ReplicaSet": (apps.list_replica_set_for_all_namespaces,
                           apps.list_namespaced_replica_set),
        }
        out: list = []
        for kind, (all_fn, ns_fn) in methods.items():
            if ns:
                r = await run_in_threadpool(lambda f=ns_fn: f(namespace=ns, **kw))
            else:
                r = await run_in_threadpool(lambda f=all_fn: f(**kw))
            out.extend(map_workload_facts(o, kind=kind) for o in r.items)
        return out

    async def _pdbs(self, cluster, kw) -> tuple[list, bool]:
        """返回 `(pdbs, readable)`。

        PDB 读不到就不报错（集群可能没装这个 API），但**必须告诉调用方
        「没读到」** —— 否则 `single_replica_no_pdb` 会把每个单副本工作负载
        都报成「没有 PDB 保护」：那是把一个读不到说成了一条关于集群的事实。
        """
        from kubernetes import client as k8s_client

        from app.infrastructure.k8s.mapper.check_mappers import map_pdb_facts

        try:
            policy, _ = self._pool.get_api(
                k8s_client.PolicyV1Api, self._session_token,
                self._kubeconfig_path, cluster)
            r = await run_in_threadpool(
                lambda: policy.list_pod_disruption_budget_for_all_namespaces(**kw)
            )
            return [map_pdb_facts(o) for o in r.items], True
        except Exception:  # noqa: BLE001 — 分类见上
            return [], False

    async def _netpols(self, cluster, kw) -> tuple[list, bool]:
        """返回 `(netpols, readable)` —— 理由与 `_pdbs` 同。"""
        from kubernetes import client as k8s_client

        from app.infrastructure.k8s.mapper.check_mappers import map_netpol_facts

        try:
            net, _ = self._pool.get_api(
                k8s_client.NetworkingV1Api, self._session_token,
                self._kubeconfig_path, cluster)
            r = await run_in_threadpool(
                lambda: net.list_network_policy_for_all_namespaces(**kw)
            )
            return [map_netpol_facts(o) for o in r.items], True
        except Exception:  # noqa: BLE001
            return [], False

    async def _served_api_versions(self, cluster, kw) -> list[str] | None:
        """discovery 读到的组版本。`None` = 没读到（不是空列表）。"""
        from kubernetes import client as k8s_client

        try:
            apis, _ = self._pool.get_api(
                k8s_client.ApisApi, self._session_token,
                self._kubeconfig_path, cluster)
            gl = await run_in_threadpool(lambda: apis.get_api_versions(**kw))
            versions: list[str] = []
            for g in (gl.groups or []):
                for v in (g.versions or []):
                    versions.append(v.group_version)
            return versions
        except Exception:  # noqa: BLE001
            return None
