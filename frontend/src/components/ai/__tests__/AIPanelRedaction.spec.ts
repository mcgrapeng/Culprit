/**
 * 遮蔽对界面的两个后果 —— 它们都是真后果，不是装饰。
 *
 * 一、**引用角标**。模型引用的是**遮蔽后**的那一行，而 `aiCitations.ts` 靠
 *     「整行精确相等」把引用挂到行号上。不把遮蔽过的行换成模型看到的样子，
 *     带凭据的日志行就永远得不到角标 —— 而那恰好是生产环境里最需要定位的行。
 *
 * 二、**点击跳转**。角标认的是模型引用的那句（遮蔽后的），而日志面板里只有
 *     原文。直接拿遮蔽后的文本去 `revealLine`，一行都找不到。
 *
 * 三、**报数**。读者问的从来不是「有没有遮蔽」，而是「遮蔽了什么」。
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

// 服务端在流开始前发的 `evidence` 帧：哪几行被遮蔽、共遮蔽了几处。
const MASKED_LINES = { '1': 'line-1 password=*** rest of the line' }
const REDACTED_COUNT = 1

vi.mock('@/api/endpoints', () => ({
  aiApi: {
    listProviders: vi.fn(async () => [
      { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini', enabled: true },
    ]),
    analyze: vi.fn(),
    // 答案里逐字引用**遮蔽后**的那一行 —— 这正是模型看到的东西。
    analyzeStream: vi.fn(async (...args: unknown[]) => {
      const onDelta = args[7] as ((text: string) => void) | undefined
      const onEvidence = args[11] as
        | ((info: { redactedCount: number; maskedLines: Record<string, string> }) => void)
        | undefined
      onEvidence?.({ redactedCount: REDACTED_COUNT, maskedLines: MASKED_LINES })
      onDelta?.('根因是口令出现在日志里：`line-1 password=*** rest of the line`')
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
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'

const i18n = getI18n()

// 第二行（index 1）带着一个口令 —— 服务端把它换成了 ***。
const CONTENT = [
  'line-0 plain start',
  'line-1 password=hunter2 rest of the line',
  'line-2 plain end',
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

describe('AIPanel — 遮蔽之后界面还说真话', () => {
  it('模型引用的那一行（遮蔽后的）能得到角标', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    // L2：index 1 → 第 2 行。没有 evidence 帧的话这一行永远匹配不上
    // （索引里是 `password=hunter2`，模型引用的却是 `password=***`）。
    expect(document.body.textContent).toMatch(/L2(?!\d)/)
  })

  it('报出遮蔽了几处', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    expect(document.body.textContent).toContain('已遮蔽 1 处疑似凭据')
  })

  it('点角标送回去的是**原始**那一行，不是遮蔽后的', async () => {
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

    // 日志面板里只有原文 —— 送遮蔽后的文本过去，一行都找不到。
    expect(store.citeLine).toBe('line-1 password=hunter2 rest of the line')
  })

  it('事前就说清会遮蔽什么（读者按「分析」之前）', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()

    // 还没点「分析」—— 这句话必须已经在屏幕上。
    expect(document.body.textContent).toContain('***')
    expect(document.body.textContent).toMatch(/凭据|口令|token/)
  })
})
