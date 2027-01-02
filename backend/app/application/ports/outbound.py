"""Outbound ports: interfaces the application needs.

All async-native — K8s SDK is sync, so adapter methods run the actual
SDK call via `run_in_threadpool` and stay non-blocking. `stream_logs`
keeps its sync iterator signature because the SSE route already wraps
it in `run_in_executor` for keepalive-racing.
"""
from __future__ import annotations

import threading
from typing import AsyncIterator, Iterator, Protocol, runtime_checkable

from app.domain.entities.ai import AIProviderConfig
from app.domain.entities.ai import AIAnalysisRequest, AIAnalysisResult, Favorite
from app.domain.entities.metrics import ClusterMetricsSummary, NodeMetrics, PodMetrics
from app.domain.entities.resources import (
    Cluster, K8sEvent, LogEntry, Namespace, Node, Pod, Service, Workload,
)
from app.domain.value_objects.primitives import LabelSelector, ResourceRef


@runtime_checkable
class K8sRepositoryPort(Protocol):
    async def list_clusters(self) -> list[Cluster]: ...
    def current_cluster(self) -> str | None: ...

    async def list_namespaces(self, cluster: str | None) -> list[Namespace]: ...
    async def list_pods(
        self, cluster: str | None, namespace: str | None,
        label_selector: LabelSelector, search: str | None, status: str | None,
    ) -> list[Pod]: ...
    async def get_pod(self, ref: ResourceRef) -> Pod: ...
    async def list_events(
        self, cluster: str | None, namespace: str | None,
        involved_name: str | None, limit: int,
    ) -> list[K8sEvent]: ...
    async def list_nodes(self, cluster: str | None) -> list[Node]: ...
    async def list_services(
        self, cluster: str | None, namespace: str | None,
    ) -> list[Service]: ...
    async def list_workloads(
        self, cluster: str | None, namespace: str | None, kind: str,
    ) -> list[Workload]: ...
    async def list_ingresses(
        self, cluster: str | None, namespace: str | None,
    ) -> list: ...
    async def list_pvcs(
        self, cluster: str | None, namespace: str | None,
    ) -> list: ...
    async def list_hpas(
        self, cluster: str | None, namespace: str | None,
    ) -> list: ...

    # ── metrics.k8s.io（资源用量）─────────────────────────────
    #
    # **读不到不是错误。** metrics-server 没装 / 被裁 / 权限不足时，这个
    # API 组不存在（404）或被拒（403）—— 那是「这份集群没有可用用量数据」
    # 这个事实。所以这三个方法**永远返回一个值**，用实体上的
    # `readable` / `reason` 表达读不到，而不是抛异常。

    async def read_cluster_metrics(
        self, cluster: str | None, namespace: str | None,
    ) -> "ClusterMetricsSnapshot": ...
    async def read_node_metrics(
        self, cluster: str | None, name: str,
    ) -> NodeMetrics: ...
    async def read_pod_metrics(
        self, cluster: str | None, namespace: str | None, name: str,
    ) -> PodMetrics: ...

    async def read_logs(
        self, ref: ResourceRef, container: str | None,
        tail_lines: int, since: str | None,
        previous: bool = False,
        until: str | None = None,
    ) -> list[LogEntry]: ...
    def stream_logs(
        self, ref: ResourceRef, container: str | None, tail_lines: int,
        stop_event: "threading.Event | None" = None,
    ) -> Iterator[LogEntry]: ...


@runtime_checkable
class FavoriteRepositoryPort(Protocol):
    async def list(self, owner: str) -> list[Favorite]: ...
    async def add(self, fav: Favorite) -> Favorite: ...
    async def remove(self, fav_id: int, owner: str) -> bool: ...


@runtime_checkable
class AIRepositoryPort(Protocol):
    async def list_providers(self) -> list[AIProviderConfig]: ...
    async def get_provider(self, provider_id: int) -> AIProviderConfig | None: ...
    async def add_provider(self, cfg: AIProviderConfig) -> AIProviderConfig: ...
    async def update_provider(self, cfg: AIProviderConfig) -> AIProviderConfig: ...
    async def remove_provider(self, provider_id: int) -> bool: ...
    async def set_default(self, provider_id: int) -> AIProviderConfig: ...
    async def enable_provider(self, provider_id: int) -> AIProviderConfig: ...
    async def disable_provider(self, provider_id: int) -> AIProviderConfig: ...

    async def analyze(self, cfg: AIProviderConfig, req: AIAnalysisRequest) -> AIAnalysisResult: ...

    def stream_analyze(
        self, cfg: AIProviderConfig, req: AIAnalysisRequest,
    ) -> AsyncIterator[str]:
        """Yield the answer as it is produced, token by token.

        The whole point is the wait: a log analysis takes the model tens
        of seconds, and a reader staring at a spinner for that long has no
        way to tell "working" from "stuck". The streaming variant lets the
        panel render the answer as it arrives.

        **空字符串是进展信号，不是答案文本。** 推理型模型先吐 `reasoning_content`
        （思考过程），在第一个答案 token 之前可能沉默几十秒 —— 而它的分片会
        不断重置上游的读超时，所以后端也不会报超时。适配器在这种「还在想」
        的时刻 yield `""`：消费方不该把它渲染成答案字符，但它证明模型还在
        产出，前端的产出看门狗据此区分「在想」与「真卡住」。非推理模型永远
        不会 yield 空字符串。
        """
        ...



