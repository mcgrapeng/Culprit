/**
 * 查询框自动补全的候选算法 —— 三条口径逐条钉住。
 *
 * 1. 候选只来自这次真的有的东西（没有 JSON 字段就不出字段候选）；
 * 2. 只补光标前的那一个 token，前面的条件原样保留；
 * 3. 空串 / 引号里 / 没有候选 → 不弹。
 */
import { describe, expect, it } from 'vitest'
import {
  applySuggestion,
  currentToken,
  suggestionsFor,
  suggestionsForToken,
  type SuggestionSources,
} from '../logAutocomplete'

const sources: SuggestionSources = {
  fields: ['result', 'status', 'requestId'],
  valuesOfField: (k) => (k === 'result'
    ? [{ value: 'success', count: 12 }, { value: 'failure', count: 3 }]
    : k === 'status' ? [{ value: '200', count: 15 }] : []),
  containers: ['app', 'sidecar'],
  pods: ['web-a', 'web-b'],
  traces: ['11111111-2222-3333-4444-555555555555'],
}

describe('currentToken', () => {
  it('取出光标前最后一个空白分隔片段及其起点', () => {
    expect(currentToken('level:err cont', 14)).toEqual({ text: 'cont', start: 10 })
    expect(currentToken('level:err ', 10)).toBeNull()
    expect(currentToken('', 0)).toBeNull()
  })

  it('引号里的内容不补全（短语不该被打断）', () => {
    expect(currentToken('"connection ref', 15)).toBeNull()
    // 引号闭合之后照常补（光标在末尾）。
    const q = '"connection refused" lev'
    expect(currentToken(q, q.length)).toEqual({ text: 'lev', start: q.length - 3 })
  })
})

describe('suggestionsForToken', () => {
  it('没有分隔符时补字段名：已知语法字段 + 这批日志的 JSON 字段', () => {
    const out = suggestionsForToken('re', sources)
    const labels = out.map((s) => s.label)
    expect(labels).toContain('result')
    expect(labels).toContain('requestId')
    expect(out.find((s) => s.label === 'result')!.insert).toBe('result=')
  })

  it('已知字段提示带冒号（`level:`），JSON 字段带等号（`result=`）', () => {
    const out = suggestionsForToken('lev', sources)
    expect(out[0]).toMatchObject({ label: 'level', insert: 'level:' })
  })

  it('`level:` 之后补级别词', () => {
    const out = suggestionsForToken('level:er', sources)
    expect(out.map((s) => s.label)).toEqual(['error', 'err'])
    expect(out[0]!.insert).toBe('level:error')
  })

  it('`container:` / `pod:` / `trace:` 之后只补这一页真的有的值', () => {
    expect(suggestionsForToken('container:app', sources).map((s) => s.label)).toEqual(['app'])
    expect(suggestionsForToken('pod:web-', sources).map((s) => s.label)).toEqual(['web-a', 'web-b'])
    expect(suggestionsForToken('trace:1111', sources).map((s) => s.label))
      .toEqual(['11111111-2222-3333-4444-555555555555'])
  })

  it('`field=value` 之后只补这个字段真的有的值，并带行数', () => {
    const out = suggestionsForToken('result=su', sources)
    expect(out).toHaveLength(1)
    expect(out[0]).toMatchObject({ insert: 'result=success', label: 'success', hint: '12' })
    // 不是这批日志的字段 → 没有候选（不猜）。
    expect(suggestionsForToken('nope=xxx', sources)).toEqual([])
  })

  it('排除前缀 `-` 被保留在候选里', () => {
    const out = suggestionsForToken('-container:ap', sources)
    expect(out[0]!.insert).toBe('-container:app')
    const fields = suggestionsForToken('-res', sources)
    expect(fields.find((s) => s.label === 'result')!.insert).toBe('-result=')
  })

  it('值里带空白或引号的字段不给候选（写进去就是 0 行）', () => {
    const s: SuggestionSources = {
      fields: ['msg'],
      valuesOfField: () => [{ value: 'a b', count: 2 }, { value: 'ok', count: 1 }],
    }
    expect(suggestionsForToken('msg=', s).map((x) => x.label)).toEqual(['ok'])
  })

  it('裸词不猜（没有候选）', () => {
    const out = suggestionsFor('timeout', 7, sources)
    // "timeout" 只会命中前缀为 timeout 的字段；没有 → 空。
    expect(out).toEqual([])
    void suggestionsForToken
  })
})

describe('applySuggestion', () => {
  it('只替换光标前那个 token，前面的条件原样保留', () => {
    const q = 'level:err cont'
    const tok = currentToken(q, q.length)!
    expect(tok.text).toBe('cont')
    const s = suggestionsForToken('cont', sources)[0]!
    const next = applySuggestion(q, q.length, s)
    expect(next.query.startsWith('level:err ')).toBe(true)
    expect(next.query).toContain(s.insert)
    expect(next.caret).toBe(next.query.length)
  })

  it('光标在中间时保留后半段', () => {
    const q = 'lev  -noise'
    const next = applySuggestion(q, 3, { insert: 'level:', label: 'level', kind: 'level' })
    expect(next.query).toBe('level:  -noise')
    expect(next.caret).toBe(6)
  })
})
