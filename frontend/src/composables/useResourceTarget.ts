/**
 * 资源级提问的面板侧逻辑 —— 与 `useNodeTarget` 同构。
 *
 * 预览：由调用方（`ResourceAskAiButton`）点击时拉一次 `GET /ai/resources/.../context`，
 * 放进 `ai.pod.context` / `contextSummary` 供面板原样展示，不重复请求。
 *
 * 提交：走 `POST /ai/resources/{kind}/{ns}/{name}`，**后端在提交时重新实时读集群**
 * 组装事实（前端传上来的 `context` 在服务端被忽略），保证模型读到的是最新判定。
 */
import { computed } from 'vue'
import { aiApi } from '@/api/endpoints'
import type { AIHistoryTurn, AIRetrievalIn } from '@/api/types'

export function useResourceTarget(pod: () => { kind?: string; resourceKind?: string } | null) {
  const isResource = computed(() => pod()?.kind === 'resource')

  async function submitResource(args: {
    cluster: string | null
    namespace: string
    kind: string
    name: string
    providerId: number
    question: string
    scope?: string
    signal?: AbortSignal
    history?: AIHistoryTurn[]
    retrieval?: AIRetrievalIn
  }): Promise<{
    answer: string
    model: string
    redactedCount: number
    truncated: boolean
    /** `null` = provider 没报（不是 0）。 */
    inputTokens: number | null
    outputTokens: number | null
    /** 服务端取证的覆盖事实（读不到 / 跳过 / 扫描裁剪 / 预算裁剪）。 */
    retrievalUnreadablePods: string[]
    retrievalSkippedPods: string[]
    retrievalScanDropped: number
    retrievalBudgetDropped: number
    /** 最终进了 prompt 的那段取证行（与给模型的那份逐行对应）。 */
    retrievalLines: string[]
    /** 这次取证按什么条件、在哪个范围读的。 */
    retrievalQuery: string
    retrievalNamespace: string
    retrievalSince: string
    retrievalUntil: string
    retrievalPodsRead: number
    retrievalPodsTotal: number
  }> {
    const res = await aiApi.analyzeResource(
      args.cluster, args.kind, args.namespace, args.name,
      args.providerId, args.question, args.scope ?? '', args.signal,
      args.history, args.retrieval,
    )
    return {
      answer: res.answer,
      model: res.model,
      redactedCount: res.redacted_count,
      truncated: res.truncated ?? false,
      inputTokens: res.input_tokens ?? null,
      outputTokens: res.output_tokens ?? null,
      retrievalUnreadablePods: res.retrieval_unreadable_pods ?? [],
      retrievalSkippedPods: res.retrieval_skipped_pods ?? [],
      retrievalScanDropped: res.retrieval_scan_dropped ?? 0,
      retrievalBudgetDropped: res.retrieval_budget_dropped ?? 0,
      retrievalLines: res.retrieval_lines ?? [],
      retrievalQuery: res.retrieval_query ?? '',
      retrievalNamespace: res.retrieval_namespace ?? '',
      retrievalSince: res.retrieval_since ?? '',
      retrievalUntil: res.retrieval_until ?? '',
      retrievalPodsRead: res.retrieval_pods_read ?? 0,
      retrievalPodsTotal: res.retrieval_pods_total ?? 0,
    }
  }

  return { isResource, submitResource }
}
