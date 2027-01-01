/**
 * 用量 —— 这次调用用了多少 token，读者要看得见（那是他花的钱）。
 *
 * 两条来源：
 *   - 非流式：`AIAnalyzeOut.input_tokens` / `output_tokens`（节点、资源两条路）；
 *   - 流式：`done` 之前的 `usage` 帧。
 *
 * **`null` = 没读到，绝不显示成 0。** 一个 0 是关于这次调用的一个断言，而
 * provider 可能根本不报（后端整帧不发）。所以没读到时这一项整项不出现。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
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
import { aiApi } from '@/api/endpoints'

const i18n = getI18n()
const enc = new TextEncoder()
const DONE = 'event: done\ndata: [DONE]\n\n'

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
  fetchMock = vi.fn(async () => sseResponse([DONE]) as unknown as Response)
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('XMLHttpRequest', undefined)
})

afterEach(() => vi.unstubAllGlobals())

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

// 与其它 AIPanel 用例同一写法：流式 delta 按帧合批，断言前等一帧。
// 不用 Promise.withResolvers —— tsconfig 的 lib 是 ES2022，它不在类型里。
function frame(): Promise<void> {
  return new Promise((resolve) => requestAnimationFrame(() => resolve()))
}

describe('AIPanel — 用量', () => {
  it('节点也是流式：usage 帧里的 token 数显示出来', async () => {
    // 节点这条以前是非流式（读 AIAnalyzeOut.input_tokens）—— 节点分析同样
    // 可能跑过后端硬超时，整包 JSON 意味着超时即全丢。现在与 Pod 事实那条
    // 路同一个 SSE 协议，用量走 `usage` 帧。
    fetchMock = vi.fn(async () => sseResponse([
      'event: delta\ndata: {"text":"the node is out of memory"}\n\n',
      'event: usage\ndata: {"input_tokens":1234,"output_tokens":56}\n\n',
      DONE,
    ]) as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)
    const store = useAiStore()
    mountPanel()
    store.openNode({ namespace: '', name: 'node-a', logContent: '', context: 'facts' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()

    expect(document.body.textContent).toContain('the node is out of memory')
    expect(document.body.textContent).toContain('输入 1,234 / 输出 56 tokens')
  })

  it('流式：usage 帧在 done 之前到达，数字显示出来', async () => {
    fetchMock = vi.fn(async () => sseResponse([
      'event: delta\ndata: {"text":"根因"}\n\n',
      'event: usage\ndata: {"input_tokens":321,"output_tokens":87}\n\n',
      DONE,
    ]) as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()

    expect(document.body.textContent).toContain('输入 321 / 输出 87 tokens')
  })

  it('usage 帧的某个字段是 null：那一侧说「未报告」，另一侧照常显示', async () => {
    fetchMock = vi.fn(async () => sseResponse([
      'event: delta\ndata: {"text":"根因"}\n\n',
      'event: usage\ndata: {"input_tokens":null,"output_tokens":87}\n\n',
      DONE,
    ]) as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()

    // 「0 tokens」是一个我们没有依据的断言 —— 绝不能显示。
    expect(document.body.textContent).not.toContain('0 tokens')
    expect(document.body.textContent).toContain('未报告')
    expect(document.body.textContent).toContain('输出 87 tokens')
  })

  it('provider 不报（整帧缺席）：用量整项不出现', async () => {
    fetchMock = vi.fn(async () => sseResponse([
      'event: delta\ndata: {"text":"根因"}\n\n',
      DONE,
    ]) as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({ namespace: 'default', name: 'p', logContent: 'a' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    await frame()

    expect(document.body.textContent).not.toContain('tokens')
    expect(document.body.textContent).not.toContain('未报告')
  })
})
