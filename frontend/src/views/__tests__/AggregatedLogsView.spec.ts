import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'

const routeRef = reactive<{ query: Record<string, string>; path: string }>({
  query: {},
  path: '/logs/aggregate',
})
function writeBack(arg: { query: Record<string, string> }) {
  for (const k of Object.keys(routeRef.query)) {
    if (!(k in arg.query)) delete routeRef.query[k]
  }
  Object.assign(routeRef.query, arg.query)
}
vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => routeRef,
    useRouter: () => ({ replace: vi.fn(writeBack), push: vi.fn() }),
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
}))

import AggregatedLogsView from '../AggregatedLogsView.vue'
import { getI18n } from '@/i18n'

const i18n = getI18n()

function line(over: Record<string, unknown> = {}) {
  return {
    timestamp: '2026-01-01T00:00:01Z',
    content: 'boom',
    pod: 'web-1',
    container: 'app',
    severity: 'error',
    ...over,
  }
}

function payload(items: unknown[], over: Record<string, unknown> = {}) {
  return {
    total: items.length,
    truncated: false,
    redacted_count: 0,
    selector_readable: true,
    pods_total: 2,
    pods_read: 2,
    unreadable_pods: [],
    skipped_pods: [],
    items,
    ...over,
  }
}

let mounted: { unmount: () => void } | null = null

async function mountView() {
  const w = mount(AggregatedLogsView, { global: { plugins: [getI18n()] } })
  mounted = w
  await flushPromises()
  return w
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  routeRef.query = { kind: 'Deployment', namespace: 'default', name: 'web' }
  aggregate.mockReset()
  aggregate.mockResolvedValue(payload([line()]))
})

afterEach(() => {
  mounted?.unmount()
  mounted = null
})

describe('AggregatedLogsView', () => {
  it('renders a line with its pod and container attribution', async () => {
    const w = await mountView()
    expect(aggregate).toHaveBeenCalled()
    expect(w.text()).toContain('web-1')
    expect(w.text()).toContain('app')
    expect(w.text()).toContain('boom')
  })

  it('shows how many pods were read out of how many', async () => {
    const w = await mountView()
    expect(w.text()).toContain('2/2')
  })

  it('says so when a pod\u2019s logs could not be read', async () => {
    aggregate.mockResolvedValue(payload([line()], {
      pods_read: 1, unreadable_pods: ['web-2'],
    }))
    const w = await mountView()
    expect(w.text()).toContain('1 个 Pod 的日志读不到')
    expect(w.text()).toContain('web-2')
  })

  it('says so when pods were skipped over the cap', async () => {
    aggregate.mockResolvedValue(payload([line()], { skipped_pods: ['web-9', 'web-10'] }))
    const w = await mountView()
    expect(w.text()).toContain('2 个 Pod 超过上限被跳过')
  })

  it('flags an unreadable selector instead of claiming no pods', async () => {
    aggregate.mockResolvedValue(payload([], { selector_readable: false, pods_total: 0 }))
    const w = await mountView()
    expect(w.text()).toContain('没读到这个工作负载的 selector')
  })

  it('says so when the axis is truncated', async () => {
    aggregate.mockResolvedValue(payload([line()], { total: 900, truncated: true }))
    const w = await mountView()
    expect(w.text()).toContain('只显示最近 1 行')
  })

  it('says how many suspected credentials were masked', async () => {
    aggregate.mockResolvedValue(payload([line()], { redacted_count: 3 }))
    const w = await mountView()
    expect(w.text()).toContain('已遮蔽 3 处疑似凭据')
  })

  it('says nothing about masking when nothing was masked', async () => {
    aggregate.mockResolvedValue(payload([line()], { redacted_count: 0 }))
    const w = await mountView()
    expect(w.text()).not.toContain('疑似凭据')
  })

  it('shows an empty state when there are no lines', async () => {
    aggregate.mockResolvedValue(payload([]))
    const w = await mountView()
    expect(w.text()).toContain('没有日志')
  })

  it('shows a permission-denied panel on 403', async () => {
    const err = Object.assign(new Error('forbidden'), { response: { status: 403 } })
    aggregate.mockRejectedValue(err)
    const w = await mountView()
    expect(w.text()).toContain('没有权限查看日志')
    // 拒绝来自集群，不是 Culprit 的某个权限码 —— 文案说清是哪一侧。
    expect(w.text()).toContain('集群')
  })

  it('says what it needs when opened without a workload (no ?name)', async () => {
    // 直接敲 `/logs/aggregate`、旧书签、从命令面板进入：这一页聚合的是
    // **一个**工作负载的日志，没名字就没有可显示的东西。
    //
    // 之前 `load()` 在 `!name` 时直接 return，而 `loading` 的初值是 true ——
    // 页面永久停在「正在读取聚合日志…」，不报错、不说要什么、也没出口。
    routeRef.query = {}
    const w = await mountView()
    expect(aggregate, '没有目标时不该发请求').not.toHaveBeenCalled()
    expect(w.text(), '停在「正在读取」上').not.toContain('正在读取聚合日志')
    expect(w.text()).toContain('没有选定工作负载')
    expect(w.text()).toContain('工作负载')
    // 不能说「没有日志」—— 那是另一回事（读了，但确实没日志）。
    expect(w.text()).not.toContain('没有日志')
    // 刷新按钮不能一直转：`loading` 的初值是 true，不复位的话它永远
    // 停在 aria-busy 上（按钮带着 spinner）。
    const refresh = w.findAll('button').find(b => (b.attributes('aria-label') ?? '').includes('刷新'))
    expect(refresh, '找不到刷新按钮').toBeTruthy()
    expect(refresh!.attributes('aria-busy'), '按钮还停在加载态').toBeUndefined()
  })
})
