/**
 * 降噪在前端的那一半：把服务端的折叠记录重现成「模型看到的那份片段」。
 *
 * 没有这一步，模型引用的 `boom  (x3)` 与客户端手里的 500 行 `boom` 永远
 * 匹配不上（`aiCitations.ts` 只认整行精确相等），引用角标就此消失 ——
 * 而带重复行的日志恰恰是最需要定位的那一种。
 */
import { describe, expect, it } from 'vitest'
import { applyCollapse, collapseOrigins, isCollapsed, originalFromCollapsed } from '../logDenoise'

describe('applyCollapse', () => {
  it('folds a run into one line with a count, matching the server format', () => {
    const out = applyCollapse(['a', 'b', 'b', 'b', 'c'], [[1, 3]])
    expect(out).toEqual(['a', 'b  (x3)', 'c'])
  })

  it('folds each run when several are recorded', () => {
    const out = applyCollapse(
      ['b', 'b', 'x', 'c', 'c', 'c'],
      [[0, 2], [3, 3]],
    )
    expect(out).toEqual(['b  (x2)', 'x', 'c  (x3)'])
  })

  it('returns the lines untouched when there is no record', () => {
    expect(applyCollapse(['a', 'b'], [])).toEqual(['a', 'b'])
  })

  it('ignores a record whose index is past the end of the lines', () => {
    expect(applyCollapse(['a'], [[99, 5]])).toEqual(['a'])
  })

  it('the folded line is the text the model quotes verbatim', () => {
    // 与服务端 `log_denoise.py` 里的格式逐字节一致 —— 不一致角标就挂不上。
    const out = applyCollapse(['boom', 'boom', 'boom'], [[0, 3]])
    expect(out[0]).toBe('boom  (x3)')
  })
})

describe('originalFromCollapsed', () => {
  it('strips the count marker to get the original line back', () => {
    expect(originalFromCollapsed('boom  (x3)')).toBe('boom')
  })

  it('leaves a line that was not folded alone', () => {
    expect(originalFromCollapsed('plain line')).toBe('plain line')
  })

  it('does not strip a marker-shaped suffix from an unstyled line', () => {
    // 只有「两空格 + (x数字)」才算标记 —— 日志里出现 `(x2)` 是内容。
    expect(originalFromCollapsed('value (x2) here')).toBe('value (x2) here')
  })
})

describe('isCollapsed', () => {
  it('is true only for a folded line', () => {
    expect(isCollapsed('boom  (x3)')).toBe(true)
    expect(isCollapsed('boom')).toBe(false)
  })
})

describe('the folding is the inverse of the marker', () => {
  it('round-trips: fold then strip gives the original text', () => {
    const original = 'dial tcp 10.0.0.1:80: connection refused'
    const folded = applyCollapse([original, original], [[0, 2]])[0]!
    expect(originalFromCollapsed(folded)).toBe(original)
  })
})

describe('collapseOrigins', () => {
  it('maps each folded row back to the original index it came from', () => {
    const lines = ['a', 'b', 'b', 'b', 'c']
    expect(collapseOrigins(lines, [[1, 3]])).toEqual([0, 1, 4])
  })

  it('is the identity when nothing was folded', () => {
    expect(collapseOrigins(['a', 'b'], [])).toEqual([0, 1])
  })

  it('ignores a record past the end, like applyCollapse does', () => {
    expect(collapseOrigins(['a'], [[99, 5]])).toEqual([0])
  })

  it('stays aligned with applyCollapse for overlapping and out-of-order records', () => {
    // 两条函数各算一遍同一份记录，长度与下标必须互相对得上 —— 对不上，
    // 角标点下去就会落到别人那一行。
    const lines = ['a', 'b', 'b', 'b', 'c', 'c', 'd', 'e', 'e']
    const recs: [number, number][] = [[5, 2], [1, 3], [1, 3], [99, 4]]
    const folded = applyCollapse(lines, recs)
    const origins = collapseOrigins(lines, recs)
    expect(origins.length).toBe(folded.length)
    for (let k = 0; k < folded.length; k++) {
      const line = lines[origins[k]!]!
      // 未折叠的行逐字相等；折叠的行是它 + 标记
      expect(folded[k] === line || folded[k]!.startsWith(line)).toBe(true)
    }
  })
})
