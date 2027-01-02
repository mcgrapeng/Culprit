/**
 * 时间直方图的纯计算 —— 三条口径逐条钉住。
 *
 * 1. 桶边界是**等宽时间**（不是等宽行数）；
 * 2. 无法解析时间戳的行不进任何桶，计入 `unparsed`；
 * 3. **空桶保留**（count 0）—— 丢掉空桶会让两次尖峰看起来挨在一起。
 */
import { describe, expect, it } from 'vitest'
import {
  DEFAULT_BUCKETS,
  MAX_BUCKETS,
  MIN_BUCKETS,
  bucketHeight,
  buildTimeHistogram,
  errorShare,
  isErrorRow,
} from '../logHistogram'

function row(ts: string, severity = 'info') {
  return { timestamp: ts, severity }
}

describe('buildTimeHistogram', () => {
  it('按等宽时间分桶，每行落进它那一桶', () => {
    const h = buildTimeHistogram([
      row('2026-01-01T00:00:00Z'),
      row('2026-01-01T00:00:30Z'),
      row('2026-01-01T00:01:00Z'),
      row('2026-01-01T00:01:30Z', 'error'),
    ], 4)
    expect(h.buckets).toHaveLength(4)
    expect(h.buckets.map((b) => b.count)).toEqual([1, 1, 1, 1])
    expect(h.buckets[3]!.errors).toBe(1)
    expect(h.min).toBe(Date.parse('2026-01-01T00:00:00Z'))
    expect(h.max).toBe(Date.parse('2026-01-01T00:01:30Z'))
  })

  it('尖峰落在它自己那一桶 —— 不是按行数平摊', () => {
    // 跨度正好 100 秒，两桶各 50 秒：前 50 秒 3 行、后 50 秒 6 行。
    const h = buildTimeHistogram([
      row('2026-01-01T00:00:00Z'),
      row('2026-01-01T00:00:10Z'),
      row('2026-01-01T00:00:20Z'),
      row('2026-01-01T00:00:50Z'),
      row('2026-01-01T00:01:00Z'),
      row('2026-01-01T00:01:10Z'),
      row('2026-01-01T00:01:20Z'),
      row('2026-01-01T00:01:30Z'),
      row('2026-01-01T00:01:40Z'),
    ], 2)
    expect(h.buckets.map((b) => b.count)).toEqual([3, 6])
  })

  it('自己数的直方图知道错误数（页面级的那两张图）', () => {
    const h = buildTimeHistogram([
      row('2026-01-01T00:00:00Z', 'error'),
      row('2026-01-01T00:00:10Z', 'info'),
    ], 2)
    // 自己数当前可见的行 → 错误数是真的。
    expect(h.errorsKnown).toBe(true)
    expect(h.buckets.reduce((s, b) => s + b.errors, 0)).toBe(1)
  })

  it('空桶保留 —— 两次尖峰之间那一段没有日志，图上必须能看到空', () => {
    const h = buildTimeHistogram([
      row('2026-01-01T00:00:00Z'),
      row('2026-01-01T00:00:10Z'),
      row('2026-01-01T01:00:00Z'),
      row('2026-01-01T01:00:10Z'),
    ], 4)
    expect(h.buckets.map((b) => b.count)).toEqual([2, 0, 0, 2])
    expect(h.buckets[1]!.firstIndex).toBe(-1)
  })

  it('时间戳解析不了的行不进桶，计入 unparsed', () => {
    const h = buildTimeHistogram([
      row('2026-01-01T00:00:00Z'),
      row('not-a-time'),
      row('2026-01-01T00:00:10Z'),
    ], 2)
    expect(h.unparsed).toBe(1)
    expect(h.buckets.reduce((s, b) => s + b.count, 0)).toBe(2)
  })

  it('全部解析不了时返回空桶列表，不编一个时间轴', () => {
    const h = buildTimeHistogram([row('nope'), row('also nope')])
    expect(h.buckets).toEqual([])
    expect(h.unparsed).toBe(2)
  })

  it('全部同一瞬间（跨度为 0）退成 1 桶，仍如实报「都在这一刻」', () => {
    const h = buildTimeHistogram([
      row('2026-01-01T00:00:00Z'),
      row('2026-01-01T00:00:00Z'),
      row('2026-01-01T00:00:00Z'),
    ], 20)
    expect(h.buckets).toHaveLength(1)
    expect(h.buckets[0]!.count).toBe(3)
  })

  it('max 那一点（正好等于上界）被夹回最后一桶，不越界', () => {
    const h = buildTimeHistogram([
      row('2026-01-01T00:00:00Z'),
      row('2026-01-01T00:00:30Z'),
      row('2026-01-01T00:01:00Z'),
    ], 3)
    expect(h.buckets.reduce((s, b) => s + b.count, 0)).toBe(3)
    expect(h.buckets.at(-1)!.count).toBeGreaterThan(0)
  })

  it('桶数按调用方给的来，只有上限被夹', () => {
    const many = [
      row('2026-01-01T00:00:00Z'),
      row('2026-01-01T01:00:00Z'),
    ]
    // 纯计算不替调用方决定粒度：要 2 桶就给 2 桶。
    expect(buildTimeHistogram(many, 2).buckets).toHaveLength(2)
    expect(buildTimeHistogram(many, 1).buckets).toHaveLength(1)
    expect(buildTimeHistogram(many, 9999).buckets).toHaveLength(MAX_BUCKETS)
    expect(buildTimeHistogram(many).buckets).toHaveLength(DEFAULT_BUCKETS)
    expect(MIN_BUCKETS).toBe(1)
  })

  it('firstIndex 是桶里第一行在输入数组里的下标', () => {
    const h = buildTimeHistogram([
      row('2026-01-01T00:00:00Z'),
      row('2026-01-01T00:00:10Z'),
      row('2026-01-01T00:01:00Z'),
      row('2026-01-01T00:01:10Z'),
    ], 2)
    expect(h.buckets[0]!.firstIndex).toBe(0)
    expect(h.buckets[1]!.firstIndex).toBe(2)
  })
})

describe('bucketHeight / errorShare / isErrorRow', () => {
  it('平方根刻度：1 行的桶在 100 行的尖峰旁仍看得见', () => {
    const one = { start: 0, end: 1, count: 1, errors: 0, firstIndex: -1 }
    const hundred = { start: 0, end: 1, count: 100, errors: 0, firstIndex: -1 }
    const r = bucketHeight(one, 100)
    expect(r).toBeCloseTo(0.1, 5)
    expect(bucketHeight(hundred, 100)).toBeCloseTo(1, 5)
    expect(bucketHeight({ ...one, count: 0 }, 100)).toBe(0)
    expect(bucketHeight(one, 0)).toBe(0)
  })

  it('errorShare 是桶内错误占比，夹在 0..1', () => {
    const b = { start: 0, end: 1, count: 4, errors: 1, firstIndex: -1 }
    expect(errorShare(b)).toBeCloseTo(0.25, 5)
    expect(errorShare({ ...b, count: 0 })).toBe(0)
    expect(errorShare({ ...b, errors: 9 })).toBe(1)
  })

  it('错误级别识别覆盖 error/critical/fatal 等，大小写不敏感', () => {
    for (const s of ['error', 'ERR', 'Critical', 'fatal', 'alert', 'emergency']) {
      expect(isErrorRow(s), s).toBe(true)
    }
    for (const s of ['info', 'warn', 'debug', 'unknown', '', null, undefined]) {
      expect(isErrorRow(s), String(s)).toBe(false)
    }
  })
})
