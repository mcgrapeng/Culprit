/**
 * 前后端查询语义对拍 —— 同一份 fixture，两侧必须选中同一批行。
 *
 * `backend/tests/fixtures/log_query_parity.json` 是这份契约的真相：后端
 * pytest（`tests/unit/domain/test_log_query_parity.py`）与这里各读一遍，
 * 断言自己那边命中的行下标等于 `expect`。任何一侧悄悄改语义都会红。
 *
 * **为什么它必须存在**：同一个查询在实时面板（这里）与服务端取证 / 聚合
 * （`log_match.py`）给出不同的行数，是最伤信任的一种不一致。此前 `pod:`
 * 在两侧就有过实质分叉（前端回落成文本匹配，后端严格判不成立）。
 *
 * **不在对拍范围**：`regex` / `caseSensitive` 两枚开关 —— 后端这门语言没有
 * 这两个维度，它们是前端独有的能力。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { ref } from 'vue'

import { useLogFilters } from '@/composables/useLogFilters'
import { buildTraceIdMap } from '@/lib/logTrace'
import type { LogLineOut } from '@/api/types'

interface FixtureLine {
  content: string
  severity: string
  container: string
  pod: string
}

interface FixtureCase {
  query: string
  expect: number[]
}

const fixture = JSON.parse(
  readFileSync(resolve(__dirname, '../../../../backend/tests/fixtures/log_query_parity.json'), 'utf8'),
) as { lines: FixtureLine[]; cases: FixtureCase[] }

type PodLine = LogLineOut & { pod?: string }

const lines: PodLine[] = fixture.lines.map((l) => {
  const row: PodLine = {
    timestamp: '2026-01-01T00:00:00Z',
    content: l.content,
    severity: l.severity,
    container: l.container,
  }
  // 空串 = 这一行没有归属字段（单 Pod 面板的行就是这种，后端 `pod` 为 ""）。
  if (l.pod) row.pod = l.pod
  return row
})

const rows = ref<readonly PodLine[]>(lines)

/** 与面板同一份「跨行共享 UUID」判据（`lib/logTrace.ts`）。 */
const traceIdMap = buildTraceIdMap(lines.map((l) => l.content))
function traceIdOf(l: PodLine): string | null {
  return traceIdMap.get(l.content) ?? null
}

describe('查询语义对拍 —— 与后端 LogQueryMatcher 选中同一批行', () => {
  for (const c of fixture.cases) {
    it(`${c.query} → 下标 ${JSON.stringify(c.expect)}`, () => {
      const { filtered } = useLogFilters({
        lines: rows,
        search: ref(c.query),
        minSeverity: ref(0),
        traceIdOf,
      })
      // 用 `rows.value` 做下标参考：`ref` 把行包成了响应式代理，
      // 原始 `lines` 数组里的对象引用与它不相等。
      const got = filtered.value.map((l) => rows.value.indexOf(l as PodLine))
      expect(got).toEqual(c.expect)
    })
  }

  it('契约盖住了曾经分叉的那几条算子', () => {
    const queries = fixture.cases.map((c) => c.query)
    expect(queries.some((q) => q.startsWith('pod:'))).toBe(true)
    expect(queries.some((q) => q.startsWith('-pod:'))).toBe(true)
    expect(queries.some((q) => q.startsWith('level:'))).toBe(true)
    expect(queries.some((q) => q.startsWith('level>='))).toBe(true)
    expect(queries.some((q) => q.startsWith('trace:'))).toBe(true)
    expect(queries.some((q) => q.includes('=') && !q.startsWith('-'))).toBe(true)
    expect(queries.some((q) => q.startsWith('-'))).toBe(true)
  })

  it('契约里有不带归属字段的行 —— pod: 的分叉只在那些行上显形', () => {
    expect(fixture.lines.some((l) => l.pod === '')).toBe(true)
    expect(fixture.lines.some((l) => l.pod !== '')).toBe(true)
  })
})
