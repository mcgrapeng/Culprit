// Hand-written top-level aliases over the generated OpenAPI types.
// The generated file lives in `types.gen.ts` (refresh with `pnpm types:gen`);
// this shim keeps `import type { PodOut } from '@/api/types'` working.

import type { components } from './types.gen'

type Schemas = components['schemas']

export type AIAnalyzeIn = Schemas['AIAnalyzeIn']
export type AIAnalyzeOut = Schemas['AIAnalyzeOut']
export type AIHistoryTurn = Schemas['AIHistoryTurn']
export type AIRetrievalIn = Schemas['AIRetrievalIn']
export type AIContextOut = Schemas['AIContextOut']
export type AINodeContextOut = Schemas['AINodeContextOut']
export type AIResourceContextOut = Schemas['AIResourceContextOut']
export type AIProviderIn = Schemas['AIProviderIn']
export type AIProviderOut = Schemas['AIProviderOut']
export type ClusterOut = Schemas['ClusterOut']
export type ClusterMetricsOut = Schemas['ClusterMetricsOut']
export type ClusterMetricsSummaryOut = Schemas['ClusterMetricsSummaryOut']
export type ContainerMetricsOut = Schemas['ContainerMetricsOut']
export type NodeMetricsOut = Schemas['NodeMetricsOut']
export type PodMetricsOut = Schemas['PodMetricsOut']
export type ResourceUsageOut = Schemas['ResourceUsageOut']
export type ContainerOut = Schemas['ContainerOut']
export type DashboardOut = Schemas['DashboardOut']
export type EventOut = Schemas['EventOut']
export type FavoriteCreate = Schemas['FavoriteCreate']
export type FavoriteOut = Schemas['FavoriteOut']
export type LogHistoryOut = Schemas['LogHistoryOut']
export type HistoryBucketOut = Schemas['HistoryBucketOut']
export type HistoryHitsOut = Schemas['HistoryHitsOut']
export type HistorySearchOut = Schemas['HistorySearchOut']
export type LogStreamParams = Schemas['LogStreamParams']
export type NamespaceOut = Schemas['NamespaceOut']
export type NodeOut = Schemas['NodeOut']
export type PodFacetsOut = Schemas['PodFacetsOut']
export type PodListOut = Schemas['PodListOut']
export type PodOut = Schemas['PodOut']
export type ServiceOut = Schemas['ServiceOut']
export type ServicePortOut = Schemas['ServicePortOut']
export type ServiceListOut = Schemas['ServiceListOut']
export type WorkloadOut = Schemas['WorkloadOut']
export type WorkloadConditionOut = Schemas['WorkloadConditionOut']
export type WorkloadListOut = Schemas['WorkloadListOut']
export type IngressOut = Schemas['IngressOut']
export type IngressListOut = Schemas['IngressListOut']
export type PVCOut = Schemas['PVCOut']
export type PVCListOut = Schemas['PVCListOut']
export type HPAOut = Schemas['HPAOut']
export type HPAListOut = Schemas['HPAListOut']
export type ChecksOut = Schemas['ChecksOut']
export type FindingOut = Schemas['FindingOut']
export type RuleOut = Schemas['RuleOut']
export type TimelineOut = Schemas['TimelineOut']
export type TimelineFactOut = Schemas['TimelineFactOut']
export type AggregatedLogsOut = Schemas['AggregatedLogsOut']
export type AggregatedLineOut = Schemas['AggregatedLineOut']

/** Wire name is LogStreamParams; call sites still say LogLineOut. */
export type LogLineOut = LogStreamParams

/** Severity values produced by the backend classifier (LogSeverity enum). */
export type LogSeverity =
  | 'trace'
  | 'debug'
  | 'info'
  | 'notice'
  | 'warn'
  | 'error'
  | 'critical'
  | 'fatal'
  | 'unknown'
