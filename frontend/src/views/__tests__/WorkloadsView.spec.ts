import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'

// route 必须是 reactive，且 `replace` 真的写回代理 —— 筛选读的是
// `route.query` 的 computed。写原始对象会让组件看不到自己选的状态。
const routeState: { query: Record<string, string>; path: string } = { query: {}, path: '/workloads' }
const routeRef = reactive(routeState)
function writeBack(arg: { query: Record<string, string> }) {
  for (const k of Object.keys(routeRef.query)) {
    if (!(k in arg.query)) delete routeRef.query[k]
  }
  Object.assign(routeRef.query, arg.query)
}
const routerReplace = vi.fn(writeBack)

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => routeRef,
    useRouter: () => ({ replace: routerReplace, push: vi.fn() }),
  }
})

vi.mock('@/stores/cluster', async () => {
  const { reactive } = await import('vue')
  const reactiveObj = reactive({ activeCluster: 'demo-cluster', activeNamespace: null })
  return { useClusterStore: () => reactiveObj, __cluster: reactiveObj }
})

const workloadsList = vi.fn()
vi.mock('@/api/endpoints', () => ({
  workloadsApi: { list: (...a: unknown[]) => workloadsList(...a) },
}))

import WorkloadsView from '../WorkloadsView.vue'
import { getI18n } from '@/i18n'

const i18n = getI18n()

function wl(over: Record<string, unknown> = {}) {
  return {
    kind: 'Deployment',
    name: 'web',
    namespace: 'default',
    desired_replicas: 3,
    ready_replicas: 3,
    available_replicas: 3,
    updated_replicas: 3,
    conditions: [],
    images: ['nginx:1.25'],
    age: '10m',
    age_seconds: 600,
    labels: {},
    verdict_tone: 'success',
    verdict_issue: null,
    verdict_unknown_dimensions: [],
    ...over,
  }
}

function payload(items: unknown[], facets: Record<string, number> = {}, scopeTotal?: number) {
  return {
    total: items.length,
    items,
    facets: { all: items.length, error: 0, warning: 0, ok: items.length, ...facets },
    scope_total: scopeTotal ?? items.length,
  }
}

let mounted: { unmount: () => void } | null = null

async function mountView() {
  const w = mount(WorkloadsView, { global: { plugins: [getI18n()] } })
  mounted = w
  await flushPromises()
  return w
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  routeRef.query = {}
  workloadsList.mockReset()
  routerReplace.mockClear()
})

afterEach(() => {
  mounted?.unmount()
  mounted = null
})

describe('WorkloadsView', () => {
  it('renders the list with the verdict from the backend', async () => {
    workloadsList.mockResolvedValue(payload([
      wl(),
      wl({ name: 'broken', ready_replicas: 0, verdict_tone: 'error', verdict_issue: 'none_ready' }),
    ]))
    const w = await mountView()
    expect(w.text()).toContain('web')
    expect(w.text()).toContain('broken')
    expect(w.text()).toContain('一个就绪的都没有')
  })

  // 这是这一页最要紧的一条：`None` 不是 0。
  //
  // 断言**那一格**（就绪副本列），不是整页文本 ——「读不到」这四个字还能
  // 来自 issue chip（「读不到副本数」），于是把 null 渲染成 0 的变体会
  // 蒙混过关（实测过：那条变异没被抓到）。
  it('shows unreadable replica counts as 读不到, never as 0', async () => {
    workloadsList.mockResolvedValue(payload([
      wl({
        name: 'fresh', ready_replicas: null,
        verdict_tone: 'warning', verdict_issue: 'replicas_unreadable',
        verdict_unknown_dimensions: ['ready_replicas'],
      }),
    ]))
    const w = await mountView()
    // 列序：acuity / name / namespace / desired / ready / images / age
    expect(w.findAll('tbody tr td')[4]!.text()).toContain('读不到')
    expect(w.findAll('tbody tr td')[4]!.text()).not.toBe('0')
    expect(w.text()).toContain('读不到副本数')
  })

  it('does not paint a success verdict green when dimensions are unreadable', async () => {
    workloadsList.mockResolvedValue(payload([
      wl({ ready_replicas: 3, verdict_tone: 'success', verdict_issue: null,
           verdict_unknown_dimensions: ['ready_replicas'] }),
    ]))
    const w = await mountView()
    const cell = w.find('tbody .acuity-cell')
    expect(cell.classes()).toContain('bg-muted-foreground/65')
    expect(cell.classes()).not.toContain('bg-success')
  })

  it('keeps multiple images to one row plus a count', async () => {
    workloadsList.mockResolvedValue(payload([
      wl({ images: ['nginx:1.25', 'sidecar:2.0', 'metrics:3.1'] }),
    ]))
    const w = await mountView()
    const imagesCell = w.findAll('tbody tr td')[5]!
    expect(imagesCell.text()).toContain('nginx:1.25')
    expect(imagesCell.text()).toContain('+2')
    expect(imagesCell.text()).not.toContain('sidecar:2.0')
    expect(imagesCell.find('[title]').attributes('title')).toContain('sidecar:2.0')
  })

  it('asks the backend for the kind in the URL', async () => {
    routeRef.query = { kind: 'StatefulSet' }
    workloadsList.mockResolvedValue(payload([]))
    await mountView()
    expect(workloadsList).toHaveBeenCalledWith(expect.objectContaining({ kind: 'StatefulSet' }))
  })

  // 少了那个 watch 就是真 bug：点 kind 切页只改 URL，表格纹丝不动。
  it('refetches when the kind changes', async () => {
    workloadsList.mockResolvedValue(payload([wl()]))
    await mountView()
    expect(workloadsList).toHaveBeenCalledTimes(1)

    routeRef.query = { kind: 'DaemonSet' }
    await flushPromises()
    expect(workloadsList).toHaveBeenCalledTimes(2)
    expect(workloadsList).toHaveBeenLastCalledWith(expect.objectContaining({ kind: 'DaemonSet' }))
  })

  it('refetches when the status filter changes', async () => {
    workloadsList.mockResolvedValue(payload([wl()]))
    await mountView()
    const before = workloadsList.mock.calls.length

    routeRef.query = { status: 'error' }
    await flushPromises()
    expect(workloadsList.mock.calls.length).toBeGreaterThan(before)
    expect(workloadsList).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'error' }))
  })

  it('shows the facet counts from the backend', async () => {
    workloadsList.mockResolvedValue(payload([wl()], { all: 5, error: 2, warning: 1, ok: 2 }, 5))
    const w = await mountView()
    const text = w.text()
    expect(text).toContain('5')
    expect(text).toContain('2')
  })

  it('distinguishes "no permission" from "no workloads"', async () => {
    workloadsList.mockRejectedValue(
      Object.assign(new Error('HTTP 403'), { response: { status: 403, data: { detail: '没有权限' } } }),
    )
    const w = await mountView()
    const text = w.text()
    expect(text).toContain('没有权限')
    expect(text).not.toContain('尚无 Deployment')
  })

  it('把表格放进横向滚动容器并给最小宽度（日志列在 390px 可达）', async () => {
    workloadsList.mockResolvedValue(payload([wl()]))
    const w = await mountView()
    const table = w.find('table')
    expect(table.exists()).toBe(true)
    expect(table.classes()).toContain('min-w-[36rem]')
    const scroller = table.element.parentElement
    expect(scroller?.className).toContain('overflow-x-auto')
  })
})
