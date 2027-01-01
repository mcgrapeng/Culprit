import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, RouterLinkStub, flushPromises } from '@vue/test-utils'

vi.mock('vue-router', async (orig) => {
  const actual = await orig<typeof import('vue-router')>()
  return {
    ...actual,
    useRoute: () => ({ query: {}, path: '/events' }),
    useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  }
})

vi.mock('@/stores/cluster', () => {
  const reactiveObj: any = { activeCluster: 'demo-cluster', activeNamespace: 'default' }
  return { useClusterStore: () => reactiveObj }
})

const LONG_MESSAGE =
  'Back-off restarting failed container in pod cache-001. The container redis failed to start ' +
  'because the image pull was rate limited, and the kubelet is backing off before the next attempt, ' +
  'which is a long enough message that three lines cannot hold it.'

vi.mock('@/api/endpoints', () => ({
  eventsApi: {
    list: vi.fn(async () => [
      {
        name: 'ev1', namespace: 'default', type: 'Warning', reason: 'BackOff',
        involved_kind: 'Pod', involved_name: 'cache-001', count: 4,
        last_seen: '2026-10-21T09:00:00Z', message: LONG_MESSAGE,
      },
    ]),
  },
}))

import EventsView from '../EventsView.vue'
import { getI18n } from '@/i18n'
import { eventsApi } from '@/api/endpoints'

const i18n = getI18n()

beforeAll(() => {
  // happy-dom does no layout, so the clamp measurement has to be simulated:
  // a clamped element is shorter than its content, an expanded one is not.
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
    configurable: true, get() { return 60 },
  })
  Object.defineProperty(HTMLElement.prototype, 'scrollHeight', {
    configurable: true,
    get() { return this.classList.contains('line-clamp-3') ? 300 : 60 },
  })
})

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  vi.clearAllMocks()
})

function mountEvents() {
  return mount(EventsView, {
    global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
  })
}

function expandButton(wrapper: ReturnType<typeof mountEvents>) {
  return wrapper.findAll('button').find((b) => b.text().includes('展开'))
}

describe('EventsView message truncation', () => {
  it('offers the expand button for a message that overflows three lines', async () => {
    const wrapper = mountEvents()
    await flushPromises()
    expect(expandButton(wrapper)).toBeTruthy()
  })

  it('keeps the expand button after the message is expanded and collapsed again', async () => {
    const wrapper = mountEvents()
    await flushPromises()

    await expandButton(wrapper)!.trigger('click')
    await flushPromises()
    // A window resize re-measures every message. An expanded message has no
    // clamp, so it measures as "not overflowing" — but it is exactly the
    // ones that overflowed, and dropping it there would take its own
    // "expand" button with it.
    window.dispatchEvent(new Event('resize'))
    await flushPromises()
    await flushPromises()

    const collapse = wrapper.findAll('button').find((b) => b.text().includes('收起'))
    expect(collapse).toBeTruthy()
    await collapse!.trigger('click')
    await flushPromises()

    // Collapsing brings the clamp back, and the button has to stay.
    expect(expandButton(wrapper)).toBeTruthy()
  })
})

describe('EventsView folding', () => {
  const ev = (over: Record<string, unknown>) => ({
    name: 'e', namespace: 'default', type: 'Warning', reason: 'FindingPod',
    involved_kind: 'Pod', involved_name: 'p1', count: 1,
    last_seen: '2026-10-21T09:00:00Z', message: 'same', ...over,
  })

  it('folds the same event on several pods into one row and sums the count', async () => {
    // 真实集群里一整串是同一句话在 6 个 Pod 上各来一遍 —— 读者要的是
    // 「这件事涉及几个 Pod、重复了多少次」，不是把同一句话读 6 遍。
    vi.mocked(eventsApi.list).mockResolvedValueOnce([
      ev({ name: 'a', involved_name: 'p1', count: 2 }),
      ev({ name: 'b', involved_name: 'p2', count: 3, last_seen: '2026-10-21T09:05:00Z' }),
    ] as any)

    const wrapper = mountEvents()
    await flushPromises()

    expect(wrapper.findAll('p').filter((p) => p.text() === 'same')).toHaveLength(1)
    expect(wrapper.text()).toContain('p1')
    expect(wrapper.text()).toContain('p2')
    // 次数求和（2 + 3），不是各说各的
    expect(wrapper.text()).toContain('5')
    // 折叠行先说明它由 2 条事件合并而来，再给出累计次数；顶部也要说明
    // 2 条事件合并成了 1 行，避免把筛选器的条数和 Event.count 混为一谈。
    expect(wrapper.text()).toContain('2 条事件')
    expect(wrapper.text()).toContain('累计')
    expect(wrapper.text()).toContain('2 条事件合并为 1 行')
  })

  it('keeps events apart when the message differs', async () => {
    vi.mocked(eventsApi.list).mockResolvedValueOnce([
      ev({ name: 'a', involved_name: 'p1', message: 'one' }),
      ev({ name: 'b', involved_name: 'p2', message: 'two' }),
    ] as any)

    const wrapper = mountEvents()
    await flushPromises()

    expect(wrapper.findAll('p').filter((p) => p.text() === 'one')).toHaveLength(1)
    expect(wrapper.findAll('p').filter((p) => p.text() === 'two')).toHaveLength(1)
  })

  it('does not promise a single destination on a folded row', async () => {
    // 多目标的那一行没有「查看详情」：那个链接不知道该去哪。名字自己就是链接。
    vi.mocked(eventsApi.list).mockResolvedValueOnce([
      ev({ name: 'a', involved_name: 'p1' }),
      ev({ name: 'b', involved_name: 'p2' }),
    ] as any)

    const wrapper = mountEvents()
    await flushPromises()

    const overlay = wrapper.findAllComponents(RouterLinkStub).filter((l) =>
      l.classes().join(' ').includes('after:inset-0'),
    )
    expect(overlay).toHaveLength(0)
  })
})

describe('EventsView new event arrivals', () => {
  const ev = (over: Record<string, unknown>) => ({
    name: 'e', namespace: 'default', type: 'Warning', reason: 'FindingPod',
    involved_kind: 'Pod', involved_name: 'p1', count: 1,
    last_seen: '2026-10-21T09:00:00Z', message: 'one', ...over,
  })

  it('animates only rows for events that arrived after the first load', async () => {
    vi.mocked(eventsApi.list).mockResolvedValueOnce([
      ev({ name: 'a', involved_name: 'p1', message: 'one' }),
    ] as any)
    const wrapper = mountEvents()
    await flushPromises()

    const initialRow = wrapper.find('[data-event-key]')
    expect(initialRow.classes()).not.toContain('event-arrive')

    vi.mocked(eventsApi.list).mockResolvedValueOnce([
      ev({ name: 'a', involved_name: 'p1', message: 'one' }),
      ev({ name: 'b', involved_name: 'p2', message: 'two' }),
    ] as any)
    const refresh = wrapper.findAll('button').find((b) => b.attributes('aria-label') === '刷新')
    expect(refresh).toBeTruthy()
    await refresh!.trigger('click')
    await flushPromises()

    const rows = wrapper.findAll('[data-event-key]')
    expect(rows).toHaveLength(2)
    const oldRow = rows.find((r) => r.text().includes('one'))!
    const newRow = rows.find((r) => r.text().includes('two'))!
    expect(oldRow.classes()).not.toContain('event-arrive')
    expect(newRow.classes().join(' ')).toContain('event-arrive')
    // warning rows use the stronger warm-tinted arrival keyframe.
    expect(newRow.classes()).toContain('event-arrive--warning')
  })
})

describe('EventsView event cards', () => {
  it('makes the whole card a click target for pod events', async () => {
    // 这条路是事件页的主路径：读到一条告警 → 点进去看那个 Pod。
    // 之前它只有右下角一个 12px 的「查看详情 ›」，约 60×16px。
    const wrapper = mountEvents()
    await flushPromises()

    const link = wrapper.findAllComponents(RouterLinkStub).find((l) => {
      const to = l.props('to') as { name?: string } | undefined
      return to?.name === 'pod-detail'
    })
    expect(link).toBeTruthy()
    // 链接用 ::after 铺满整张卡，所以它必须不是 relative
    // ——否则覆盖层会以链接为定位祖先，铺不开。
    expect(link!.classes().join(' ')).toContain('after:inset-0')
    expect(link!.classes().join(' ')).not.toContain('relative')
  })

  it('keeps the event message selectable above the card overlay', async () => {
    // 正文是读者真正要读、要复制的东西（上游原文）。它必须抬在整卡
    // 覆盖层之上，否则鼠标按下去是跳转而不是选字。
    const wrapper = mountEvents()
    await flushPromises()
    const msg = wrapper.findAll('p').find((p) => p.text().includes('Back-off restarting'))
    expect(msg).toBeTruthy()
    expect(msg!.classes().join(' ')).toContain('z-10')
  })

  it('renders the event message at the contract size (16px, text-lg)', async () => {
    // DESIGN.md: 事件原文 16px —— 值班时真正要读的内容，比正文大一档。
    const wrapper = mountEvents()
    await flushPromises()
    const msg = wrapper.findAll('p').find((p) => p.text().includes('Back-off restarting'))
    expect(msg).toBeTruthy()
    expect(msg!.classes().join(' ')).toContain('text-lg')
  })

  it('does not dim the repeat count below the contrast floor', async () => {
    // opacity-60 的次要文字在暗色下是 3.2:1，低于 AA 的 4.5:1。
    // 层级改由颜色承担：数字用 foreground，单位用 muted-foreground。
    const wrapper = mountEvents()
    await flushPromises()
    const times = wrapper.findAll('span').find((s) => s.text() === '次')
    expect(times).toBeTruthy()
    expect(times!.classes().join(' ')).not.toContain('opacity-60')
    const count = wrapper.findAll('span').find((s) => s.text() === '4')
    expect(count).toBeTruthy()
    expect(count!.classes().join(' ')).toContain('text-foreground')
  })

  it('drops the 3px accent border from event cards', async () => {
    // 3px 彩色左边框撞上 12px 圆角，检测器判它 side-tab。
    const wrapper = mountEvents()
    await flushPromises()
    const card = wrapper.findAll('div').find((d) => d.classes().includes('rounded-card'))
    expect(card).toBeTruthy()
    expect(card!.classes().join(' ')).not.toContain('border-l-[3px]')
  })
})

describe('EventsView 切回标签页补刷', () => {
  it('离开超过阈值回来就重拉一次', async () => {
    // 03-P2-7：后台标签页会停更，这一页没有轮询 —— 切走 40 分钟回来，
    // 列表还是旧的且没有任何提示。
    const { eventsApi } = await import('@/api/endpoints')
    const list = eventsApi.list as unknown as ReturnType<typeof vi.fn>
    list.mockClear()

    const realNow = Date.now
    let offset = 0
    vi.spyOn(Date, 'now').mockImplementation(() => realNow() + offset)
    const setVisibility = (state: DocumentVisibilityState) =>
      vi.spyOn(document, 'visibilityState', 'get').mockReturnValue(state)

    const w = mount(EventsView, {
      global: { stubs: { RouterLink: RouterLinkStub }, plugins: [i18n] },
      attachTo: document.body,
    })
    await flushPromises()
    const before = list.mock.calls.length

    setVisibility('hidden')
    document.dispatchEvent(new Event('visibilitychange'))
    // 阈值（默认 2 分钟）之内回来：不刷 —— 纯噪声。
    offset += 30_000
    setVisibility('visible')
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(list.mock.calls.length).toBe(before)

    // 离开 3 分钟：该补刷。
    setVisibility('hidden')
    document.dispatchEvent(new Event('visibilitychange'))
    offset += 180_000
    setVisibility('visible')
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(list.mock.calls.length).toBeGreaterThan(before)
    w.unmount()
    vi.restoreAllMocks()
  })
})

describe('EventsView · 事件级 AI 入口', () => {
  it('Pod 事件行给一枚「问 AI」，点击走 Pod 事实（后端读集群），问题点明这条事件', async () => {
    const { createPinia, setActivePinia } = await import('pinia')
    setActivePinia(createPinia())
    const { useAiStore } = await import('@/stores/ai')
    const { eventsApi } = await import('@/api/endpoints')
    vi.mocked(eventsApi.list).mockResolvedValue([
      {
        name: 'ev1', namespace: 'default', type: 'Warning', reason: 'BackOff',
        involved_kind: 'Pod', involved_name: 'cache-001', count: 4,
        last_seen: '2026-10-21T09:00:00Z', message: LONG_MESSAGE,
      },
    ] as never)
    const w = mountEvents()
    await flushPromises()
    const ai = useAiStore()
    const btn = w.findAll('button').find((b) => (b.text() || '').trim() === '问 AI')
    expect(btn, 'Pod 事件行要有问 AI 入口').toBeTruthy()
    await btn!.trigger('click')
    expect(ai.open).toBe(true)
    // 证据由后端读集群组装（Pod 判定 / 容器 / events）—— 不是浏览器拼的一段文本。
    expect(ai.pod?.kind).toBe('podFacts')
    expect(ai.pod?.namespace).toBe('default')
    expect(ai.pod?.name).toBe('cache-001')
    expect(ai.pod?.question).toContain('BackOff')
    expect(ai.pod?.logContent).toBe('')
    w.unmount()
  })

  it('非 Pod 对象的事件行不给这枚按钮（没有对应的证据通路）', async () => {
    const { eventsApi } = await import('@/api/endpoints')
    vi.mocked(eventsApi.list).mockResolvedValue([
      {
        name: 'ev2', namespace: 'default', type: 'Warning', reason: 'FailedMount',
        involved_kind: 'Node', involved_name: 'worker-07', count: 1,
        last_seen: '2026-10-21T09:00:00Z', message: 'mount failed',
      },
    ] as never)
    const w = mountEvents()
    await flushPromises()
    expect(w.findAll('button').some((b) => (b.text() || '').trim() === '问 AI')).toBe(false)
    w.unmount()
  })
})
