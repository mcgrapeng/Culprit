/**
 * trace id 的选取 —— 「哪几行属于同一次请求」。
 *
 * 硬约束：面板画竖条用的 trace id 与过滤器用的必须是同一个，否则点了竖条
 * 筛出来的不是那些行。
 */
import { describe, expect, it } from 'vitest'
import { buildTraceIdMap, extractUuids } from '../logTrace'

const UUID_A = '11111111-1111-4111-8111-111111111111'
const UUID_B = '22222222-2222-4222-8222-222222222222'
const UUID_C = '33333333-3333-4333-8333-333333333333'

describe('extractUuids', () => {
  it('取出行里的所有 UUID（小写）', () => {
    expect(extractUuids(`a ${UUID_A.toUpperCase()} b ${UUID_B}`)).toEqual([UUID_A, UUID_B])
  })

  it('没有 UUID 就是空', () => {
    expect(extractUuids('plain text')).toEqual([])
  })
})

describe('buildTraceIdMap', () => {
  it('取跨行共享的那个 UUID，不是行里的第一个', () => {
    // 真实的结构化日志：每行一个 httpRequestId（唯一）+ 一个
    // applicationSessionId（5 行共享）。
    const lines = Array.from({ length: 5 }, (_, i) =>
      `{"httpRequestId":"${UUID_A.slice(0, 8)}-${i}","applicationSessionId":"${UUID_B}"}`,
    )
    const map = buildTraceIdMap(lines)
    // 5 行的 trace id 相同 —— 它们是同一次请求。
    const ids = new Set(lines.map((l) => map.get(l)))
    expect(ids.size).toBe(1)
    expect([...ids][0]).toBe(UUID_B)
  })

  it('每行都不同的 UUID 时取行内第一个（退化行为，与旧的一致）', () => {
    const lines = [
      `start ${UUID_A}`,
      `middle ${UUID_B}`,
      `end ${UUID_C}`,
    ]
    const map = buildTraceIdMap(lines)
    expect(map.get(lines[0]!)).toBe(UUID_A)
    expect(map.get(lines[1]!)).toBe(UUID_B)
    expect(map.get(lines[2]!)).toBe(UUID_C)
  })

  it('没有 UUID 的行返回 null', () => {
    const map = buildTraceIdMap(['plain text'])
    expect(map.get('plain text')).toBeNull()
  })

  it('超出统计窗口的行退回「行内第一个」', () => {
    const lines = Array.from({ length: 30 }, (_, i) => `line ${i} ${UUID_A}`)
    const map = buildTraceIdMap(lines, 10)
    // 窗口外的第 20 行没被统计过 —— 退回第一个 UUID。
    expect(map.get(lines[20]!)).toBe(UUID_A)
  })
})

describe('buildTraceIdMap — 大缓冲与统计窗口稳定', () => {
  it('2000 行之后的行仍取跨行共享 UUID（默认统计整批，不退回第一个）', () => {
    const lines = Array.from({ length: 2500 }, (_, i) => {
      const unique = `aaaaaaaa-0000-4000-8000-${String(i).padStart(12, '0')}`
      return `{"httpRequestId":"${unique}","sessionId":"${UUID_B}","msg":"row ${i}"}`
    })
    const map = buildTraceIdMap(lines)
    expect(map.get(lines[0]!)).toBe(UUID_B)
    expect(map.get(lines[2001]!)).toBe(UUID_B)
    expect(map.get(lines[2499]!)).toBe(UUID_B)
  })

  it('显式 maxRows 窗口外的行也用同一张频次表，不退回行内第一个 UUID', () => {
    const lines = Array.from({ length: 20 }, (_, i) => {
      const unique = `aaaaaaaa-0000-4000-8000-${String(i).padStart(12, '0')}`
      return `{"first":"${unique}","shared":"${UUID_B}"}`
    })
    const map = buildTraceIdMap(lines, 10)
    // 第 15 行在统计窗口外：行内第一个是 unique，但共享 UUID_B 频次最高。
    expect(map.get(lines[15]!)).toBe(UUID_B)
  })
})
