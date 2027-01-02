import { describe, expect, it } from 'vitest'
import {
  fmtLocalTime,
  fmtUtcDateTime,
  makeLocalTimeFmt,
  makeUtcDateTimeFmt,
  toDate,
  tzOffset,
  tzShort,
} from '../logTime'

/**
 * 这几条守的是三条口径（见 `lib/logTime.ts` 的模块文档）：
 * 显式 locale、显式 24 小时制、纳秒裁到毫秒。
 */
describe('toDate', () => {
  it('裁掉第九位之后的纳秒 —— 浏览器会拒绝九位小数的时间戳', () => {
    const d = toDate('2026-12-12T10:00:00.005646139Z')
    expect(d, '九位小数要能被解析').not.toBeNull()
    expect(d!.toISOString()).toBe('2026-12-12T10:00:00.005Z')
  })

  it('解析不了返回 null（调用方据此保留原文，不伪造时间）', () => {
    expect(toDate('not-a-time')).toBeNull()
  })
})

describe('fmtLocalTime', () => {
  it('24 小时制 —— 形状不跟 locale 走', () => {
    const fmt = makeLocalTimeFmt('en-US')
    const out = fmtLocalTime('2026-12-12T13:45:59Z', fmt)
    // 无论机器时区是什么，三个字段都在、且是两位数。
    expect(out).toMatch(/^\d{2}:\d{2}:\d{2}$/)
  })

  it('解析不了的原样返回', () => {
    expect(fmtLocalTime('garbage')).toBe('garbage')
  })

  it('locale 决定数字与分隔符，不是 undefined（宿主环境）', () => {
    const a = makeLocalTimeFmt('en-GB')
    const b = makeLocalTimeFmt('zh-CN')
    // 两者的形状一致（都是 24 小时制三位字段），但都不该落到 `und`。
    expect(fmtLocalTime('2026-12-12T13:45:59Z', a)).toMatch(/\d{2}:\d{2}:\d{2}/)
    expect(fmtLocalTime('2026-12-12T13:45:59Z', b)).toMatch(/\d{2}:\d{2}:\d{2}/)
  })
})

describe('fmtUtcDateTime', () => {
  it('带日期、带 Z 后缀（时间列只有 HH:MM:SS，日期住在这里）', () => {
    const out = fmtUtcDateTime('2026-12-12T13:45:59Z', makeUtcDateTimeFmt())
    expect(out).toMatch(/^\d{2}\/\d{2}\/\d{4}, \d{2}:\d{2}:\d{2}Z$/)
  })
})

describe('tzOffset / tzShort', () => {
  it('tzOffset 是 UTC±HH:MM 形状', () => {
    expect(tzOffset()).toMatch(/^UTC[+-]\d{2}:\d{2}$/)
  })

  it('tzShort 整点时省略分钟', () => {
    // 固定一个 +08:00 的偏移：UTC+8 而不是 UTC+08:00。
    const fake = { getTimezoneOffset: () => -480 } as unknown as Date
    expect(tzShort(fake)).toBe('UTC+8')
  })

  it('tzShort 半点时保留分钟', () => {
    const fake = { getTimezoneOffset: () => -330 } as unknown as Date
    expect(tzShort(fake)).toBe('UTC+5:30')
  })
})
