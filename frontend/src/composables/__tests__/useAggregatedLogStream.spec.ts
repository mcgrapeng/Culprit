/**
 * 聚合日志实时跟读 —— 新行并进轴、去重、排序、三态诚实。
 *
 * 盯住三件事：
 * 1. **新行真的并进来**，按时间重排、带归属，`total` 跟着涨；
 * 2. **同一行被推两次（重连）不重复** —— 去重按 (timestamp, pod, container,
 *    content)；
 * 3. **三态诚实**：`new EventSource` 没抛错不算连通，`connected` 只在真的
 *    收到帧时才为 true；`denied` / `error(CLOSED)` / `end` 各走各的路。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'

const aggregateStreamUrl = vi.fn(() => '/api/v1/logs/aggregate/stream?x=1')
vi.mock('@/api/endpoints', () => ({
  logsApi: { aggregateStreamUrl: (...a: unknown[]) => aggregateStreamUrl(...(a as [])) },
}))

import { useAggregatedLogStream } from '../useAggregatedLogStream'
import type { AggregatedLogsOut } from '@/api/types'

class FakeES {
  static instances: FakeES[] = []
  url: string
  readyState = 0
  listeners: Record<string, ((e: unknown) => void)[]> = {}
  closed = false
  constructor(url: string) {
    this.url = url
    FakeES.instances.push(this)
  }
  addEventListener(name: string, fn: (e: unknown) => void) {
    (this.listeners[name] ??= []).push(fn)
  }
  emit(name: string, data?: unknown) {
    for (const fn of this.listeners[name] ?? []) fn(data)
  }
  close() { this.closed = true; this.readyState = 2 }
  static reset() { FakeES.instances = [] }
}

type AggLine = NonNullable<AggregatedLogsOut['items']>[number]

function line(over: Partial<AggLine> = {}): AggLine {
  return {
    timestamp: '2026-01-01T00:00:02Z', content: 'new', pod: 'web-1',
    container: 'app', severity: 'info', ...over,
  }
}

function host(initial: AggregatedLogsOut | null, enabled = ref(false)) {
  const data = ref<AggregatedLogsOut | null>(initial)
  const params = ref({
    cluster: 'c1', namespace: 'default', name: 'web', kind: 'Deployment',
  })
  let api!: ReturnType<typeof useAggregatedLogStream>
  const C = defineComponent({
    setup() { api = useAggregatedLogStream({ data, enabled, params }); return () => h('div') },
  })
  mount(C)
  return { api, data, enabled, params }
}

const BASE: AggregatedLogsOut = {
  total: 1, truncated: false, pods_total: 1, pods_read: 1,
  items: [line({ timestamp: '2026-01-01T00:00:01Z', content: 'old' })],
} as AggregatedLogsOut

beforeEach(() => {
  FakeES.reset()
  vi.stubGlobal('EventSource', FakeES as unknown as typeof EventSource)
})

afterEach(() => vi.unstubAllGlobals())

describe('useAggregatedLogStream', () => {
  it('默认关着；开了才建连接，新行按时间并进轴', async () => {
    const { data, enabled } = host(structuredClone(BASE))
    expect(FakeES.instances).toHaveLength(0)
    enabled.value = true
    await nextTick()
    expect(FakeES.instances).toHaveLength(1)
    const es = FakeES.instances[0]
    es.emit('log', { data: JSON.stringify([line({ timestamp: '2026-01-01T00:00:03Z', content: 'newer' })]) })
    // 轴按时间升序：old → new。
    expect(data.value!.items!.map((i) => i.content)).toEqual(['old', 'newer'])
    expect(data.value!.total).toBe(2)
  })

  it('同一行推两次不重复（去重按四元组）', async () => {
    const { data, enabled } = host(structuredClone(BASE))
    enabled.value = true
    await nextTick()
    const es = FakeES.instances[0]
    const t = line({ timestamp: '2026-01-01T00:00:03Z', content: 'x' })
    es.emit('log', { data: JSON.stringify([t]) })
    es.emit('log', { data: JSON.stringify([t]) })
    expect(data.value!.items!.filter((i) => i.content === 'x')).toHaveLength(1)
    expect(data.value!.total).toBe(2)
  })

  it('断开前不把 connected 说成 true；收到帧才置位', async () => {
    const { api, enabled } = host(structuredClone(BASE))
    enabled.value = true
    await nextTick()
    const es = FakeES.instances.at(-1)!
    expect(api.streaming.value).toBe(true)
    expect(api.connected.value).toBe(false)
    es.emit('ping')
    expect(api.connected.value).toBe(true)
  })

  it('denied 帧：报 forbidden 并关流', async () => {
    const { api, enabled } = host(structuredClone(BASE))
    enabled.value = true
    await nextTick()
    const es = FakeES.instances.at(-1)!
    es.emit('denied', { data: '{}' })
    expect(api.error.value).toBe('forbidden')
    expect(es.closed).toBe(true)
  })

  it('end 帧：关掉，不让浏览器每 3s 重连', async () => {
    const { api, enabled } = host(structuredClone(BASE))
    enabled.value = true
    await nextTick()
    const es = FakeES.instances.at(-1)!
    es.emit('end', { data: '{}' })
    expect(api.streaming.value).toBe(false)
    expect(es.closed).toBe(true)
  })

  it('error 只在 CLOSED 时说清（CONNECTING 时浏览器还在重试）', async () => {
    const { api, enabled } = host(structuredClone(BASE))
    enabled.value = true
    await nextTick()
    const es = FakeES.instances.at(-1)!
    es.readyState = 0
    es.emit('error')
    expect(api.error.value).toBeNull()
    es.readyState = 2
    es.emit('error')
    expect(api.error.value).toBe('disconnected')
  })

  it('换目标会重开流（旧连接关掉，参数变了）', async () => {
    const { enabled, params } = host(structuredClone(BASE))
    enabled.value = true
    await nextTick()
    expect(FakeES.instances).toHaveLength(1)
    params.value = { ...params.value, name: 'web-2' }
    await nextTick()
    expect(FakeES.instances).toHaveLength(2)
    expect(FakeES.instances[0].closed).toBe(true)
  })
})
