/**
 * 聚合页范围声明的契约：发给模型的那句「这些行是怎么选出来的」。
 *
 * 每一格都有它防的那个谎：
 * - `filtered=筛后/总` 防「只有 error 行的子集被当成整条轴」；
 * - `unreadable` / `skipped` / `pods=` 防「读了 2 个副本当读完了整个工作负载」；
 * - `axis-truncated` 防「被截掉的那些当成不存在」；
 * - 上限 500 防 `AIAnalyzeIn.scope` 422（那个字段 max_length=500）。
 */
import { describe, expect, it } from 'vitest'
import { buildAggregatedScope, type AggregatedScopeInput } from '../aggregatedLogScope'

const clean: AggregatedScopeInput = {
  search: '', minSeverity: 0, unknownOnly: false, caseSensitive: false,
  regexMode: false, pod: null, container: null, since: null, until: null,
  shown: 10, total: 10, truncated: false,
  unreadable: 0, skipped: 0, podsRead: 2, podsTotal: 2,
}

describe('buildAggregatedScope', () => {
  it('没有任何筛选与缺读时只声明行数比', () => {
    expect(buildAggregatedScope(clean)).toBe('filtered=10/10')
  })

  it('筛后的子集写出「筛后/总」而不是只写筛后', () => {
    expect(buildAggregatedScope({ ...clean, shown: 3, total: 4800 }))
      .toBe('filtered=3/4800')
  })

  it('级别与搜索词走日志面板同一套语法', () => {
    expect(buildAggregatedScope({ ...clean, minSeverity: 3, search: 'timeout' }))
      .toBe('filtered=10/10 level>=error search=timeout')
  })

  it('搜索词带正则/大小写时把模式说出来', () => {
    const s = buildAggregatedScope({
      ...clean, search: 'Err.*', regexMode: true, caseSensitive: true,
    })
    expect(s).toContain('regex')
    expect(s).toContain('case-sensitive')
    expect(s).toContain('search=Err.*')
  })

  it('没有搜索词时不声称搜索模式（没搜就不是一个范围）', () => {
    expect(buildAggregatedScope({ ...clean, regexMode: true })).toBe('filtered=10/10')
  })

  it('Pod / 容器芯片写进范围；含空格的加引号', () => {
    expect(buildAggregatedScope({ ...clean, pod: 'web-1', container: 'app' }))
      .toBe('filtered=10/10 pod=web-1 container=app')
    expect(buildAggregatedScope({ ...clean, pod: 'web 1' }))
      .toBe('filtered=10/10 pod="web 1"')
  })

  it('轴自己截断了要说出来（只取回了最近的那部分）', () => {
    expect(buildAggregatedScope({ ...clean, truncated: true }))
      .toBe('filtered=10/10 axis-truncated')
  })

  it('读不到的、被跳过的、没读全的 Pod 都写出来', () => {
    const s = buildAggregatedScope({
      ...clean, unreadable: 2, skipped: 1, podsRead: 2, podsTotal: 5,
    })
    expect(s).toContain('pods=2/5')
    expect(s).toContain('unreadable=2')
    expect(s).toContain('skipped=1')
  })

  it('读全了就不写 pods= 那一段', () => {
    expect(buildAggregatedScope({ ...clean, podsRead: 4, podsTotal: 4 }))
      .not.toContain('pods=')
  })

  it('缺读的事实排在筛选前面 —— 截断时先丢的是搜索词', () => {
    const s = buildAggregatedScope({
      ...clean, shown: 1, total: 5000, truncated: true, unreadable: 3, skipped: 2,
      podsRead: 1, podsTotal: 9, search: 'x'.repeat(400),
    })
    expect(s.length).toBeLessThanOrEqual(500)
    expect(s).toContain('filtered=1/5000')
    expect(s).toContain('pods=1/9')
    expect(s).toContain('axis-truncated')
    expect(s).toContain('unreadable=3')
    expect(s).toContain('skipped=2')
  })

  it('超长搜索词被限长并带省略号', () => {
    const s = buildAggregatedScope({ ...clean, search: 'a'.repeat(300) })
    expect(s.length).toBeLessThanOrEqual(500)
    expect(s).toContain('…')
  })

  it('即使搜索词全是引号也不会超过 500（后端 max_length=500，超了 422）', () => {
    const s = buildAggregatedScope({
      ...clean, shown: 1, total: 2, unreadable: 1, search: '"'.repeat(300),
    })
    expect(s.length).toBeLessThanOrEqual(500)
    expect(s).toContain('filtered=1/2')
    expect(s).toContain('unreadable=1')
  })

  it('搜索词把预算吃光时，pod= / container= 仍在怀里（先于搜索词）', () => {
    // 引号会翻倍，再加上几个缺读 token，500 预算会被搜索词用尽。pod / container
    // 是行上读不出来的筛选事实，丢了它们模型会把子集当整条轴。
    const s = buildAggregatedScope({
      ...clean, shown: 1, total: 9, truncated: true, unreadable: 3, skipped: 2,
      podsRead: 1, podsTotal: 9,
      pod: 'web-1-with-a-long-name', container: 'application-container',
      search: '"'.repeat(300),
    })
    expect(s.length).toBeLessThanOrEqual(500)
    expect(s).toContain('filtered=1/9')
    expect(s).toContain('pod=web-1-with-a-long-name')
    expect(s).toContain('container=application-container')
  })

  it('时间窗写进范围，并且排在 pod= 之前（截尾先丢搜索词，不是窗口）', () => {
    expect(buildAggregatedScope({ ...clean, since: '5m', pod: 'web-1' }))
      .toBe('filtered=10/10 since=5m pod=web-1')
    // 窗口就是「有多少日志回来了」（服务端每个 Pod 各自切的）—— 与缺读同一层。
    const s = buildAggregatedScope({
      ...clean, shown: 1, total: 9, truncated: true, since: '15m',
      pod: 'web-1', container: 'app', search: '"'.repeat(300),
    })
    expect(s.length).toBeLessThanOrEqual(500)
    expect(s).toContain('since=15m')
    expect(s.indexOf('since=15m')).toBeLessThan(s.indexOf('pod='))
  })

  it('不限时间窗时不写 since=（没切窗口就不是一个范围事实）', () => {
    expect(buildAggregatedScope(clean)).not.toContain('since=')
  })

  it('上界写进范围，紧跟在 since 之后、pod= 之前', () => {
    expect(buildAggregatedScope({ ...clean, until: '2026-01-01T00:00:00Z', pod: 'web-1' }))
      .toBe('filtered=10/10 until=2026-01-01T00:00:00Z pod=web-1')
    const s = buildAggregatedScope({
      ...clean, since: '5m', until: '2026-01-01T00:00:00Z', pod: 'web-1',
    })
    expect(s).toBe('filtered=10/10 since=5m until=2026-01-01T00:00:00Z pod=web-1')
    expect(s.indexOf('until=')).toBeLessThan(s.indexOf('pod='))
  })

  it('只设上界不写 since（没设起点就不声称一个起点）', () => {
    const s = buildAggregatedScope({ ...clean, until: '2026-01-01T00:00:00Z' })
    expect(s).toContain('until=2026-01-01T00:00:00Z')
    expect(s).not.toContain('since=')
  })

  it('上限不含上界时不写 until=', () => {
    expect(buildAggregatedScope(clean)).not.toContain('until=')
  })

  it('「上一轮」模式必须写进范围（否则模型把死进程的输出当成现在）', () => {
    // 与 Pod 详情页同一条 token：`instance=previous`。
    expect(buildAggregatedScope({ ...clean, previousInstance: true }))
      .toBe('filtered=10/10 instance=previous')
    expect(buildAggregatedScope({ ...clean, previousInstance: false }))
      .toBe('filtered=10/10')
  })

  it('上一轮 token 与窗口同层，排在 pod=/搜索词之前', () => {
    const s = buildAggregatedScope({
      ...clean, previousInstance: true, since: '5m',
      pod: 'web-1', search: '"'.repeat(300),
    })
    expect(s.length).toBeLessThanOrEqual(500)
    expect(s).toContain('instance=previous')
    expect(s.indexOf('instance=previous')).toBeLessThan(s.indexOf('pod='))
  })

  it('窗口吃预算时先丢搜索词而不是 until=', () => {
    const s = buildAggregatedScope({
      ...clean, shown: 1, total: 9, truncated: true, since: '5m',
      until: '2026-01-01T00:00:00Z', pod: 'web-1', search: '"'.repeat(300),
    })
    expect(s.length).toBeLessThanOrEqual(500)
    expect(s).toContain('since=5m')
    expect(s).toContain('until=2026-01-01T00:00:00Z')
  })
})
