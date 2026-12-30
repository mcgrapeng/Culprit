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


// ── trace id 的形态 ─────────────────────────────────────────────────────
//
// 此前只认带连字符的标准 UUID，而 `log_query` 放行 `[0-9a-f-]{8,}` —— 于是
// W3C / OpenTelemetry 的 32 位无连字符 hex（也是 Tempo / Jaeger UI 里复制出来
// 的那一串）与 Jaeger 的 16 位 hex **永远 0 命中**：读者搜一个标准 trace ID，
// 屏幕返回空。
//
// 只认这三种明确形态，不认任意 hex 串 —— 认定不了就别当 trace。

const W3C = '4bf92f3577b34da6a3ce929d0e0e4736'
const JAEGER = '9f2c11ab3d4e5f60'

describe('trace id 的形态', () => {
  it('认 W3C / OpenTelemetry 的 32 位 hex', () => {
    expect(extractUuids(`{"traceId":"${W3C}","msg":"boom"}`)).toEqual([W3C])
  })

  it('认 Jaeger 的 16 位 hex', () => {
    expect(extractUuids(`trace_id=${JAEGER} boom`)).toEqual([JAEGER])
  })

  it('带连字符的 UUID 照旧', () => {
    expect(extractUuids(`a ${UUID_A} b`)).toEqual([UUID_A])
  })

  it('大写的 hex 归一为小写', () => {
    expect(extractUuids(W3C.toUpperCase())).toEqual([W3C])
  })

  it('8 位 hex 不是 trace 形态（不认，认错会拉进无关的行）', () => {
    expect(extractUuids('{"traceId":"9f2c11ab"}')).toEqual([])
    expect(extractUuids('status=deadbeefcafe')).toEqual([])
  })

  it('32 位 hex 不会从更长的 hex 串里切出来', () => {
    // 40 位（SHA-1）不是 trace id —— 切出前 32 位会把无关的行拉进来。
    expect(extractUuids('sha1=4bf92f3577b34da6a3ce929d0e0e47361a2b3c4')).toEqual([])
  })

  it('跨行共享的 W3C trace id 被选中', () => {
    const lines = Array.from({ length: 5 }, (_, i) =>
      `{"httpRequestId":"${UUID_A.slice(0, 8)}-${i}","traceId":"${W3C}"}`,
    )
    const map = buildTraceIdMap(lines)
    const ids = new Set(lines.map((l) => map.get(l)))
    expect(ids.size).toBe(1)
    expect([...ids][0]).toBe(W3C)
  })
})
