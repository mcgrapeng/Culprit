import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'

const stats = {
  total_pods: 287,
  running: 258,
  pending: 17,
  failed: 0,
  succeeded: 12,
  nodes_ready: 3,
  nodes_total: 3,
  warning_events: 25,
  restart_top: [
    { pod: 'default/tempo-distributed-query-658f6bc', restarts: 21320 },
    { pod: 'default/tempo-distributed-query-658f6bd', restarts: 21320 },
    { pod: 'default/loki-write-0', restarts: 21320 },
  ],
  recent_warns: [],
}

vi.mock('@/stores/cluster', async () => {
  // reactive(): the view watches `cluster.activeCluster`, so a plain object
  // would never fire the watcher and the switch would never happen.
  const { reactive } = await import('vue')
  const reactiveObj = reactive({ activeCluster: 'demo-cluster', activeNamespace: 'default' })
  return { useClusterStore: () => reactiveObj, __cluster: reactiveObj }
})

// 这些用例不装 Pinia（mount 只挂 i18n），而 DashboardView 现在读了
// `useAiStore()` —— 不 mock 的话 `getActivePinia()` 直接抛。
vi.mock('@/stores/ai', () => ({
  useAiStore: () => ({ open: false, openAnalyze: vi.fn(), close: vi.fn() }),
}))

/**
 * 行动行现在从 Pod 列表算判定桶（lib/podVerdict 的 verdictBuckets），不再从
 * stats 的 phase 计数算。所以这里也要给列表 —— 否则判定桶是空的，行动行
 * 一行都不渲染，测的就不是同一件事了。
 *
 * 3 个 21,320 次重启的（warning 桶）+ 2 个健康的（ok 桶），和上面那份
 * stats 里的 restart_top 对得上。
 */
function podOf(name: string, restarts: number) {
  return {
    name, namespace: 'default', phase: 'Running', node: 'node-1',
    pod_ip: '10.0.0.1', age: '1d', reason: null, message: null, labels: {},
    restart_count: restarts, owner_kind: 'ReplicaSet', owner_name: name,
    cluster: 'demo-cluster',
    containers_readable: true,
    containers: [{ name: 'app', image: 'app:1', ready: true, state: 'running', reason: null }],
  }
}
const podListFixture = {
  total: 287,
  items: [
    podOf('tempo-distributed-query-658f6bc', 21320),
    podOf('tempo-distributed-query-658f6bd', 21320),
    podOf('loki-write-0', 21320),
    podOf('healthy-a', 0),
    podOf('healthy-b', 0),
  ],
}

vi.mock('@/api/endpoints', () => ({
  podsApi: {
    stats: vi.fn(async () => structuredClone(stats)),
    list: vi.fn(async () => structuredClone(podListFixture)),
  },
}))

import DashboardView from '../DashboardView.vue'
import type { DashboardOut } from '@/api/types'
import PhaseBar from '@/components/common/PhaseBar.vue'
import { getI18n } from '@/i18n'
import { podsApi } from '@/api/endpoints'

const i18n = getI18n()

beforeEach(() => {
  vi.clearAllMocks()
  i18n.global.locale.value = 'zh-CN'
  // useCachedFetch hydrates from localStorage before it hits the network, and
  // the cache outlives a single test — without clearing it the second test
  // would render the first test's stats.
  try { localStorage.clear() } catch { /* no storage in this env */ }
})

function mountDashboard() {
  return mount(DashboardView, {
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
  })
}

describe('DashboardView hero', () => {
  it('puts the number in the 48px slot, not a phrase', async () => {
    const wrapper = mountDashboard()
    await flushPromises()
    // 21,320 是这一屏最刺眼的数字，之前它躺在右下角 16px 的表里。
    expect(wrapper.text()).toContain('21,320')
    expect(wrapper.text()).toContain('次重启')
  })

  it('does not repeat the hero item in the action list', async () => {
    const wrapper = mountDashboard()
    await flushPromises()
    const text = wrapper.text()
    // 「3 个 Pod 需要人看一眼」只出现一次：以前主位和行动卡第一行讲的是同一句
    // 话，中间隔 60px，看的人会当成渲染 bug。
    const occurrences = text.split('3 个 Pod 需要人看一眼').length - 1
    expect(occurrences).toBe(1)
    // 剩下的那项（25 个 Warning 事件）出现在下面的卡里。
    expect(text).toContain('25 个 Warning 事件')
  })

  it('does not keep the previous cluster\'s numbers when the switch fails', async () => {
    // Switching to a cluster that cannot be read used to leave cluster A's
    // snapshot on screen under cluster B's name — and the error state never
    // fired, because `stats` was still set.
    const statsMock = (await import('@/api/endpoints')).podsApi.stats as unknown as ReturnType<typeof vi.fn>
    const { __cluster } = await import('@/stores/cluster') as unknown as {
      __cluster: { activeCluster: string; activeNamespace: string }
    }
    statsMock.mockResolvedValue(stats)
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).toContain('287')

    statsMock.mockRejectedValue({ response: { status: 500 } })
    __cluster.activeCluster = 'cluster-b'
    await flushPromises()

    expect(wrapper.text()).not.toContain('287')
  })

  it('the board carries no heading that repeats a count — every row has its own', async () => {
    // 「还有 1 项需要处理」紧挨着「25 个告警事件」：两个数字贴着出现，读
    // 起来像自相矛盾（到底是 1 还是 25？）。分诊板没有这样的标题 —— 每一行
    // 自己带自己的数，读者数行就知道有几件事。
    const statsMock = (await import('@/api/endpoints')).podsApi.stats as unknown as ReturnType<typeof vi.fn>
    statsMock.mockResolvedValue(structuredClone(stats))
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).not.toMatch(/还有 \d+ 项需要处理/)
    expect(wrapper.text()).not.toContain('其他待处理')
    // 只数**分诊板**里的行（第一 section）—— 后面的「现在在跑」小节也是
    // 一列链接，混进选择器就把行数撑爆了。
    const board = wrapper.find('section')
    const rows = board.findAll('a')
    expect(rows.length).toBe(2) // 频繁重启 + 告警：两件事，两行
    expect(rows[0].text()).toContain('3 个 Pod 需要人看一眼')
    expect(rows[1].text()).toContain('25 个 Warning 事件')
  })

  it('hides the action card when the hero covers everything', async () => {
    // 行动行现在来自 Pod 列表的判定桶，所以光清 restart_top 不够 ——
    // 列表里那 3 个 21,320 次重启的仍然会撑起一行。
    const api = (await import('@/api/endpoints')).podsApi as unknown as { stats: ReturnType<typeof vi.fn>; list: ReturnType<typeof vi.fn> }
    api.stats.mockResolvedValue({ ...stats, restart_top: [], warning_events: 0 })
    api.list.mockResolvedValue({ total: 2, items: [podOf('healthy-a', 0), podOf('healthy-b', 0)] })
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).not.toContain('需要处理')
  })

  it('shows a quiet all-clear when there is nothing to handle', async () => {
    const api = (await import('@/api/endpoints')).podsApi as unknown as { stats: ReturnType<typeof vi.fn>; list: ReturnType<typeof vi.fn> }
    api.stats.mockResolvedValue({ ...stats, restart_top: [], warning_events: 0 })
    api.list.mockResolvedValue({ total: 2, items: [podOf('healthy-a', 0), podOf('healthy-b', 0)] })
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).toContain('一切正常')
  })

  it('paints no phase segment in the colour of the bar\'s own track', async () => {
    // ponytail: 阶段条上「已成功」那一段之前用的是 --muted，而底槽就是
    // bg-muted —— 画出来和底槽一个颜色，等于没画，而 aria-label 里还报着
    // 「Succeeded 12」。
    //
    // 颜色读 PhaseBar 的 slices prop，不读 style 属性：jsdom 的 CSS 解析器
    // 不认 `hsl(var(--x) / 0.35)` 这种现代写法，会把整条声明丢掉 —— 于是
    // pending 那一段在这个测试里一直是「看不见」的（改之前只数到 2 段，
    // 换成同款写法的 succeeded 再少一段，测试就红了）。slices 是模板
    // :style 的唯一来源，读它才是读「画什么」。
    const wrapper = mountDashboard()
    await flushPromises()
    const bar = wrapper.find('[role="img"]')
    const track = bar.classes().find((c) => c.startsWith('bg-'))
    const colors = (wrapper.findComponent(PhaseBar).props('slices') as { color: string }[])
      .map((s) => s.color)
    expect(colors.length).toBeGreaterThan(1)
    expect(colors).not.toContain('hsl(var(--muted))')
    expect(new Set(colors).size).toBe(colors.length)
    expect(track).toBe('bg-muted')
  })

  it('on a readiness-only warning bucket, the hero metric and link follow the readiness axis (05-P2-1)', async () => {
    // 全桶都是「在跑但没就绪」、重启 0 次：主位不能再写「0 次重启 · 最高」、
    // 链接也不能按 restarts 倒序（那是关于这组 Pod 的一句假话）。
    vi.mocked(podsApi.stats).mockResolvedValue({ ...stats, restart_top: [], warning_events: 0 })
    const notReady = (name: string) => ({
      ...podOf(name, 0),
      phase: 'Running',
      containers: [{ name: 'app', image: 'app:1', ready: false, state: 'running', restart_count: 0, reason: null }],
    })
    vi.mocked(podsApi.list).mockResolvedValue({
      total: 2,
      scope_total: 2,
      facets: { status: { all: 2, error: 0, warning: 0, ok: 2 }, attention: 0 },
      items: [notReady('probe-a'), notReady('probe-b')],
    })
    const wrapper = mountDashboard()
    await flushPromises()

    const text = wrapper.text()
    expect(text).toContain('2 个 Pod 需要人看一眼')
    expect(text).not.toContain('0 次重启')
    expect(text).toContain('2')
    expect(text).toContain('未就绪容器')
    const heroLink = wrapper.findAllComponents(RouterLinkStub).find((l) => {
      const to = l.props('to') as { name?: string; query?: Record<string, string> } | undefined
      return to?.name === 'pods' && to?.query?.attention === '1'
    })
    expect(heroLink, 'the hero row should link to the filtered pods list').toBeTruthy()
    const to = heroLink!.props('to') as { query?: Record<string, string> }
    expect(to.query).toMatchObject({ sort: 'containers' })
  })

  it('says how loud the alert is, not only how many there are', async () => {
    // "1 Warning event" answers "how many things are wrong". It does not
    // answer "how loud" — and the real cluster has one alert that has
    // repeated 49,002 times since September. Read alone, "1" sounds like
    // it is over.
    const statsMock = (await import('@/api/endpoints')).podsApi.stats as unknown as ReturnType<typeof vi.fn>
    statsMock.mockResolvedValue({
      ...stats,
      restart_top: [],
      warning_events: 1,
      recent_warns: [
        { name: 'w1', namespace: 'kube-system', type: 'Warning', reason: 'FailedToRetrieveImagePullSecret',
          message: 'x', involved_kind: 'Pod', involved_name: 'p1', count: 49002,
          first_seen: '2026-09-08T16:24:20Z', last_seen: '2026-10-21T11:50:02Z' },
      ],
    })
    const wrapper = mountDashboard()
    await flushPromises()
    const text = wrapper.text()
    expect(text).toContain('1 个 Warning 事件')
    expect(text).toContain('同一告警已重复 49,002 次')
  })

  it('folds duplicate recent warnings into one row', async () => {
    const warn = (name: string) => ({
      name, namespace: 'app-pg', type: 'Warning', reason: 'FindingPod',
      message: "Couldn't find target pod pg-main-2", involved_kind: 'Backup',
      involved_name: name, count: 10, first_seen: '2026-12-20T10:00:00Z',
      last_seen: '2026-12-20T10:01:00Z',
    })
    // Fixture mirrors the server EventOut shape; the store only reads the
    // fields asserted below.
    vi.mocked(podsApi.stats).mockResolvedValue({
      ...stats,
      restart_top: [],
      warning_events: 2,
      recent_warns: [warn('pg-a'), warn('pg-b')],
    } as unknown as DashboardOut)
    const wrapper = mountDashboard()
    await flushPromises()
    const rows = wrapper.findAll('[data-testid="recent-activity"] li')
    expect(rows).toHaveLength(1)
    expect(rows[0]!.text()).toContain('FindingPod')
    expect(rows[0]!.text()).toContain('+1')
  })
})

describe('DashboardView freshness', () => {
  it('refreshes itself every minute', async () => {
    // The dashboard used to only refresh when you pressed the button. A page
    // left open all shift kept saying "更新于 几秒前" while the numbers
    // underneath it aged — the one freshness signal in the product, and it
    // was frozen.
    vi.useFakeTimers({
      toFake: ['Date', 'setInterval', 'clearInterval', 'setTimeout', 'clearTimeout', 'setImmediate', 'clearImmediate'],
    })
    try {
      const wrapper = mountDashboard()
      await vi.advanceTimersByTimeAsync(0)
      expect(vi.mocked(podsApi.stats).mock.calls.length).toBe(1)

      await vi.advanceTimersByTimeAsync(60_000)
      await vi.advanceTimersByTimeAsync(0)
      expect(vi.mocked(podsApi.stats).mock.calls.length).toBe(2)

      // A second minute buys a third read.
      await vi.advanceTimersByTimeAsync(60_000)
      await vi.advanceTimersByTimeAsync(0)
      expect(vi.mocked(podsApi.stats).mock.calls.length).toBe(3)

      wrapper.unmount()
      // Unmounting stops the poll: a timer that outlives the page keeps
      // hitting the cluster for a view nobody is looking at.
      const callsBefore = vi.mocked(podsApi.stats).mock.calls.length
      await vi.advanceTimersByTimeAsync(120_000)
      expect(vi.mocked(podsApi.stats).mock.calls.length).toBe(callsBefore)
    } finally {
      vi.useRealTimers()
    }
  })
})

/**
 * 换命名空间时屏幕不能空。
 *
 * 以前 `load(true)` 在 `targetChanged` 时把 `stats` 清空，而它只设 `refreshing`
 * 不设 `loading` —— 模板三个分支（loading / error / stats）全不匹配，整屏是
 * 一片空白，连 spinner 都没有。
 *
 * 换**集群**仍然必须清空：集群 A 的数字挂在集群 B 的名字下是一句假话。
 * 换命名空间不清空：旧快照和新问题的答案相关，而 `usePodList` 早就不这么
 * 做了（「Do NOT empty `data` here」）。
 */
describe('DashboardView scope switch', () => {
  async function clusterStore() {
    const mod = await import('@/stores/cluster') as unknown as {
      __cluster: { activeCluster: string; activeNamespace: string }
    }
    return mod.__cluster
  }

  it('keeps the snapshot on screen while a namespace switch is in flight', async () => {
    const statsMock = (await import('@/api/endpoints')).podsApi.stats as unknown as ReturnType<typeof vi.fn>
    const __cluster = await clusterStore()
    __cluster.activeCluster = 'demo-cluster'
    __cluster.activeNamespace = 'default'

    let release!: () => void
    const gate = new Promise<void>((r) => { release = r })
    // 持久 implementation + 开关，而不是 `mockImplementationOnce`：mount 那次
    // 可能命中 localStorage 缓存而不发请求，于是 once 队列里留给 mount 的那条
    // 会被切换那一次消费掉 —— 门就没卡住。
    let gated = false
    statsMock.mockImplementation(async () => {
      if (gated) await gate
      return structuredClone(stats)
    })

    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).toContain('287')

    gated = true
    __cluster.activeNamespace = 'kube-system'
    await flushPromises()

    // The old snapshot is still there — no blank screen, no spinner.
    expect(wrapper.text()).toContain('287')
    // … and it says which scope it belongs to, so it can't be read as the new one.
    expect(wrapper.text()).toContain('正在切换范围')
    expect(wrapper.text()).toContain('default')

    gated = false
    release()
    await flushPromises()
    // Once the new snapshot lands the notice is gone.
    expect(wrapper.text()).not.toContain('正在切换范围')
  })
  it('still clears the snapshot when the CLUSTER changes', async () => {
    const statsMock = (await import('@/api/endpoints')).podsApi.stats as unknown as ReturnType<typeof vi.fn>
    const __cluster = await clusterStore()
    __cluster.activeCluster = 'demo-cluster'
    __cluster.activeNamespace = 'default'
    statsMock.mockResolvedValue(structuredClone(stats))
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).toContain('287')

    // 换集群会触发**两个** watcher（集群那个调 load()，命名空间那个调
    // load(true)），所以两条路径都要卡住，否则第一条一回来快照就填上了。
    let release!: () => void
    const gate = new Promise<void>((r) => { release = r })
    statsMock.mockImplementation(async () => { await gate; return structuredClone(stats) })
    __cluster.activeCluster = 'cluster-b'
    __cluster.activeNamespace = '_all'
    await flushPromises()

    // Cluster A's numbers must not sit under cluster B's name.
    expect(wrapper.text()).not.toContain('287')
    release()
    await flushPromises()
    await flushPromises()
    expect(wrapper.text()).toContain('287')
  })

  it('marks the snapshot stale, not fresh, when a namespace refresh fails', async () => {
    const statsMock = (await import('@/api/endpoints')).podsApi.stats as unknown as ReturnType<typeof vi.fn>
    const __cluster = await clusterStore()
    __cluster.activeCluster = 'demo-cluster'
    __cluster.activeNamespace = 'default'
    statsMock.mockResolvedValue(structuredClone(stats))
    const wrapper = mountDashboard()
    await flushPromises()

    statsMock.mockRejectedValue({ response: { status: 500 } })
    __cluster.activeNamespace = 'kube-system'
    await flushPromises()

    // The snapshot stayed (the whole point), but the failure is reported and
    // the scope notice is still up — it never claims to be the new scope.
    expect(wrapper.text()).toContain('287')
    expect(wrapper.text()).toContain('刷新失败')
    expect(wrapper.text()).toContain('正在切换范围')
  })
})

// 2026-12-12：用户看了健康态截图说「首页信息很空 很丑」——右卡的空态是一个
// py-16 的大空盒（共享 EmptyState），板子下面是整屏黑。改法：空态收成一行
// 安静语（和左卡同款），空白由「现在在跑」的真实负载清单补上。
describe('DashboardView 健康态的信息密度', () => {
  async function mountQuiet() {
    const { podsApi } = await import('@/api/endpoints')
    ;(podsApi.stats as any).mockResolvedValue({
      ...structuredClone(stats), total_pods: 1, running: 1, pending: 0,
      failed: 0, succeeded: 0, warning_events: 0, restart_top: [], recent_warns: [],
    })
    ;(podsApi.list as any).mockResolvedValue({ total: 1, items: [podOf('healthy-a', 0)] })
    const wrapper = mountDashboard()
    await flushPromises()
    return wrapper
  }

  it('「频繁重启」的空态是一行安静语，不是大空盒', async () => {
    const wrapper = await mountQuiet()
    expect(wrapper.text()).toContain('安静 — 没有频繁重启的 Pod')
    // 左卡同款：安静语之外没有第二个空态标记。
    expect(wrapper.text()).toContain('安静 — 1 小时内没有事件')
  })

  it('「现在在跑」把负载清单摆在板子下面，带全量链接', async () => {
    const wrapper = await mountQuiet()
    expect(wrapper.text()).toContain('现在在跑')
    // 名字完整出现在行里（读者要拿去敲 kubectl）。
    expect(wrapper.text()).toContain('healthy-a')
    // 全量链接给出去处（stubbed RouterLink 不渲染 href，断言文案即可）。
    expect(wrapper.text()).toContain('在 Pod 列表看全部')
  })

  it('排序把要人看一眼的排在健康的前面', async () => {
    const { podsApi } = await import('@/api/endpoints')
    ;(podsApi.list as any).mockResolvedValue({ total: 4, items: [
      podOf('healthy-a', 0),
      podOf('zz-broken', 7),
      podOf('healthy-b', 0),
      podOf('aa-noisy', 300),
    ] })
    const wrapper = mountDashboard()
    await flushPromises()
    const text = wrapper.text()
    // 300 > 7 重启，两个都在健康行前面。
    expect(text.indexOf('aa-noisy')).toBeLessThan(text.indexOf('zz-broken'))
    expect(text.indexOf('zz-broken')).toBeLessThan(text.indexOf('healthy-a'))
  })
})

describe('DashboardView 零集群', () => {
  it('说「没有可访问的集群」，给下一步 —— 不是空白，也不是永远转圈', async () => {
    // 04-P2-3：token 登录 / Teleport 零可达集群时，这一块以前是整页空白。
    // `__cluster` 是 mock 的导出，真实 store 类型里没有它。
    const { __cluster } = (await import('@/stores/cluster')) as any
    __cluster.activeCluster = null as any
    const wrapper = mountDashboard()
    await flushPromises()
    expect(wrapper.text()).toContain('当前会话没有可访问的集群')
    expect(wrapper.text()).toContain('Teleport')
    // 不能还在「加载中」。
    expect(wrapper.text()).not.toContain('加载')
    __cluster.activeCluster = 'demo-cluster'
  })
})

describe('DashboardView 数据表面与 WebGL 预算', () => {
  it('分诊板与数据卡是不透明表面，不挂 liquidglass / 环境光 / canvas', async () => {
    const wrapper = mountDashboard()
    await flushPromises()
    // 首屏不初始化 WebGL 玻璃（无 GPU 下 3–4s 长任务），也不用彩带光斑垫数据。
    expect(wrapper.find('canvas').exists()).toBe(false)
    expect(wrapper.find('.glass-ambient').exists()).toBe(false)
    expect(wrapper.find('.glass-card').exists()).toBe(false)
    // 分诊板 hero + 下方两张数据卡都显式带实心底（bg-card）。
    expect(wrapper.findAll('.bg-card').length).toBeGreaterThanOrEqual(3)
    const board = wrapper.find('section')
    expect(board.find('.bg-card').exists()).toBe(true)
  })
})
