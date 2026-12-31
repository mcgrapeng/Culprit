import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'

const routeRef = reactive<{ query: Record<string, string>; path: string }>({
  query: {},
  path: '/timeline',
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

const whatChanged = vi.fn()
vi.mock('@/api/endpoints', () => ({
  timelineApi: { whatChanged: (...a: unknown[]) => whatChanged(...a) },
}))

import TimelineView from '../TimelineView.vue'
import { getI18n } from '@/i18n'

const i18n = getI18n()

function fact(over: Record<string, unknown> = {}) {
  return {
    kind: 'event',
    at: '2026-01-01T01:00:00Z',
    title: 'BackOff',
    subject_kind: 'Pod',
    subject_name: 'web-1',
    namespace: 'default',
    severity: 'Warning',
    count: 3,
    revision: null,
    detail: 'restarting',
    ...over,
  }
}

function payload(items: unknown[], over: Record<string, unknown> = {}) {
  return {
    total: items.length,
    truncated: false,
    undated: 0,
    unreadable: [],
    items,
    ...over,
  }
}

let mounted: { unmount: () => void } | null = null

async function mountView() {
  const w = mount(TimelineView, { global: { plugins: [getI18n()] } })
  mounted = w
  await flushPromises()
  return w
}

beforeEach(() => {
  i18n.global.locale.value = 'zh-CN'
  routeRef.query = {}
  whatChanged.mockReset()
  whatChanged.mockResolvedValue(payload([fact()]))
})

afterEach(() => {
  mounted?.unmount()
  mounted = null
})

describe('TimelineView', () => {
  it('renders a fact with its title and subject', async () => {
    const w = await mountView()
    expect(whatChanged).toHaveBeenCalled()
    expect(w.text()).toContain('BackOff')
    expect(w.text()).toContain('web-1')
  })

  it('shows the repeat count when an event happened more than once', async () => {
    const w = await mountView()
    expect(w.text()).toContain('× 3')
  })

  it('a rollout fact carries its revision in the title', async () => {
    whatChanged.mockResolvedValue(payload([
      fact({ kind: 'rollout', title: 'web rev 7', severity: null, count: null }),
    ]))
    const w = await mountView()
    expect(w.text()).toContain('web rev 7')
    expect(w.text()).toContain('发布')
  })

  it('says so when the axis is truncated — 200 is not "all of it"', async () => {
    whatChanged.mockResolvedValue(payload([fact()], { total: 500, truncated: true }))
    const w = await mountView()
    expect(w.text()).toContain('只显示最近 1 条')
  })

  it('says so when some facts have no timestamp', async () => {
    whatChanged.mockResolvedValue(payload([fact()], { undated: 3 }))
    const w = await mountView()
    expect(w.text()).toContain('3 条无时间戳')
  })

  it('names the source that could not be read instead of showing an empty axis', async () => {
    // 读不到事件 ≠ 没有事件。这是这一页最重要的一条。
    whatChanged.mockResolvedValue(payload([], { unreadable: ['events'] }))
    const w = await mountView()
    expect(w.text()).toContain('有一部分读不到')
    expect(w.text()).toContain('事件')
  })

  it('an empty unreadable list means everything was readable', async () => {
    const w = await mountView()
    expect(w.text()).not.toContain('有一部分读不到')
  })

  it('shows an empty state when nothing changed', async () => {
    whatChanged.mockResolvedValue(payload([]))
    const w = await mountView()
    expect(w.text()).toContain('没有变更')
  })

  it('says the rollouts source only covers Deployment rollouts', async () => {
    // 一整页「没有变更」不能被读成「没人发过版」—— 这条轴只读 ReplicaSet
    // 的 revision（Deployment 的滚动），StatefulSet / DaemonSet 不在其中。
    const w = await mountView()
    expect(w.text()).toContain('StatefulSet')
    expect(w.text()).toContain('Deployment')
  })

  it('shows a permission-denied panel on 403', async () => {
    const err = Object.assign(new Error('forbidden'), { response: { status: 403 } })
    whatChanged.mockRejectedValue(err)
    const w = await mountView()
    expect(w.text()).toContain('没有权限查看时间线')
    // 拒绝来自集群，不是 Culprit 的某个权限码 —— 文案说清是哪一侧。
    expect(w.text()).toContain('集群')
  })
})
