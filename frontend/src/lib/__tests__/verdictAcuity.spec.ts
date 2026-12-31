import { describe, expect, it } from 'vitest'
import { verdictAcuityClass } from '../verdictAcuity'

describe('verdictAcuityClass：判定格四色，读不到的维度不是绿色', () => {
  it('error / warning 保持自己的颜色，与未读维度无关', () => {
    expect(verdictAcuityClass('error', [])).toBe('bg-error')
    expect(verdictAcuityClass('error', ['x'])).toBe('bg-error')
    expect(verdictAcuityClass('warning', [])).toBe('bg-warning')
    expect(verdictAcuityClass('warning', ['x'])).toBe('bg-warning')
  })

  it('success 且没有读不到的维度是绿色', () => {
    expect(verdictAcuityClass('success', [])).toBe('bg-success')
  })

  it('success 但有读不到的维度是灰色 —— 不是「稳定」', () => {
    for (const dims of [['x'], ['memory_pressure', 'disk_pressure'], ['endpoints']]) {
      expect(verdictAcuityClass('success', dims), dims.join(',')).toBe('bg-muted-foreground/65')
    }
  })

  it('旧后端没有 tone 字段但报了读不到的维度也是灰色，不是绿色', () => {
    expect(verdictAcuityClass(undefined, ['pod_count'])).toBe('bg-muted-foreground/65')
    expect(verdictAcuityClass(null, ['pod_count'])).toBe('bg-muted-foreground/65')
  })

  it('缺省 / 空串且没有读不到的维度落到绿色（既有语义）', () => {
    expect(verdictAcuityClass(undefined, [])).toBe('bg-success')
    expect(verdictAcuityClass('', undefined)).toBe('bg-success')
    expect(verdictAcuityClass(undefined, null)).toBe('bg-success')
  })
})
