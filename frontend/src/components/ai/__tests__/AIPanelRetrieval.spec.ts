/**
 * 服务端取证：面板把「条件」交给后端，后端自己去集群取证据。
 *
 * 这些测试钉住的是**三条线**：
 *
 * 1. **默认关** —— 不打开取证控件，请求里**不能**有 `retrieval`。这是
 *    「行为与以前逐字不变」的唯一保证。
 * 2. **开了就真的发出去** —— 条件（查询、Pod、时间窗、命名空间）要完整
 *    地进请求，少一项就是后端按默认值去读了一个错的范围。
 * 3. **关掉之后** —— `retrieval` 不该再进请求。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return { ...actual, useRoute: () => ({ name: 'dashboard', query: {}, params: {} }) }
})

vi.mock('@/stores/cluster', () => {
  const obj = { activeCluster: 'demo-cluster', activeNamespace: 'default' }
  return { useClusterStore: () => obj }
})

vi.mock('@/api/endpoints', () => ({
  aiApi: {
    listProviders: vi.fn(async () => [
      { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini', enabled: true },
    ]),
    analyze: vi.fn(),
    analyzeStream: vi.fn(async (...args: unknown[]) => {
      const onDelta = args[7] as ((text: string) => void) | undefined
      onDelta?.('好的')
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
import { aiApi } from '@/api/endpoints'
import { getI18n } from '@/i18n'

const i18n = getI18n()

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

/** 打开面板并填好日志，停在「可以提问」的状态。 */
async function openPanel(logContent = 'line-1\nline-2') {
  const store = useAiStore()
  mountPanel()
  store.openAnalyze({ namespace: 'default', name: 'web-1', logContent })
  await flushPromises()
  return store
}

/** 取证开关按钮（面板里标题为「服务端取证」的那个）。 */
function retrievalToggle(): HTMLButtonElement {
  const btn = Array.from(document.querySelectorAll('button'))
    .find((b) => b.textContent?.includes('服务端取证'))
  if (!btn) throw new Error('no retrieval toggle in the DOM')
  return btn
}

/** 面板里的一个输入框（按 id 取）。 */
function field(id: string): HTMLInputElement {
  const el = document.querySelector(`#${id}`)
  if (!(el instanceof HTMLInputElement)) {
    throw new Error(`no input field #${id} in the DOM`)
  }
  return el
}

/** 往输入框里写值并触发 v-model 更新。 */
function type(fieldEl: HTMLInputElement, value: string): void {
  fieldEl.value = value
  fieldEl.dispatchEvent(new Event('input'))
}

/** 最近一次 analyzeStream 调用的最后一个参数（取证请求在那儿）。 */
function lastRetrieval(): unknown {
  const calls = (aiApi.analyzeStream as unknown as { mock: { calls: unknown[][] } }).mock.calls
  const last = calls[calls.length - 1]
  return last?.[last.length - 1]
}

describe('AIPanel — 服务端取证', () => {
  it('默认不发取证 —— 请求与以前逐字不变', async () => {
    await openPanel()
    analyzeButton().click()
    await flushPromises()

    expect(lastRetrieval()).toBeUndefined()
  })

  it('打开开关后能填条件', async () => {
    await openPanel()
    retrievalToggle().click()
    await flushPromises()

    expect(field('ai-retrieval-query'), 'query field should exist').toBeTruthy()
    expect(field('ai-retrieval-pod'), 'pod field should exist').toBeTruthy()
    expect(field('ai-retrieval-since'), 'since field should exist').toBeTruthy()
  })

  it('条件完整地进请求', async () => {
    await openPanel()
    retrievalToggle().click()
    await flushPromises()

    type(field('ai-retrieval-query'), 'level:err')
    type(field('ai-retrieval-pod'), 'web-2')
    type(field('ai-retrieval-since'), '2h')
    await flushPromises()

    analyzeButton().click()
    await flushPromises()

    expect(lastRetrieval()).toMatchObject({
      namespace: 'default',
      query: 'level:err',
      pod: 'web-2',
      since: '2h',
    })
  })

  it('关掉之后就不再发了', async () => {
    await openPanel()
    retrievalToggle().click()
    await flushPromises()
    retrievalToggle().click()
    await flushPromises()

    analyzeButton().click()
    await flushPromises()

    expect(lastRetrieval()).toBeUndefined()
  })

  it('取证的命名空间是当前上下文的那个', async () => {
    await openPanel()
    retrievalToggle().click()
    await flushPromises()

    analyzeButton().click()
    await flushPromises()

    expect(lastRetrieval()).toMatchObject({ namespace: 'default' })
  })
})
