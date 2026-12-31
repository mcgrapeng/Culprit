/**
 * 「导出证据包」入口的行为。
 *
 * 这一层要验的是：按钮在、点了会请求服务端生成的那一份、拿到的是文件、
 * 失败时说出来（说后端给的那句人话，不是原始 JSON）。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'

const routerMock = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn() }))
const toastMock = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
const exportPod = vi.hoisted(() => vi.fn())
const download = vi.hoisted(() => vi.fn())

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => ({
      query: {},
      path: '/pods/default/cache-001',
      params: { name: 'cache-001', namespace: 'default' },
    }),
    useRouter: () => routerMock,
  }
})

vi.mock('@/stores/cluster', async () => {
  const { reactive } = await import('vue')
  const obj: any = reactive({ activeCluster: 'demo-cluster', activeNamespace: 'default' })
  return { useClusterStore: () => obj }
})

vi.mock('@/api/endpoints', () => ({
  podsApi: {
    get: vi.fn(async () => ({
      name: 'cache-001', namespace: 'default', phase: 'Running', node: 'node-1',
      pod_ip: '10.0.0.1', age_seconds: 60, created_at: '2026-01-01T00:00:00Z',
      reason: null, message: null, labels: {}, restart_count: 0,
      owner_kind: 'ReplicaSet', owner_name: 'rs-1',
      containers: [{ name: 'app', image: 'img:1', ready: true, state: 'running', reason: null }],
      cluster: 'demo-cluster',
    })),
  },
  eventsApi: { list: vi.fn(async () => []) },
  aiApi: { listProviders: vi.fn(async () => []) },
  favoritesApi: { list: vi.fn(async () => []), add: vi.fn(), remove: vi.fn() },
  evidenceApi: { exportPod },
}))

vi.mock('vue-sonner', () => ({ toast: toastMock }))
vi.mock('@/lib/download', () => ({ downloadTextFile: download, evidenceFilename: () => 'x.html' }))

vi.mock('@/composables/usePodLogs', async () => {
  const { ref } = await import('vue')
  return {
    usePodLogs: () => ({
      lines: ref([]), streaming: ref(false), error: ref(null), errorPermission: ref(null),
      unreadCount: ref(0), start: vi.fn(), close: vi.fn(), clear: vi.fn(),
      loadEarlier: vi.fn(),
    }),
  }
})

import PodDetailView from '../PodDetailView.vue'
import { createPinia, setActivePinia } from 'pinia'
import { getI18n } from '@/i18n'

const i18n = getI18n()

/**
 * 每挂一次新建一个 Pinia，并把它设为 active —— 测试里事先用
 * `useAiStore()` 塞进去的答案才会被组件读到（`mount` 用的就是 active
 * 那个实例）。
 */
function freshPinia() {
  const pinia = createPinia()
  setActivePinia(pinia)
  return pinia
}

function mountView(pinia: ReturnType<typeof createPinia> = freshPinia()) {
  return mount(PodDetailView, {
    global: {
      stubs: { RouterLink: true },
      plugins: [i18n, pinia],
    },
  })
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  exportPod.mockReset()
  download.mockReset()
  toastMock.success.mockReset()
  toastMock.error.mockReset()
})

describe('PodDetailView evidence export', () => {
  it('the export button is in the toolbar', async () => {
    const w = mountView()
    await flushPromises()
    expect(w.find('[aria-label="导出证据包"]').exists()).toBe(true)
  })

  it('clicking it requests the server-built file and downloads it', async () => {
    exportPod.mockResolvedValue('<!DOCTYPE html><html>…</html>')
    const w = mountView()
    await flushPromises()
    await w.find('[aria-label="导出证据包"]').trigger('click')
    await flushPromises()
    expect(exportPod).toHaveBeenCalledWith(
      'demo-cluster', 'default', 'cache-001',
      expect.objectContaining({ aiAnswer: '', aiModel: '' }),
    )
    expect(download).toHaveBeenCalledWith(
      'x.html', '<!DOCTYPE html><html>…</html>',
    )
    expect(toastMock.success).toHaveBeenCalled()
  })

  it('a cluster refusal says the backend sentence instead of a raw object', async () => {
    // 后端不再发权限码：403 的 detail 是一句纯字符串。
    exportPod.mockRejectedValue({
      response: { status: 403, data: { detail: '没有权限导出证据包' } },
    })
    const w = mountView()
    await flushPromises()
    await w.find('[aria-label="导出证据包"]').trigger('click')
    await flushPromises()
    expect(toastMock.error).toHaveBeenCalled()
    const msg = toastMock.error.mock.calls[0][0] as string
    expect(msg).toContain('没有权限导出证据包')
    expect(msg).not.toContain('{')
  })
})


// ── 导出要带走屏幕上那条 AI 结论 ────────────────────────────────────────
//
// `ai.lastAnswer` 在「关面板」时被清空（`stores/ai.ts` 的 `close()`），而导出
// 读的正是它。于是：读者拿到满意答案 → 关掉面板去读日志 → 导出证据包 →
// **报告里 AI 结论那一节凭空消失**。
//
// store 那条注释说清空是为了「上一问的答案不该被下一次导出当成本次的结论」
// —— 对，但那说的是**换一个问题**，不是**关掉面板**。`startNewQuestion` 与
// `submit` 也各自清空（那两条是对的）。

describe('导出 —— AI 结论不因关面板而丢失', () => {
  it('关掉面板后导出，仍带上那条答案', async () => {
    const pinia = freshPinia()
    const { useAiStore } = await import('@/stores/ai')
    const ai = useAiStore()
    // 这条答案属于当前这个 Pod（面板落库时会绑定目标并带上端点）。
    ai.bindLastAnswerTo('pod|||demo-cluster|default|cache-001|')
    ai.setLastAnswer('根因是 cache 击穿', 'gpt-4o-mini')
    ai.close()   // 读者关掉面板去读日志

    exportPod.mockResolvedValue('<!DOCTYPE html><html>…</html>')
    const w = mountView(pinia)
    await flushPromises()
    await w.find('[aria-label="导出证据包"]').trigger('click')
    await flushPromises()

    const call = exportPod.mock.calls[0]
    expect(call[3].aiAnswer, '关面板后导出的报告里 AI 结论不该消失').toBe('根因是 cache 击穿')
  })

  it('换一个新问题后，旧答案不算本次结论', async () => {
    const pinia = freshPinia()
    const { useAiStore } = await import('@/stores/ai')
    const ai = useAiStore()
    ai.setLastAnswer('上一问的答案', 'gpt-4o-mini')
    // 与 `startNewQuestion` / `submit` 一致：新问题清掉旧答案。
    ai.setLastAnswer('', '')

    exportPod.mockResolvedValue('<!DOCTYPE html><html>…</html>')
    const w = mountView(pinia)
    await flushPromises()
    await w.find('[aria-label="导出证据包"]').trigger('click')
    await flushPromises()

    expect(exportPod.mock.calls[0][3].aiAnswer).toBe('')
  })

  it('导出带上模型端点（报告的数据流信息不能是空的）', async () => {
    const pinia = freshPinia()
    const { useAiStore } = await import('@/stores/ai')
    const ai = useAiStore()
    ai.bindLastAnswerTo('pod|||demo-cluster|default|cache-001|')
    ai.setLastAnswer('根因', 'gpt-4o-mini')
    ai.setLastAnswerEndpoint('https://api.openai.com/v1')

    exportPod.mockResolvedValue('<!DOCTYPE html><html>…</html>')
    const w = mountView(pinia)
    await flushPromises()
    await w.find('[aria-label="导出证据包"]').trigger('click')
    await flushPromises()

    expect(exportPod.mock.calls[0][3].aiEndpoint).toBe('https://api.openai.com/v1')
  })

  it('另一条属于别的 Pod 的结论不会被写进这个 Pod 的报告', async () => {
    // 换 Pod 后导出：store 里那条答案还在（关面板不清它），但它属于
    // web-1，不属于 cache-001。此前守卫 `bindLastAnswerTo` 只被测试调用，
    // 于是 cache-001 的报告里写着 web-1 的根因。
    const pinia = freshPinia()
    const { useAiStore } = await import('@/stores/ai')
    const ai = useAiStore()
    ai.bindLastAnswerTo('pod|||demo-cluster|default|web-1|')
    ai.setLastAnswer('web-1 的根因', 'gpt-4o-mini')

    exportPod.mockResolvedValue('<!DOCTYPE html><html>…</html>')
    const w = mountView(pinia)
    await flushPromises()
    await w.find('[aria-label="导出证据包"]').trigger('click')
    await flushPromises()

    expect(exportPod.mock.calls[0][3].aiAnswer).toBe('')
  })
})
