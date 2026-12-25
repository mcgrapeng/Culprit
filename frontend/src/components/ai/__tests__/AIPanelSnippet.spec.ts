/**
 * 粘贴片段目标：走 /ai/analyze-snippet/stream（不是 Pod 路由），
 * 标题与披露说的是「粘贴的片段」而不是某个 Pod 的日志。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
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
vi.mock('@/api/endpoints', async (orig) => {
  const actual = await orig<typeof import('@/api/endpoints')>()
  return {
    ...actual,
    aiApi: {
      ...actual.aiApi,
      listProviders: vi.fn(async () => [
        { id: 1, name: 'Local Ollama', provider: 'ollama', model: 'qwen2.5', enabled: true },
      ]),
    },
  }
})

import AIPanel from '@/components/ai/AIPanel.vue'
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'

const i18n = getI18n()
const enc = new TextEncoder()

function sseResponse(frames: string[]) {
  let i = 0
  return {
    ok: true,
    status: 200,
    json: async () => ({}),
    body: {
      getReader: () => ({
        read: async () =>
          i < frames.length
            ? { done: false, value: enc.encode(frames[i++]) }
            : { done: true, value: undefined },
        releaseLock: () => {},
      }),
    },
  }
}

let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  setActivePinia(createPinia())
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
  localStorage.clear()
  document.body.innerHTML = ''
  fetchMock = vi.fn(async () =>
    sseResponse([
      'event: evidence\ndata: {"redacted_count":1,"masked_lines":{},"denoised_count":0,"collapsed":[],"budget_dropped":3}\n\n',
      'event: delta\ndata: {"text":"根因"}\n\n',
      'event: done\ndata: [DONE]\n\n',
    ]) as unknown as Response,
  )
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => vi.unstubAllGlobals())

function mountPanel() {
  return mount(AIPanel, {
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
    attachTo: document.body,
  })
}

describe('AIPanel — 粘贴片段', () => {
  it('走 analyze-snippet 路由并发 log_lines，不碰 Pod 路由', async () => {
    const store = useAiStore()
    mountPanel()
    store.openSnippet({ logContent: 'ERROR boom\ntoken=secret123', scope: 'source=pasted lines=2' })
    await flushPromises()

    const btn = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '分析') as HTMLButtonElement | undefined
    expect(btn).toBeTruthy()
    btn!.click()
    await flushPromises()

    const url = fetchMock.mock.calls.at(-1)![0] as string
    expect(url).toBe('/api/v1/ai/analyze-snippet/stream')
    const body = JSON.parse(fetchMock.mock.calls.at(-1)![1].body as string)
    expect(body.log_lines).toEqual(['ERROR boom', 'token=secret123'])
    expect(body.scope).toBe('source=pasted lines=2')
  })

  it('预算裁掉的量在答案下方报出来', async () => {
    const store = useAiStore()
    mountPanel()
    store.openSnippet({ logContent: 'ERROR boom' })
    await flushPromises()
    const btn = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '分析') as HTMLButtonElement
    btn.click()
    await flushPromises()

    expect(document.body.textContent).toContain('证据预算')
    expect(document.body.textContent).toContain('3')
  })

  it('标题说粘贴片段，不说 Pod 日志分析', async () => {
    const store = useAiStore()
    mountPanel()
    store.openSnippet({ logContent: 'ERROR boom' })
    await flushPromises()
    expect(document.body.textContent).toContain('粘贴片段')
    expect(document.body.textContent).not.toContain('AI 日志分析')
  })
})
