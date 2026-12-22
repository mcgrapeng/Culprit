/**
 * 工作负载目标在面板上的三件事：
 *
 * 1. 请求体里带 `target_kind` —— 不带，后端会把这几个副本的行写成 `# Pod:`；
 * 2. Pod 目标照旧不带（JSON 里根本没有这个键）—— 那是用得最多的一条路；
 * 3. 标题与数据流向披露说的是**几个 Pod 的行**，不是「Pod 的日志片段」——
 *    披露说一种而实发另一种，是关于数据流向的假话。
 *
 * 这里用**真实的 `aiApi.analyzeStream` + 桩 fetch**，断言的是**发出去的
 * JSON 请求体**（而不是 mock 函数的参数）：`target_kind` 是否真进了 JSON、
 * 以及 `log_lines` 是否真带着 `[pod/container]` 前缀 —— 那两件事都发生在
 * 序列化那一步，mock 掉 aiApi 就看不见。
 *
 * 摘录档位 / 范围 / 引用角标那些不需要新的契约：行前缀就在 live 的
 * `logContent` 里，`indexExcerpt` 整行精确匹配照旧成立。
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
      // 只有 provider 列表是桩：请求那一段走真实的 analyzeStream。
      listProviders: vi.fn(async () => [
        { id: 1, name: 'OpenAI', provider: 'openai', model: 'gpt-4o-mini', enabled: true },
      ]),
    },
  }
})

import AIPanel from '@/components/ai/AIPanel.vue'
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'

const i18n = getI18n()
const enc = new TextEncoder()
const DONE = 'event: done\ndata: [DONE]\n\n'

/** 一个吐一帧 `done` 就结束的假 fetch Response（同 api/__tests__/aiStream.spec.ts）。 */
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

/** 发出去的那个 JSON 请求体（真实 serialize 之后的样子）。 */
function sentBody(): Record<string, unknown> {
  const call = fetchMock.mock.calls.at(-1) as unknown as [string, RequestInit] | undefined
  if (!call) throw new Error('fetch was never called')
  return JSON.parse(call[1].body as string)
}

describe('AIPanel — 尾部窗口省略声明', () => {
  it('筛选出 600 行只发最后 500 行时，scope 带 window=last:500/600，不把末尾当成全部', async () => {
    localStorage.setItem('culprit:ai-excerpt-lines', '500')
    const store = useAiStore()
    mountPanel()
    const lines = Array.from({ length: 600 }, (_, i) => `line-${i}`)
    store.openAnalyze({
      namespace: 'default', name: 'web',
      logContent: lines.join('\n'),
      scope: 'filtered=600/600',
    })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    const body = sentBody()
    expect(body.log_lines).toHaveLength(500)
    expect((body.log_lines as string[])[0]).toBe('line-100')
    expect(String(body.scope)).toContain('window=last:500/600')
  })
})

describe('AIPanel — 工作负载目标', () => {
  it('工作负载请求的 JSON 体带 target_kind，行带 [pod/container] 前缀', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({
      kind: 'workload',
      workloadKind: 'Deployment',
      namespace: 'default', name: 'web',
      // 聚合页就是这样拼的：每行带归属前缀。
      logContent: '[web-1/app] boom\n[web-2/app] bang',
    })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    const body = sentBody()
    expect(body.target_kind).toBe('Deployment')
    // 模型看到的那几行必须真带着归属 —— 后端 prompt 说的就是这个前缀。
    expect(body.log_lines).toEqual(['[web-1/app] boom', '[web-2/app] bang'])
  })

  it('Pod 目标的 JSON 体里没有 target_kind 这个键', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({
      namespace: 'default', name: 'web-0',
      logContent: 'boom',
    })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    const body = sentBody()
    expect('target_kind' in body).toBe(false)
    expect(body.log_lines).toEqual(['boom'])
  })

  it('工作负载目标却没给 workloadKind：拒绝发请求，不默默按 Pod 那一档发', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({
      kind: 'workload',
      // 缺 workloadKind —— 漏传的话后端会把 prompt 头写成 `# Pod: ns/web`。
      namespace: 'default', name: 'web',
      logContent: '[web-1/app] boom',
    })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()

    expect(fetchMock).not.toHaveBeenCalled()
    expect(document.body.textContent).toContain('分析失败')
    // 重试也是空头承诺：runRequest 每次都拒绝发，按钮不能给。
    expect(document.body.textContent).not.toContain('重试')
  })

  it('标题与描述说的是工作负载，不是「AI 日志分析」', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({
      kind: 'workload', workloadKind: 'Deployment',
      namespace: 'default', name: 'web',
      logContent: '[web-1/app] boom',
    })
    await flushPromises()
    expect(document.body.textContent).toContain('AI 工作负载日志分析')
    expect(document.body.textContent).not.toContain('AI 日志分析')
  })

  it('数据流向披露说「可能来自多个 Pod」并点出 [pod/container] 前缀', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({
      kind: 'workload', workloadKind: 'Deployment',
      namespace: 'default', name: 'web',
      logContent: '[web-1/app] boom',
    })
    await flushPromises()
    // 「可能」而不是「多个」：单副本或 Pod 芯片筛后其实只发一个 Pod 的行。
    expect(document.body.textContent).toContain('可能来自多个 Pod 的日志行')
    expect(document.body.textContent).toContain('[pod/container]')
    // 不能还说成「Pod 的日志片段」—— 那是关于数据流向的假话。
    expect(document.body.textContent).not.toContain('这会把 Pod 的日志片段发给')
  })

  it('工作负载目标筛到 0 行（logContent 为空）：面板说 0 行，提交按钮禁用', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({
      kind: 'workload', workloadKind: 'Deployment',
      namespace: 'default', name: 'web',
      logContent: '',
      scope: 'filtered=0/2',
    })
    await flushPromises()
    // `''.split('\n')` 是 `['']` —— 不特判会把 0 行写成「最近 1 行」。
    expect(document.body.textContent).toContain('最近 0 行')
    expect(document.body.textContent).not.toContain('最近 1 行')
    expect(analyzeButton().disabled).toBe(true)
  })

  it('Pod 目标的披露与标题照旧（没被工作负载那套话术污染）', async () => {
    const store = useAiStore()
    mountPanel()
    store.openAnalyze({
      namespace: 'default', name: 'web-0',
      logContent: 'boom',
    })
    await flushPromises()
    expect(document.body.textContent).toContain('AI 日志分析')
    expect(document.body.textContent).toContain('这会把 Pod 的日志片段发给')
    expect(document.body.textContent).not.toContain('AI 工作负载日志分析')
  })
})
