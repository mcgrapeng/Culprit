/**
 * 结构化日志的着色与摘要 —— 两条不能破的规则。
 *
 * **规则一：JSON 的值是数据，不是信号。**
 *
 * DESIGN.md 的 Signal Rule 说状态色只在表达状态时出现。而 JSON 展开块
 * 曾经是：值绿 / 布尔红 / 数字琥珀 —— 四种颜色说四种事，而它们说的都不是
 * 这四件事。绿是「就绪」，于是每个 `status` 的值都在说「就绪」；红是
 * 「坏了」，于是每个 `false` 都在说「坏了」；琥珀是「需要人看一眼」，于是
 * 每一个 `durationMs` 都在喊。
 *
 * 唯一保留颜色的是 **key** —— key 是结构，读者靠它认出这是哪一层字段。
 *
 * **规则二：摘要折叠的是显示，不是数据。** 收进 JSON 按钮的字段一个不少。
 *
 * 这两条都靠**实现**守：文档写了不算，源码里真的没有才算。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { buildJsonSummary, SUMMARY_SKIP_KEYS, SUMMARY_MAX_FIELDS } from '@/lib/logJson'

/**
 * 着色实现住在 `lib/logJsonHighlight.ts`（从 `LogViewer.vue` 里抽出来的，
 * 为了能单独测）。这道闸门跟着它走 —— 它守的是**实现**，不是某个文件。
 */
const jsonHighlight = readFileSync(resolve('src/lib/logJsonHighlight.ts'), 'utf8')

/** 信号色 —— 状态色只用于表达状态。 */
const SIGNAL_CLASSES = ['text-success', 'text-warning', 'text-error', 'text-fault', 'text-ok', 'text-lamp']

describe('JSON 值的着色 —— 数据不是信号', () => {
  it('源码里 JSON 着色不再用信号色', () => {
    // 找到 JSON 着色函数（tokenizeJsonLine）的那一段。
    const start = jsonHighlight.indexOf('export function tokenizeJsonLine')
    expect(start, '找不到 tokenizeJsonLine').toBeGreaterThan(-1)
    const body = jsonHighlight.slice(start, start + 2000)
    for (const cls of SIGNAL_CLASSES) {
      expect(
        body.includes(`"${cls}"`),
        `tokenizeJsonLine 里出现了信号色 ${cls} —— JSON 的值是数据，不是状态`,
      ).toBe(false)
    }
  })

  it('key 仍然是信息蓝 —— key 是结构，读者靠它认出字段层级', () => {
    const start = jsonHighlight.indexOf('export function tokenizeJsonLine')
    const body = jsonHighlight.slice(start, start + 2000)
    expect(body).toContain('"text-info"')
  })
})

describe('摘要 —— 折叠的是显示，不是数据', () => {
  it('惯例字段不印摘要 —— 别的列已经说过它们', () => {
    const summary = buildJsonSummary(
      '{"timestamp":"2026-12-10T14:32:28.156Z","time":"x","level":"info",'
      + '"severity":"warn","msg":"hi","message":"yo","event":"done"}',
    )!
    const keys = summary.fields.map((f) => f.key)
    for (const k of SUMMARY_SKIP_KEYS) {
      expect(keys, `${k} 不该印在摘要里`).not.toContain(k)
    }
    expect(keys).toContain('event')
  })

  it('每个被收起的字段都被计入 hidden —— 数据一个不少', () => {
    const obj: Record<string, string> = { keep: 'short' }
    for (let i = 0; i < 5; i++) obj[`long${i}`] = 'x'.repeat(40)
    const summary = buildJsonSummary(JSON.stringify(obj))!
    // 5 个长值 + 超出的字段都进了 hidden。
    expect(summary.hidden).toBe(5)
    expect(summary.fields.map((f) => f.key)).toEqual(['keep'])
  })

  it('字段数有上限', () => {
    const obj: Record<string, string> = {}
    for (let i = 0; i < SUMMARY_MAX_FIELDS + 4; i++) obj[`k${i}`] = `v${i}`
    const summary = buildJsonSummary(JSON.stringify(obj))!
    expect(summary.fields.length).toBe(SUMMARY_MAX_FIELDS)
    expect(summary.hidden).toBe(4)
  })
})
