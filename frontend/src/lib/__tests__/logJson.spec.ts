/**
 * JSON 字段读取与摘要 —— 「字段=值」筛选与紧凑摘要行的地基。
 *
 * 两条硬规则在这里定：
 *   1. 值条件比的是**值**，不是子串（`result=success` ≠ `successful`）。
 *   2. 摘要折叠的是**显示**，不是数据（长标识符收进 JSON 按钮，一个不少）。
 */
import { describe, expect, it } from 'vitest'
import {
  buildJsonSummary,
  collectJsonFieldNames,
  collectJsonFieldValues,
  fieldValueToString,
  isOpaqueIdentifier,
  jsonFieldMatchResult,
  jsonFieldMatches,
  parseJsonLine,
  readJsonField,
  SUMMARY_MAX_FIELDS,
} from '../logJson'

describe('parseJsonLine', () => {
  it('解析 JSON 对象', () => {
    expect(parseJsonLine('{"a":1}')).toEqual({ a: 1 })
  })

  it('非 JSON 行返回 null（不抛）', () => {
    expect(parseJsonLine('plain text')).toBeNull()
    expect(parseJsonLine('{not json')).toBeNull()
    expect(parseJsonLine('[1,2]')).toBeNull()
  })
})

describe('readJsonField', () => {
  it('字段名不区分大小写', () => {
    expect(readJsonField({ Event: 'x' }, 'event')).toBe('x')
    expect(readJsonField({ event: 'x' }, 'EVENT')).toBe('x')
  })

  it('点号路径读嵌套字段', () => {
    expect(readJsonField({ a: { b: { c: 7 } } }, 'a.b.c')).toBe(7)
  })

  it('找不到返回 undefined', () => {
    expect(readJsonField({ a: 1 }, 'b')).toBeUndefined()
    expect(readJsonField({ a: 1 }, 'a.b')).toBeUndefined()
  })
})

describe('fieldValueToString', () => {
  it('数字与布尔按字面量', () => {
    expect(fieldValueToString(200)).toBe('200')
    expect(fieldValueToString(true)).toBe('true')
    expect(fieldValueToString(null)).toBe('')
  })

  it('对象不变成 [object Object]', () => {
    expect(fieldValueToString({ a: 1 })).toBe('{"a":1}')
  })
})

describe('jsonFieldMatches', () => {
  it('比值而不是子串', () => {
    expect(jsonFieldMatches('{"result":"success"}', 'result', 'success')).toBe(true)
    expect(jsonFieldMatches('{"result":"successful"}', 'result', 'success')).toBe(false)
  })

  it('数字按字面量比', () => {
    expect(jsonFieldMatches('{"status":200}', 'status', '200')).toBe(true)
    expect(jsonFieldMatches('{"status":404}', 'status', '200')).toBe(false)
  })

  it('不区分大小写', () => {
    expect(jsonFieldMatches('{"Result":"Success"}', 'result', 'SUCCESS')).toBe(true)
  })

  it('字段不存在 → unknown（保留这一行，不判不命中）', () => {
    // 与后端 `log_match.py` 的 `_json_state` 同一口径：这一行是 JSON，但没有
    // `result` 这个字段 —— 「这个字段是什么」没人知道，所以 `unknown` 既不
    // 构成命中也不构成排除（`jsonFieldMatches` 是 `!== 'miss'` 的投影）。
    //
    // 此前这里判 `miss`（直接排除）—— 与后端分叉：同一个 `result=success`
    // 在实时面板与聚合/取证里给出不同的行集。
    expect(jsonFieldMatches('{"other":1}', 'result', 'success')).toBe(true)
    expect(jsonFieldMatchResult(parseJsonLine('{"other":1}'), 'result', 'success')).toBe('unknown')
  })

  it('非 JSON 行不命中（这条条件对它不成立 —— 不藏证据）', () => {
    // 读者写 `result=success` 是想看成功的行，而一行文字可能就是成功的 ——
    // 只是这份日志不是 JSON。把它筛掉是在藏证据。
    expect(jsonFieldMatches('plain success line', 'result', 'success')).toBe(true)
  })
})

describe('collectJsonFieldNames / collectJsonFieldValues', () => {
  it('字段名集合是小写的', () => {
    const names = collectJsonFieldNames(['{"Event":"x","id":1}', 'not json'])
    expect([...names].sort()).toEqual(['event', 'id'])
  })

  it('值清单按出现次数倒序', () => {
    const values = collectJsonFieldValues(
      ['{"r":"a"}', '{"r":"b"}', '{"r":"a"}'],
      'r',
    )
    expect(values).toEqual([{ value: 'a', count: 2 }, { value: 'b', count: 1 }])
  })

  it('对象与数组不算「一个值」', () => {
    const values = collectJsonFieldValues(['{"r":{"a":1}}'], 'r')
    expect(values).toEqual([])
  })
})

describe('isOpaqueIdentifier', () => {
  it('UUID 是读不出东西的标识符', () => {
    expect(isOpaqueIdentifier('f04ca791-4462-4de5-bb53-666921377981')).toBe(true)
  })

  it('长 hex 与长数字也是', () => {
    expect(isOpaqueIdentifier('a'.repeat(32))).toBe(true)
    expect(isOpaqueIdentifier('1234567890123456')).toBe(true)
  })

  it('短值与普通词不是', () => {
    expect(isOpaqueIdentifier('success')).toBe(false)
    expect(isOpaqueIdentifier('http_completed')).toBe(false)
    expect(isOpaqueIdentifier('/v1/mcp/:domain')).toBe(false)
  })
})

describe('buildJsonSummary', () => {
  it('只收短值字段，长标识符收进 hidden', () => {
    const summary = buildJsonSummary(
      '{"timestamp":"2026-12-10T14:32:28.156Z","httpRequestId":"f04ca791-4462-4de5-bb53-666921377981",'
      + '"event":"http_completed","result":"success","status":200}',
    )
    expect(summary).not.toBeNull()
    const keys = summary!.fields.map((f) => f.key)
    expect(keys).toContain('event')
    expect(keys).toContain('result')
    expect(keys).toContain('status')
    // UUID 不印在摘要里。
    expect(keys).not.toContain('httpRequestId')
    expect(summary!.hidden).toBeGreaterThan(0)
  })

  it('惯例字段不印 —— 时间列与严重度列已经说过它们', () => {
    const summary = buildJsonSummary(
      '{"timestamp":"2026-12-10T14:32:28.156Z","level":"info","msg":"hello","event":"x"}',
    )!
    const keys = summary.fields.map((f) => f.key)
    expect(keys).not.toContain('timestamp')
    expect(keys).not.toContain('level')
    expect(keys).not.toContain('msg')
    expect(keys).toContain('event')
  })

  it('字段数有上限 —— 再多就不是摘要而是原文了', () => {
    const obj: Record<string, string> = {}
    for (let i = 0; i < 12; i++) obj[`k${i}`] = `v${i}`
    const summary = buildJsonSummary(JSON.stringify(obj))!
    expect(summary.fields.length).toBe(SUMMARY_MAX_FIELDS)
    // 多出来的收进 hidden —— 数据一个不少。
    expect(summary.hidden).toBe(12 - SUMMARY_MAX_FIELDS)
  })

  it('非 JSON 行没有摘要', () => {
    expect(buildJsonSummary('plain')).toBeNull()
  })

  it('全是长标识符时摘要为空（那时仍印原文）', () => {
    const summary = buildJsonSummary(
      '{"a":"11111111-2222-3333-4444-555555555555","b":"99999999-8888-7777-6666-555555555555"}',
    )
    expect(summary!.fields).toEqual([])
    expect(summary!.hidden).toBe(2)
  })

  it('折叠的是显示不是数据 —— 每个字段都有去处', () => {
    const content = '{"a":"short","b":"' + 'x'.repeat(40) + '"}'
    const summary = buildJsonSummary(content)!
    expect(summary.fields.map((f) => f.key)).toEqual(['a'])
    // 长的那个被计入 hidden —— 它仍在原始载荷里（JSON 按钮展开能看到）。
    expect(summary.hidden).toBe(1)
  })
})

describe('parseJsonLine — 带 ANSI 颜色前缀的 JSON', () => {
  it('ANSI 包裹的 JSON 仍识别为结构化对象，不被当成纯文本', () => {
    expect(parseJsonLine('\x1b[31m{"level":"ERROR","message":"boom"}\x1b[0m')).toEqual({ level: 'ERROR', message: 'boom' })
  })
})

describe('logJson — 原型键 / 摘要复用 / 三态匹配', () => {
  it('constructor / toString 这类原型键不抛错，也不命中普通 JSON 行', () => {
    expect(readJsonField({ a: 1 }, 'constructor')).toBeUndefined()
    expect(readJsonField({ a: 1 }, 'toString')).toBeUndefined()
    // 缺字段是 `unknown`（保留），不是命中 —— 判 `!== 'miss'` 的投影是 true。
    // 真要在面板上排除它们靠的是「key 不是这批日志的字段名 → 回落子串」那
    // 一步（`jsonKeyIsField` / 后端 `_json_keys`），这一层只保证不抛错。
    expect(jsonFieldMatchResult(parseJsonLine('{"a":1}'), 'constructor', 'x')).toBe('unknown')
    expect(jsonFieldMatchResult(parseJsonLine('{"a":1}'), 'toString', 'x')).toBe('unknown')
    expect(fieldValueToString(() => 1)).toBe('')
  })

  it('buildJsonSummary 可复用已解析字段（避免二次 JSON.parse），结果一致', () => {
    const content = '{"event":"x","result":"success","status":200,"id":"11111111-2222-3333-4444-555555555555"}'
    const fields = parseJsonLine(content)
    expect(buildJsonSummary(content, fields)).toEqual(buildJsonSummary(content))
  })

  it('jsonFieldMatchResult 区分 match / miss / unknown（读不出这个字段都是 unknown）', () => {
    expect(jsonFieldMatchResult(parseJsonLine('{"r":"ok"}'), 'r', 'ok')).toBe('match')
    expect(jsonFieldMatchResult(parseJsonLine('{"r":"no"}'), 'r', 'ok')).toBe('miss')
    // JSON 行缺这个字段 → unknown（与后端 `_json_state` 同一口径）。
    expect(jsonFieldMatchResult(parseJsonLine('{"other":1}'), 'r', 'ok')).toBe('unknown')
    expect(jsonFieldMatchResult(parseJsonLine('plain'), 'r', 'ok')).toBe('unknown')
  })
})
