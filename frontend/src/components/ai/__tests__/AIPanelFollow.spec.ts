/**
 * 答案流式长出来时，视线跟着走。
 *
 * ## 这个缺陷的活体
 *
 * AI 面板的答案是一段几十秒里不断变长的文本，而面板那块滚动区原来**完全
 * 没有跟随逻辑** —— `scrollTop` 一动不动。于是模型写出来的每一段都堆在折
 * 线以下：读者盯着一个不动的屏幕（只有一个「正在分析…」），直到流结束才
 * 发现下面已经有一整篇答案 —— 他必须手动一路拖到底。
 *
 * 而答案常常比面板高好几倍。**不滚到底就等于没读** —— 这个面板的主功能
 * （读一份分析）在默认状态下拿不到结果。
 *
 * 日志面板早就有同一套东西（auto-follow），但那里的读者住在日志尾部；这里
 * 的读者**不看日志**，他盯着的是答案，答案在下面长出来。所以同一套模型在这
 * 里更必要。
 *
 * ## 与日志面板的差别（所以这里少一样东西）
 *
 * 日志面板的尾部是**新日志到达**（另一批数据），所以它有「N 条新」的计数
 * 与跳转。这里的尾部是**同一段流的增量** —— 内容一直在屏上，读者知道还
 * 有多少，只是位置被拉上去了。所以这里只有一个「跳到最新」，没有计数。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return { ...actual, useRoute: () => ({ name: 'dashboard', query: {}, params: {} }) }
})

vi.mock('@/stores/cluster', () => {
  const obj: any = { activeCluster: 'demo-cluster', activeNamespace: 'default' }
  return { useClusterStore: () => obj }
})

vi.mock('@/api/endpoints', () => ({
  aiApi: {
    listProviders: vi.fn(async () => [
      { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini', enabled: true },
    ]),
    analyze: vi.fn(async () => ({ answer: 'ok', model: 'm', latency_ms: 1 })),
    analyzeStream: vi.fn(async () => {}),
  },
  podsApi: {
    stats: vi.fn(async () => ({
      total_pods: 1, running: 1, pending: 0, failed: 0, succeeded: 0,
      warning_events: 0, nodes_ready: 1, nodes_total: 1, restart_top: [], recent_warns: [],
    })),
  },
}))

import AIPanel from '@/components/ai/AIPanel.vue'
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'
import { aiApi } from '@/api/endpoints'

const i18n = getI18n()

/**
 * happy-dom 没有布局：`scrollHeight` 与 `clientHeight` 都是 0，于是每个滚
 * 动位置都读成「已经在底部」。
 *
 * 给滚动区一个真实尺寸，尾巴才在一个已知偏移上。
 */
const CLIENT_HEIGHT = 400
const SCROLL_HEIGHT = 2000
const TAIL = SCROLL_HEIGHT - CLIENT_HEIGHT

beforeEach(() => {
  setActivePinia(createPinia())
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
  localStorage.clear()
  document.body.innerHTML = ''
})

function mountPanel() {
  return mount(AIPanel, {
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
    attachTo: document.body,
  })
}

/** 面板里那块滚动区。 */
function scroller(): HTMLElement {
  const el = document.querySelector('.flex-1.overflow-auto') as HTMLElement | null
  if (!el) throw new Error('no scroller in the DOM')
  return el
}

/** 给滚动区一个真实尺寸（happy-dom 没有布局）。 */
function withLayout(el: HTMLElement): HTMLElement {
  Object.defineProperty(el, 'scrollHeight', { value: SCROLL_HEIGHT, configurable: true })
  Object.defineProperty(el, 'clientHeight', { value: CLIENT_HEIGHT, configurable: true })
  return el
}

/** 读者自己滚到某个位置。 */
function scrollTo(top: number): void {
  const el = withLayout(scroller())
  el.scrollTop = top
  el.dispatchEvent(new Event('scroll'))
}

/** 读者的滚轮手势在 happy-dom 里没有默认行为，只能手工派发。 */
function readerScroll(top: number): void {
  scrollTo(top)
}

/** 一帧。跟随是按帧合批的，所以断言之前要等一帧。 */
function frame(): Promise<void> {
  return new Promise((resolve) => requestAnimationFrame(() => resolve()))
}

/** 「跳到最新」按钮。 */
function jumpButton(): HTMLButtonElement | null {
  return Array.from(document.querySelectorAll('button'))
    .find((b) => b.textContent?.trim() === '跳到最新') ?? null
}
/**
 * 打开面板并让答案流起来。
 *
 * `onDelta` 由测试自己调用 —— 流式答案是「内容一段段长出来」，而缺陷正是
 * 「长出来的时候视线不动」。
 *
 * 返回的是一个**转发函数**而不是 `onDelta` 本身：mock 实现要等提交之后
 * 才被调用，那时 `onDelta` 才拿到值 —— 直接返回变量会得到 undefined。
 *
 * **布局在这里就定下来**（而不是等答案开始流了才定）：跟随计算的是「离底
 * 部多远」，而那个数要有一个真的尺寸才有意义。happy-dom 里 `scrollHeight`
 * 与 `clientHeight` 都是 0 —— 若那时才定义，跟随会把读者带到一个假的位置
 * 上，而读者往上滚的那一下也就算不出「往上滚」。
 */
async function openStreaming(): Promise<(text: string) => void> {
  let onDelta: ((t: string) => void) | null = null
  ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
    (...args: unknown[]) => {
      onDelta = args[7] as (t: string) => void
      return new Promise(() => {})   // 永远不结束：流还在飞
    },
  )
  const store = useAiStore()
  mountPanel()
  store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
  await flushPromises()
  withLayout(scroller())
  return (text: string) => {
    if (!onDelta) throw new Error('the stream has not started yet')
    onDelta(text)
  }
}

/** 提交，让流跑起来。 */
async function submit(): Promise<void> {
  const btn = Array.from(document.querySelectorAll('button'))
    .find((b) => b.textContent?.trim() === '分析')
  if (!btn) throw new Error('no analyze button in the DOM')
  btn.click()
  await flushPromises()
}

describe('AIPanel — 答案长出来时视线跟着走', () => {
  it('流式答案把内容撑高时，滚动位置跟到底部', async () => {
    const onDelta = await openStreaming()
    await submit()
    await frame()

    const el = withLayout(scroller())
    // 起点在顶部（读者刚打开面板，什么都还没看）。
    el.scrollTop = 0
    el.dispatchEvent(new Event('scroll'))
    await frame()

    // 答案长出一大段 —— 内容变高。
    onDelta('x'.repeat(5000))
    await flushPromises()
    await frame()
    await frame()

    // 视线必须跟到底：新写出来的那段在底部，不跟着就看不见。
    expect(el.scrollTop).toBe(TAIL)
  })

  it('读者自己往上滚了之后，跟随断开 —— 内容继续长但不再抢他的位置', async () => {
    const onDelta = await openStreaming()
    await submit()
    await frame()

    const el = withLayout(scroller())
    // 先让答案长出一段 —— 跟随把读者带到底（真实场景的开头就是这样）。
    onDelta('x'.repeat(5000))
    await flushPromises()
    await frame()
    await frame()
    expect(el.scrollTop).toBe(TAIL)

    // 读者滚回上面去读某一段。
    readerScroll(300)
    await frame()

    // 内容又长了一段。
    onDelta('y'.repeat(5000))
    await flushPromises()
    await frame()
    await frame()

    // 读者的位置必须留着 —— 他在读上面那一段，把它拽到底下是抢注意力。
    expect(el.scrollTop).toBe(300)
  })

  it('断开时给出「跳到最新」的出口', async () => {
    const onDelta = await openStreaming()
    await submit()
    await frame()

    // 先让跟随把读者带到底（真实场景的开头）。
    onDelta('x'.repeat(5000))
    await flushPromises()
    await frame()
    await frame()

    expect(jumpButton(), '跟着的时候不该出现这个按钮 —— 它是点不动的噪音').toBeNull()

    readerScroll(300)
    await frame()

    const btn = jumpButton()
    expect(btn, '读者滚走了却没给出口 —— 他回不去正在写的那一段').not.toBeNull()

    // 点它：回到正在写的那一段。
    btn!.click()
    await frame()
    expect(withLayout(scroller()).scrollTop).toBe(TAIL)
  })

  it('读者自己滚回底部，跟随重新接上，按钮消失', async () => {
    const onDelta = await openStreaming()
    await submit()
    await frame()

    // 先让跟随把读者带到底。
    onDelta('x'.repeat(5000))
    await flushPromises()
    await frame()
    await frame()

    readerScroll(300)
    await frame()
    expect(jumpButton()).not.toBeNull()

    // 读者自己滚回底部 —— 他想继续跟着看。
    readerScroll(TAIL)
    await frame()
    expect(jumpButton(), '读者回到底部了，按钮该消失').toBeNull()

    // 跟随接上了：内容再长，视线跟着走。
    onDelta('z'.repeat(5000))
    await flushPromises()
    await frame()
    await frame()
    expect(withLayout(scroller()).scrollTop).toBe(TAIL)
  })

  it('还回来的上一条答案不出现「跳到最新」—— 它不再长了，没有「最新」可跳', async () => {
    const store = useAiStore()
    // 第一条答案：让面板记住它。
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementation(
      (...args: unknown[]) => {
        const onDelta = args[7] as (t: string) => void
        onDelta('第一段答案')
        return Promise.resolve()
      },
    )
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    await submit()
    await frame()
    expect(document.body.textContent).toContain('第一段答案')

    // 关掉面板再打开 —— 面板还回上一条答案。
    store.close()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'c\nd' })
    await flushPromises()
    await frame()
    expect(document.body.textContent).toContain('这是上一次提问的答案')

    // 还回来的那条不参与跟随，所以这个按钮没有意义。
    expect(jumpButton(), '还回来的上一条答案不是正在长的那份，不该给「跳到最新」').toBeNull()
  })
})
