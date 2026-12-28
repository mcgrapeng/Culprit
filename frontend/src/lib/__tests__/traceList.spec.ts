/**
 * trace 聚合的行为契约：列表是导航不是报表 —— 按最近活动排序、限量截尾。
 */
import { describe, expect, it } from 'vitest'
import { summarizeTraces, traceIdColor } from '../traceList'

const A = '11111111-2222-3333-4444-555555555555'
const B = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'

describe('summarizeTraces', () => {
  it('聚合行数、错误数与首末时间', () => {
    const out = summarizeTraces([
      { traceId: A, timestamp: '2026-01-01T00:00:01Z', isError: false },
      { traceId: A, timestamp: '2026-01-01T00:00:05Z', isError: true },
      { traceId: A, timestamp: '2026-01-01T00:00:03Z', isError: false },
    ])
    expect(out).toHaveLength(1)
    expect(out[0]).toMatchObject({
      traceId: A, lines: 3, errors: 1,
      firstSeen: '2026-01-01T00:00:01Z',
      lastSeen: '2026-01-01T00:00:05Z',
    })
  })

  it('单行 trace 也是一条（lines=1、无错误）', () => {
    const out = summarizeTraces([{ traceId: B, timestamp: '2026-01-01T00:00:00Z', isError: false }])
    expect(out[0]).toMatchObject({ traceId: B, lines: 1, errors: 0 })
  })

  it('多 trace 按最近活动倒序', () => {
    const out = summarizeTraces([
      { traceId: A, timestamp: '2026-01-01T00:00:01Z', isError: false },
      { traceId: B, timestamp: '2026-01-01T00:00:09Z', isError: false },
    ])
    expect(out.map((t) => t.traceId)).toEqual([B, A])
  })

  it('超限截尾 —— 列表是导航不是报表', () => {
    const entries = Array.from({ length: 10 }, (_, i) => ({
      traceId: `t-${i}`,
      timestamp: `2026-01-01T00:00:${String(i).padStart(2, '0')}Z`,
      isError: false,
    }))
    const out = summarizeTraces(entries, 3)
    expect(out).toHaveLength(3)
    // 最近的三个活下来。
    expect(out.map((t) => t.traceId)).toEqual(['t-9', 't-8', 't-7'])
  })

  it('无 trace 的行由调用方滤掉（这里只认 traceId 非空）', () => {
    expect(summarizeTraces([])).toEqual([])
  })
})

describe('traceIdColor', () => {
  it('同一 trace 永远同一颜色（行竖条与列表色块共用）', () => {
    expect(traceIdColor(A)).toBe(traceIdColor(A))
    expect(traceIdColor(B)).toMatch(/^light-dark\(/)
  })

  // 竖条是**非文字图形指示器**，WCAG 1.4.11 要求 3:1。旧写法（一个亮度 +
  // 调用方叠 `opacity-40/50`）实测 72 个色相全部低于 3:1，暗色下最深的
  // 一批只有 1.4:1 —— 读者看到的是「有的行有竖条有的没有」，而那是「有的
  // 竖条看不见」。所以现在亮度按主题分档，由 `light-dark()` 选，色相不动
  // （色相是身份）。
  it('两个主题各给一个亮度，色相相同（色相是身份，亮度只是可读性）', () => {
    const m = traceIdColor(A).match(
      /^light-dark\(hsl\((\d+) 65% (\d+)%\), hsl\((\d+) 65% (\d+)%\)\)$/,
    )
    expect(m).not.toBeNull()
    const [, lightHue, lightL, darkHue, darkL] = m!.map(Number)
    expect(lightHue).toBe(darkHue)
    // 亮底上要够暗、暗底上要够亮 —— 不存在一个亮度同时满足两个主题。
    expect(lightL).toBeLessThan(darkL)
  })

  it('不同 trace 拿到不同色相（分不清比不够亮更伤这个功能）', () => {
    expect(traceIdColor(A)).not.toBe(traceIdColor(B))
  })
})
