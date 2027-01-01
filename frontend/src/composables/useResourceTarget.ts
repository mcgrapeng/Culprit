/**
 * 资源级提问的面板侧逻辑 —— 与 `useNodeTarget` 同构。
 *
 * 预览：由调用方（`ResourceAskAiButton`）点击时拉一次 `GET /ai/resources/.../context`，
 * 放进 `ai.pod.context` / `contextSummary` 供面板原样展示，不重复请求。
 *
 * 提交：走 `POST /ai/resources/{kind}/{ns}/{name}/stream`，**后端在提交时重新
 * 实时读集群**组装事实（前端传上来的 `context` 在服务端被忽略），保证模型
 * 读到的是最新判定。流式是因为分析同样可能跑过后端硬超时 —— 整包 JSON
 * 意味着超时即全丢。
 */
import { computed } from 'vue'
import { aiApi, type AnalyzeEvidence, type StreamUsage } from '@/api/endpoints'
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
    onDelta: (text: string) => void
    onEvidence?: (info: AnalyzeEvidence) => void
    onUsage?: (usage: StreamUsage) => void
    onTruncated?: () => void
  }): Promise<void> {
    await aiApi.analyzeResourceStream(
      args.cluster, args.kind, args.namespace, args.name,
      args.providerId, args.question,
      args.onDelta, args.signal, args.onEvidence, args.history,
      args.onUsage, args.onTruncated, args.retrieval, args.scope,
    )
  }

  return { isResource, submitResource }
}
