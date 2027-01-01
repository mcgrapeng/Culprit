import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import { useLogFilters, parseTraceQuery } from '../useLogFilters'
import type { LogLineOut } from '@/api/types'

function line(content: string, severity: LogLineOut['severity'] = 'info', container = 'main'): LogLineOut {
  return { timestamp: '2026-01-01T00:00:00Z', severity, container, content }
}

describe('useLogFilters — trace filter', () => {
  it('parseTraceQuery extracts a uuid from "trace:<uuid>"', () => {
    expect(parseTraceQuery('trace:11111111-2222-3333-4444-555555555555'))
      .toBe('11111111-2222-3333-4444-555555555555')
  })

  it('parseTraceQuery returns null when prefix missing', () => {
    expect(parseTraceQuery('hello world')).toBeNull()
  })

  it('parseTraceQuery returns null when payload too short', () => {
    expect(parseTraceQuery('trace:abc')).toBeNull()
  })

  it('filters by trace_id when search starts with trace:', () => {
    const tid = '11111111-2222-3333-4444-555555555555'
    const lines = ref<readonly LogLineOut[]>([
      line(`started ${tid}`),
      line(`continuation ${tid}`),
      line('unrelated noise'),
    ])
    const search = ref(`trace:${tid}`)
    const minSeverity = ref(0)
    const { filtered, traceFilterActive } = useLogFilters({ lines, search, minSeverity })
    expect(traceFilterActive.value).toBe(true)
    expect(filtered.value.length).toBe(2)
    expect(filtered.value.every((l) => l.content.includes(tid))).toBe(true)
  })

  it('trace filter does NOT match plain substring search (mutually exclusive)', () => {
    const tid = '11111111-2222-3333-4444-555555555555'
    const lines = ref<readonly LogLineOut[]>([
      // plain text that mentions the search string but does NOT embed a UUID
      line('this is a random log line that mentions the word elsewhere'),
    ])
    const search = ref(`trace:${tid}`)
    const minSeverity = ref(0)
    const { filtered, traceFilterActive } = useLogFilters({ lines, search, minSeverity })
    expect(traceFilterActive.value).toBe(true)
    expect(filtered.value.length).toBe(0)
  })

  it('plain text search keeps working when no trace: prefix', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('first'),
      line('second hello world'),
      line('third'),
    ])
    const search = ref('hello world')
    const minSeverity = ref(0)
    const { filtered, traceFilterActive } = useLogFilters({ lines, search, minSeverity })
    expect(traceFilterActive.value).toBe(false)
    expect(filtered.value.length).toBe(1)
  })
})
describe('useLogFilters — 查询语法', () => {
  it('level: 是级别下限：err 包含 critical，不含 warn', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('a', 'warn'), line('b', 'error'), line('c', 'critical'), line('d', 'info'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('level:err'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['b', 'c'])
  })

  it('level:unknown 只看未识别行', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('a', 'info'), line('b', 'unknown'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('level:unknown'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['b'])
  })

  it('container: 精确匹配（app 不命中 app-frontend）', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('a', 'info', 'app'), line('b', 'info', 'app-frontend'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('container:app'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['a'])
  })

  it('多条件 AND，- 排除', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('timeout retry ok'), line('timeout healthz probe'), line('other'),
    ])
    const { filtered } = useLogFilters({
      lines, search: ref('timeout -healthz'), minSeverity: ref(0),
    })
    expect(filtered.value.map((l) => l.content)).toEqual(['timeout retry ok'])
  })

  it('短语匹配含空格的连续子串', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('connection refused now'), line('refused connection'),
    ])
    const { filtered } = useLogFilters({
      lines, search: ref('"connection refused"'), minSeverity: ref(0),
    })
    expect(filtered.value.map((l) => l.content)).toEqual(['connection refused now'])
  })

  it('多词从「连续子串」升级为「AND」（这是有意的行为变化）', () => {
    const lines = ref<readonly LogLineOut[]>([line('hello brave new world')])
    const { filtered } = useLogFilters({ lines, search: ref('hello world'), minSeverity: ref(0) })
    expect(filtered.value).toHaveLength(1)
  })

  it('悬空引号整串回落老语义：按连续子串匹配', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('say "dangling quote'), line('dangling " quote'),
    ])
    const { filtered } = useLogFilters({
      lines, search: ref('"dangling quote'), minSeverity: ref(0),
    })
    // 老语义：整串（含引号）是连续子串。
    expect(filtered.value.map((l) => l.content)).toEqual(['say "dangling quote'])
  })

  it('字段芯片的 `"key":` token 命中 JSON 行', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('{"id":1,"level":"ERROR"}'), line('plain'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('"level":'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['{"id":1,"level":"ERROR"}'])
  })

  it('key=value 比的是**值**，不是子串', () => {
    // `result=success` 若按子串匹配，`"result":"successful"` 也会命中 ——
    // 一个「精确」的筛选却匹配了更长的值，说谎。
    const lines = ref<readonly LogLineOut[]>([
      line('{"result":"success"}'),
      line('{"result":"successful"}'),
      line('{"result":"failed"}'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('result=success'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['{"result":"success"}'])
  })

  it('key=value 不区分大小写', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('{"Result":"Success"}'),
      line('{"result":"failed"}'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('result=SUCCESS'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['{"Result":"Success"}'])
  })

  it('key=value 对数字与布尔比字面量', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('{"status":200}'),
      line('{"status":404}'),
      line('{"ok":true}'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('status=200'), minSeverity: ref(0) })
    // `{"ok":true}` 是 JSON 但没有 status 字段 → unknown（保留）—— 与后端
    // `_json_state` 同一口径：读不出这个字段不构成排除的理由。
    expect(filtered.value.map((l) => l.content)).toEqual(['{"status":200}', '{"ok":true}'])
    const { filtered: ok } = useLogFilters({ lines, search: ref('ok=true'), minSeverity: ref(0) })
    expect(ok.value.map((l) => l.content)).toEqual(['{"status":200}', '{"status":404}', '{"ok":true}'])
  })

  it('key=value 不把「字段不存在」的 JSON 行筛掉 —— 那是藏证据', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('{"result":"success"}'),
      line('{"other":"x"}'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('result=success'), minSeverity: ref(0) })
    // 字段不存在 → unknown（保留）—— 与后端 `log_match.py` 的 `_json_state`
    // 同一口径：「这个字段是什么」没人知道，所以它既不是命中也不是排除。
    // 此前这里判 `miss`（排除）—— 与后端分叉，同一个查询两边行数不同。
    expect(filtered.value.map((l) => l.content)).toEqual([
      '{"result":"success"}',
      '{"other":"x"}',
    ])
  })

  it('key=value 对**非 JSON** 行不生效 —— 一行文字不该因为没字段而被藏掉', () => {
    // 读者写 `result=success` 是想看成功的行，而一条非 JSON 行可能就是
    // 成功的 —— 只是这份日志不是 JSON。把它静默筛掉是在藏证据。
    const lines = ref<readonly LogLineOut[]>([
      line('{"result":"success"}'),
      line('plain success line'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('result=success'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual([
      '{"result":"success"}',
      'plain success line',
    ])
  })

  it('key=value 与其它条件 AND', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('{"result":"success"}', 'error', 'app'),
      line('{"result":"success"}', 'info', 'app'),
      line('{"result":"failed"}', 'error', 'app'),
    ])
    const { filtered } = useLogFilters({
      lines, search: ref('result=success level:err'), minSeverity: ref(0),
    })
    expect(filtered.value.map((l) => l.severity)).toEqual(['error'])
  })

  it('key 不是这批日志的字段时回落成子串 —— base64 的一段不会被当条件', () => {
    // 语法层看到 `a=b` 无从判断它是字段还是 base64；语义层知道这批日志
    // 没有 `a` 这个字段，于是回落成子串（老语义）。
    const lines = ref<readonly LogLineOut[]>([
      line('{"result":"success"}'),
      line('payload a=b here'),
      line('other'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('a=b'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['payload a=b here'])
  })

  it('组合条件：级别 + 容器 + 排除', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('timeout in app', 'error', 'app'),
      line('timeout in app', 'warn', 'app'),
      line('timeout healthz', 'error', 'app'),
    ])
    const { filtered } = useLogFilters({
      lines, search: ref('level:warn container:app -healthz'), minSeverity: ref(0),
    })
    expect(filtered.value.map((l) => l.severity)).toEqual(['error', 'warn'])
  })
})

describe('useLogFilters — 正则与大小写', () => {
  const off = ref(false)
  const on = ref(true)

  it('正则模式命中模式而不是字面', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('retry 3 times'), line('retry x times'), line('other'),
    ])
    const { filtered } = useLogFilters({
      lines, search: ref('retry \\d'), minSeverity: ref(0), regexMode: on,
    })
    expect(filtered.value.map((l) => l.content)).toEqual(['retry 3 times'])
  })

  it('非法正则回落字面量，不筛不出行', () => {
    const lines = ref<readonly LogLineOut[]>([line('literal m-( here'), line('plain')])
    const { filtered } = useLogFilters({
      lines, search: ref('m-('), minSeverity: ref(0), regexMode: on,
    })
    expect(filtered.value.map((l) => l.content)).toEqual(['literal m-( here'])
  })

  it('区分大小写开关只影响裸词（level: 语义不变）', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('Error boom'), line('error boom'), line('x', 'error'),
    ])
    const exact = useLogFilters({
      lines, search: ref('Error'), minSeverity: ref(0), caseSensitive: on,
    })
    expect(exact.filtered.value.map((l) => l.content)).toEqual(['Error boom'])
    const folded = useLogFilters({
      lines, search: ref('Error'), minSeverity: ref(0), caseSensitive: off,
    })
    // 不区分大小写时 severity 也是命中维度（老语义）：三行全中。
    expect(folded.filtered.value).toHaveLength(3)
  })
})

describe('useLogFilters — 级别语义（A-P1-1）', () => {
  const rows = () => ref<readonly LogLineOut[]>([
    line('t', 'trace'), line('d', 'debug'), line('i', 'info'),
    line('n', 'notice'), line('w', 'warn'), line('e', 'error'),
    line('c', 'critical'), line('u', 'unknown'),
  ])

  it('level:debug / level:trace 保留有级别行（含 debug/trace），排除未识别', () => {
    for (const q of ['level:debug', 'level:trace']) {
      const { filtered } = useLogFilters({ lines: rows(), search: ref(q), minSeverity: ref(0) })
      expect(filtered.value.map((l) => l.content)).toEqual(['t', 'd', 'i', 'n', 'w', 'e', 'c'])
    }
  })

  it('level:info 保留有级别行，level:warn 排除 info/debug/trace，level:error 只留 error+', () => {
    const info = useLogFilters({ lines: rows(), search: ref('level:info'), minSeverity: ref(0) })
    expect(info.filtered.value.map((l) => l.content)).toEqual(['t', 'd', 'i', 'n', 'w', 'e', 'c'])
    const warn = useLogFilters({ lines: rows(), search: ref('level:warn'), minSeverity: ref(0) })
    expect(warn.filtered.value.map((l) => l.content)).toEqual(['w', 'e', 'c'])
    const err = useLogFilters({ lines: rows(), search: ref('level:error'), minSeverity: ref(0) })
    expect(err.filtered.value.map((l) => l.content)).toEqual(['e', 'c'])
  })

  it('minSeverity 芯片语义不变：INFO+ 仍不含 debug/trace', () => {
    const { filtered } = useLogFilters({ lines: rows(), search: ref(''), minSeverity: ref(1) })
    expect(filtered.value.map((l) => l.content)).toEqual(['i', 'n', 'w', 'e', 'c'])
  })
})

describe('useLogFilters — 引号短语 / JSON 字段 / 原型键（A-P2-1/P2-3/P2-4）', () => {
  it('引号短语 "level:error" 只匹配字面文本，不做级别过滤', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('config says "level:error" here', 'info'),
      line('plain error line', 'error'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('"level:error"'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['config says "level:error" here'])
  })

  it('嵌套点号字段 a.b=c 命中 JSON 行（不再永远走子串）', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('{"a":{"b":"c"}}'),
      line('{"a":{"b":"other"}}'),
      line('literal a.b=c text'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('a.b=c'), minSeverity: ref(0) })
    // JSON 嵌套条件命中 a.b=c 那行；非 JSON 行是 unknown -> 保留（不藏证据）。
    expect(filtered.value.map((l) => l.content)).toContain('{"a":{"b":"c"}}')
    expect(filtered.value.map((l) => l.content)).not.toContain('{"a":{"b":"other"}}')
  })

  it('key 不是字段时的回退子串遵循大小写开关', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('PAYLOAD A=B HERE'),
      line('payload a=b here'),
    ])
    const folded = useLogFilters({ lines, search: ref('a=b'), minSeverity: ref(0) })
    expect(folded.filtered.value).toHaveLength(2)
    const exact = useLogFilters({
      lines, search: ref('A=B'), minSeverity: ref(0), caseSensitive: ref(true),
    })
    expect(exact.filtered.value.map((l) => l.content)).toEqual(['PAYLOAD A=B HERE'])
  })

  it('排除 -result=success 保留非 JSON 行（正/负都不藏读不懂的行）', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('{"result":"success"}'),
      line('{"result":"failed"}'),
      line('plain text line'),
    ])
    const { filtered } = useLogFilters({ lines, search: ref('-result=success'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['{"result":"failed"}', 'plain text line'])
  })

  it('constructor=x / toString=x 不抛错，也不匹配普通 JSON 行', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('{"a":1}'),
      line('{"constructor":"x"}'),
    ])
    // `constructor` 是这批日志的字段名（第二行）→ 走字段条件；第一行是 JSON
    // 但没有这个字段 → unknown（保留）。不抛错是这里要钉的事。
    const { filtered } = useLogFilters({ lines, search: ref('constructor=x'), minSeverity: ref(0) })
    expect(filtered.value.map((l) => l.content)).toEqual(['{"a":1}', '{"constructor":"x"}'])
    // `toString` 不是这批日志的字段名 → 回落子串：没有行含字面量 tostring=x。
    const { filtered: ts } = useLogFilters({ lines, search: ref('toString=x'), minSeverity: ref(0) })
    expect(ts.value.map((l) => l.content)).toEqual([])
  })

  it('范围声明 token（level>=warn / container=app）与查询语法同义', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('a', 'warn', 'app'), line('b', 'info', 'app'), line('c', 'warn', 'sidecar'),
    ])
    const { filtered } = useLogFilters({
      lines, search: ref('level>=warn container=app'), minSeverity: ref(0),
    })
    expect(filtered.value.map((l) => l.content)).toEqual(['a'])
  })
})
