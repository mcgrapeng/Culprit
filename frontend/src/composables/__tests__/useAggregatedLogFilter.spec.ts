import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import { useAggregatedLogFilter } from '../useAggregatedLogFilter'
import type { AggregatedLineOut } from '@/api/types'

const SHARED = '11111111-2222-3333-4444-555555555555'

function l(content: string): AggregatedLineOut {
  return { timestamp: '2026-01-01T00:00:01Z', content, pod: 'web-1', container: 'app', severity: 'info' }
}

describe('useAggregatedLogFilter — trace 语义与 LogViewer 一致', () => {
  it('trace: 用跨行共享的 UUID，而不是每行不同的 httpRequestId', () => {
    // httpRequestId 各不相同（出现 1 次），applicationSessionId 跨行共享（出现 4 次）。
    const lines = ref<readonly AggregatedLineOut[]>([
      l(`{"httpRequestId":"aaaaaaaa-0000-0000-0000-000000000001","applicationSessionId":"${SHARED}","msg":"step 1"}`),
      l(`{"httpRequestId":"aaaaaaaa-0000-0000-0000-000000000002","applicationSessionId":"${SHARED}","msg":"step 2"}`),
      l(`{"httpRequestId":"aaaaaaaa-0000-0000-0000-000000000003","applicationSessionId":"${SHARED}","msg":"step 3"}`),
      l('no uuid here'),
    ])
    const storageKey = ref<string | null>(null)
    const axisKey = ref<string | null>(null)
    const f = useAggregatedLogFilter(lines, storageKey, axisKey)
    f.search.value = `trace:${SHARED}`
    f.appliedSearch.value = `trace:${SHARED}`
    expect(f.visibleLines.value).toHaveLength(3)
    expect(f.visibleLines.value.every((x) => x.content.includes('applicationSessionId'))).toBe(true)
  })
})

describe('useAggregatedLogFilter — traceIdOf 以整条轴为口径', () => {
  it('筛选子集后同一行的 traceIdOf 仍等于整轴频次选出的 UUID', () => {
    const A = '11111111-2222-4333-8444-555555555555'
    const B = '22222222-3333-4444-8555-666666666666'
    const lines = ref<readonly AggregatedLineOut[]>([
      l(`needle ${B} ${A}`),
      l(`needle ${A}`),
      l(`later ${A}`),
      l(`later2 ${A}`),
    ])
    const f = useAggregatedLogFilter(lines, ref(null), ref(null))
    f.search.value = 'needle'
    f.appliedSearch.value = 'needle'
    expect(f.visibleLines.value).toHaveLength(2)
    // 整轴 A 出现 4 次、B 1 次 -> 行内 B 在前也选 A；子集里若重算会选 B。
    expect(f.traceIdOf(f.visibleLines.value[0]!)).toBe(A)
  })
})
