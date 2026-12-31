/**
 * 遮蔽碰撞之后，角标不能给一个确定的错误行号。
 *
 * 两行不同的原文（`password=hunter2` 与 `password=s3cret`）被遮成同一行
 * `password=***`。模型引用的那句同时对应两个位置 —— 标成 L2 或 L3 都有
 * 一半概率是错的，比不给角标更危险（读者会以为那就是模型说的那行）。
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

// 两行不同的原文被服务端遮成了同一行。
const MASKED_LINES = {
  '1': 'line-1 password=*** rest of the line',
  '2': 'line-1 password=*** rest of the line',
}

vi.mock('@/api/endpoints', () => ({
  aiApi: {
    listProviders: vi.fn(async () => [
      { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini', enabled: true },
    ]),
    analyze: vi.fn(),
    analyzeStream: vi.fn(async (...args: unknown[]) => {
      const onDelta = args[7] as ((text: string) => void) | undefined
      const onEvidence = args[11] as
        | ((info: { redactedCount: number; maskedLines: Record<string, string> }) => void)
        | undefined
      onEvidence?.({ redactedCount: 2, maskedLines: MASKED_LINES })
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

const CONTENT = [
  'line-0 plain start',
  'line-1 password=hunter2 rest of the line',
  'line-1 password=s3cret rest of the line',
  'line-3 plain end',
].join('\n')

beforeEach(() => {
  setActivePinia(createPinia())
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
  localStorage.clear()
  document.body.innerHTML = ''
})

describe('AIPanel — 遮蔽碰撞不给错误行号', () => {
  it('两行原文被遮成同一行时，引用不给角标', async () => {
    const store = useAiStore()
    mount(AIPanel, {
      global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
      attachTo: document.body,
    })
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: CONTENT })
    await flushPromises()
    const btn = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '分析')
    if (!btn) throw new Error('no analyze button in the DOM (still loading?)')
    btn.click()
    await flushPromises()

    expect(document.body.textContent).not.toMatch(/L\d/)
    // 答案照常显示，引用原文也在。
    expect(document.body.textContent).toContain('line-1 password=*** rest of the line')
  })
})
