import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return { ...actual, useRoute: () => ({ name: 'services', query: {}, params: {} }) }
})
vi.mock('@/stores/cluster', () => {
  const obj = { activeCluster: 'demo-cluster', activeNamespace: 'prod' }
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

let http: ReturnType<typeof vi.fn>

beforeEach(() => {
  setActivePinia(createPinia())
  getI18n().global.locale.value = 'zh-CN'
  localStorage.clear()
  document.body.innerHTML = ''
  http = vi.fn(async (url: string) => ({
    ok: true,
    status: 200,
    json: async () => {
      if (String(url).includes('/ai/resources/')) {
        return { answer: 'selector 与 Pod 标签不匹配', model: 'qwen2.5', latency_ms: 12 }
      }
      return {}
    },
    body: null,
    headers: { get: () => 'application/json' },
  }))
  vi.stubGlobal('fetch', http)
  vi.stubGlobal('XMLHttpRequest', undefined)
})

afterEach(() => vi.unstubAllGlobals())

describe('AIPanel — 跨资源诊断目标', () => {
  it('展示服务端事实、如实披露数据流向，提交调 POST /ai/resources/... 且不伪造 context', async () => {
    // mock analyzeResource 走 http.post —— 直接 spy 最干净，同时断言 body。
    const { aiApi } = await import('@/api/endpoints')
    const spy = vi.spyOn(aiApi, 'analyzeResource').mockResolvedValue({
      answer: 'selector 与 Pod 标签不匹配', model: 'qwen2.5', latency_ms: 12,
      input_tokens: 100, output_tokens: 30, redacted_count: 0, denoised_count: 0,
      budget_dropped: 0, line_truncated: false, truncated: false,
      retrieval_scan_dropped: 0, retrieval_budget_dropped: 0,
      retrieval_lines: [], retrieval_query: '', retrieval_namespace: '',
      retrieval_since: '', retrieval_until: '',
      retrieval_pods_read: 0, retrieval_pods_total: 0,
      retrieval_unreadable_pods: [], retrieval_skipped_pods: [],
    })

    const store = useAiStore()
    const w = mount(AIPanel, {
      global: { stubs: { RouterLink: RouterLinkStub }, plugins: [getI18n()] },
      attachTo: document.body,
    })
    store.openAnalyze({
      kind: 'resource',
      resourceKind: 'Service',
      namespace: 'prod', name: 'web',
      logContent: '',
      context: '# Resource: Service prod/web\nendpoint_count: 0',
      contextIsUserSupplied: false,
      contextSummary: 'Service prod/web · error / no_endpoints',
      scope: 'kind=Service',
    })
    await flushPromises()

    expect(document.body.textContent).toContain('AI 资源诊断')
    expect(document.body.textContent).toContain('实时读取')
    expect(document.body.textContent).toContain('endpoint_count: 0')
    expect(document.body.textContent).toContain('Local Ollama')

    const btn = Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.trim() === '分析') as HTMLButtonElement
    expect(btn.disabled).toBe(false)
    btn.click()
    await flushPromises()

    expect(spy).toHaveBeenCalledTimes(1)
    const args = spy.mock.calls[0] as unknown[]
    expect(args.slice(0, 6)).toEqual(['demo-cluster', 'Service', 'prod', 'web', 1, '请分析这个资源当前的状态、可能根因、影响范围与下一步排查建议'])
    // analyzeResource 的签名里没有 context 参数 —— 服务端重新实时读取。
    expect(document.body.textContent).toContain('selector 与 Pod 标签不匹配')
    w.unmount()
  })
})
