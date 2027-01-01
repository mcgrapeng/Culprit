/**
 * 聚合日志页的**实时跟读** —— 一个工作负载的多个 Pod，持续推送新增的行。
 *
 * ## 为什么单独一个 composable
 *
 * 快照那份（`logsApi.aggregate`）一次读回整条轴；读者盯着刚发生的崩溃看时，
 * 屏幕上那份永远是「打开那一刻」的 —— 只能反复点刷新，而刷新会让整条轴
 * 重排、滚动位置跳走。
 *
 * 这里补的是**增量**：一条 SSE 连接，后端给每个匹配到的 Pod 各跟一路，
 * 新行带归属推过来，前端并进已有轴。
 *
 * ## 三态纪律（与单 Pod 日志面板同一条）
 *
 * `streaming` / `connected` / `error` 三个事实分开：
 * - `streaming` = 这一路开着吗（读者按了暂停，就是没开）；
 * - `connected` = 后端真的送过东西（ping / log）—— 而不是 `new EventSource`
 *   没抛错就算连上了。握手被拒时 `readyState` 仍然是 CONNECTING，旧写法
 *   会让屏幕上的「实时」撒谎；
 * - `error` = 断开的原因（人话）。
 *
 * ## 断开后不自动重连
 *
 * 与单 Pod 面板不同：单 Pod 是「盯一个进程」，断了必须自己接上（凌晨三点
 * 不能等读者发现）。聚合这条路的半截轴已经有 `end` 帧与 `denied` 帧说清
 * 了发生了什么 —— 读者手动「刷新」会重读整条轴，比在半截之上续接更诚实
 * （续接会缺中间那段）。
 */
import { onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { logsApi } from '@/api/endpoints'
import type { AggregatedLineOut, AggregatedLogsOut } from '@/api/types'

export interface AggregatedStreamParams {
  cluster: string | null
  namespace: string
  name: string
  kind: string
  container?: string | null
  since?: string | null
  until?: string | null
  query?: string | null
  previous?: boolean
}

export interface UseAggregatedLogStreamOptions {
  /** 当前的轴（快照或已经并过新行的那份）—— 新行并进来要写回这里。 */
  data: Ref<AggregatedLogsOut | null>
  /** 读者要跟实时吗（`null` / 未给 = 不跟 —— 默认与快照同一条路）。 */
  enabled: Ref<boolean>
  /**
   * 当前跟读的参数；`null` = 还没有可跟的目标（无集群 / 无工作负载名）。
   *
   * 参数变了 = 换了一份证据（与快照同一条纪律：换目标/换窗口/换 `previous`
   * 都要重开流，而不是把新目标的日志续到旧轴上）。
   */
  params: Ref<AggregatedStreamParams | null>
  /** 一条新行离开缓冲前的净增上限（与快照的轴上限同一量级）。 */
  maxLines?: number
}

const DEFAULT_MAX_LINES = 5000

export function useAggregatedLogStream(opts: UseAggregatedLogStreamOptions) {
  const maxLines = opts.maxLines ?? DEFAULT_MAX_LINES

  /** 这一路开着吗。 */
  const streaming = ref(false)
  /** 后端真的送过东西吗（ping / log）。 */
  const connected = ref(false)
  /** 断开的原因（人话）—— `null` = 没有。 */
  const error = ref<string | null>(null)
  /** 这条流推来了多少行（读者能核对「流有没有在动」）。 */
  const received = ref(0)

  let es: EventSource | null = null
  let alive = true
  let gen = 0
  let lastKey = ''

  function close() {
    es?.close()
    es = null
    streaming.value = false
    connected.value = false
  }

  function resetCounters() {
    received.value = 0
    error.value = null
  }

  /**
   * 把推来的一批行并进轴，按时间重排，裁到上限。
   *
   * 时间戳字符串可直接比较（后端只给一种固定格式，与快照同一条约定）。
   * 同一行可能因为重连被推两次 —— 用 (timestamp, pod, container, content)
   * 去重，而不是覆盖：改判重会让「谁替换了谁」变得不可解释。
   */
  function merge(batch: AggregatedLineOut[]) {
    const cur = opts.data.value
    if (!cur) return
    if (!batch.length) return
    const curItems = cur.items ?? []
    const seen = new Set<string>()
    const key = (l: AggregatedLineOut) => `${l.timestamp}\u0000${l.pod}\u0000${l.container}\u0000${l.content}`
    const out: AggregatedLineOut[] = []
    for (const l of [...curItems, ...batch]) {
      const k = key(l)
      if (seen.has(k)) continue
      seen.add(k)
      out.push(l)
    }
    out.sort((a, b) => (a.timestamp < b.timestamp ? -1 : a.timestamp > b.timestamp ? 1 : 0))
    const kept = out.length > maxLines ? out.slice(-maxLines) : out
    opts.data.value = {
      ...cur,
      // `total` 是「符合条件且读到的行数」。流推来的新行也符合条件（服务端
      // 已按同一份查询筛过），所以跟着涨 —— 不涨的话副标题会说「显示 500 /
      // 共 500」而屏幕上是 520 行。
      total: cur.total + batch.filter((l) => !curItems.some(
        (i) => i.timestamp === l.timestamp && i.pod === l.pod
          && i.container === l.container && i.content === l.content,
      )).length,
      items: kept,
    }
    received.value += batch.length
  }

  function start() {
    const p = opts.params.value
    if (!alive || !opts.enabled.value || !p || !p.name || !p.cluster) {
      close()
      return
    }
    const key = JSON.stringify([p.cluster, p.namespace, p.kind, p.name,
      p.container ?? '', p.since ?? '', p.until ?? '', p.query ?? '', p.previous ?? false])
    if (key !== lastKey) {
      lastKey = key
      resetCounters()
    }
    const myGen = ++gen
    close()
    if (typeof EventSource === 'undefined') {
      // 嵌入式 webview / 严格 CSP：能看快照，不能跟尾。如实说，不假装连着。
      error.value = 'streamUnsupported'
      return
    }
    const url = logsApi.aggregateStreamUrl(p)
    es = new EventSource(url)
    streaming.value = true
    connected.value = false

    es.addEventListener('log', (e) => {
      if (!alive || myGen !== gen) return
      try {
        const batch = JSON.parse((e as MessageEvent).data) as AggregatedLineOut[] | undefined
        if (Array.isArray(batch)) merge(batch)
      } catch {
        // 坏帧：不崩，继续读下一帧。
      }
      connected.value = true
      error.value = null
    })
    es.addEventListener('ping', () => {
      if (!alive || myGen !== gen) return
      connected.value = true
      if (error.value) error.value = null
    })
    es.addEventListener('end', () => {
      if (!alive || myGen !== gen) return
      // 所有被跟的 Pod 都走了（或连接正常结束）：关掉，别让浏览器每 ~3s
      // 重连一次、把同一个结束再演一遍。
      close()
    })
    es.addEventListener('denied', () => {
      if (!alive || myGen !== gen) return
      error.value = 'forbidden'
      close()
    })
    es.addEventListener('error', () => {
      if (!alive || myGen !== gen) return
      // EventSource 自带重试；这里只在**确定**断了（CLOSED）时说清 ——
      // CONNECTING 时它还在重试，说「已断开」会闪。
      if (es?.readyState === 2) {
        error.value = 'disconnected'
        close()
      }
    })
  }

  watch(
    () => [opts.enabled.value, opts.params.value] as const,
    () => { start() },
  )

  onBeforeUnmount(() => {
    alive = false
    close()
  })

  return { streaming, connected, error, received, restart: start, close }
}
