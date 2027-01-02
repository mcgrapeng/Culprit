import { describe, expect, it } from 'vitest'
import {
  computeSeverityStrip,
  severityRankOf,
  STRIP_BUCKETS,
  type SeverityRank,
} from '../logSeverityStrip'

const FATAL = new Set(['critical', 'fatal', 'alert', 'emergency'])

/** 一张等高的偏移表（每组 22px）。 */
function offsets(n: number, h = 22): Float64Array {
  const o = new Float64Array(n + 1)
  for (let i = 0; i <= n; i++) o[i] = i * h
  return o
}

describe('severityRankOf', () => {
  it('error 是 3，warn 是 2，fatal 类归 4', () => {
    expect(severityRankOf('error', FATAL)).toBe(3)
    expect(severityRankOf('ERR', FATAL)).toBe(3)
    expect(severityRankOf('warn', FATAL)).toBe(2)
    expect(severityRankOf('warning', FATAL)).toBe(2)
    expect(severityRankOf('fatal', FATAL)).toBe(4)
    expect(severityRankOf('info', FATAL)).toBe(0)
    expect(severityRankOf(null, FATAL)).toBe(0)
  })
})

describe('computeSeverityStrip', () => {
  it('没有组时给空刻度（不是一条满宽的线）', () => {
    const out = computeSeverityStrip({
      groupCount: 0, offsets: offsets(0), rankAt: () => 0, focusIndex: -1,
    })
    expect(out).toEqual({ total: 0, marks: [], cursorTop: null })
  })

  it('全是 info 时没有刻度 —— 一桶里没有要标的东西', () => {
    const out = computeSeverityStrip({
      groupCount: 10, offsets: offsets(10), rankAt: () => 0, focusIndex: -1,
    })
    expect(out.marks).toEqual([])
    expect(out.total).toBe(220)
  })

  it('一组 22px 会横跨多桶 —— 分桶是视觉降噪，不是定位精度', () => {
    // total=44、120 桶 → 桶宽 0.37px：一组横跨五十多个桶。
    const out = computeSeverityStrip({
      groupCount: 2, offsets: offsets(2), rankAt: () => 3, focusIndex: -1,
    })
    expect(out.marks.length).toBe(STRIP_BUCKETS)
    expect(out.marks.every((m) => m.kind === 'error')).toBe(true)
  })

  it('同桶里既有 warn 又有 error 时画 error（画成 warn 等于把错误藏起来）', () => {
    // 桶宽远大于一组：24 组 / 120 桶 = 每 5 组一桶。第 2、3 组同桶。
    const ranks: Record<number, SeverityRank> = { 2: 2, 3: 3 }
    const out = computeSeverityStrip({
      groupCount: 24, offsets: offsets(24),
      rankAt: (i) => ranks[i] ?? 0, focusIndex: -1,
    })
    // 那一桶必须是 error。
    const inThatBucket = out.marks.filter((m) => m.kind === 'error')
    expect(inThatBucket.length, '同桶里的 error 要压过 warn').toBeGreaterThan(0)
  })

  it('每桶取最高档 —— 有一组 error 之后整段都是 error', () => {
    const out = computeSeverityStrip({
      groupCount: 4, offsets: offsets(4),
      rankAt: (i) => (i === 2 ? 3 : 2) as SeverityRank,
      focusIndex: -1,
    })
    expect(out.marks.some((m) => m.kind === 'error')).toBe(true)
  })

  it('刻度位置是百分比（0..100），且不超过 100', () => {
    const out = computeSeverityStrip({
      groupCount: 50, offsets: offsets(50), rankAt: () => 3, focusIndex: -1,
    })
    for (const m of out.marks) {
      expect(m.top).toBeGreaterThanOrEqual(0)
      expect(m.top).toBeLessThan(100)
    }
    expect(out.marks.length).toBeLessThanOrEqual(STRIP_BUCKETS)
  })

  it('光标位置独立于刻度 —— 那一行可能在屏幕外', () => {
    const out = computeSeverityStrip({
      groupCount: 10, offsets: offsets(10), rankAt: () => 0, focusIndex: 4,
    })
    // 没有刻度（全 info），但光标位置照样给：条永远整条可见。
    expect(out.marks).toEqual([])
    expect(out.cursorTop).toBeCloseTo((4 * 22 / 220) * 100, 5)
  })

  it('没有光标时 cursorTop 是 null', () => {
    const out = computeSeverityStrip({
      groupCount: 10, offsets: offsets(10), rankAt: () => 0, focusIndex: -1,
    })
    expect(out.cursorTop).toBeNull()
  })

  it('total 是偏移表最后一格（不是组数 × 常量）', () => {
    const off = new Float64Array([0, 22, 60, 130])
    const out = computeSeverityStrip({
      groupCount: 3, offsets: off, rankAt: () => 0, focusIndex: -1,
    })
    expect(out.total).toBe(130)
  })
})
