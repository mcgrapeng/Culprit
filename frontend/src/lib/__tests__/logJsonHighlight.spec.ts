import { describe, expect, it } from 'vitest'
import { formatJsonLines, tokenizeJsonLine } from '../logJsonHighlight'

/**
 * 这几条守的是 Signal Rule 那一条：**只有 key 有颜色，值一律前景色**。
 * 绿在这个产品里是「就绪」、红是「坏了」—— 让每个 `false` 都印成红字
 * 等于让数据冒充信号。
 */
describe('tokenizeJsonLine', () => {
  it('key 染信息蓝，字符串值不染', () => {
    const out = tokenizeJsonLine('"status": "ok"')
    expect(out).toContain('<span class="text-info">"status"</span>')
    // 值不该带任何状态色。
    expect(out).not.toContain('text-success')
    expect(out).not.toContain('text-error')
  })

  it('布尔与数字都是前景色，不是信号色', () => {
    const out = tokenizeJsonLine('"ready": false, "n": 3')
    expect(out).toContain('<span class="text-foreground">false</span>')
    expect(out).toContain('<span class="text-foreground">3</span>')
    expect(out).not.toContain('text-error')
  })

  it('HTML 转义 —— 这些字符串会走 v-html 进 DOM', () => {
    const out = tokenizeJsonLine('"a < b & c"')
    expect(out).toContain('&lt;')
    expect(out).toContain('&amp;')
    expect(out).not.toContain('<b>')
  })
})

describe('formatJsonLines', () => {
  it('按层给缩进（层级数，不是空格数）', () => {
    const out = formatJsonLines({ a: { b: 1 } })
    expect(out.map((l) => l.indent)).toEqual([0, 1, 2, 1, 0])
    expect(out.map((l) => l.num)).toEqual([1, 2, 3, 4, 5])
  })

  it('null / undefined 给空数组（没有可画的）', () => {
    expect(formatJsonLines(null)).toEqual([])
    expect(formatJsonLines(undefined)).toEqual([])
  })

  it('数组也能拍（不是只有对象）', () => {
    const out = formatJsonLines([1, 2])
    expect(out.length).toBeGreaterThan(0)
    expect(out[0]!.indent).toBe(0)
  })
})
