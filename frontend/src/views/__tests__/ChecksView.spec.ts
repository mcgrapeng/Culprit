import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'

const routeRef = reactive<{ query: Record<string, string>; path: string }>({
  query: {},
  path: '/checks',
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

const list = vi.fn()
vi.mock('@/api/endpoints', () => ({
  checksApi: { list: (...a: unknown[]) => list(...a) },
}))

import ChecksView from '../ChecksView.vue'
import { getI18n } from '@/i18n'

const i18n = getI18n()

function finding(over: Record<string, unknown> = {}) {
  return {
    rule_id: 'workload.image_latest_tag',
    severity: 'warning',
    category: 'workload',
    title: 'Image tag is latest or missing',
    kind: 'Deployment',
    name: 'web',
    namespace: 'default',
    message: 'container app: image nginx:latest has no pinned tag',
    detail: {},
    ...over,
  }
}

function rules() {
  return [
    { id: 'workload.image_latest_tag', severity: 'warning', category: 'workload', title: 'Image tag is latest or missing' },
    { id: 'pvc.pending', severity: 'error', category: 'network', title: 'PVC is Pending' },
    { id: 'node.pressure', severity: 'info', category: 'cluster', title: 'Node reports resource pressure' },
  ]
}

function payload(
  items: unknown[], facets: Record<string, number> = {}, scopeTotal = 10,
  skipped: string[] = [],
) {
  return {
    total: items.length,
    facets: { all: items.length, error: 0, warning: 0, info: 0, ...facets },
    scope_total: scopeTotal,
    rules_total: 38,
    rules: rules(),
    skipped_rules: skipped,
    items,
  }
}

let mounted: { unmount: () => void } | null = null

async function mountView() {
  const w = mount(ChecksView, { global: { plugins: [getI18n()] } })
  mounted = w
  await flushPromises()
  return w
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  routeRef.query = {}
  list.mockReset()
  list.mockResolvedValue(payload([finding()], { warning: 1 }, 10))
})

afterEach(() => {
  mounted?.unmount()
  mounted = null
})

describe('ChecksView', () => {
  it('renders a finding with its severity and rule id', async () => {
    const w = await mountView()
    expect(list).toHaveBeenCalled()
    expect(w.text()).toContain('workload.image_latest_tag')
    expect(w.text()).toContain('web')
  })

  it('paginates a large findings list instead of rendering every row', async () => {
    const many = Array.from({ length: 120 }, (_, i) => finding({ name: `web-${i}` }))
    list.mockResolvedValue(payload(many, { warning: 120 }, 10))
    const w = await mountView()
    expect(w.findAll('tbody tr')).toHaveLength(50)
    expect(w.text()).toContain('第 1 / 3 页')

    const next = w.findAll('button').find((b) => b.attributes('aria-label') === '下一页')
    expect(next).toBeTruthy()
    await next!.trigger('click')
    expect(w.findAll('tbody tr')).toHaveLength(50)
    expect(w.findAll('tbody tr')[0]!.text()).toContain('web-50')
  })

  it('keeps the findings header sticky inside the scroll area', async () => {
    const w = await mountView()
    expect(w.find('thead').classes()).toContain('sticky')
    expect(w.find('.max-h-\\[65dvh\\]').exists()).toBe(true)
  })

  it('filters the list down by a fired rule from the rule summary', async () => {
    list.mockResolvedValue(payload([
      finding(),
      finding({ rule_id: 'pvc.pending', severity: 'error', name: 'data' }),
    ], { error: 1, warning: 1 }, 10))
    const w = await mountView()
    const summary = w.find('[data-testid="rule-summary"]')
    const ruleBtn = summary.findAll('button').find((b) => b.text().includes('pvc.pending'))
    expect(ruleBtn).toBeTruthy()
    await ruleBtn!.trigger('click')
    await flushPromises()
    expect(list).toHaveBeenLastCalledWith(expect.objectContaining({ status: 'pvc.pending' }))
  })

  it('shows the checked object count alongside the finding count', async () => {
    // 「0 条发现」在只看到 0 的时候是歧义的。
    const w = await mountView()
    expect(w.text()).toContain('10')
  })

  it('distinguishes "checked and clean" from "nothing to check"', async () => {
    // 两个地方都要说得清：标题（EmptyState）与副标题（PageHeader 的 subtitle）
    // —— 因为「0 条发现」在只看到 0 的时候是歧义的。
    list.mockResolvedValue(payload([], { all: 0 }, 10))
    const w1 = await mountView()
    expect(w1.text()).toContain('没有发现问题')
    expect(w1.text()).toContain('查了 10 个对象，没有发现')
    mounted?.unmount()

    routeRef.query = {}
    list.mockResolvedValue(payload([], { all: 0 }, 0))
    const w2 = await mountView()
    expect(w2.text()).toContain('没有可检查的对象')
    expect(w2.text()).not.toContain('查了 0 个对象')
  })

  it('does not claim all rules pass when some did not run', async () => {
    // PDB / NetworkPolicy / discovery 读不到时那几条规则直接跳过 —— 此前
    // 界面照样写「38 条规则全部通过」，而其中三四条根本没跑过。
    list.mockResolvedValue(payload(
      [], { all: 0 }, 10,
      ['workload.single_replica_no_pdb', 'cluster.pdb_selects_nothing'],
    ))
    const w = await mountView()
    expect(w.text()).not.toContain('38 条规则全部通过')
    expect(w.text()).toContain('没有发现问题（部分规则未执行）')
    expect(w.text()).toContain('2 条规则没有执行')
    expect(w.text()).toContain('workload.single_replica_no_pdb')
  })

  it('does not count errors that the current status filter hides', async () => {
    // 副标题里的 total 是**状态筛选后**的条数，而 facets.error 是筛选**前**的
    // （那个数是给「换状态会看到几行」的芯片用的）。混着用：status=info 时
    // 副标题写「12 条发现 · 40 条故障级」，而表里一条故障级都没有。
    list.mockResolvedValue(payload(
      [
        finding({ rule_id: 'node.pressure', severity: 'info' }),
        finding({ rule_id: 'pvc.pending', severity: 'info', name: 'p2' }),
      ],
      { all: 42, error: 40, warning: 0, info: 2 },
    ))
    routeRef.query = { status: 'info' }
    const w = await mountView()
    expect(w.text()).not.toContain('40 条故障级')
    expect(w.text()).toContain('2 条发现')
  })

  it('renders the full rule catalogue, including rules that did not fire', async () => {
    const w = await mountView()
    // 三条规则都在，尽管只有一条触发了。
    expect(w.text()).toContain('pvc.pending')
    expect(w.text()).toContain('node.pressure')
  })

  it('expands a rule to show what it looks for', async () => {
    const w = await mountView()
    const btn = w.findAll('button').find((b) => b.text().includes('pvc.pending'))
    expect(btn).toBeTruthy()
    await btn!.trigger('click')
    expect(w.text()).toContain('Pending 的 PVC')
  })

  it('filters by severity and refetches', async () => {
    await mountView()
    expect(list).toHaveBeenCalledTimes(1)
    routeRef.query = { status: 'error' }
    await flushPromises()
    expect(list).toHaveBeenCalledTimes(2)
    const last = list.mock.calls.at(-1)![0] as { status: string }
    expect(last.status).toBe('error')
  })

  it('sends the search box to the backend', async () => {
    routeRef.query = { q: 'latest' }
    await mountView()
    const last = list.mock.calls.at(-1)![0] as { search?: string }
    expect(last.search).toBe('latest')
  })

  it('distinguishes "no permission" from an empty list', async () => {
    list.mockRejectedValue(
      Object.assign(new Error('HTTP 403'), {
        response: { status: 403, data: { detail: '没有权限' } },
      }),
    )
    const w = await mountView()
    expect(w.text()).toContain('没有权限')
  })
})
