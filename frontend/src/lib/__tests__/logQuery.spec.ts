/**
 * 查询语法的行为契约：向后兼容是硬约束 —— 解析不出来整串按老语义。
 */
import { describe, expect, it } from 'vitest'
import { parseLogQuery, compileText, hasInvalidRegex } from '../logQuery'

describe('parseLogQuery', () => {
  it('裸词 = 老的子串条件', () => {
    expect(parseLogQuery('timeout').terms).toEqual([
      { exclude: false, field: 'text', value: 'timeout' },
    ])
  })

  it('多词是 AND 的多个条件', () => {
    const { terms } = parseLogQuery('connection refused')
    expect(terms.map((t) => t.field)).toEqual(['text', 'text'])
  })

  it('完整包裹的引号 = 短语，引号去掉', () => {
    expect(parseLogQuery('"connection refused"').terms).toEqual([
      { exclude: false, field: 'text', value: 'connection refused' },
    ])
  })

  it('不完整包裹的引号是字面量 —— `"level":` 是 JSON 字段筛选的 token', () => {
    // JSON 写作 `"level":"ERROR"`：搜 `level:` 反而匹不上，引号必须留着。
    expect(parseLogQuery('"level":').terms).toEqual([
      { exclude: false, field: 'text', value: '"level":' },
    ])
  })

  it('引号里的空格不拆 token', () => {
    expect(parseLogQuery('"my key": x').terms.map((t) => t.field)).toEqual(['text', 'text'])
  })

  it('- 排除条件', () => {
    expect(parseLogQuery('-healthz').terms).toEqual([
      { exclude: true, field: 'text', value: 'healthz' },
    ])
  })

  it('level: 是级别下限，不是精确匹配', () => {
    expect(parseLogQuery('level:err').terms).toEqual([
      { exclude: false, field: 'level', rank: 3, unknownOnly: false },
    ])
    expect(parseLogQuery('level:warn').terms[0]).toMatchObject({ rank: 2 })
    expect(parseLogQuery('level:error').terms[0]).toMatchObject({ rank: 3 })
  })

  it('level:unknown 是独立过滤器', () => {
    expect(parseLogQuery('level:unknown').terms).toEqual([
      { exclude: false, field: 'level', rank: 0, unknownOnly: true },
    ])
  })

  it('认不出的 level 值当普通子串（老语义）', () => {
    expect(parseLogQuery('level:foo').terms).toEqual([
      { exclude: false, field: 'text', value: 'level:foo' },
    ])
  })

  it('container: 精确匹配容器名（小写归一）', () => {
    expect(parseLogQuery('container:App').terms).toEqual([
      { exclude: false, field: 'container', value: 'app' },
    ])
  })

  it('trace:<uuid> 是 trace 条件；不合法的载荷回落子串', () => {
    const uuid = '11111111-2222-3333-4444-555555555555'
    expect(parseLogQuery(`trace:${uuid}`).terms).toEqual([
      { exclude: false, field: 'trace', value: uuid },
    ])
    expect(parseLogQuery('trace:abc').terms).toEqual([
      { exclude: false, field: 'text', value: 'trace:abc' },
    ])
  })

  it('悬空引号 = 整串回落老语义（不打断输入）', () => {
    const q = parseLogQuery('"dangling')
    expect(q.terms).toEqual([])
    expect(q.legacy).toBe('"dangling')
  })

  it('空查询没有条件', () => {
    expect(parseLogQuery('   ').terms).toEqual([])
    expect(parseLogQuery('   ').legacy).toBeNull()
  })

  it('组合：级别 + 容器 + 排除 + 短语', () => {
    const { terms, legacy } = parseLogQuery('level:err container:app -healthz "connection refused"')
    expect(legacy).toBeNull()
    expect(terms).toEqual([
      { exclude: false, field: 'level', rank: 3, unknownOnly: false },
      { exclude: false, field: 'container', value: 'app' },
      { exclude: true, field: 'text', value: 'healthz' },
      { exclude: false, field: 'text', value: 'connection refused' },
    ])
  })

  it('key=value 是 JSON 字段的**值**条件', () => {
    expect(parseLogQuery('result=success').terms).toEqual([
      { exclude: false, field: 'json', key: 'result', value: 'success' },
    ])
  })

  it('key=value 的 key 不区分大小写，value 保留原样', () => {
    expect(parseLogQuery('Result=Success').terms).toEqual([
      { exclude: false, field: 'json', key: 'Result', value: 'Success' },
    ])
  })

  it('-key=value 是排除', () => {
    expect(parseLogQuery('-result=success').terms).toEqual([
      { exclude: true, field: 'json', key: 'result', value: 'success' },
    ])
  })

  it('key 不是标识符时回落子串 —— 裸词里的 = 不被抢走', () => {
    // URL 的查询串、base64、`a=b` 都得是老的子串语义。
    expect(parseLogQuery('=novalue').terms).toEqual([
      { exclude: false, field: 'text', value: '=novalue' },
    ])
    expect(parseLogQuery('key=').terms).toEqual([
      { exclude: false, field: 'text', value: 'key=' },
    ])
  })

  it('key 是标识符时是候选字段条件（key 保留原样）', () => {
    // 语法层不知道 `a` 是不是字段 —— 语义层拿实际字段名确认。
    expect(parseLogQuery('a=b').terms).toEqual([
      { exclude: false, field: 'json', key: 'a', value: 'b' },
    ])
    expect(parseLogQuery('Result=Success').terms).toEqual([
      { exclude: false, field: 'json', key: 'Result', value: 'Success' },
    ])
  })
})

describe('compileText / hasInvalidRegex', () => {
  const literal = { caseSensitive: false, regex: false }

  it('字面量模式：元字符不当正则', () => {
    expect(compileText('a.c', literal).test('abc')).toBe(false)
    expect(compileText('a.c', literal).test('xa.cy')).toBe(true)
  })

  it('正则模式：模式生效', () => {
    const re = compileText('m-\\d+', { caseSensitive: false, regex: true })
    expect(re.test('got m-42 here')).toBe(true)
    expect(re.test('got m-x here')).toBe(false)
  })

  it('非法正则回落字面量 —— 打半个括号不炸面板', () => {
    const re = compileText('m-(', { caseSensitive: false, regex: true })
    expect(re.test('literal m-( here')).toBe(true)
    expect(re.test('plain')).toBe(false)
  })

  it('区分大小写开关', () => {
    expect(compileText('Error', literal).test('error line')).toBe(true)
    expect(compileText('Error', { caseSensitive: true, regex: false }).test('error line')).toBe(false)
    expect(compileText('Error', { caseSensitive: true, regex: false }).test('Error line')).toBe(true)
  })

  it('hasInvalidRegex 只在正则模式下报警', () => {
    expect(hasInvalidRegex('m-(', { caseSensitive: false, regex: true })).toBe(true)
    expect(hasInvalidRegex('m-(', literal)).toBe(false)
    expect(hasInvalidRegex('m-\\d+', { caseSensitive: false, regex: true })).toBe(false)
    // 字段条件不参与正则（level: 的语义不变）。
    expect(hasInvalidRegex('level:err m-(', { caseSensitive: false, regex: true })).toBe(true)
    expect(hasInvalidRegex('level:err', { caseSensitive: false, regex: true })).toBe(false)
  })

  it('text 条件保留原始大小写', () => {
    expect(parseLogQuery('Error').terms).toEqual([
      { exclude: false, field: 'text', value: 'Error' },
    ])
  })
})

describe('parseLogQuery — 引号短语不再拆字段条件', () => {
  it('"level:error" / "container:app" / "key=value" 都是字面文本条件', () => {
    expect(parseLogQuery('"level:error"').terms).toEqual([
      { exclude: false, field: 'text', value: 'level:error' },
    ])
    expect(parseLogQuery('"container:app"').terms).toEqual([
      { exclude: false, field: 'text', value: 'container:app' },
    ])
    expect(parseLogQuery('"result=success"').terms).toEqual([
      { exclude: false, field: 'text', value: 'result=success' },
    ])
    expect(parseLogQuery('-"pod:web-1"').terms).toEqual([
      { exclude: true, field: 'text', value: 'pod:web-1' },
    ])
  })

  it('不带引号的字段条件仍按原语法解析（container:"app" 仍剥 payload 引号）', () => {
    expect(parseLogQuery('container:"app"').terms).toEqual([
      { exclude: false, field: 'container', value: 'app' },
    ])
    expect(parseLogQuery('level:"error"').terms[0]).toMatchObject({
      field: 'text', value: 'level:"error"',
    })
  })
})

describe('parseLogQuery — 范围声明 token 可还原', () => {
  const uuid = '9f2c1a3b-4d5e-4f60-8a7b-0c1d2e3f4a5b'

  it('level>= / level=unknown / container= / pod= / trace= 与 : 语法同义', () => {
    expect(parseLogQuery('level>=warn').terms).toEqual([
      { exclude: false, field: 'level', rank: 2, unknownOnly: false },
    ])
    expect(parseLogQuery('level=unknown').terms).toEqual([
      { exclude: false, field: 'level', rank: 0, unknownOnly: true },
    ])
    expect(parseLogQuery('container=app').terms).toEqual([
      { exclude: false, field: 'container', value: 'app' },
    ])
    expect(parseLogQuery('pod="web 1"').terms).toEqual([
      { exclude: false, field: 'pod', value: 'web 1' },
    ])
    expect(parseLogQuery(`trace=${uuid}`).terms).toEqual([
      { exclude: false, field: 'trace', value: uuid },
    ])
    expect(parseLogQuery('-level>=error').terms).toEqual([
      { exclude: true, field: 'level', rank: 3, unknownOnly: false },
    ])
  })

  it('普通 JSON 字段 key=value 仍是 json 条件', () => {
    expect(parseLogQuery('result=success').terms).toEqual([
      { exclude: false, field: 'json', key: 'result', value: 'success' },
    ])
  })
})
