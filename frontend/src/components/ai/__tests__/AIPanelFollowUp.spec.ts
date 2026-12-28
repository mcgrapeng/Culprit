/**
 * Follow-up questions keep the same on-screen conversation, send bounded
 * history with the new question, and never leak history into another target.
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
    analyze: vi.fn(),
    analyzeStream: vi.fn(async () => {}),
    analyzeNode: vi.fn(async () => ({ answer: 'node answer', model: 'm', latency_ms: 1 })),
    analyzeResource: vi.fn(async () => ({ answer: 'res answer', model: 'm', latency_ms: 1 })),
  },
}))

import AIPanel from '@/components/ai/AIPanel.vue'
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'
import { aiApi } from '@/api/endpoints'

const i18n = getI18n()

beforeEach(() => {
  setActivePinia(createPinia())
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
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
  if (!btn) throw new Error('no analyze button in the DOM')
  return btn
}

function questionInput(): HTMLTextAreaElement {
  const el = document.querySelector('#ai-analyze-question') as HTMLTextAreaElement | null
  if (!el) throw new Error('no question box in the DOM')
  return el
}

function frame(): Promise<void> {
  return new Promise((resolve) => requestAnimationFrame(() => resolve()))
}

async function ask(text: string) {
  const input = questionInput()
  input.value = text
  input.dispatchEvent(new Event('input'))
  await flushPromises()
  analyzeButton().click()
  await flushPromises()
  await frame()
}

describe('AIPanel follow-up turns', () => {
  it('sends earlier Q/A as history and renders the earlier turn', async () => {
    const store = useAiStore()
    let call = 0
    const streamMock = (aiApi.analyzeStream as unknown as {
      mockImplementation: (fn: (...args: unknown[]) => Promise<void>) => void
    })
    streamMock.mockImplementation(async (...args: unknown[]) => {
      const onDelta = args[7] as (t: string) => void
      call++
      onDelta(call === 1 ? '第一轮答案' : '第二轮答案')
    })
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    await ask('第一问')
    expect(document.body.textContent).toContain('第一轮答案')

    await ask('第二问')
    const calls = (aiApi.analyzeStream as unknown as {
      mock: { calls: unknown[][] }
    }).mock.calls
    expect(calls).toHaveLength(2)
    expect(calls[1][5]).toBe('第二问')
    expect(calls[1][14]).toEqual([{ question: '第一问', answer: '第一轮答案' }])
    // Earlier turn is visible above the new answer.
    expect(document.body.textContent).toContain('第 1 轮：第一问')
    expect(document.body.textContent).toContain('第一轮答案')
    expect(document.body.textContent).toContain('第二轮答案')
  })

  it('clears history on 新问题 and on switching target', async () => {
    const store = useAiStore()
    const streamMock = (aiApi.analyzeStream as unknown as {
      mockImplementation: (fn: (...args: unknown[]) => Promise<void>) => void
    })
    streamMock.mockImplementation(async (...args: unknown[]) => {
      const onDelta = args[7] as (t: string) => void
      onDelta('答案')
    })
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    await ask('第一问')

    const fresh = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '新问题') as HTMLButtonElement
    fresh.click()
    await flushPromises()
    expect(document.body.textContent).not.toContain('第 1 轮')
    await ask('重新问')
    const calls = (aiApi.analyzeStream as unknown as {
      mock: { calls: unknown[][] }
    }).mock.calls
    expect(calls.at(-1)![14]).toEqual([])

    // Answer once on p, then switch to q: no history leaks to q.
    store.close()
    store.openAnalyze({ namespace: 'default', name: 'q', logContent: 'a\nb' })
    await flushPromises()
    await ask('q 的问题')
    expect(calls.at(-1)![2]).toBe('q')
    expect(calls.at(-1)![14]).toEqual([])
  })

  it('重开面板恢复上一条答案时，也恢复之前的轮次记忆', async () => {
    const store = useAiStore()
    let call = 0
    const streamMock = (aiApi.analyzeStream as unknown as {
      mockImplementation: (fn: (...args: unknown[]) => Promise<void>) => void
    })
    streamMock.mockImplementation(async (...args: unknown[]) => {
      const onDelta = args[7] as (t: string) => void
      call++
      onDelta(call === 1 ? '第一轮答案' : call === 2 ? '第二轮答案' : '第三轮答案')
    })
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    await ask('第一问')
    await ask('第二问')

    // Close and reopen the same target: the restored exchange must carry the
    // earlier turns so a follow-up keeps the same conversation context.
    store.close()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a\nb' })
    await flushPromises()
    await ask('第三问')

    const calls = vi.mocked(aiApi.analyzeStream).mock.calls
    expect(calls.at(-1)![14]).toEqual([
      { question: '第一问', answer: '第一轮答案' },
      { question: '第二问', answer: '第二轮答案' },
    ])
  })
})
