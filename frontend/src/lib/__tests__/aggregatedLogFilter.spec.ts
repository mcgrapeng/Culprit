/**
 * 聚合日志筛选的行为契约：读回来的状态必须能信、每枚芯片上的数字必须等于
 * 「点了之后会看到几行」。
 */
import { afterEach, describe, expect, it } from 'vitest'
import {
  DEFAULT_AGGREGATED_FILTER,
  chipCounts,
  distinctValues,
  filterByAttribution,
  isDefaultFilterState,
  readFilterState,
  sanitizeFilterState,
  writeFilterState,
  type AggregatedFilterState,
  type AttributedLine,
} from '../aggregatedLogFilter'

function line(over: Partial<AttributedLine> = {}): AttributedLine {
  return {
    timestamp: '2026-01-01T00:00:00Z',
    content: 'boom',
    pod: 'web-1',
    container: 'app',
    severity: 'error',
    ...over,
  }
}

const KEY = 'culprit:test-aggregated-log-filter'

afterEach(() => {
  try { sessionStorage.removeItem(KEY) } catch { /* 存储不可用 */ }
})

describe('sanitizeFilterState', () => {
  it('每一项单独校验：认不出来的回落默认值', () => {
    const s = sanitizeFilterState({
      search: 42, minSeverity: 'lots', unknownOnly: 7, caseSensitive: 'yes',
      regexMode: null, pod: 3, container: {},
    })
    expect(s).toEqual(DEFAULT_AGGREGATED_FILTER)
  })

  it('负的 / 非整数的档位不算数', () => {
    // 一个坏掉的档位会是 NaN，而 NaN 的比较结果是把整页日志藏光。
    expect(sanitizeFilterState({ minSeverity: -1 }).minSeverity).toBe(0)
    expect(sanitizeFilterState({ minSeverity: 1.5 }).minSeverity).toBe(0)
    expect(sanitizeFilterState({ minSeverity: 3 }).minSeverity).toBe(3)
  })

  it('芯片表达不了的档位回落 0 —— 不然整条轴会被藏光而没有一枚芯片是选中态', () => {
    // 芯片只提供 0 / 1 / 2 / 3（info / warn / error）。99 把所有行都排掉，
    // 而 4（critical）没有任何芯片能点亮，读者看不到是什么在过滤。
    expect(sanitizeFilterState({ minSeverity: 99 }).minSeverity).toBe(0)
    expect(sanitizeFilterState({ minSeverity: 4 }).minSeverity).toBe(0)
    expect(sanitizeFilterState({ minSeverity: 1 }).minSeverity).toBe(1)
    expect(sanitizeFilterState({ minSeverity: 2 }).minSeverity).toBe(2)
  })

  it('不是对象就整份回落默认值', () => {
    expect(sanitizeFilterState(null)).toEqual(DEFAULT_AGGREGATED_FILTER)
    expect(sanitizeFilterState('nope')).toEqual(DEFAULT_AGGREGATED_FILTER)
  })

  it('unknownOnly 与 minSeverity 互斥 —— 同时为真会亮两枚芯片，而引擎只看 unknownOnly', () => {
    expect(sanitizeFilterState({ minSeverity: 2, unknownOnly: true })).toEqual({
      ...DEFAULT_AGGREGATED_FILTER, unknownOnly: true, minSeverity: 0,
    })
    // 单独的 minSeverity / unknownOnly 各自保留。
    expect(sanitizeFilterState({ minSeverity: 2 }).minSeverity).toBe(2)
    expect(sanitizeFilterState({ unknownOnly: true })).toEqual({
      ...DEFAULT_AGGREGATED_FILTER, unknownOnly: true,
    })
  })

  it('合法的值逐一留下', () => {
    const full: AggregatedFilterState = {
      search: 'timeout -healthz',
      minSeverity: 2,
      unknownOnly: false,
      caseSensitive: true,
      regexMode: true,
      pod: 'web-1',
      container: 'app',
    }
    expect(sanitizeFilterState(full)).toEqual(full)
  })
})

describe('readFilterState / writeFilterState', () => {
  it('写进去再读回来是同一份', () => {
    const s: AggregatedFilterState = {
      ...DEFAULT_AGGREGATED_FILTER,
      search: 'level:err', minSeverity: 3, pod: 'web-2',
    }
    writeFilterState(KEY, s)
    expect(readFilterState(KEY)).toEqual(s)
  })

  it('全是默认值就不写 —— 「没有筛选」不是一个要记的状态', () => {
    writeFilterState(KEY, { ...DEFAULT_AGGREGATED_FILTER, search: 'x' })
    writeFilterState(KEY, DEFAULT_AGGREGATED_FILTER)
    expect(sessionStorage.getItem(KEY)).toBeNull()
  })

  it('没存过就是默认值', () => {
    expect(readFilterState(KEY)).toEqual(DEFAULT_AGGREGATED_FILTER)
  })

  it('存了半截坏值只丢坏的那格，其余照旧', () => {
    sessionStorage.setItem(KEY, JSON.stringify({ minSeverity: 'lots', pod: 'web-2' }))
    const s = readFilterState(KEY)
    expect(s.minSeverity).toBe(0)
    expect(s.pod).toBe('web-2')
  })

  it('isDefaultFilterState 只认「每一格都是默认」', () => {
    expect(isDefaultFilterState(DEFAULT_AGGREGATED_FILTER)).toBe(true)
    expect(isDefaultFilterState({ ...DEFAULT_AGGREGATED_FILTER, regexMode: true })).toBe(false)
    expect(isDefaultFilterState({ ...DEFAULT_AGGREGATED_FILTER, pod: 'web-1' })).toBe(false)
  })
})

describe('distinctValues', () => {
  it('去重并排序，轴上的芯片顺序不跟着最新一行换位', () => {
    const lines = [line({ pod: 'web-2' }), line({ pod: 'web-1' }), line({ pod: 'web-2' })]
    expect(distinctValues(lines, 'pod')).toEqual(['web-1', 'web-2'])
  })

  it('空轴没有取值', () => {
    expect(distinctValues([], 'pod')).toEqual([])
  })
})

describe('chipCounts / filterByAttribution', () => {
  it('chipCounts 数是「点了这枚芯片会看到几行」', () => {
    const lines = [
      line({ pod: 'web-1' }), line({ pod: 'web-1' }), line({ pod: 'web-2' }),
    ]
    const c = chipCounts(lines, 'pod')
    expect(c.all).toBe(3)
    expect(c.byValue).toEqual({ 'web-1': 2, 'web-2': 1 })
  })

  it('两个维度可以同时套，行还是原来那些对象', () => {
    const keep = line({ pod: 'web-1', container: 'app' })
    const lines = [keep, line({ pod: 'web-2', container: 'app' }), line({ pod: 'web-1', container: 'sidecar' })]
    const out = filterByAttribution(lines, 'web-1', 'app')
    expect(out).toEqual([keep])
    // 同一个引用：`pod` 是这一页的一半意义，不能在这一步丢掉。
    expect(out[0]).toBe(keep)
  })

  it('没有选择时返回原数组（只读引用，不做整表 slice 拷贝）', () => {
    const lines = [line()]
    const out = filterByAttribution(lines, null, null)
    expect(out).toEqual(lines)
    expect(out).toBe(lines)
  })
})
