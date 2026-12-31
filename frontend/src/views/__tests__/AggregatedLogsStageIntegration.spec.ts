import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

const routeRef = reactive<{ query: Record<string, string>; path: string }>({
  query: { kind: 'Deployment', namespace: 'default', name: 'web' },
  path: '/logs/aggregate',
})
vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => routeRef,
    useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  }
})
vi.mock('@/stores/cluster', async () => {
  const { reactive } = await import('vue')
  const s = reactive({ activeCluster: 'demo-cluster', activeNamespace: null })
  return { useClusterStore: () => s }
})

const aggregate = vi.fn()
vi.mock('@/api/endpoints', () => ({
  logsApi: { aggregate: (...a: unknown[]) => aggregate(...a) },
  aiApi: { analyzeStream: vi.fn(), analyze: vi.fn() },
}))
vi.mock('vue-sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }))

import AggregatedLogsView from '../AggregatedLogsView.vue'
import { getI18n } from '@/i18n'
import { useAiStore } from '@/stores/ai'
import { attributedEvidenceLine } from '@/domain/services/aiCitations'

let mounted: { unmount: () => void } | null = null

async function mountView() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const i18n = getI18n()
  i18n.global.locale.value = 'zh-CN'
  const w = mount(AggregatedLogsView, { global: { plugins: [i18n, pinia] }, attachTo: document.body })
  mounted = w
  await flushPromises()
  return w
}

beforeEach(() => {
  routeRef.query = { kind: 'Deployment', namespace: 'default', name: 'web' }
  sessionStorage.clear()
  localStorage.clear()
})
afterEach(() => {
  mounted?.unmount()
  mounted = null
})

describe('AggregatedLogsView — 新舞台集成', () => {
  it('ANSI 颜色变成语义 class，JSON message 作主文案，短字段作摘要芯片', async () => {
    aggregate.mockResolvedValue({
      total: 1, truncated: false, redacted_count: 0, selector_readable: true,
      pods_total: 1, pods_read: 1, unreadable_pods: [], skipped_pods: [],
      items: [{
        timestamp: '2026-01-01T00:00:01Z',
        pod: 'web-1', container: 'app', severity: 'error',
        content: '\x1b[31m' + JSON.stringify({ level: 'error', message: 'connection refused', service: 'billing' }) + '\x1b[0m',
      }],
    })
    // 带 ANSI 前缀时不是以 { 开头的 JSON；纯 JSON 单独测。
    const w = await mountView()
    expect(w.text()).toContain('connection refused')
    expect(w.text()).not.toContain('\x1b')
    w.unmount()

    aggregate.mockResolvedValueOnce({
      total: 1, truncated: false, redacted_count: 0, selector_readable: true,
      pods_total: 1, pods_read: 1, unreadable_pods: [], skipped_pods: [],
      items: [{
        timestamp: '2026-01-01T00:00:01Z',
        pod: 'web-1', container: 'app', severity: 'error',
        content: JSON.stringify({ level: 'error', message: 'connection refused', service: 'billing' }),
      }],
    })
    const w2 = await mountView()
    expect(w2.text()).toContain('connection refused')
    expect(w2.text()).toContain('service')
    expect(w2.text()).toContain('billing')
    // 不印整坨 JSON 双引号键
    expect(w2.find('tbody').text()).not.toContain('"message"')
    w2.unmount()
  })

  it('选中两行后点「AI 分析选中行」：按时间正序发送选中行且 scope 带 selection=2', async () => {
    aggregate.mockResolvedValue({
      total: 3, truncated: false, redacted_count: 0, selector_readable: true,
      pods_total: 1, pods_read: 1, unreadable_pods: [], skipped_pods: [],
      items: [
        { timestamp: '2026-01-01T00:00:03Z', content: 'third', pod: 'web-1', container: 'app', severity: 'info' },
        { timestamp: '2026-01-01T00:00:01Z', content: 'first', pod: 'web-2', container: 'app', severity: 'info' },
        { timestamp: '2026-01-01T00:00:02Z', content: 'second', pod: 'web-3', container: 'app', severity: 'info' },
      ],
    })
    const w = await mountView()
    const trs = w.findAll('tr[data-line-index]')
    await trs[0].trigger('click', { metaKey: true })
    await trs[1].trigger('click', { metaKey: true })
    await flushPromises()

    const btn = w.findAll('button').find((b) => b.text().includes('AI 分析选中行'))
    expect(btn).toBeTruthy()
    await btn!.trigger('click')
    const ai = useAiStore()
    expect(ai.open).toBe(true)
    // 发给模型的那一行带归属前缀（时间戳 / 级别 / [pod/container]）——
    // 契约在 `attributedEvidenceLine`，行数与行序不变。
    expect(ai.pod?.logContent).toBe([
      attributedEvidenceLine({ timestamp: '2026-01-01T00:00:01Z', pod: 'web-2', container: 'app', severity: 'info', content: 'first' }),
      attributedEvidenceLine({ timestamp: '2026-01-01T00:00:03Z', pod: 'web-1', container: 'app', severity: 'info', content: 'third' }),
    ].join('\n'))
    expect(ai.pod?.scope).toContain('selection=2')
  })

  it('含 ANSI 的行：引用按去 ESC 文本匹配，回跳高亮精确命中原始行', async () => {
    aggregate.mockResolvedValue({
      total: 2, truncated: false, redacted_count: 0, selector_readable: true,
      pods_total: 1, pods_read: 1, unreadable_pods: [], skipped_pods: [],
      items: [
        { timestamp: '2026-01-01T00:00:01Z', content: '\x1b[31mFATAL OutOfMemoryError: Java heap space\x1b[0m', pod: 'web-1', container: 'app', severity: 'error' },
        { timestamp: '2026-01-01T00:00:02Z', content: 'normal info', pod: 'web-1', container: 'app', severity: 'info' },
      ],
    })
    const w = await mountView()
    const ai = useAiStore()
    // 模型逐字引用时不会带不可见的 ESC 码
    ai.requestCite('2026-01-01T00:00:01Z [error] [web-1/app] FATAL OutOfMemoryError: Java heap space')
    await flushPromises()
    await w.vm.$nextTick()
    expect(w.findAll('tr.cite-row')).toHaveLength(1)
    expect(w.find('tr.cite-row').text()).toContain('OutOfMemoryError')
  })

  it('筛到 0 行卸载舞台后点引用：清筛选露出该行并触发滚动定位', async () => {
    aggregate.mockResolvedValue({
      total: 2, truncated: false, redacted_count: 0, selector_readable: true,
      pods_total: 1, pods_read: 1, unreadable_pods: [], skipped_pods: [],
      items: [
        { timestamp: '2026-01-01T00:00:01Z', content: 'target-secret-line', pod: 'web-1', container: 'app', severity: 'info' },
        { timestamp: '2026-01-01T00:00:02Z', content: 'ERROR crash loop back-off', pod: 'web-1', container: 'app', severity: 'error' },
      ],
    })
    const w = await mountView()
    const input = w.find('input[aria-label="过滤聚合日志"]')
    await input.setValue('zzz-no-match')
    await new Promise((r) => setTimeout(r, 160))
    await flushPromises()
    expect(w.find('tr[data-line-index]').exists()).toBe(false)

    const ai = useAiStore()
    ai.requestCite('2026-01-01T00:00:01Z [info] [web-1/app] target-secret-line')
    await flushPromises()
    await new Promise((r) => setTimeout(r, 20))
    await flushPromises()

    expect(w.findAll('tr.cite-row')).toHaveLength(1)
    expect(w.find('tr.cite-row').text()).toContain('target-secret-line')
  })

  it('AI 引用指向第 4000 行（窗口外）时也能滚动定位并高亮 cite-row', async () => {
    const items = Array.from({ length: 4500 }, (_, i) => ({
      timestamp: '2026-01-01T00:00:01Z',
      content: i === 4000 ? 'needle-4000' : `line-${i}`,
      pod: 'web-1', container: 'app', severity: 'info',
    }))
    aggregate.mockResolvedValue({
      total: 4500, truncated: false, redacted_count: 0, selector_readable: true,
      pods_total: 1, pods_read: 1, unreadable_pods: [], skipped_pods: [],
      items,
    })
    const w = await mountView()
    expect(w.text()).not.toContain('needle-4000')

    const ai = useAiStore()
    ai.requestCite('2026-01-01T00:00:01Z [info] [web-1/app] needle-4000')
    await flushPromises()
    await w.vm.$nextTick()

    expect(w.findAll('tr.cite-row')).toHaveLength(1)
    expect(w.find('tr.cite-row').text()).toContain('needle-4000')
    expect(ai.citeLine).toBeNull()
  })
})

describe('AggregatedLogsView — trace id 单一口径与键盘快捷键', () => {
  it('筛选子集后 trace 色条仍用整轴 trace id，点击筛出该 trace 而不是 0 行', async () => {
    const A = '11111111-2222-4333-8444-555555555555'
    const B = '22222222-3333-4444-8555-666666666666'
    const row = (content: string) => ({
      timestamp: '2026-01-01T00:00:01Z', content,
      pod: 'web-1', container: 'app', severity: 'info',
    })
    aggregate.mockResolvedValue({
      total: 4, truncated: false, redacted_count: 0, selector_readable: true,
      pods_total: 1, pods_read: 1, unreadable_pods: [], skipped_pods: [],
      items: [
        row(`needle ${B} ${A}`),
        row(`needle ${A}`),
        row(`later ${A}`),
        row(`later2 ${A}`),
      ],
    })
    const w = await mountView()
    const input = w.find('input[aria-label="过滤聚合日志"]')
    await input.setValue('needle')
    await new Promise((r) => setTimeout(r, 160))
    await flushPromises()

    const traceBtn = w.findAll('button').find((b) => (b.attributes('aria-label') ?? '').startsWith('按 trace_id'))
    expect(traceBtn, '可见子集里应有 trace 色条').toBeTruthy()
    expect(traceBtn!.attributes('aria-label')).toContain(A)
    await traceBtn!.trigger('click')
    await flushPromises()
    await new Promise((r) => setTimeout(r, 160))
    await flushPromises()

    expect(w.text()).not.toContain('没有符合当前筛选的日志行')
    expect(w.text()).toContain('needle')
    // 整轴里 trace A 有 4 行（包括筛选子集外的 later 行）—— 不是 0 行。
    expect(w.findAll('tr[data-line-index]').length).toBe(4)
  })

  it('/ 聚焦搜索框，e 跳到下一个错误', async () => {
    aggregate.mockResolvedValue({
      total: 3, truncated: false, redacted_count: 0, selector_readable: true,
      pods_total: 1, pods_read: 1, unreadable_pods: [], skipped_pods: [],
      items: [
        { timestamp: '2026-01-01T00:00:01Z', content: 'first error', pod: 'web-1', container: 'app', severity: 'error' },
        { timestamp: '2026-01-01T00:00:02Z', content: 'info line', pod: 'web-1', container: 'app', severity: 'info' },
        { timestamp: '2026-01-01T00:00:03Z', content: 'second error', pod: 'web-1', container: 'app', severity: 'error' },
      ],
    })
    const w = await mountView()
    ;(document.activeElement as HTMLElement | null)?.blur?.()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: '/', bubbles: true }))
    await flushPromises()
    const input = w.find('input[aria-label="过滤聚合日志"]').element
    expect(document.activeElement).toBe(input)

    ;(document.activeElement as HTMLElement | null)?.blur?.()
    const errorLabels = () => w.findAll('span')
      .map((s) => s.text().trim())
      .filter((t) => /^\d+\/\d+$/.test(t))
    expect(errorLabels()[0]).toBe('1/2')
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'e', bubbles: true }))
    await w.vm.$nextTick()
    expect(errorLabels()[0]).toBe('2/2')
  })
})

describe('AggregatedLogsView — 多行条目的引用定位', () => {
  it('引用多行条目里的续行时仍高亮那一条', async () => {
    aggregate.mockResolvedValue({
      total: 2, truncated: false, redacted_count: 0, selector_readable: true,
      pods_total: 1, pods_read: 1, unreadable_pods: [], skipped_pods: [],
      items: [
        { timestamp: '2026-01-01T00:00:01Z', content: 'other long enough line', pod: 'web-1', container: 'app', severity: 'info' },
        { timestamp: '2026-01-01T00:00:02Z', content: 'first line of the entry\nsecond line of the entry', pod: 'web-1', container: 'app', severity: 'error' },
      ],
    })
    const w = await mountView()
    const ai = useAiStore()
    ai.requestCite('2026-01-01T00:00:02Z [error] [web-1/app] second line of the entry')
    await flushPromises()
    await w.vm.$nextTick()
    await flushPromises()
    const marked = w.findAll('tr.cite-row')
    expect(marked).toHaveLength(1)
    expect(marked[0].text()).toContain('second line of the entry')
  })
})
