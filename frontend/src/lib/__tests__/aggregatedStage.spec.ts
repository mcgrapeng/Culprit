import { describe, expect, it } from 'vitest'
import {
  STAGE_ROW_HEIGHT,
  compileStageHighlight,
  decorateStageLines,
  splitHighlightParts,
  textMatchesHighlight,
  orderStageSelection,
  rangeSelectStage,
  toggleStageLine,
} from '../aggregatedStage'
import { buildTraceIdMap } from '../logTrace'
import type { AggregatedLineOut } from '@/api/types'

const T = '2026-01-01T00:00:01Z'
const UUID_A = '11111111-2222-3333-4444-555555555555'
const UUID_B = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'

function line(over: Partial<AggregatedLineOut> = {}): AggregatedLineOut {
  return { timestamp: T, content: 'hello', pod: 'web-1', container: 'app', severity: 'info', ...over }
}

describe('aggregatedStage — 行装饰与共享 trace', () => {
  it('trace 取跨行共享的 UUID，与筛选保持一致', () => {
    // 每行第一个 UUID 都不同（httpRequestId），第二个才是跨行共享的 session/trace UUID。
    const rows = [
      line({ content: `{"httpRequestId":"${UUID_B}","sessionId":"${UUID_A}","msg":"one"}` }),
      line({ content: `{"httpRequestId":"${UUID_A}","sessionId":"${UUID_A}","msg":"two"}` }),
      line({ content: `plain ${UUID_A} more` }),
    ]
    // 第一行两个 UUID 频次：A 出现 3 次，B 出现 1 次 → A 是共享 trace。
    const dec = decorateStageLines(rows)
    expect(dec.map((d) => d.traceId)).toEqual([UUID_A, UUID_A, UUID_A])
  })

  it('JSON 行提取 message/msg 作主文案，其它短字段作为摘要芯片', () => {
    const rows = [line({
      content: JSON.stringify({ level: 'info', message: 'connection refused', service: 'billing', region: 'sh', trace: UUID_A }),
    })]
    const [d] = decorateStageLines(rows)
    expect(d.primary).toBe('connection refused')
    expect(d.summary?.fields.map((f) => `${f.key}=${f.value}`)).toEqual(['service=billing', 'region=sh'])
    expect(d.segments.map((s) => s.text).join('')).toBe('connection refused')
  })

  it('ANSI 片段不带 ESC 控制码且不含 HTML 标签', () => {
    const [d] = decorateStageLines([line({ content: '\x1b[31mboom \x1b[0m<tag>' })])
    expect(d.segments.map((s) => s.text).join('')).toBe('boom <tag>')
    expect(d.plain).toBe('boom <tag>')
  })

  it('固定行高与窗口计算只返回窗口内行 + 上下占位高度', async () => {
    const { stageWindow } = await import('../aggregatedStage')
    const dec = decorateStageLines(Array.from({ length: 5000 }, (_, i) => line({ content: `row-${i}` })))
    const w = stageWindow(dec.length, 3200, 640, STAGE_ROW_HEIGHT, 8)
    expect(w.start).toBe(92) // 3200/32 = 100, 减 buffer 8
    expect(w.end).toBeLessThanOrEqual(130)
    expect(w.topPad).toBe(w.start * STAGE_ROW_HEIGHT)
    expect(w.bottomPad).toBe((dec.length - w.end) * STAGE_ROW_HEIGHT)
    expect(STAGE_ROW_HEIGHT).toBe(32)
  })

  it('窗口夹在列表边界内', async () => {
    const { stageWindow } = await import('../aggregatedStage')
    expect(stageWindow(0, 0, 640, 32, 8)).toEqual({ start: 0, end: 0, topPad: 0, bottomPad: 0 })
    expect(stageWindow(10, 99999, 640, 32, 8)).toEqual({ start: 2, end: 10, topPad: 64, bottomPad: 0 })
  })
})

describe('aggregatedStage — 多选逻辑', () => {
  it('Cmd/Ctrl 切换单组，Shift 区间替换选择，顺序按当前可见轴', () => {
    const rows = ['a', 'b', 'c', 'd'].map((c) => line({ content: c }))
    let sel = new Set<AggregatedLineOut>()
    sel = toggleStageLine(sel, rows[1])
    sel = toggleStageLine(sel, rows[3])
    expect(orderStageSelection(rows, sel).map((l) => l.content)).toEqual(['b', 'd'])

    sel = rangeSelectStage(rows, rows[0], rows[2])
    expect(orderStageSelection(rows, sel).map((l) => l.content)).toEqual(['a', 'b', 'c'])

    // 被筛掉但选中的行不丢，排在末尾
    const subset = [rows[0]]
    expect(orderStageSelection(subset, new Set([rows[2], rows[0]])).map((l) => l.content)).toEqual(['a', 'c'])
  })
})

describe('aggregatedStage — 缓存与搜索高亮', () => {
  it('同一行对象再次装饰复用 ANSI 片段与摘要（WeakMap 缓存，不重新解析）', () => {
    const l = line({ content: JSON.stringify({ message: 'timeout boom', result: 'success', status: 500 }) })
    const a = decorateStageLines([l])[0]!
    const b = decorateStageLines([l])[0]!
    expect(b.segments).toBe(a.segments)
    expect(b.summary).toBe(a.summary)
    expect(b.primary).toBe('timeout boom')
  })

  it('注入整轴 traceIdOf 后，子集装饰沿用整轴 id（不在子集频次上重算）', () => {
    const rows = [
      line({ content: `one ${UUID_B} ${UUID_A}` }),
      line({ content: `two ${UUID_A}` }),
    ]
    // 整轴（含另外 3 行 A）里 A 最高频；子集两行里若是自己算会选第一个 B。
    const fullAxis = [...rows, line({ content: `three ${UUID_A}` }), line({ content: `four ${UUID_A}` })]
    const map = buildTraceIdMap(fullAxis.map((l) => l.content))
    const dec = decorateStageLines(rows, (l) => map.get(l.content))
    expect(dec.map((d) => d.traceId)).toEqual([UUID_A, UUID_A])
  })

  it('高亮只切分文本条件，排除项与字段条件不参与', () => {
    const re = compileStageHighlight('timeout -noise level:err', { caseSensitive: false, regex: false })
    expect(re).not.toBeNull()
    expect(textMatchesHighlight('TIMEOUT happened', re)).toBe(true)
    expect(textMatchesHighlight('noise only', re)).toBe(false)
    expect(splitHighlightParts('a timeout b', re)).toEqual([
      { text: 'a ', hit: false },
      { text: 'timeout', hit: true },
      { text: ' b', hit: false },
    ])
    expect(compileStageHighlight('level:err', { caseSensitive: false, regex: false })).toBeNull()
  })
})
