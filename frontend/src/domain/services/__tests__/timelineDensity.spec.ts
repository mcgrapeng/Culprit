import { describe, expect, it } from 'vitest'
import {
  bucketHeights,
  bucketTimeline,
  chooseStepMs,
  MAX_BUCKETS,
} from '../timelineDensity'
import type { TimelineFactOut } from '@/api/types'

function fact(at: string, kind: string = 'event'): TimelineFactOut {
  return {
    kind,
    at,
    title: 't',
    subject_kind: 'Pod',
    subject_name: 'p',
    namespace: 'default',
    severity: null,
    count: null,
    revision: null,
    detail: '',
  }
}

describe('chooseStepMs', () => {
  it('跨度很短时用最细的档（1 分钟）', () => {
    expect(chooseStepMs(30_000)).toBe(60_000)
  })

  it('跨度变宽时步长跟着变粗', () => {
    const short = chooseStepMs(10 * 60_000)
    const long = chooseStepMs(10 * 24 * 60 * 60_000)
    expect(long).toBeGreaterThan(short)
  })

  it('跨度为 0 时给最细档，不给 0（0 会除零）', () => {
    expect(chooseStepMs(0)).toBe(60_000)
  })
})

describe('bucketTimeline', () => {
  it('没有事实时返回 null（而不是空数组 —— 空数组画出来是一张空图）', () => {
    expect(bucketTimeline([])).toBeNull()
  })

  it('没有时间戳的事实不进桶', () => {
    const bad = { ...fact('2026-01-01T00:00:00Z'), at: 'not-a-date' }
    expect(bucketTimeline([bad])).toBeNull()
  })

  it('按来源分别计数', () => {
    const t0 = '2026-01-01T00:00:00Z'
    const r = bucketTimeline([
      fact(t0, 'event'),
      fact(t0, 'event'),
      fact(t0, 'rollout'),
      fact(t0, 'container_start'),
    ])!
    const bucket = r.buckets[0]!
    expect(bucket.total).toBe(4)
    expect(bucket.byKind.event).toBe(2)
    expect(bucket.byKind.rollout).toBe(1)
    expect(bucket.byKind.container_start).toBe(1)
  })

  it('同一桶里的事实总数等于三类之和', () => {
    const t0 = '2026-01-01T00:00:00Z'
    const r = bucketTimeline([fact(t0, 'event'), fact(t0, 'rollout'), fact(t0, 'container_start')])!
    for (const b of r.buckets) {
      expect(b.total).toBe(b.byKind.event + b.byKind.rollout + b.byKind.container_start)
    }
  })

  it('全部事实都被分到某个桶里 —— 不重不漏', () => {
    const facts = [
      fact('2026-01-01T00:00:10Z'),
      fact('2026-01-01T00:00:20Z'),
      fact('2026-01-01T00:01:30Z'),
      fact('2026-01-01T00:05:00Z'),
    ]
    const r = bucketTimeline(facts)!
    const counted = r.buckets.reduce((n, b) => n + b.total, 0)
    expect(counted).toBe(facts.length)
  })

  it('桶是左闭右开的：恰好落在边界上的事实只算进一个桶', () => {
    // 步长由数据自己定（每桶装三四条），所以这里不写死「相隔 1 分钟就在
    // 两个桶里」—— 真正的不变量是：**任何一条事实都只落在一个桶里**，
    // 而落在桶边界上的那条不会同时算进两个。
    const r = bucketTimeline([
      fact('2026-01-01T00:00:00Z'),
      fact('2026-01-01T00:01:00Z'),
      fact('2026-01-01T00:02:00Z'),
      fact('2026-01-01T00:03:00Z'),
      fact('2026-01-01T00:04:00Z'),
    ])!
    const counted = r.buckets.reduce((n, b) => n + b.total, 0)
    expect(counted).toBe(5)
    // 没有桶被重复计入同一条事实。
    for (const b of r.buckets) expect(b.total).toBeLessThanOrEqual(5)
  })

  it('桶数不超过上限（一条 DOM 节点就是一根柱子）', () => {
    const many = Array.from({ length: 400 }, (_, i) =>
      fact(new Date(Date.UTC(2026, 0, 1) + i * 60_000).toISOString()),
    )
    const r = bucketTimeline(many)!
    expect(r.buckets.length).toBeLessThanOrEqual(MAX_BUCKETS)
  })

  it('跨度很宽时桶数仍然有界', () => {
    const many = Array.from({ length: 200 }, (_, i) =>
      fact(new Date(Date.UTC(2026, 0, 1) + i * 36 * 60 * 60_000).toISOString()),
    )
    const r = bucketTimeline(many)!
    expect(r.buckets.length).toBeLessThanOrEqual(MAX_BUCKETS)
  })

  it('桶起点对齐到步长边界', () => {
    const r = bucketTimeline([fact('2026-01-01T00:00:37Z')])!
    expect(Date.parse(r.buckets[0]!.at) % r.stepMs).toBe(0)
  })

  it('步长是对齐后桶数不超过目标值（不为 0）', () => {
    const r = bucketTimeline([fact('2026-01-01T00:00:00Z'), fact('2026-01-01T03:00:00Z')])!
    expect(r.stepMs).toBeGreaterThan(0)
  })

  it('突发数据：密集的那一段要能被分开（不被摊成一根柱子）', () => {
    // 真实集群最常见的形状：30 条事件挤在头 10 分钟里，另有几条散在 6 小时后。
    const base = Date.UTC(2026, 0, 1, 1, 0)
    const burst = Array.from({ length: 30 }, (_, i) =>
      fact(new Date(base + i * 20_000).toISOString()),
    )
    const sparse = Array.from({ length: 10 }, (_, i) =>
      fact(new Date(base + 6 * 3600_000 + i * 600_000).toISOString()),
    )
    const r = bucketTimeline([...burst, ...sparse])!
    const nonEmpty = r.buckets.filter((b) => b.total > 0)
    // 密集的那 30 条要落在多根柱子上，而不是全挤进一根。
    const burstBuckets = nonEmpty.filter((b) =>
      Date.parse(b.at) < base + 15 * 60_000,
    )
    expect(burstBuckets.length).toBeGreaterThan(3)
  })

  it('突发数据：稀疏的那几段仍在轴上（步长变细不等于丢掉数据）', () => {
    const base = Date.UTC(2026, 0, 1, 1, 0)
    const burst = Array.from({ length: 30 }, (_, i) =>
      fact(new Date(base + i * 20_000).toISOString()),
    )
    const late = fact(new Date(base + 6 * 3600_000).toISOString())
    const r = bucketTimeline([...burst, late])!
    const counted = r.buckets.reduce((n, b) => n + b.total, 0)
    expect(counted).toBe(31)
  })

  it('**一条事实都不能丢** —— 桶数上限不该靠截断达成', () => {
    // 跨度极宽（4 个月）+ 大量事实：桶数会超上限，此时要把步长调粗，
    // 而不是把多出来的桶连同里面的事实一起砍掉。
    const base = Date.UTC(2026, 0, 1)
    const facts = Array.from({ length: 500 }, (_, i) =>
      fact(new Date(base + i * 6 * 3600_000).toISOString()),
    )
    const r = bucketTimeline(facts)!
    const counted = r.buckets.reduce((n, b) => n + b.total, 0)
    expect(counted).toBe(500)
    expect(r.buckets.length).toBeLessThanOrEqual(MAX_BUCKETS)
  })

  it('均匀分布的数据也分得开（步长不会细到每条一根柱子）', () => {
    const base = Date.UTC(2026, 0, 1)
    const even = Array.from({ length: 60 }, (_, i) =>
      fact(new Date(base + i * 10 * 60_000).toISOString()),
    )
    const r = bucketTimeline(even)!
    const nonEmpty = r.buckets.filter((b) => b.total > 0)
    // 60 条均匀分布在 10 小时里 —— 每桶不该只有 1 条（那会是一排等高细柱）。
    expect(nonEmpty.length).toBeLessThan(60)
    expect(nonEmpty.length).toBeGreaterThan(5)
    // 但也不能粗到全挤进一根柱子。
    expect(Math.max(...r.buckets.map((b) => b.total))).toBeGreaterThan(1)
  })

  it('突发数据：密集的那一段不能并成一根柱子', () => {
    const base = Date.UTC(2026, 0, 1, 1, 0)
    const burst = Array.from({ length: 30 }, (_, i) =>
      fact(new Date(base + i * 20_000).toISOString()),
    )
    const sparse = Array.from({ length: 10 }, (_, i) =>
      fact(new Date(base + 6 * 3600_000 + i * 600_000).toISOString()),
    )
    const r = bucketTimeline([...burst, ...sparse])!
    // 密集段最高的那根柱子不能装下全部 30 条 —— 否则密度图什么也没说。
    const peak = Math.max(...r.buckets.map((b) => b.total))
    expect(peak).toBeLessThan(30)
    // 但也不该一根一条（那是栅栏，不是形状）。
    expect(peak).toBeGreaterThan(1)
  })
})

describe('bucketHeights', () => {
  it('按最大值归一 —— 最高的那根是 1', () => {
    const heights = bucketHeights([
      { at: 'x', total: 2, byKind: { event: 2, rollout: 0, container_start: 0 } },
      { at: 'y', total: 10, byKind: { event: 10, rollout: 0, container_start: 0 } },
    ])
    expect(heights[0]).toBeCloseTo(0.2)
    expect(heights[1]).toBe(1)
  })

  it('全为 0 时返回全 0，不返回 NaN', () => {
    const heights = bucketHeights([
      { at: 'x', total: 0, byKind: { event: 0, rollout: 0, container_start: 0 } },
    ])
    expect(heights[0]).toBe(0)
    expect(Number.isNaN(heights[0]!)).toBe(false)
  })
})
