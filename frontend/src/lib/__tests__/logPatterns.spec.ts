/**
 * 日志模式聚类（Patterns）—— 归一化顺序、模板占位符、计数与错误数。
 *
 * 三条口径：
 * 1. 归一化按固定顺序（时间戳 → UUID → IP → hex → 数字 → 长串字母数字）；
 * 2. 模板占位符是带类型的记号（`<N>` / `<UUID>` / `<TS>` …），不是空洞；
 * 3. 不做语义聚类 —— 两条模板不同就是不同。
 */
import { describe, expect, it } from 'vitest'
import { clusterPatterns, isErrorSeverity, templateOf } from '../logPatterns'

describe('templateOf', () => {
  it('抹掉 ISO 时间戳（毫秒 / Z / 时区）', () => {
    expect(templateOf('2026-01-01T00:00:01.123Z starting')).toBe('<TS> starting')
    expect(templateOf('2026-01-01 12:00:00+08:00 starting')).toBe('<TS> starting')
  })

  it('抹掉 UUID / IP / 长 hex（trace id）', () => {
    expect(templateOf('req 11111111-2222-3333-4444-555555555555 done'))
      .toBe('req <UUID> done')
    expect(templateOf('connect to 10.0.0.5:8080 failed')).toBe('connect to <IP>:<N> failed')
    expect(templateOf('trace=0123456789abcdef0123456789abcdef done'))
      .toBe('trace=<HEX> done')
  })

  it('抹掉数字与带单位的量', () => {
    expect(templateOf('took 42ms for 3 retries')).toBe('took <N> for <N> retries')
    expect(templateOf('memory 512MB at 87%')).toBe('memory <N> at <N>')
    expect(templateOf('port -1 bad')).toBe('port <N> bad')
  })

  it('长串字母数字（含字母与数字）变 <ID>；纯字母词不动', () => {
    expect(templateOf('id a1b2c3d4e5f6g7h8 ok')).toBe('id <ID> ok')
    expect(templateOf('connection refused')).toBe('connection refused')
  })

  it('空白差异不算不同形态', () => {
    expect(templateOf('a   b\tc')).toBe('a b c')
  })

  it('ANSI 颜色码不进模板', () => {
    expect(templateOf('\x1b[31mERROR\x1b[0m boom')).toBe('ERROR boom')
  })

  it('两条只差数字/时间/UUID 的行得到同一个模板', () => {
    const a = templateOf('2026-01-01T00:00:01Z req 11111111-2222-3333-4444-555555555555 took 12ms')
    const b = templateOf('2026-01-01T00:00:09Z req aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee took 99ms')
    expect(a).toBe(b)
  })
})

describe('clusterPatterns', () => {
  it('按出现次数降序，并统计错误行数与样例', () => {
    const rows = [
      { content: 'connection refused from 10.0.0.1', severity: 'error', timestamp: '2026-01-01T00:00:01Z' },
      { content: 'connection refused from 10.0.0.2', severity: 'error', timestamp: '2026-01-01T00:00:03Z' },
      { content: 'GET /healthz 200', severity: 'info', timestamp: '2026-01-01T00:00:02Z' },
    ]
    const r = clusterPatterns(rows)
    expect(r.total).toBe(2)
    expect(r.patterns[0]).toMatchObject({
      template: 'connection refused from <IP>',
      count: 2,
      errors: 2,
      sample: 'connection refused from 10.0.0.1',
      firstIndex: 0,
      firstTimestamp: '2026-01-01T00:00:01Z',
      lastTimestamp: '2026-01-01T00:00:03Z',
    })
    expect(r.patterns[1]).toMatchObject({ template: 'GET /healthz <N>', count: 1, errors: 0 })
  })

  it('截断时说得出总数（total 是截断前的）', () => {
    // 五个真正不同的形态（只差数字的会归成同一条模板 —— 那是对的）。
    const rows = ['alpha', 'beta', 'gamma', 'delta', 'epsilon'].map((w) => ({ content: `${w} line` }))
    const r = clusterPatterns(rows, 2)
    expect(r.patterns).toHaveLength(2)
    expect(r.total).toBe(5)
  })

  it('空行被跳过并计入 skipped，不产生空模板', () => {
    const r = clusterPatterns([{ content: 'ok' }, { content: '   ' }, { content: '' }])
    expect(r.total).toBe(1)
    expect(r.skipped).toBe(2)
  })

  it('不合并语义相近但模板不同的两条', () => {
    const r = clusterPatterns([
      { content: 'connection refused from <IP>' },
      { content: 'connection reset from <IP>' },
    ])
    expect(r.total).toBe(2)
  })
})

describe('isErrorSeverity', () => {
  it('认 error / critical / fatal 等，不认 info / warn', () => {
    expect(isErrorSeverity('ERROR')).toBe(true)
    expect(isErrorSeverity('fatal')).toBe(true)
    expect(isErrorSeverity('warn')).toBe(false)
    expect(isErrorSeverity(null)).toBe(false)
  })
})

describe('patternQueryTokens', () => {
  it('占位符被切掉，固定片段变成短语条件', async () => {
    const { patternQueryTokens } = await import('../logPatterns')
    expect(patternQueryTokens('connection refused from <IP>', false))
      .toEqual(['"connection refused from"'])
  })

  it('exclude 时每个 token 前加 -（排除这一类）', async () => {
    const { patternQueryTokens } = await import('../logPatterns')
    expect(patternQueryTokens('connection refused from <IP>', true))
      .toEqual(['-"connection refused from"'])
  })

  it('太短的片段不收（一个字符的短语等于没筛）', async () => {
    const { patternQueryTokens } = await import('../logPatterns')
    expect(patternQueryTokens('GET /healthz <N>', false))
      .toEqual(['"GET /healthz"'])
    // 全是占位符或单字符 → 空（不写一个筛不出东西的条件）。
    expect(patternQueryTokens('<N> a <IP>', false)).toEqual([])
  })

  it('引号被转义（不会写进两个短语）', async () => {
    const { patternQueryTokens } = await import('../logPatterns')
    expect(patternQueryTokens('say "hi" now', false)).toEqual(['"say \\"hi\\" now"'])
  })
})
