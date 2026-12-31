/**
 * Pod 级**服务端事实**提问的面板侧逻辑 —— 与 `useNodeTarget` /
 * `useResourceTarget` 同构。
 *
 * ## 与那两条的差别
 *
 * 节点与资源各有一个 `GET …/context` 可以预览事实清单，Pod **没有**：
 * `/ai/pods/{ns}/{name}` 与它的 `/stream` 是同一个 POST，证据在**提交那一刻**
 * 才由后端读集群组装。所以这条路在面板上**没有预览**可摆 —— 而不摆预览比
 * 摆一个「打开时的快照」诚实：快照会与提交时的事实对不上，而「模型看到的与
 * 读者看到的是同一件事」正是这条路存在的全部理由。
 *
 * ## 三态纪律
 *
 * 读不到就说读不到：后端 `k8s_call` 把「没权限」映射成 403、「Pod 不存在」
 * 映射成 404，事件读不到只在事实清单里降级那一段（`# Could not read:`）。
 * 面板**不**替它把任何一种失败渲染成「没有」—— 所以这里没有任何「没有
 * 证据就禁用按钮」的分支：能不能问由后端答，答不了时面板如实报。
 *
 * ## 为什么是流式的
 *
 * Pod 事实里带着事件原文，一次分析经常跑过后端的硬超时；整包 JSON 意味着
 * 超时即全丢，流式至少保住已写出的部分。
 */
import { computed } from 'vue'
import { aiApi, type AnalyzeEvidence, type StreamUsage } from '@/api/endpoints'
import type { AIHistoryTurn, AIRetrievalIn } from '@/api/types'

export function usePodFactsTarget(pod: () => { kind?: string } | null) {
  const isPodFacts = computed(() => pod()?.kind === 'podFacts')

  /**
   * 提交一次 Pod 事实提问。
   *
   * 只发 `provider_id` / `question` / `scope` / `history` —— 后端把客户端
   * 传来的 `log_lines` / `context` / `target_kind` 一个字节都不进提示词。
   */
  async function submitPodFacts(args: {
    cluster: string | null
    namespace: string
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
    await aiApi.analyzePodStream(
      args.cluster, args.namespace, args.name,
      args.providerId, args.question, args.scope ?? '',
      args.onDelta, args.signal, args.onEvidence, args.history, args.onUsage,
      args.onTruncated, args.retrieval,
    )
  }

  return { isPodFacts, submitPodFacts }
}
