"""Application-layer DTOs.

Pydantic models that cross the application boundary. The interface layer
re-exports them; the application layer owns the shape so it can be tested
without any HTTP/SQL/K8s imports.
"""
from app.application.dto.auth import (
    ClusterSelectIn,
    LoginIn,
    LoginOut,
    PreflightCheckOut,
    PreflightIn,
    PreflightOut,
    ProviderFieldOut,
    ProviderInfoOut,
    SessionInfoOut,
    StatusOut,
)
from app.application.dto.clusters import (
    ClusterOut,
    DashboardOut,
    NamespaceOut,
    NodeOut,
)
from app.application.dto.events import EventOut
from app.application.dto.favorites import FavoriteCreate, FavoriteOut
from app.application.dto.logs import (
    HistoryBucketOut,
    HistoryHitsOut,
    HistorySearchOut,
    LogHistoryOut,
    LogStreamParams,
)
from app.application.dto.pods import ContainerOut, PodFacetsOut, PodListOut, PodOut
from app.application.dto.services import (
    ServiceListOut,
    ServiceOut,
    ServicePortOut,
)
from app.application.dto.workloads import (
    WorkloadConditionOut,
    WorkloadListOut,
    WorkloadOut,
)
from app.application.dto.access import (
    HPAOut,
    HPAListOut,
    IngressListOut,
    IngressOut,
    PVCListOut,
    PVCOut,
)
from app.application.dto.ai import (
    AIAnalyzeIn,
    AIAnalyzeOut,
    AIContextOut,
    AINodeContextOut,
    AIProviderIn,
    AIProviderOut,
    AIResourceContextOut,
    AIRetrievalIn,
    AIRetrievalOut,
    AISnippetIn,
)
from app.application.dto.timeline import TimelineFactOut, TimelineOut
from app.application.dto.aggregate_logs import AggregatedLineOut, AggregatedLogsOut
from app.application.dto.metrics import (
    ClusterMetricsOut,
    ClusterMetricsSummaryOut,
    ContainerMetricsOut,
    NodeMetricsOut,
    PodMetricsOut,
    ResourceUsageOut,
)

__all__ = [
    "ClusterOut",
    "NamespaceOut",
    "NodeOut",
    "DashboardOut",
    "PodOut",
    "ContainerOut",
    "PodListOut",
    "PodFacetsOut",
    "EventOut",
    "ClusterMetricsOut",
    "ClusterMetricsSummaryOut",
    "ContainerMetricsOut",
    "NodeMetricsOut",
    "PodMetricsOut",
    "ResourceUsageOut",
    "LogStreamParams",
    "LogHistoryOut",
    "HistoryBucketOut",
    "HistoryHitsOut",
    "HistorySearchOut",
    "FavoriteCreate",
    "FavoriteOut",
    "AIAnalyzeIn",
    "AISnippetIn",
    "AIAnalyzeOut",
    "AIContextOut",
    "AINodeContextOut",
    "AIResourceContextOut",
    "AIRetrievalIn",
    "AIRetrievalOut",
    "AIProviderIn",
    "AIProviderOut",
    "ClusterSelectIn",
    "LoginIn",
    "LoginOut",
    "ProviderFieldOut",
    "ProviderInfoOut",
    "PreflightCheckOut",
    "PreflightOut",
    "SessionInfoOut",
    "StatusOut",
    "TimelineFactOut",
    "TimelineOut",
    "AggregatedLineOut",
    "AggregatedLogsOut",
]
