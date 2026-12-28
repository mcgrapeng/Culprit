/**
 * trace 聚合的行为契约：列表是导航不是报表 —— 按最近活动排序、限量截尾。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { summarizeTraces, traceIdColor } from '../traceList'

const css = readFileSync(resolve('src/styles/main.css'), 'utf8')
const rootBlock = css.slice(css.indexOf(':root {'), css.indexOf('.dark {'))
const darkBlock = css.slice(css.indexOf('.dark {'), css.indexOf('.dark .overlay-scrim'))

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
    expect(traceIdColor(B)).toMatch(/^hsl\(\d+ 65% var\(--trace-l, 33%\)\)$/)
  })

  // 竖条是**非文字图形指示器**，WCAG 1.4.11 要求 3:1。亮度按主题由 main.css
  // 的 --trace-l 给出（亮 33% / 暗 64%），不用 light-dark()：不支持的浏览器
  // 会把它渲染成透明。色相是身份，不随主题变。
  it('色相固定、亮度交给主题变量，并带回退值', () => {
    const m = traceIdColor(A).match(
      /^hsl\((\d+) 65% var\(--trace-l, (\d+)%\)\)$/,
    )
    expect(m).not.toBeNull()
    const [, hue, fallbackL] = m!.map(Number)
    expect(hue).toBeGreaterThanOrEqual(0)
    expect(fallbackL).toBe(33)
  })

  it('main.css 在两个主题下都定义了 --trace-l', () => {
    expect(rootBlock).toContain('--trace-l: 33%')
    expect(darkBlock).toContain('--trace-l: 64%')
  })

  it('不同 trace 拿到不同色相（分不清比不够亮更伤这个功能）', () => {
    expect(traceIdColor(A)).not.toBe(traceIdColor(B))
  })
})
