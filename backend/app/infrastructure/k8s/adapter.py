"""Adapter: implements K8sRepositoryPort by delegating to the kubernetes SDK + mappers.

The kubernetes SDK is sync — every call into `api.list_*` blocks for the
duration of the apiserver round-trip. Wrapping them in `run_in_threadpool`
keeps the FastAPI event loop free to handle other requests (especially the
SSE log stream, which must keep ticking).
"""
from __future__ import annotations

import ast
import asyncio
import threading
import time
from collections import deque
from typing import Deque, Iterator, Optional

from fastapi.concurrency import run_in_threadpool
from kubernetes.client.exceptions import ApiException

from app.domain.services.log_parser import (
    parse_log_line,
    parse_timestamped_line,
    split_log_lines,
)
from app.domain.services.no_previous_instance import NoPreviousInstanceError
# `since` / `until` 的解析住在 domain（用例层要在并发读 Pod 之前校验它们）。
# 这里保留私有名：单测与集成测试都按这个名字导入。
from app.domain.services.since import since_to_seconds as _since_to_seconds
from app.domain.services.since import until_to_datetime as _until_to_datetime

# Follow-stream tuning. See KubernetesRepository.stream_logs for why each of
# these exists — the numbers are measured against a real apiserver, not guessed.
#
# THE INVARIANT: the read window must cover the longest gap between two
# polls, and that gap is the READ plus the SLEEP. A poll wakes after the
# backoff and re-reads a window that has to reach back over that whole gap,
# or the lines written while the previous poll was still reading fall out of
# the window and are gone for good. (Reproduced against a live pod: probe
# lines written into the gap never reached the panel while neighbours
# written during a busy burst did.) The window is DERIVED from the interval
# AND the read timeout so the two cannot drift apart again — see
# test_stream_logs_poll.test_read_window_covers_the_longest_backoff.
#
# The window itself is computed by the node
# (pkg/kubelet/kuberuntime/kuberuntime_logs.go), where `since` and `tail`
# commute: the answer is the last `tail` lines OF the window, not the
# window cut down to `tail`. So a tail is a cap on what comes back — which
# is why the follow poll asks for exactly as many lines as the panel can
# hold: see stream_logs.
_STREAM_MIN_INTERVAL = 2.0    # while the pod is producing
_STREAM_MAX_INTERVAL = 8.0    # once it goes quiet
# 距上次产出多久以内，都算「正在产出」。
#
# 退避必须按**最近产出时间**判断，不能按「这一轮有没有产出」——一个每
# 10 秒写一行的 Pod，在两次之间的空档里会被当成"安静"，于是轮询退到
# 8 秒，新日志最多等 8-9 秒才上屏（对着真实集群实测：中位 7.17 秒、
# 最大 7.9 秒，而面板还写着「实时」）。"实时"就不成其为实时了。
#
# 这个窗口让「写得慢但在写」的 Pod 保持 2 秒轮询。真正安静的 Pod 仍然
# 退避到 _STREAM_MAX_INTERVAL，空面板一次 API 调用还是 8 秒一次。
_STREAM_ACTIVE_WINDOW_DEFAULT = 30.0
_STREAM_READ_TIMEOUT = 10.0   # a preloaded read is ~1s; this is the safety net
_STREAM_SKEW_MARGIN = 2.0     # clock skew between the apiserver and the node
_STREAM_SINCE_SECONDS = int(
    _STREAM_MAX_INTERVAL + _STREAM_READ_TIMEOUT + _STREAM_SKEW_MARGIN
)
# The panel keeps at most this many lines (the client's ring buffer). A poll
# asks the apiserver for the same number, so the response is BOUNDED — a pod
# writing megabytes a second cannot turn one poll into megabytes — and the
# lines the tail drops are exactly the ones the panel would have dropped
# anyway.
_STREAM_MAX_TAIL = 10_000


def _window_seconds(interval: float) -> int:
    """Re-read window for the next poll: one whole poll, plus clock skew.

    shortcut: `read_namespaced_pod_log` only exposes `since_seconds`, not
    `sinceTime`, so every poll still re-reads the overlap and the dedup set
    below throws the duplicates away. An incremental read would ask for
    `sinceTime=<newest line seen>` and cut the transferred lines by the
    ratio of the window to the interval, but that needs a raw call past the
    SDK's method. Until a cluster's log volume makes this cost matter, the
    window is bounded here instead: the tail cap above keeps any single
    response to the panel's own buffer size.
    """
    return int(interval + _STREAM_READ_TIMEOUT + _STREAM_SKEW_MARGIN)


def _active_window() -> float:
    """距上次产出多久以内算「还在写」。

    可配置：每 40 秒写一行的 Pod 在一个 30 秒的窗口里会被判成安静，
    于是它的尾巴又是旧的。真有这种日志时调大它即可，代价是安静下来的
    面板多轮几次。"""
    try:
        return float(get_settings().log_stream_active_window)
    except Exception:
        return _STREAM_ACTIVE_WINDOW_DEFAULT
# The dedup has to cover one whole poll, or the lines the next poll re-reads
# come back as duplicates. A hash keeps that memory small: 10k full lines
# would be megabytes per open panel.
_STREAM_DEDUP_WINDOW = _STREAM_MAX_TAIL


def _container_names(api, ref: ResourceRef, timeout: float) -> list[str]:
    """The pod's container names, in spec order.

    Blocking on purpose: the caller is either a threadpool worker
    (read_logs) or the follow-stream's own thread (stream_logs), and the
    kubernetes SDK is synchronous.

    Init containers are included — they have logs too, and a crashed init
    container is exactly where a CrashLoopBackOff story starts.

    A deleted pod (404) or an RBAC denial (403) must propagate so the route
    maps it to 404/403: returning [] here would report "could not read" as
    "this pod has no logs".
    """
    pod = api.read_namespaced_pod(
        name=ref.name, namespace=ref.namespace, _request_timeout=timeout,
    )
    spec = getattr(pod, "spec", None)
    if spec is None:
        return []
    names = [c.name for c in (getattr(spec, "containers", None) or [])]
    names += [c.name for c in (getattr(spec, "init_containers", None) or [])]
    return [n for n in names if n]


def _pod_is_ready(pod) -> bool:
    """这个 Pod 的容器是不是都就绪了。

    用**容器状态**而不是 Pod 的 `phase`：一个 phase 仍是 Running 但容器
    反复崩的 Pod（CrashLoopBackOff）在 phase 上看不出来，而它显然是
    「没就绪」。这与 `pod_verdict.py` 的口径一致 —— 同一个 Pod 在判定桶
    与节点计数里不能一个说红一个说绿。

    读不到状态时返回 True —— **不是 False**。原因：读不到时把它算成
    「没就绪」会让节点页说「这个节点上有 N 个 Pod 没起来」，而真相是
    「我们没读到状态」。宁可少算，不可多说。
    """
    statuses = getattr(getattr(pod, "status", None), "container_statuses", None)
    if not statuses:
        # 没有 containerStatuses（Pod 刚创建、或权限不足）—— 读不到。
        return True
    for cs in statuses:
        ready = getattr(cs, "ready", None)
        if ready is False:
            return False
    return True


def _decode_sdk_log_content(value: object) -> str:
    """Normalize a value from the kubernetes SDK's pod-log endpoints into
    a proper UTF-8 string with real newlines.

    The kubernetes Python SDK 36.x falls back to ``repr(bytes_object)`` when
    its strict text decode fails on a single non-UTF-8 byte in the response
    body (e.g. an ANSI ESC ``\\x1b`` mid-stream). The fallback is
    lossless but the resulting string is unusable: ``\\n`` is two characters
    (backslash + n), not a newline, so downstream line splitting returns a
    single "line" containing the whole log blob.

    This helper unwraps both raw ``bytes`` and the ``repr`` string form, so
    ``read_logs`` and ``stream_logs`` share one decoder. Empty / ``None`` →
    empty string. Anything that is neither ``bytes`` nor a recognizable
    ``b'…'`` / ``b"…"`` repr is returned as-is (passthrough keeps a
    legitimate log line that happens to start with ``b`` intact, and any
    malformed literal raises inside ``ast.literal_eval`` and is caught).
    """
    if value is None or value == "":
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, str):
        # repr-of-bytes form: b'…' or b"…", matching outer quote. Length
        # guard rejects trivial false positives (e.g. the literal two-char
        # string "b'" which is not a valid bytes literal anyway).
        if len(value) >= 4 and value[:2] in ("b'", 'b"') and value[-1] == value[1]:
            try:
                return ast.literal_eval(value).decode("utf-8", errors="replace")
            except (SyntaxError, ValueError):
                return value  # not a real repr — pass through untouched
        return value
    return str(value)

from app.application.ports.outbound import K8sRepositoryPort
from app.domain.entities.resources import (
    Cluster, K8sEvent, LogEntry, Namespace, Node, Pod, Service, Workload,
)
from app.domain.value_objects.primitives import LabelSelector, ResourceRef
from app.infrastructure.config.settings import get_settings
from app.infrastructure.k8s.client.pool import get_pool
from app.infrastructure.k8s.mapper.mappers import (
    endpoint_addresses,
    endpoint_counts,
    map_event,
    map_namespace,
    map_namespaces_batch,
    map_node,
    map_nodes_batch,
    map_pod,
    map_pods_batch,
    map_services_batch,
    map_workloads_batch,
)


class KubernetesAdapter(K8sRepositoryPort):
    def __init__(self, session_token: str, kubeconfig_path: str | None = None) -> None:
        self._pool = get_pool()
        self._timeout = get_settings().k8s_request_timeout
        self._session_token = session_token
        self._kubeconfig_path = kubeconfig_path

    # ── cluster ──────────────────────────────────────────────
    async def list_clusters(self) -> list[Cluster]:
        # No K8s SDK call — reads the cached kubeconfig. Safe sync wrapped
        # in async for interface uniformity.
        contexts = await run_in_threadpool(self._pool.list_contexts, self._kubeconfig_path)
        return [
            Cluster(
                name=c["name"], server=c.get("server", ""), user=c["user"],
                default_namespace=c["namespace"], is_current=c["is_current"],
                cluster=c.get("cluster", ""),
            )
            for c in contexts
        ]

    def current_cluster(self) -> str | None:
        return self._pool.current(self._kubeconfig_path)

    # ── namespaces ───────────────────────────────────────────
    async def list_namespaces(self, cluster: Optional[str]) -> list[Namespace]:
        api, ctx = self._pool.get(self._session_token, self._kubeconfig_path, cluster)
        result = await run_in_threadpool(
            lambda: api.list_namespace(_request_timeout=self._timeout)
        )
        # 与 list_nodes 同一个形状，但这里的信号比节点强得多：**一个集群不可能
        # 没有命名空间**。apiserver 自己创建 `default` 与 `kube-system`（还有
        # `kube-public`），删掉它们是运维的极端动作而不是常态。所以空列表
        # 只有一个解释：Teleport 的 kubernetes_resources 按角色裁剪了
        # namespaces，而它**不回 403，回空数组**。
        #
        # 不这么做的话，前端会如实渲染「这个集群没有命名空间」，并把命名空间
        # 选择器静默禁用 —— 一个运维工具把权限边界说成了集群状态，读者会
        # 以为集群是空的（PRODUCT.md 的原则 2：读不到要说读不到）。
        #
        # 抛 403 而不是自己合成一句提示：前端的 403 处理已经会把它变成
        # 「没有权限查询命名空间」，而权限错误该由它说。
        if not result.items:
            raise ApiException(status=403, reason="Forbidden", http_resp=None)
        return map_namespaces_batch(result.items, cluster=ctx)

    # ── pods ─────────────────────────────────────────────────
    async def list_pods(
        self, cluster: Optional[str], namespace: Optional[str],
        label_selector: LabelSelector, search: Optional[str], status: Optional[str],
    ) -> list[Pod]:
        api, ctx = self._pool.get(self._session_token, self._kubeconfig_path, cluster)
        kw: dict = {"_request_timeout": self._timeout}
        if namespace and namespace != "_all":
            kw["namespace"] = namespace
        if label_selector.pairs:
            kw["label_selector"] = label_selector.to_query()
        if namespace and namespace != "_all":
            items = await run_in_threadpool(
                lambda: api.list_namespaced_pod(**kw).items
            )
        else:
            items = await run_in_threadpool(
                lambda: api.list_pod_for_all_namespaces(**kw).items
            )

        # ponytail: batch mapper hoists `datetime.now()` once instead of N times.
        pods = map_pods_batch(items, cluster=ctx)
        if status and status.lower() != "all":
            target = status.lower()
            pods = [p for p in pods if p.phase.lower() == target]
        if search:
            q = search.lower()
            pods = [
                p for p in pods
                if q in p.name.lower()
                or any(q in c.name.lower() for c in p.containers)
                or (p.node and q in p.node.lower())
                or q in p.namespace.lower()
            ]
        return pods

    async def get_pod(self, ref: ResourceRef) -> Pod:
        api, ctx = self._pool.get(self._session_token, self._kubeconfig_path, ref.cluster or None)
        obj = await run_in_threadpool(
            lambda: api.read_namespaced_pod(
                name=ref.name, namespace=ref.namespace,
                _request_timeout=self._timeout,
            )
        )
        return map_pod(obj, cluster=ctx)

    # ── events ───────────────────────────────────────────────
    async def list_events(
        self, cluster: Optional[str], namespace: Optional[str],
        involved_name: Optional[str], limit: int,
    ) -> list[K8sEvent]:
        api, _ = self._pool.get(self._session_token, self._kubeconfig_path, cluster)
        # NOTE: `limit` on the K8s list API is a *page* size, not "last N" —
        # passing it would silently truncate to the first page in arbitrary
        # order. Fetch everything (event objects are compacted away after
        # ~1h, so lists stay small) and truncate locally on sorted time.
        kw = {"_request_timeout": self._timeout}
        if namespace and namespace != "_all":
            items = await run_in_threadpool(
                lambda: api.list_namespaced_event(namespace=namespace, **kw).items
            )
        else:
            items = await run_in_threadpool(
                lambda: api.list_event_for_all_namespaces(**kw).items
            )
        events = [map_event(e) for e in items]
        if involved_name:
            events = [e for e in events if e.involved_name == involved_name]
        events.sort(key=lambda e: e.last_seen or "", reverse=True)
        return events[:limit] if limit and limit > 0 else events

    # ── nodes ────────────────────────────────────────────────
    async def list_nodes(self, cluster: Optional[str]) -> list[Node]:
        api, ctx = self._pool.get(self._session_token, self._kubeconfig_path, cluster)
        # Run the two K8s calls in parallel — both are bound by network RTT.
        # return_exceptions：Pod 只是给节点补一个「上面跑了几个 Pod」的计数。
        # 计数拿不到不该让节点列表整个取不到。
        nodes, pods = await asyncio.gather(
            run_in_threadpool(lambda: api.list_node(_request_timeout=self._timeout)),
            run_in_threadpool(lambda: api.list_pod_for_all_namespaces(_request_timeout=self._timeout)),
            return_exceptions=True,
        )
        if isinstance(nodes, BaseException):
            raise nodes
        pod_count: dict[str, int] = {}
        # 每个节点上**没就绪**的 Pod 数。
        #
        # 「这个节点上有几个 Pod 没跑起来」是节点健康最直接的信号之一 ——
        # 而 Ready condition 说的是**节点自己**（kubelet 能不能连上），
        # 不是节点上的负载。一个 Ready 的节点上跑着 12 个 CrashLoop 的
        # Pod，在节点页上仍然是绿的。
        not_ready_pod_count: dict[str, int] = {}
        for p in ([] if isinstance(pods, BaseException) else pods.items):
            if not p.spec.node_name:
                continue
            pod_count[p.spec.node_name] = pod_count.get(p.spec.node_name, 0) + 1
            if not _pod_is_ready(p):
                not_ready_pod_count[p.spec.node_name] = (
                    not_ready_pod_count.get(p.spec.node_name, 0) + 1
                )
        # ponytail: 节点列表为空，但 pod 明明跑在某些节点上 —— 那不是
        # 「集群没有节点」，是节点列表被裁掉了。
        #
        # Teleport 的 kubernetes_resources 按角色裁剪资源：没有 nodes
        # 权限时，`list_node` 不是回 403，而是**回一个空数组**。于是
        # 这里如实返回 []，前端渲染成「这个集群没有节点」——一个运维
        # 工具把权限问题说成了事实，读者会以为集群是健康的。这比报错
        # 危险得多。
        #
        # 判定信号是 pod 的 spec.nodeName：pod 能被读到（列表有权限）
        # 却指向了列表里没有的节点，说明节点存在但被裁。反过来，集群
        # 真的没有节点时，不会有任何 pod 引用 nodeName（没有节点就没有
        # pod 能被调度上去）。实测该集群 78 个 pod 全部带 nodeName，
        # 指向 3 个节点，而 list_node 返回空 —— 正是这个形状。
        #
        # 抛 403 而不是自己合成一条「节点列表为空」的提示：前端已有的
        # 403 处理会把它变成「没有权限查询节点」，而权限错误该由它说。
        # Pod 读不到时也算「看不出来的空」：一个集群至少有一个节点，
        # 空列表本身就是可疑的，而验证它的 Pod 计数又拿不到 —— 这时候
        # 说「没有权限」比说「没有节点」安全（后者是关于集群的假事实）。
        if not nodes.items and (pod_count or isinstance(pods, BaseException)):
            raise ApiException(
                status=403,
                reason="Forbidden",
                http_resp=None,
            )
        return map_nodes_batch(
            nodes.items,
            pod_count_by_node=pod_count,
            not_ready_pod_count_by_node=not_ready_pod_count,
            cluster=ctx,
        )

    # ── services ────────────────────────────────────────────
    async def list_services(
        self, cluster: Optional[str], namespace: Optional[str],
    ) -> list[Service]:
        """列出 Service，并带上它们的 Endpoints 计数。

        ## 为什么要一并读 Endpoints

        「服务为什么不通」的答案不在 Service 自己的字段里，而在它后面没有就绪
        地址。所以这两个 list 是**一起**的：拆成两次调用会让「读到了 Service
        而 Endpoints 没读到」那个半成品被下一层当成真的 0，然后说出一句
        「这个 Service 后面没有 Pod」—— 关于集群的假话。

        ## 读不到 Endpoints 时的三种情形，三种处理

        * **权限被拒（403）** → 全量标记为 unknown。Teleport 的
          kubernetes_resources 裁剪**不报错**，它把一个空数组递回来 —— 见
          `list_nodes` 里那段关于空节点列表的注释。所以 403 与空结果要分开
          看：空结果是「真的没有」，403 是「没读到」。
        * **Service 不存在对应的 Endpoints 对象（404）** —— 那不是错误，是
          「这个 Service 后面没有任何就绪地址」的**正常形态**（K8s 不为一个
          没选中任何 Pod 的 Service 建 Endpoints 对象）。所以 404 走真的 0。
        * **其它错误（5xx / 超时）** → 全量标记为 unknown，并把原因带上。

        单条 Endpoints 读取失败不拖垮整个 Service 列表 —— 宁可选到那个
        Service 并标上「地址读不到」，也不把 20 个能看的 Service 一起丢掉。
        """
        api, ctx = self._pool.get(self._session_token, self._kubeconfig_path, cluster)
        kw: dict = {"_request_timeout": self._timeout}
        namespaced = bool(namespace and namespace != "_all")

        if namespaced:
            items = await run_in_threadpool(
                lambda: api.list_namespaced_service(namespace=namespace, **kw).items
            )
        else:
            items = await run_in_threadpool(
                lambda: api.list_service_for_all_namespaces(**kw).items
            )

        counts: dict[tuple[str, str], tuple[int, int]] = {}
        addrs: dict[tuple[str, str], tuple[tuple[str, ...], tuple[str, ...]]] = {}
        errors: dict[tuple[str, str], str] = {}
        unreadable: set[tuple[str, str]] = set()

        if items:
            try:
                if namespaced:
                    eps = await run_in_threadpool(
                        lambda: api.list_namespaced_endpoints(namespace=namespace, **kw).items
                    )
                else:
                    eps = await run_in_threadpool(
                        lambda: api.list_endpoints_for_all_namespaces(**kw).items
                    )
            except ApiException as e:
                # 整份 Endpoints 读不到 → 每个 Service 的地址数都是 unknown
                # （不是 0）。原因带上，让读者知道是权限还是接口挂了。
                reason = f"{e.status} {e.reason or ''}".strip()
                for s in items:
                    unreadable.add((s.metadata.namespace, s.metadata.name))
                    errors[(s.metadata.namespace, s.metadata.name)] = reason
            except Exception as e:  # noqa: BLE001 — 分类见上
                for s in items:
                    unreadable.add((s.metadata.namespace, s.metadata.name))
                    errors[(s.metadata.namespace, s.metadata.name)] = str(e)
            else:
                # 有 Endpoints 对象的算它的地址数；**没有对象的**（那个
                # Service 没选中任何就绪 Pod，K8s 就没给它建对象）是真 0。
                for ep in eps:
                    key = (ep.metadata.namespace, ep.metadata.name)
                    counts[key] = endpoint_counts(ep)
                    addrs[key] = endpoint_addresses(ep)
                # 没在 `counts` 里的 Service 保持 0 —— 但它必须是**读了之后**
                # 的结论，不是「没试着读」。上面已经成功读到了，所以这一条
                # 成立。

        services = map_services_batch(
            items,
            endpoint_counts_by_service=counts,
            endpoint_addresses_by_service=addrs,
            endpoints_errors_by_service=errors,
            endpoints_unreadable=unreadable,
            cluster=ctx,
        )

        if not services and (counts or unreadable):
            # 与 list_nodes 同一个形状：Service 列表为空但明明读到了 Endpoints
            # —— 那不是「没有 Service」，是 Service 列表被裁了。
            raise ApiException(status=403, reason="Forbidden", http_resp=None)
        return services

    # ── workloads（Deployment / StatefulSet / DaemonSet / ReplicaSet）────
    async def list_workloads(
        self, cluster: Optional[str], namespace: Optional[str], kind: str,
    ) -> list[Workload]:
        """列出一个 kind 的工作负载。

        `kind` 是 "Deployment" / "StatefulSet" / "DaemonSet" /
        "ReplicaSet" 之一。四个 kind 活在不同的 API 组上（Deployment 等在
        `AppsV1Api`）—— 这也是 `pool.get_api` 存在的原因：同一个缓存的
        ApiClient 包成另一个 API 门面，不重建连接。

        **不吞异常。** 与 `list_namespaces` 同形：读不到就让 `ApiException`
        往上走，由 `k8s_call` 映射成 403 / 502。吞掉它就会把「没权限」说
        成「集群里没有 Deployment」—— 关于集群的假话。
        """
        from kubernetes import client as k8s_client

        api, ctx = self._pool.get_api(
            k8s_client.AppsV1Api, self._session_token,
            self._kubeconfig_path, cluster,
        )
        kw: dict = {"_request_timeout": self._timeout}
        namespaced = bool(namespace and namespace != "_all")

        # kind → (all-namespaces fn, namespaced fn)。名字与 SDK 一一对应，
        # 拼错会在第一个请求上就炸（而不是默默返回空）。
        methods = {
            "Deployment": (
                api.list_deployment_for_all_namespaces,
                api.list_namespaced_deployment,
            ),
            "StatefulSet": (
                api.list_stateful_set_for_all_namespaces,
                api.list_namespaced_stateful_set,
            ),
            "DaemonSet": (
                api.list_daemon_set_for_all_namespaces,
                api.list_namespaced_daemon_set,
            ),
            "ReplicaSet": (
                api.list_replica_set_for_all_namespaces,
                api.list_namespaced_replica_set,
            ),
        }
        if kind not in methods:
            raise ValueError(f"unknown workload kind: {kind}")
        all_fn, ns_fn = methods[kind]

        if namespaced:
            result = await run_in_threadpool(
                lambda: ns_fn(namespace=namespace, **kw)
            )
        else:
            result = await run_in_threadpool(lambda: all_fn(**kw))
        return map_workloads_batch(result.items, kind=kind, cluster=ctx)

    # ── Ingress / PVC / HPA ───────────────────────────────────────
    async def list_ingresses(
        self, cluster: Optional[str], namespace: Optional[str],
    ) -> list:
        """列出 Ingress。NetworkingV1Api（与 Deployment 不同组）。"""
        from kubernetes import client as k8s_client

        from app.infrastructure.k8s.mapper.mappers import map_ingresses_batch

        api, ctx = self._pool.get_api(
            k8s_client.NetworkingV1Api, self._session_token,
            self._kubeconfig_path, cluster,
        )
        kw: dict = {"_request_timeout": self._timeout}
        if namespace and namespace != "_all":
            r = await run_in_threadpool(
                lambda: api.list_namespaced_ingress(namespace=namespace, **kw)
            )
        else:
            r = await run_in_threadpool(lambda: api.list_ingress_for_all_namespaces(**kw))
        return map_ingresses_batch(r.items, cluster=ctx)

    async def list_pvcs(
        self, cluster: Optional[str], namespace: Optional[str],
    ) -> list:
        """列出 PVC。回到 CoreV1Api —— 所以用 `pool.get` 而不是 get_api。"""
        from app.infrastructure.k8s.mapper.mappers import map_pvcs_batch

        api, ctx = self._pool.get(self._session_token, self._kubeconfig_path, cluster)
        kw: dict = {"_request_timeout": self._timeout}
        if namespace and namespace != "_all":
            r = await run_in_threadpool(
                lambda: api.list_namespaced_persistent_volume_claim(
                    namespace=namespace, **kw)
            )
        else:
            r = await run_in_threadpool(
                lambda: api.list_persistent_volume_claim_for_all_namespaces(**kw)
            )
        return map_pvcs_batch(r.items, cluster=ctx)

    async def list_hpas(
        self, cluster: Optional[str], namespace: Optional[str],
    ) -> list:
        """列出 HPA（autoscaling/v2）。

        用 v2 而不是 v1：conditions 与 currentMetrics 只在 v2 上有，而判定
        要看它们。v1 在旧集群上仍然存在，但 v2 从 1.23 就是稳定的。
        """
        from kubernetes import client as k8s_client

        from app.infrastructure.k8s.mapper.mappers import map_hpas_batch

        api, ctx = self._pool.get_api(
            k8s_client.AutoscalingV2Api, self._session_token,
            self._kubeconfig_path, cluster,
        )
        kw: dict = {"_request_timeout": self._timeout}
        if namespace and namespace != "_all":
            r = await run_in_threadpool(
                lambda: api.list_namespaced_horizontal_pod_autoscaler(
                    namespace=namespace, **kw)
            )
        else:
            r = await run_in_threadpool(
                lambda: api.list_horizontal_pod_autoscaler_for_all_namespaces(**kw)
            )
        return map_hpas_batch(r.items, cluster=ctx)

    # ── checkers ─────────────────────────────────────────────
    async def read_check_snapshot(
        self, cluster: Optional[str], namespace: Optional[str],
    ):
        """读一份检查器快照。实现在 `snapshot.py` —— 见那里的文档。"""
        from app.infrastructure.k8s.snapshot import SnapshotReader

        return await SnapshotReader(
            self, self._pool, self._session_token, self._kubeconfig_path,
            self._timeout,
        ).read_check_snapshot(cluster, namespace)

    # ── metrics（metrics.k8s.io）────────────────────────────────────
    async def read_cluster_metrics(
        self, cluster: Optional[str], namespace: Optional[str],
    ) -> "ClusterMetricsSnapshot":
        """读一份集群/节点/Pod 的资源用量快照。

        数据源是 **metrics.k8s.io**（metrics-server 提供）—— 不引 Prometheus
        与 TSDB：那是另一个量级的依赖，而这里的诉求是「现在这个 Pod 占了
        多少」，不是「三个月前的峰值是多少」。

        ## 读不到时不是错误

        metrics-server 没装 / 被裁 / 权限不足时，这个 API 组**整个不存在**
        （404）或被拒（403）。那不是一次失败的请求 —— 它是「这份集群没有
        可用量数据」这个**事实**，页面据此显示「读不到」而不是一个空白
        图表，也不该把整个页面的其余部分拖成 500。

        所以这里的返回值永远有值：`readable=False` + `reason` 说明为什么。
        """
        from app.infrastructure.k8s.metrics_reader import MetricsReader

        return await MetricsReader(
            self, self._pool, self._session_token, self._kubeconfig_path,
            self._timeout,
        ).read(cluster, namespace)

    async def read_pod_metrics(
        self, cluster: Optional[str], namespace: Optional[str], name: str,
    ) -> "PodMetrics":
        """读一个 Pod 的容器用量。读不到时 `readable=False`。"""
        from app.infrastructure.k8s.metrics_reader import MetricsReader

        return await MetricsReader(
            self, self._pool, self._session_token, self._kubeconfig_path,
            self._timeout,
        ).read_pod(cluster, namespace, name)

    async def read_node_metrics(
        self, cluster: Optional[str], name: str,
    ) -> "NodeMetrics":
        """读一个节点的用量。读不到时 `readable=False`。"""
        from app.infrastructure.k8s.metrics_reader import MetricsReader

        return await MetricsReader(
            self, self._pool, self._session_token, self._kubeconfig_path,
            self._timeout,
        ).read_node(cluster, name)

    # ── logs ─────────────────────────────────────────────────
    async def read_logs(
        self, ref: ResourceRef, container: Optional[str],
        tail_lines: int, since: Optional[str],
        previous: bool = False,
        until: Optional[str] = None,
    ) -> list[LogEntry]:
        api, _ = self._pool.get(self._session_token, self._kubeconfig_path, ref.cluster or None)
        # ponytail: 没有指定容器时，读这个 Pod 的全部容器。
        #
        # 之前这里把 container=None 直接透给 apiserver，而 apiserver 在 Pod
        # 有多个容器时要求必须指定容器名 —— 于是它回 400，SDK 抛
        # ApiException，路由没接住，整个接口 500。
        #
        # 这个 bug 在 mock 里永远看不见：e2e 把 /logs 整个 mock 掉了，
        # 而真实集群里绝大多数 Pod 是单容器（k3d 演示集群就是），只有接到
        # 一个多容器的生产 Pod 才会露出来 —— 那是日志面板第一次打开就 500，
        # 正是这个产品最核心的那个功能。
        #
        # 前端早就按「多容器合并 + 每行带容器名」设计（容器页签、按容器
        # 过滤、containerCounts），后端只是从来没实现它。
        targets = (
            [container] if container
            else await run_in_threadpool(_container_names, api, ref, self._timeout)
        )
        if not targets:
            return []
        entries: list[LogEntry] = []
        for name in targets:
            entries.extend(
                await self._read_logs_from(
                    api, ref, name, tail_lines, since, previous, until,
                )
            )
        # 合并之后按时间排序。tail_lines 是**每个容器**的尾行数，和
        # `kubectl logs --all-containers --tail=N` 一个口径 —— 按整个 Pod
        # 裁一刀的话，安静容器的日志会被话痨容器挤掉，切到那个容器的页签
        # 看到 0 行，而它其实有日志。
        entries.sort(key=lambda e: e.timestamp)
        return entries

    async def _read_logs_from(
        self, api, ref: ResourceRef, container: str,
        tail_lines: int, since: Optional[str],
        previous: bool = False,
        until: Optional[str] = None,
    ) -> list[LogEntry]:
        # Resolve the upper bound BEFORE calling the apiserver: a bad `until`
        # must be an input error, not a "this Pod is unreadable".
        cutoff = (
            _until_to_datetime(until)
            if until and until.strip()
            else None
        )
        kw = {
            "name": ref.name, "namespace": ref.namespace,
            "container": container, "tail_lines": tail_lines,
            "_request_timeout": self._timeout,
        }
        # Ask the apiserver for per-line timestamps. Without this every line
        # comes back bare, and `parse_log_line` falls back to "now" — so the
        # whole history was stamped with the moment it was fetched (all 500
        # rows sharing one timestamp), and the follow-stream's dedup key
        # changed on every poll, re-sending lines it had already sent. Both
        # read paths must agree or their timestamps are not comparable.
        kw["timestamps"] = True
        if since:
            kw["since_seconds"] = _since_to_seconds(since)
        # 崩溃**前**的日志 —— `kubectl logs --previous` 的那份。
        #
        # 这是 OOMKilled 的唯一证据：容器被内核杀掉时，kubelet 记下的是
        # 「进程死了」，而「为什么死」写在**上一个**实例的输出里（内存
        # 分配失败、cgroup OOM 前的最后几行）。当前实例的日志里那些行
        # 根本不存在 —— 重启把它们换掉了。
        #
        # 零新增依赖：apiserver 本身就支持（CoreV1Api.read_namespaced_pod_log
        # 有 previous 参数），只是没人传。
        if previous:
            kw["previous"] = True
        try:
            content = await run_in_threadpool(
                lambda: api.read_namespaced_pod_log(**kw)
            )
        except TypeError:
            # Old kubernetes SDK without since_seconds support
            kw.pop("since_seconds", None)
            content = await run_in_threadpool(
                lambda: api.read_namespaced_pod_log(**kw)
            )
        except ApiException as e:
            # `previous=true` on a container that never restarted gets a 400
            # from the apiserver ("previous terminated container not found").
            # That is NOT "the pod is gone" — the pod is right there, it just
            # has no earlier instance to read. The route maps 400 to
            # "Pod 或容器不存在", which sends the reader hunting for a deleted
            # object that is very much alive.
            #
            # So the distinction is made HERE, where the request that caused
            # it is still known, and the route can answer it honestly.
            if previous and e.status == 400:
                raise NoPreviousInstanceError(container) from e
            raise
        content = _decode_sdk_log_content(content)
        # `timestamps=True` means every line arrives prefixed with its RFC3339
        # stamp. Split it off here rather than leaving it in `content`: the
        # LogViewer renders `timestamp` in its own column, so a prefixed
        # content would show the time twice. Keeping content as the parsed
        # remainder also makes it comparable with the follow-stream's lines.
        entries = []
        # 只按 `\n` 切 —— 见 `split_log_lines` 的文档：progress bar 的 `\r`、
        # `\x0c`、`\x1c`、`\x85`、`\u2028` 是内容，不是换行。
        for line in split_log_lines(content or ""):
            if not line:
                continue
            ts, rest, moment = parse_timestamped_line(line)
            if cutoff is not None and moment is not None and moment > cutoff:
                # kubelet has no `untilSeconds`; the upper bound is a
                # client-side cut on the timestamp the node stamped. Unstamped
                # lines have `moment=None` here and are kept: the display
                # fallback (`now`) must not silently drop them from every
                # past window.
                continue
            entries.append(
                LogEntry(timestamp=ts, content=rest, container=container or "")
            )
        return entries

    def stream_logs(
        self, ref: ResourceRef, container: Optional[str], tail_lines: int,
        stop_event: Optional[threading.Event] = None,
    ) -> Iterator[LogEntry]:
        """Follow a pod's logs by polling short, self-terminating snapshots.

        Caller MUST iterate in a thread (`asyncio.to_thread`), because this is
        a blocking sync generator.

        Why polling and not the streaming API — measured against this cluster,
        not assumed. Every streaming variant leaves the apiserver holding a
        chunked response open until the client gives up:

            Watch().stream(..., since_seconds=5)      -> ReadTimeoutError @ 30s
            Watch().stream(..., follow=True)          -> ReadTimeoutError @ 30s
            Watch().stream(..., follow=True, since=5) -> ReadTimeoutError @ 30s
            read_namespaced_pod_log(_preload_content=True)                  -> 1.14s
            read_namespaced_pod_log(since_seconds=5, preload=True)         -> 0.51s

        An earlier version of this docstring claimed an empirical probe showed
        `follow=True` returning in 0.2s. That no longer reproduces, and the
        behaviour it described is what produced a stream that lived exactly as
        long as its read timeout: every ~30s the upstream raised
        ReadTimeoutError, the producer logged it and finished, and the SSE
        response closed only to be reconnected by the browser. An idle pod —
        the common case — therefore pinned an executor thread and a session
        slot in a guaranteed-crash cycle.

        A preloaded read is self-terminating and returns in about a second, so
        this loop never blocks in a socket read. It sleeps between polls and
        backs off when a pod is quiet: 2s while lines arrive (a live tail feels
        live), up to 8s once quiet — one API call every 8s instead of a held
        connection. The re-read window covers one whole poll (read + sleep +
        skew) so a line written into a quiet gap is still inside the next
        poll's window; see the constants block above for the invariant.

        Dedup happens HERE, over a bounded recent window, because consecutive
        polls overlap by design (`since_seconds` re-reads the tail). Doing it
        server-side is what lets the client's own dedup set be bounded too.

        Terminates when the pod's container is gone (the apiserver answers 400)
        or when `stop_event` is set, which is what lets the SSE endpoint send a
        real `end` instead of dying of a timeout.

        `tail_lines` is the caller's **backfill** size, not the poll's cap.
        Each poll asks the apiserver for `_STREAM_MAX_TAIL` lines: the node
        answers with the last `tail` lines OF the window, so a poll whose tail
        is smaller than the window silently drops the lines before it — they
        never reach the client and the next poll's window has already moved
        past them. With the SSE default of `tail_lines=200` and a 14–20s
        window, a pod writing 500 lines in that window lost 300 of them, and
        the panel's 10k buffer cannot recover what it never received.

        So the poll reads the whole window (bounded by `_STREAM_MAX_TAIL`, so
        a pod writing megabytes a second still cannot turn one poll into
        megabytes), and the caller's number is honoured where the contract
        actually lives: `read_logs`, the backfill the panel's initial lines
        come from.
        """
        api, _ = self._pool.get(self._session_token, self._kubeconfig_path, ref.cluster or None)

        # One poll's response cap, per container: the whole window, so nothing
        # inside it is truncated away. Bounded below by 1 so a bogus 0/negative
        # cannot make the apiserver answer with nothing at all (a silent empty
        # stream).
        poll_tail = max(1, _STREAM_MAX_TAIL)
        # The dedup window has to cover what a poll can hand back: the next
        # poll re-reads the window, so every line this poll sent must still
        # be remembered, or it comes back as a duplicate.
        dedup_window = max(_STREAM_DEDUP_WINDOW, poll_tail)

        # ponytail: 同 read_logs —— 没指定容器时，跟这个 Pod 的所有容器。
        # 之前 container=None 直接进 apiserver，多容器 Pod 上它回 400，
        # 下面的 `except ApiException: 400/404 → return` 于是把整条流
        # 静默结束掉：面板上永远是「暂无日志」，而历史接口那边是 500。
        targets = [container] if container else _container_names(api, ref, self._timeout)
        if not targets:
            return

        # Bounded, and it has to cover ONE WHOLE POLL: the next poll re-reads
        # the window, so anything the previous poll sent has to still be
        # remembered. The set answers "have I sent this line?" in constant
        # time; the deque keeps the insertion order so the oldest entry can
        # be evicted. The signature is a hash because the window is 10k
        # lines — 10k full lines would be megabytes per open panel.
        recent: Deque[int] = deque()
        seen: set[int] = set()
        interval = _STREAM_MIN_INTERVAL
        # None = 从没产出过：一开始就按"安静"退避。
        last_output: float | None = None

        while True:
            if stop_event is not None and stop_event.is_set():
                return

            emitted = 0
            for target in list(targets):
                try:
                    raw = api.read_namespaced_pod_log(
                        name=ref.name, namespace=ref.namespace,
                        container=target,
                        # The cap on THIS poll's response: the whole window,
                        # never the caller's backfill size. The node answers
                        # with the last N lines OF the window, so a smaller
                        # tail drops the lines before it for good.
                        tail_lines=poll_tail,
                        # The window has to cover one whole poll: the sleep
                        # plus the read, plus skew between the apiserver and
                        # the node. It shrinks with the interval, so an
                        # active pod (2s polls) re-reads 14s instead of the
                        # 20s the longest backoff needs.
                        since_seconds=_window_seconds(interval),
                        timestamps=True,
                        _request_timeout=_STREAM_READ_TIMEOUT,
                        _preload_content=True,
                    )
                except ApiException as e:
                    # 401/403: the cluster refused the log read. Retrying on
                    # every poll would loop forever and the panel would show a
                    # permanent "reconnecting" instead of "no permission".
                    # Propagate so the SSE route can tell the reader the truth.
                    if e.status in (401, 403):
                        raise
                    # 400/404: that container is gone (a sidecar was
                    # removed, the pod was replaced). Drop it and keep
                    # following the others; when the last one goes, the
                    # stream is really over and the caller sends `end`.
                    # Anything else (a blip, a 500) is transient — keep
                    # following, because a log panel should survive an
                    # apiserver restart.
                    if e.status in (400, 404):
                        targets.remove(target)
                        if not targets:
                            return
                        continue
                    continue
                except Exception:
                    # Transport blip, DNS, a dropped keep-alive. Treat it as
                    # "no new lines" rather than ending the stream.
                    continue

                # 只按 `\n` 切，与读历史那条路同一个函数（`split_log_lines`）——
                # 两端切法必须一致，否则同一段输出在历史里是一行、在流里是
                # 十几段。`\r` 的覆盖写留在行内。
                for line in split_log_lines(_decode_sdk_log_content(raw)):
                    if not line.strip():
                        continue
                    # Split the apiserver's stamp off the line, exactly as
                    # the history path does, so the use case sees the same
                    # shape from both: the line's real time, and the line's
                    # text. The raw line is still what the dedup key is
                    # computed from — it is the identity of the line, and the
                    # prefix is part of it. The container name is part of the
                    # key too: two containers can legitimately print the
                    # same line, and dropping the second one would be a
                    # silent data loss.
                    ts, rest = parse_log_line(line, target)
                    sig = hash((ts, target, line))
                    if sig in seen:
                        continue
                    if len(seen) >= dedup_window:
                        seen.discard(recent.popleft())
                    seen.add(sig)
                    recent.append(sig)
                    emitted += 1
                    yield LogEntry(
                        timestamp=ts, content=rest, container=target
                    )

                # Poll-boundary marker: this poll is complete, flush whatever
                # it produced. Without it a partial batch sits in `_drain`
                # until the batch fills or the stream ends — and the stream no
                # longer ends, because following is now a long-lived poll loop.
                # (That partial flush used to happen by accident: the old
                # streaming implementation died of ReadTimeoutError every 30s,
                # and the dying generator flushed on the way out. A quiet pod
                # therefore showed pings but no lines at all.)
                yield None  # type: ignore[misc]

            if stop_event is not None and stop_event.is_set():
                return

            # Busy pod -> poll again promptly so a live tail stays live; quiet
            # pod -> back off, because an idle log panel should not cost an API
            # call every two seconds for the rest of the shift.
            #
            # 「忙碌」按最近产出时间判断，不是按这一轮有没有产出：一个写得
            # 慢但在写的 Pod，两轮之间必然有空档，按后者判断它每一轮都被
            # 当成安静，退避到最大间隔，于是它的尾巴一直是旧的。
            if emitted:
                last_output = time.monotonic()
            busy = (
                last_output is not None
                and time.monotonic() - last_output < _active_window()
            )
            interval = (
                _STREAM_MIN_INTERVAL if busy
                else min(interval * 2, _STREAM_MAX_INTERVAL)
            )

            # Interruptible sleep: stop_event.wait returns as soon as the client
            # goes away, so a closed tab does not keep this thread alive for
            # the rest of the interval.
            if stop_event is not None:
                if stop_event.wait(interval):
                    return
            else:
                time.sleep(interval)
