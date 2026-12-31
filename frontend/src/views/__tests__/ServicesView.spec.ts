import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'

// route 必须是 reactive，且 `replace` 真的写回代理 —— 筛选读的是
// `route.query` 的 computed。写原始对象会让组件看不到自己选的状态。
const routeState: { query: Record<string, string>; path: string } = { query: {}, path: '/services' }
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

const servicesList = vi.fn()
vi.mock('@/api/endpoints', () => ({
  servicesApi: { list: (...a: unknown[]) => servicesList(...a) },
}))

import ServicesView from '../ServicesView.vue'
import { getI18n } from '@/i18n'

const i18n = getI18n()

function svc(over: Record<string, unknown> = {}) {
  return {
    name: 'web',
    namespace: 'default',
    type: 'ClusterIP',
    cluster_ip: '10.96.0.10',
    external_ips: [],
    ports: [{ name: 'http', port: 80, target_port: '8080', protocol: 'TCP', node_port: null }],
    selector: { app: 'web' },
    age: '10m',
    age_seconds: 600,
    labels: {},
    endpoint_count: 3,
    not_ready_endpoint_count: 0,
    endpoints_error: null,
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
  const w = mount(ServicesView, { global: { plugins: [getI18n()] } })
  mounted = w
  await flushPromises()
  return w
}

// 卸载上一个用例的组件：它们读的是**共享**的 `routeRef`，留着就会在
// 后面的用例里继续响应 query 变化并再次调 API —— 调用计数会混成一团
// （实测：挂载一次却数到 6 次调用）。
afterEach(() => {
  mounted?.unmount()
  mounted = null
})

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
  routeRef.query = {}
  routerReplace.mockImplementation(writeBack)
  servicesList.mockResolvedValue(payload([svc()]))
})

describe('ServicesView', () => {
  it('says how many matched the search, not only the cluster total', async () => {
    // 搜索命中 3 条、范围内 260 条：此前副标题写「260 个 Service」挂在 3 行
    // 表格上面 —— 那是集群总数，不是读者正在看的那批。与 Pod 列表同一条：
    // 「筛后 N / 共 M」把两个数并排说出来。
    servicesList.mockResolvedValue(payload(
      [svc({ name: 'a' }), svc({ name: 'b' }), svc({ name: 'c' })],
      { error: 0, warning: 0, ok: 3 },
      260,
    ))
    routeRef.query = { q: 'web' }
    const w = await mountView()
    expect(w.text()).toContain('筛后 3')
    expect(w.text()).toContain('260')
  })

  it('renders a service row with its endpoint count', async () => {
    const w = await mountView()
    expect(w.text()).toContain('web')
    expect(w.text()).toContain('10.96.0.10')
  })

  it('shows "读不到" rather than 0 when endpoint_count is null', async () => {
    // 这是这一页最要紧的一条：null 是「没读到」，不是「后面没有地址」。
    // 渲染成 0 会让读者去改一个本来就对的 selector。
    servicesList.mockResolvedValue(payload(
      [svc({ endpoint_count: null, verdict_tone: 'warning', verdict_issue: 'endpoints_unreadable',
             verdict_unknown_dimensions: ['endpoints'] })],
      { warning: 1, ok: 0 },
    ))
    const w = await mountView()
    // 那一格（就绪地址列）显示的是「读不到」。
    const cell = w.findAll('tbody tr td')[5]
    expect(cell.text()).toContain('读不到')
    expect(cell.text()).not.toBe('0')
    // 页级提示也到了 —— 「读不到」不是一个中性的未知。
    expect(w.text()).toContain('读不到 Endpoints 的地址数')
  })

  it('surfaces the no_endpoints verdict', async () => {
    servicesList.mockResolvedValue(payload(
      [svc({ endpoint_count: 0, not_ready_endpoint_count: 2,
             verdict_tone: 'error', verdict_issue: 'no_endpoints' })],
      { error: 1, ok: 0 },
    ))
    const w = await mountView()
    expect(w.text()).toContain('后面没有就绪地址')
    expect(w.text()).toContain('2 个未就绪')
  })

  it('treats a single ready endpoint as an advisory, not a warning chip', async () => {
    servicesList.mockResolvedValue(payload(
      [svc({ endpoint_count: 1, verdict_tone: 'success', verdict_issue: 'single_endpoint' })],
      { warning: 0, ok: 1 },
    ))
    const w = await mountView()
    // 不再每行重复一枚黄色芯片；说明留在地址数格的 title 里。
    expect(w.text()).not.toContain('只有一个就绪地址')
    const cell = w.findAll('tbody tr td')[5]
    expect(cell.text()).toContain('1')
    expect(cell.find('[title]').attributes('title')).toContain('只有一个就绪地址')
    expect(w.find('tbody .acuity-cell').classes()).toContain('bg-success')
  })

  it('passes the status filter through to the API, not filtering locally', async () => {
    // 分面的数字必须是「点了会看到几行」—— 那只能由后端算。
    routeRef.query = { status: 'error' }
    await mountView()
    expect(servicesList).toHaveBeenCalledWith(
      expect.objectContaining({ status: 'error' }),
    )
  })

  it('refetches when the status filter changes (regression)', async () => {
    // 回归：筛选器在 URL 上、数据在后端 —— 点一下芯片只改 URL。
    // 少了那个 watch 的版本里，URL 变成 `?status=error` 而表还是 260 行
    // （真机实测过：260 → 点了不动）。这条钉住「筛选变了会重新请求」。
    //
    // 分面里 error 得 > 0，否则那个芯片按「计数 0 的不渲染」被隐藏。
    servicesList.mockResolvedValue(payload(
      [svc(), svc({ name: 'broken', endpoint_count: 0,
                    verdict_tone: 'error', verdict_issue: 'no_endpoints' })],
      { error: 1, ok: 1 },
    ))
    const w = await mountView()
    expect(servicesList).toHaveBeenCalledTimes(1)

    const errorChip = w.findAll('button').find((b) => b.text().includes('不通'))
    expect(errorChip, '找不到「不通」芯片').toBeTruthy()
    await errorChip!.trigger('click')
    await flushPromises()

    expect(servicesList).toHaveBeenCalledTimes(2)
    expect(servicesList).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: 'error' }),
    )
  })

  it('renders permission-denied instead of "no services" on a 403', async () => {
    servicesList.mockRejectedValue({ response: { status: 403, data: { detail: 'nope' } } })
    const w = await mountView()
    expect(w.text()).toContain('没有权限')
    // 关键：不能说「尚无 Service」—— 那是关于集群的一句假事实。
    expect(w.text()).not.toContain('尚无 Service')
  })

  it('does not say "no services" when the filter matches nothing', async () => {
    // 筛选无匹配 ≠ 集群里没有 Service。
    servicesList.mockResolvedValue({
      total: 0, items: [], facets: { all: 0, error: 0, warning: 0, ok: 0 }, scope_total: 5,
    })
    const w = await mountView()
    expect(w.text()).toContain('没有符合条件')
    expect(w.text()).not.toContain('尚无 Service')
  })

  it('shows cluster-wide totals in the stat cards, not filtered numbers', async () => {
    // 三个数说的是整个集群，不受筛选影响（与节点页同一个口径）。
    routeRef.query = { status: 'error' }
    servicesList.mockResolvedValue(payload(
      [svc({ endpoint_count: 0, verdict_tone: 'error', verdict_issue: 'no_endpoints' })],
      { error: 1, ok: 4 },
      5,
    ))
    const w = await mountView()
    // scope_total = 5 出现在副标题里
    expect(w.text()).toContain('5')
  })

  it('reports unreadable dimensions in the row', async () => {
    servicesList.mockResolvedValue(payload(
      [svc({ endpoint_count: null, verdict_tone: 'warning',
             verdict_issue: 'endpoints_unreadable',
             verdict_unknown_dimensions: ['endpoints'] })],
      { warning: 1, ok: 0 },
    ))
    const w = await mountView()
    expect(w.text()).toContain('读不到：endpoints')
  })

  it('does not paint a success verdict green when dimensions are unreadable', async () => {
    servicesList.mockResolvedValue(payload(
      [svc({ endpoint_count: 1, verdict_tone: 'success', verdict_issue: null,
             verdict_unknown_dimensions: ['endpoints'] })],
      { warning: 0, ok: 1 },
    ))
    const w = await mountView()
    expect(w.find('tbody .acuity-cell').classes()).toContain('bg-muted-foreground/65')
    expect(w.find('tbody .acuity-cell').classes()).not.toContain('bg-success')
  })

  it('把表格放进横向滚动容器并给最小宽度（390px 不裁列）', async () => {
    servicesList.mockResolvedValue(payload([svc()]))
    const w = await mountView()
    const table = w.find('table')
    expect(table.exists()).toBe(true)
    expect(table.classes()).toContain('min-w-[40rem]')
    const scroller = table.element.parentElement
    expect(scroller?.className).toContain('overflow-x-auto')
  })
})
