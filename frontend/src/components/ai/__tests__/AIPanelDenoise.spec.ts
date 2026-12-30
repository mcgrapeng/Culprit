/**
 * 降噪之后，引用角标与点击跳转都还得成立。
 *
 * 这是任务契约里单独点名的一条：「测试断言降噪后 citedExcerpt 仍能定位」。
 *
 * 场景：日志里有 3 行一模一样的 `boom`。服务端把它们折成一行
 * `boom  (x3)`，模型引用的就是它。客户端手里是原始的 3 行 —— 不把折叠
 * 重现出来，`aiCitations.ts` 的「整行精确相等」永远匹配不上，角标不出现，
 * 读者没有证据可点。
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

// 服务端发回来的 evidence 帧：折了 2 行，折在原下标 1（3 行）。
const COLLAPSED: [number, number][] = [[1, 3]]
const DENOISED_COUNT = 2

vi.mock('@/api/endpoints', () => ({
  aiApi: {
    listProviders: vi.fn(async () => [
      { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini', enabled: true },
    ]),
    analyze: vi.fn(),
    analyzeStream: vi.fn(async (...args: unknown[]) => {
      const onDelta = args[7] as ((text: string) => void) | undefined
      const onEvidence = args[11] as
        | ((info: {
            redactedCount: number
            maskedLines: Record<string, string>
            denoisedCount: number
            collapsed: [number, number][]
          }) => void)
        | undefined
      onEvidence?.({
        redactedCount: 0,
        maskedLines: {},
        denoisedCount: DENOISED_COUNT,
        collapsed: COLLAPSED,
      })
      onDelta?.('根因是这几行完全一样：`boom  (x3)`')
    }),
  },
  podsApi: {
    stats: vi.fn(async () => ({
      total_pods: 1, running: 1, pending: 0, failed: 0, succeeded: 0,
      warning_events: 0, nodes_ready: 1, nodes_total: 1, restart_top: [], recent_warns: [],
    })),
  },
}))

import AIPanel from '@/components/ai/AIPanel.vue'
import { aiApi } from '@/api/endpoints'
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'

const i18n = getI18n()

// 原日志：第二行起连续 3 行一样。
const CONTENT = [
  'line-0 plain start',
  'boom',
  'boom',
  'boom',
  'line-4 plain end',
].join('\n')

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

function analyzeButton(): HTMLButtonElement {
  const btn = Array.from(document.querySelectorAll('button'))
    .find((b) => b.textContent?.trim() === '分析')
  if (!btn) throw new Error('no analyze button in the DOM (still loading?)')
  return btn
}

describe('AIPanel — 降噪之后引用仍可定位', () => {
  it('模型引用的折叠行能得到角标', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    // 折叠后 `boom  (x3)` 是发出去的第 2 行（原下标 1，第 1 行是 plain start）
    // → L2。没有折叠重现，这一行永远匹配不上。
    expect(document.body.textContent).toMatch(/L2(?!\d)/)
  })

  it('点角标送回去的是**原始**那一行，不带 (x3) 标记', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    const badge = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === 'L2')
    expect(badge, 'the L2 badge should exist').toBeTruthy()
    badge!.click()
    await flushPromises()

    // 日志面板里是原始的 `boom` —— 送 `boom  (x3)` 过去找不到那一行。
    expect(store.citeLine).toBe('boom')
  })

  it('应用自己打印的 `  (xN)` 后缀不被当成折叠标记剥掉', async () => {
    // 一条**没有**被折叠的日志，内容恰好以 `  (x3)` 结尾 —— 这是应用自己的
    // 输出（重试计数之类），不是服务端加的标记。原样送回去才能定位到它。
    const store = useAiStore()
    const natural = 'retry budget exhausted  (x3)'
    ;(aiApi.analyzeStream as unknown as ReturnType<typeof vi.fn>).mockImplementationOnce(
      async (...args: unknown[]) => {
        const onDelta = args[7] as ((text: string) => void) | undefined
        const onEvidence = args[11] as ((info: {
          redactedCount: number
          maskedLines: Record<string, string>
          denoisedCount: number
          collapsed: [number, number][]
        }) => void) | undefined
        onEvidence?.({ redactedCount: 0, maskedLines: {}, denoisedCount: 0, collapsed: [] })
        onDelta?.(`根因是这行：\`${natural}\``)
      },
    )
    mountPanel()
    store.openAnalyze({
      namespace: 'default', name: 'p',
      logContent: ['plain start', natural, 'plain end'].join('\n'),
    })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    const badge = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === 'L2')
    expect(badge, 'the L2 badge should exist').toBeTruthy()
    badge!.click()
    await flushPromises()

    expect(store.citeLine).toBe(natural)
  })

  it('报出折掉了几行', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    expect(document.body.textContent).toContain('已折叠 2 行重复日志')
  })
})
