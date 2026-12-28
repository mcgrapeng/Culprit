/**
 * Pod 级**服务端事实**通路。
 *
 * 三件事必须成立：
 *
 * 1. 走 `/ai/pods/{ns}/{name}/stream`，body 里**只有** provider_id /
 *    question / scope / history —— 后端把客户端传来的 `log_lines` /
 *    `context` / `target_kind` 一个字节都不进提示词，所以这里一个都不能发；
 * 2. 面板上**没有日志摘录档位，也没有伪造的预览**：证据在提交那一刻才由
 *    后端读集群组装，摆一个「打开时的快照」会与它提交时读到的事实对不上；
 * 3. 读不到就说读不到（403 / 404 如实报），**不能**因为本地没有证据就把按钮
 *    禁成「这个 Pod 没有可问的东西」—— 那是把「读不到」渲染成「没有」。
 *
 * 这里用**真实的 `aiApi.analyzePodStream` + 桩 fetch**，断言的是**发出去的
 * JSON 请求体**：mock 掉 aiApi 就看不见有没有偷带 context。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return { ...actual, useRoute: () => ({ name: 'pods', query: {}, params: {} }) }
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
      // Pod 日志那条路绝不能被这条路碰。
      analyzeStream: vi.fn(),
    },
  }
})

import AIPanel from '@/components/ai/AIPanel.vue'
import { useAiStore } from '@/stores/ai'
import { getI18n } from '@/i18n'
import { aiApi } from '@/api/endpoints'

const i18n = getI18n()
const enc = new TextEncoder()
const DELTA = 'event: delta\ndata: {"text":"它一直在 CrashLoopBackOff"}\n\n'
const DONE = 'event: done\ndata: [DONE]\n\n'

function sseResponse(frames: string[], status = 200, body: unknown = {}) {
  let i = 0
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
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
  fetchMock = vi.fn(async () => sseResponse([DELTA, DONE]) as unknown as Response)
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

/** 一帧过去：流式 delta 按帧合批，断言之前要等它 flush。 */
function frame(): Promise<void> {
  return new Promise((resolve) => requestAnimationFrame(() => resolve()))
}

function lastRequestBody(): Record<string, unknown> {
  const call = fetchMock.mock.calls.at(-1) as unknown as [string, RequestInit]
  return JSON.parse(call[1].body as string) as Record<string, unknown>
}

describe('AIPanel — Pod 服务端事实通路', () => {
  it('走 /ai/pods/.../stream，body 里没有 context / log_lines / target_kind', async () => {
    const store = useAiStore()
    const w = mountPanel()
    store.openPodFacts({ namespace: 'default', name: 'web-0' })
    await flushPromises()

    expect(document.body.textContent).toContain('AI Pod 状态诊断')
    // 没有日志摘录档位：这条路的证据不是日志行。
    expect(document.body.textContent).not.toContain('日志片段')
    // 也不摆一个「打开时的快照」—— 证据在提交那一刻才读。
    expect(document.body.textContent).toContain('这份证据在提问那一刻才由后端从集群读取')
    // 数据流向说的是后端读出来的 Pod 事实，不是「读者粘贴的文本」。
    expect(document.body.textContent).toContain('由后端实时读取的这个 Pod 的事实')

    analyzeButton().click()
    await flushPromises()
    await frame()

    const [url] = fetchMock.mock.calls.at(-1) as unknown as [string]
    expect(url).toContain('/api/v1/ai/pods/default/web-0/stream')
    expect(url).toContain('context=demo-cluster')
    const body = lastRequestBody()
    expect(body.provider_id).toBe(1)
    expect(body.scope).toBeUndefined()
    expect('context' in body).toBe(false)
    expect('log_lines' in body).toBe(false)
    expect('target_kind' in body).toBe(false)
    expect('context_is_user_supplied' in body).toBe(false)
    expect(document.body.textContent).toContain('它一直在 CrashLoopBackOff')
    expect(aiApi.analyzeStream).not.toHaveBeenCalled()
    w.unmount()
  })

  it('scope 与问题随请求发出', async () => {
    const store = useAiStore()
    mountPanel()
    store.openPodFacts({
      namespace: 'prod', name: 'api-7', question: '为什么一直在重启？',
      scope: 'evidence=pod-facts+events',
    })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    const body = lastRequestBody()
    expect(body.question).toBe('为什么一直在重启？')
    expect(body.scope).toBe('evidence=pod-facts+events')
  })

  it('本地没有证据也能提交 —— 「读不到」由后端答，不由界面假造', async () => {
    const store = useAiStore()
    mountPanel()
    store.openPodFacts({ namespace: 'default', name: 'web-0' })
    await flushPromises()
    // 这条路没有 logContent 也没有 context：按钮**不能**因此禁用 ——
    // 那等于把「还没读」渲染成「没有」。
    expect(analyzeButton().disabled).toBe(false)
  })

  it('Pod 读不到（403）：如实报权限，不说「这个 Pod 没有问题」', async () => {
    fetchMock = vi.fn(async () => sseResponse([], 403, {
      detail: { code: 'forbidden', permission: 'pods.read', message: '没有读取该 Pod 的权限' },
    }) as unknown as Response)
    vi.stubGlobal('fetch', fetchMock)
    const store = useAiStore()
    mountPanel()
    store.openPodFacts({ namespace: 'default', name: 'web-0' })
    await flushPromises()
    analyzeButton().click()
    await flushPromises()
    expect(document.body.textContent).toContain('集群拒绝')
    // 权限名由后端 message 里那句话带出来；`askAdmin` 只陈述「集群拒绝了这次
    // 读取」，不拼权限字符串。这里断言拒绝的原因被如实报出来，而不是「没有」。
    expect(document.body.textContent).toContain('没有读取该 Pod 的权限')
    expect(document.body.textContent).not.toContain('没有可问')
    // 权限拒绝不给「重试」—— 重试不会授予权限。
    expect(Array.from(document.querySelectorAll('button'))
      .some((b) => b.textContent?.trim() === '重试')).toBe(false)
  })

  it('日志筛选的刷新不会把 Pod 事实那份证据覆盖成日志行', () => {
    const store = useAiStore()
    store.openPodFacts({ namespace: 'default', name: 'web-0', scope: 'evidence=pod-facts' })
    store.refreshAnalyzeSource('default', 'web-0', '2026-01-01 [error] [app] boom', 'filtered=1/1')
    // 事实清单是后端组装的，日志面板一刷新就把它换掉，发出去的就成了另一份证据。
    expect(store.pod?.logContent).toBe('')
    expect(store.pod?.scope).toBe('evidence=pod-facts')
  })
})
