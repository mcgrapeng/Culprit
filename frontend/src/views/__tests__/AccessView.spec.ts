import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'

const routeState: { query: Record<string, string>; path: string } = { query: {}, path: '/access' }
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

const ingresses = vi.fn()
const pvcs = vi.fn()
const hpas = vi.fn()
vi.mock('@/api/endpoints', () => ({
  accessApi: {
    ingresses: (...a: unknown[]) => ingresses(...a),
    pvcs: (...a: unknown[]) => pvcs(...a),
    hpas: (...a: unknown[]) => hpas(...a),
  },
}))

import AccessView from '../AccessView.vue'
import { getI18n } from '@/i18n'

const i18n = getI18n()

function payload(items: unknown[], facets: Record<string, number> = {}, scopeTotal?: number) {
  return {
    total: items.length,
    items,
    facets: { all: items.length, error: 0, warning: 0, ok: items.length, ...facets },
    scope_total: scopeTotal ?? items.length,
  }
}

function ing(over: Record<string, unknown> = {}) {
  return {
    name: 'web', namespace: 'default', class_name: 'nginx',
    load_balancer_ips: ['1.2.3.4'], load_balancer_readable: true,
    hosts: ['web.example.com'], tls_count: 1, backend_services: ['web'],
    age: '10m', age_seconds: 600, labels: {},
    verdict_tone: 'success', verdict_issue: null, verdict_unknown_dimensions: [],
    ...over,
  }
}

function pvc(over: Record<string, unknown> = {}) {
  return {
    name: 'data', namespace: 'default', phase: 'Bound', capacity: '10Gi',
    access_modes: ['ReadWriteOnce'], storage_class_name: 'standard',
    volume_name: 'pv-1', age: '10m', age_seconds: 600, labels: {},
    verdict_tone: 'success', verdict_issue: null, verdict_unknown_dimensions: [],
    ...over,
  }
}

function hpa(over: Record<string, unknown> = {}) {
  return {
    name: 'web', namespace: 'default', target_kind: 'Deployment', target_name: 'web',
    min_replicas: 1, max_replicas: 10, current_replicas: 3, desired_replicas: 3,
    metrics_unavailable: false, age: '10m', age_seconds: 600, labels: {},
    verdict_tone: 'success', verdict_issue: null, verdict_unknown_dimensions: [],
    ...over,
  }
}

let mounted: { unmount: () => void } | null = null

async function mountView() {
  const w = mount(AccessView, { global: { plugins: [getI18n()] } })
  mounted = w
  await flushPromises()
  return w
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  routeRef.query = {}
  ingresses.mockReset()
  pvcs.mockReset()
  hpas.mockReset()
  ingresses.mockResolvedValue(payload([ing()]))
  pvcs.mockResolvedValue(payload([pvc()]))
  hpas.mockResolvedValue(payload([hpa()]))
})

afterEach(() => {
  mounted?.unmount()
  mounted = null
})

describe('AccessView', () => {
  it('shows ingresses by default and switches tab from the URL', async () => {
    const w = await mountView()
    expect(ingresses).toHaveBeenCalled()
    expect(w.text()).toContain('web.example.com')
  })

  it('loads pvcs when the tab is pvcs', async () => {
    routeRef.query = { tab: 'pvcs' }
    await mountView()
    expect(pvcs).toHaveBeenCalled()
    expect(ingresses).not.toHaveBeenCalled()
  })

  it('loads hpas when the tab is hpas', async () => {
    routeRef.query = { tab: 'hpas' }
    await mountView()
    expect(hpas).toHaveBeenCalled()
  })

  // 这是三条判定共有的那条纪律：`None` 不是 0，也不是 Pending。
  it('shows an unreadable ingress load balancer differently from an empty one', async () => {
    ingresses.mockResolvedValue(payload([
      ing({ name: 'unread', load_balancer_readable: false, load_balancer_ips: [],
            verdict_tone: 'warning', verdict_issue: null,
            verdict_unknown_dimensions: ['load_balancer'] }),
    ]))
    const w = await mountView()
    expect(w.text()).toContain('读不到')
    expect(w.text()).not.toContain('没有入口地址')
  })

  it('shows an empty ingress address as a real error', async () => {
    ingresses.mockResolvedValue(payload([
      ing({ name: 'nolb', load_balancer_ips: [], verdict_tone: 'error',
            verdict_issue: 'no_load_balancer' }),
    ]))
    const w = await mountView()
    expect(w.text()).toContain('没有入口地址')
  })

  it('does not paint a success verdict green when dimensions are unreadable', async () => {
    ingresses.mockResolvedValue(payload([
      ing({ name: 'unread', load_balancer_readable: false, load_balancer_ips: [],
            verdict_tone: 'success', verdict_issue: null,
            verdict_unknown_dimensions: ['load_balancer'] }),
    ]))
    const w = await mountView()
    const cell = w.find('tbody .acuity-cell')
    expect(cell.classes()).toContain('bg-muted-foreground/65')
    expect(cell.classes()).not.toContain('bg-success')
  })

  it('does not repeat the no_load_balancer issue as both a chip and the address cell', async () => {
    ingresses.mockResolvedValue(payload([
      ing({ name: 'nolb', load_balancer_ips: [], verdict_tone: 'error',
            verdict_issue: 'no_load_balancer' }),
    ]))
    const w = await mountView()
    expect((w.text().match(/没有入口地址/g) ?? [])).toHaveLength(1)
    expect(w.find('tbody .acuity-cell').classes()).toContain('bg-error')
  })

  it('shows an empty pvc phase as 读不到, not as Pending', async () => {
    routeRef.query = { tab: 'pvcs' }
    pvcs.mockResolvedValue(payload([
      pvc({ name: 'unknown', phase: '', verdict_tone: 'warning',
            verdict_issue: 'unknown_phase', verdict_unknown_dimensions: ['phase'] }),
    ]))
    const w = await mountView()
    expect(w.text()).toContain('读不到')
    expect(w.text()).not.toContain('Pending')
  })

  it('shows an unreadable hpa replica count as 读不到, never as 0', async () => {
    routeRef.query = { tab: 'hpas' }
    hpas.mockResolvedValue(payload([
      hpa({ name: 'unknown', current_replicas: null, verdict_tone: 'warning',
            verdict_issue: 'replicas_unreadable',
            verdict_unknown_dimensions: ['current_replicas'] }),
    ]))
    const w = await mountView()
    // 副本那一格（index 4：acuity / name / namespace / target / replicas）
    expect(w.findAll('tbody tr td')[4]!.text()).toContain('读不到')
    expect(w.findAll('tbody tr td')[4]!.text()).not.toBe('0')
  })

  it('refetches when the tab changes', async () => {
    await mountView()
    expect(ingresses).toHaveBeenCalledTimes(1)
    routeRef.query = { tab: 'pvcs' }
    await flushPromises()
    expect(pvcs).toHaveBeenCalled()
  })

  it('sends sort and dir to the backend', async () => {
    await mountView()
    const first = ingresses.mock.calls[0]![0] as { sort?: string; dir?: string }
    expect(first.sort).toBe('name')
    expect(first.dir).toBe('asc')
  })

  it('clicking the name header flips the sort direction and refetches', async () => {
    const w = await mountView()
    expect(ingresses).toHaveBeenCalledTimes(1)
    const nameBtn = w.findAll('thead button')
      .find((b) => b.text().includes('名字'))
    expect(nameBtn).toBeTruthy()
    await nameBtn!.trigger('click')
    await flushPromises()
    expect(ingresses).toHaveBeenCalledTimes(2)
    const last = ingresses.mock.calls.at(-1)![0] as { sort?: string; dir?: string }
    expect(last.sort).toBe('name')
    expect(last.dir).toBe('desc')
  })

  it('reads sort and dir from the URL and passes them through', async () => {
    routeRef.query = { tab: 'pvcs', sort: 'age', dir: 'desc' }
    await mountView()
    const last = pvcs.mock.calls.at(-1)![0] as { sort?: string; dir?: string }
    expect(last.sort).toBe('age')
    expect(last.dir).toBe('desc')
  })

  it('an unknown sort key falls back to name', async () => {
    routeRef.query = { sort: 'nonsense' }
    await mountView()
    const last = ingresses.mock.calls.at(-1)![0] as { sort?: string }
    expect(last.sort).toBe('name')
  })

  it('refetches when the sort changes', async () => {
    await mountView()
    routeRef.query = { sort: 'namespace', dir: 'desc' }
    await flushPromises()
    expect(ingresses).toHaveBeenCalledTimes(2)
  })

  it('distinguishes "no permission" from "nothing here"', async () => {
    ingresses.mockRejectedValue(
      Object.assign(new Error('HTTP 403'), { response: { status: 403, data: { detail: '没有权限' } } }),
    )
    const w = await mountView()
    expect(w.text()).toContain('没有权限')
  })

  it('把表格放进横向滚动容器并给最小宽度（右侧列在 390px 可达）', async () => {
    const w = await mountView()
    const table = w.find('table')
    expect(table.exists()).toBe(true)
    expect(table.classes()).toContain('min-w-[32rem]')
    const scroller = table.element.parentElement
    expect(scroller?.className).toContain('overflow-x-auto')
  })
})
