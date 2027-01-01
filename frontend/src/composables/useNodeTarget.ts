/**
 * 节点级提问的面板侧逻辑。
 *
 * ## 为什么单独一个文件
 *
 * AI 面板已经接近一千行。节点这条通路要加的东西散在好几处（标题、披露、
 * 提交、证据展示），每加一处就往面板里塞一段 —— 面板会一直涨。
 *
 * 这里把「节点这条路特有的东西」收拢起来：面板只问两个问题
 * （`isNode` / `submitNode`），其余细节在这里。
 *
 * ## 与 Pod 那条路的差别
 *
 * 证据形态不同：Pod 的证据是**非结构化文本**（日志行、事件原文），节点的
 * 证据是**结构化事实**（状态、原因、余量、Pod 密度）。把节点事实塞进
 * `log_lines` 会让模型按日志的读法去读它；把日志塞进节点的事实清单里
 * 一样会错。
 *
 * 而且节点的事实**由后端组装**（`/ai/nodes/context`）—— 前端不拼。前端
 * 拼的那份会与节点页看到的判定对不上，而那正是节点级提问的全部意义：
 * 读者看到的与模型看到的是同一件事。
 */
import { computed } from 'vue'
import { aiApi } from '@/api/endpoints'
import type { AIHistoryTurn, AIRetrievalIn } from '@/api/types'

/**
 * 面板在分析的**对象**是节点吗？
 *
 * 读的是 store 上的 `kind` —— 它在打开时就定了（`openNode` / `openAnalyze`）。
 */

export function useNodeTarget(pod: () => { kind?: string } | null) {
  const isNode = computed(() => pod()?.kind === 'node')

  /**
   * 提交一次节点提问。
   *
   * **不是流式的** —— 节点的事实清单是结构化的，答案通常不长，一次拿回
   * 完整答案比逐字写出更省事，也没有「写了一半」的中间态需要交代。
   *
   * 返回模型名，好让面板在答案下面写「谁答的、花了多久」。
   */
  async function submitNode(args: {
    cluster: string | null
    name: string
    providerId: number
    question: string
    signal?: AbortSignal
    history?: AIHistoryTurn[]
    retrieval?: AIRetrievalIn
  }): Promise<{
    answer: string
    model: string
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
    const res = await aiApi.analyzeNode(
      args.cluster,
      args.name,
      args.providerId,
      args.question,
      args.signal,
      args.history,
      args.retrieval,
    )
    return {
      answer: res.answer,
      model: res.model,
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

  return { isNode, submitNode }
}
