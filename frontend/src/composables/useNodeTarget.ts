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
import { aiApi, type AnalyzeEvidence, type StreamUsage } from '@/api/endpoints'
import type { AIHistoryTurn, AIRetrievalIn } from '@/api/types'

/**
 * 面板在分析的**对象**是节点吗？
 *
 * 读的是 store 上的 `kind` —— 它在打开时就定了（`openNode` / `openAnalyze`）。
 */

export function useNodeTarget(pod: () => { kind?: string } | null) {
  const isNode = computed(() => pod()?.kind === 'node')

  /**
   * 提交一次节点提问（**流式**）。
   *
   * 与 Pod 事实那条路同一条纪律：证据由后端读集群组装，客户端一个字节的
   * 证据都不发。流式是因为一次节点分析同样可能跑过后端的硬超时 —— 整包
   * JSON 意味着超时即全丢，流式至少保住已写出的部分。
   */
  async function submitNode(args: {
    cluster: string | null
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
    await aiApi.analyzeNodeStream(
      args.cluster,
      args.name,
      args.providerId,
      args.question,
      args.onDelta,
      args.signal,
      args.onEvidence,
      args.history,
      args.onUsage,
      args.onTruncated,
      args.retrieval,
      args.scope,
    )
  }

  return { isNode, submitNode }
}
