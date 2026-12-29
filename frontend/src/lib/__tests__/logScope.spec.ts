/**
 * 范围声明的行为契约：读者和模型看到同一句「这些行是怎么筛出来的」。
 */
import { describe, expect, it } from 'vitest'
import { buildLogScope } from '../logScope'

const clean = { search: '', minSeverity: 0, unknownOnly: false, container: null }

describe('buildLogScope', () => {
  it('没有过滤时不声明范围', () => {
    expect(buildLogScope(clean)).toBe('')
  })

  it('级别下限映射到 level>= 档位名', () => {
    expect(buildLogScope({ ...clean, minSeverity: 3 })).toBe('level>=error')
    expect(buildLogScope({ ...clean, minSeverity: 2 })).toBe('level>=warn')
    expect(buildLogScope({ ...clean, minSeverity: 1 })).toBe('level>=info')
    expect(buildLogScope({ ...clean, minSeverity: 4 })).toBe('level>=critical')
  })

  it('未识别级别是独立过滤器', () => {
    expect(buildLogScope({ ...clean, unknownOnly: true })).toBe('level=unknown')
  })

  it('trace 查询进 trace=，不再重复当搜索词', () => {
    const uuid = '9f2c1a3b-4d5e-4f60-8a7b-0c1d2e3f4a5b'
    expect(buildLogScope({ ...clean, search: `trace:${uuid}` })).toBe(`trace=${uuid}`)
  })

  it('普通搜索词进 search=；含空格加引号', () => {
    expect(buildLogScope({ ...clean, search: 'timeout' })).toBe('search=timeout')
    expect(buildLogScope({ ...clean, search: 'connection refused' })).toBe('search="connection refused"')
  })

  it('时间窗口进范围声明', () => {
    expect(buildLogScope({ ...clean, since: '1h' })).toBe('since=1h')
    expect(buildLogScope({ ...clean, minSeverity: 3, since: '1h' })).toBe('level>=error since=1h')
  })

  it('窗口上界（until）也进范围声明 —— 它和 since 是一扇窗的两端', () => {
    const until = '2026-01-01T00:00:00Z'
    expect(buildLogScope({ ...clean, until })).toBe(`until=${until}`)
    expect(buildLogScope({ ...clean, since: '5m', until })).toBe(`since=5m until=${until}`)
  })

  it('窗口事实排在 search= 之前 —— 它们活得下来，而长的 search= 被截', () => {
    const until = '2026-01-01T00:00:00Z'
    const s = buildLogScope({ ...clean, search: 'timeout', since: '5m', until })
    expect(s).toBe('since=5m until=2026-01-01T00:00:00Z search=timeout')
    expect(s.indexOf('until=')).toBeLessThan(s.indexOf('search='))
  })

  it('长查询不会把窗口上界截成一个看起来合法的时间戳', () => {
    // `search=` 是唯一能长到几百字的一段，而范围声明有 500 字上限、
    // 超了从尾部截。上界排在 search= 之前，才不会被拦腰截断。
    const until = '2026-01-01T00:00:00Z'
    const s = buildLogScope({ ...clean, search: 'a'.repeat(600), since: '5m', until })
    const truncated = s.slice(0, 500)
    expect(truncated).toContain(`until=${until}`)
    // 关键：不能留下 `until=2026-01` 这种看着合法的半个时间戳。
    expect(truncated).not.toMatch(/until=2026-01(?!-01T00:00:00Z)/)
  })

  it('until 含空格时加引号（ISO 带 Z 后缀没有空格，但将来换格式也不会破 token 边界）', () => {
    expect(buildLogScope({ ...clean, until: '2026-01-01 00:00:00' }))
      .toBe('until="2026-01-01 00:00:00"')
  })

  it('没有 until 时不声明（读到最新不是一个上界事实）', () => {
    expect(buildLogScope({ ...clean, since: '1h' })).not.toContain('until=')
    expect(buildLogScope({ ...clean, until: null })).not.toContain('until=')
  })

  it('悬空引号（legacy 路径）也带 until —— 两条路径的范围事实必须一致', () => {
    const until = '2026-01-01T00:00:00Z'
    expect(buildLogScope({ ...clean, search: '"dangling', since: '1h', until }))
      .toBe(`since=1h until=${until} search="\\"dangling"`)
  })

  it('多条件 AND 拼接', () => {
    const s = buildLogScope({
      search: 'timeout', minSeverity: 3, unknownOnly: false, container: 'app',
    })
    expect(s).toBe('level>=error container=app search=timeout')
  })

  it('未知档位回退 info，不抛错', () => {
    expect(buildLogScope({ ...clean, minSeverity: 9 })).toBe('level>=info')
  })
})
