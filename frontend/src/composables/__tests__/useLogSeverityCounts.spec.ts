import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import type { LogLineOut } from '@/api/types'
import {
  SEVERITY_FILTER_CHIPS,
  cumulativeSeverityCounts,
  showUnknownSeverityChip,
  useLogSeverityCounts,
  visibleSeverityChips,
} from '../useLogSeverityCounts'

function line(severity: string, content = ''): LogLineOut {
  return {
    timestamp: '2026-01-01T00:00:00Z',
    severity,
    container: 'c',
    content,
  }
}

describe('useLogSeverityCounts', () => {
  it('counts a mixed batch into 5 buckets', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('error'),
      line('err'),
      line('critical'),
      line('fatal'),
      line('warn'),
      line('warning'),
      line('info'),
      line('notice'),
      line('debug'),
      line('trace'),
    ])
    const counts = useLogSeverityCounts(lines)
    expect(counts.value).toEqual({ error: 4, warn: 2, info: 2, debug: 2, unknown: 0 })
  })

  it('returns zeros for empty input', () => {
    const counts = useLogSeverityCounts(ref<readonly LogLineOut[]>([]))
    expect(counts.value).toEqual({ error: 0, warn: 0, info: 0, debug: 0, unknown: 0 })
  })

  it('treats alert / emergency as error', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('alert'),
      line('emergency'),
    ])
    const counts = useLogSeverityCounts(lines)
    expect(counts.value).toEqual({ error: 2, warn: 0, info: 0, debug: 0, unknown: 0 })
  })

  it('gives unrecognised lines their own bucket instead of calling them info', () => {
    // The bug this pins: unrecognised lines were counted as info, so a pod
    // whose every line was unlabelled showed "INFO+ 513" — 513 lines nobody
    // had read, presented as 513 lines at INFO or above. A reader who
    // filtered by ERROR got nothing and was told there were no errors.
    const lines = ref<readonly LogLineOut[]>([
      line('unknown'),
      line('unknown'),
      line('info'),
    ])
    const counts = useLogSeverityCounts(lines)
    expect(counts.value).toEqual({ error: 0, warn: 0, info: 1, debug: 0, unknown: 2 })
  })

  it('treats a missing severity as unrecognised', () => {
    const counts = useLogSeverityCounts(ref<readonly LogLineOut[]>([line('')]))
    expect(counts.value.unknown).toBe(1)
  })

  it('is case-insensitive on severity', () => {
    const lines = ref<readonly LogLineOut[]>([
      line('ERROR'),
      line('Warn'),
      line('INFO'),
      line('Trace'),
    ])
    const counts = useLogSeverityCounts(lines)
    expect(counts.value).toEqual({ error: 1, warn: 1, info: 1, debug: 1, unknown: 0 })
  })

  it('updates reactively when lines change', () => {
    const lines = ref<readonly LogLineOut[]>([line('info')])
    const counts = useLogSeverityCounts(lines)
    expect(counts.value.info).toBe(1)
    lines.value = [line('info'), line('error'), line('warn')]
    expect(counts.value).toEqual({ error: 1, warn: 1, info: 1, debug: 0, unknown: 0 })
  })
})

describe('visibleSeverityChips', () => {
  it('hides a chip with nothing behind it', () => {
    // DESIGN.md: "a filter option with a count of 0 is not rendered — it has
    // no rows to filter, and sitting there makes people think it can filter
    // but hasn't." The live panel and the history page only compared the
    // count with "all", so a zero-count chip survived whenever its bucket
    // happened to differ from the total.
    const visible = visibleSeverityChips(
      SEVERITY_FILTER_CHIPS,
      { info: 0, warn: 3, error: 1 },
      4,
      0,
    )
    expect(visible.map((c) => c.bucket)).toEqual(['warn', 'error'])
  })

  it('hides a chip that would say the same number as all', () => {
    const visible = visibleSeverityChips(
      SEVERITY_FILTER_CHIPS,
      { info: 3, warn: 3, error: 3 },
      3,
      0,
    )
    expect(visible).toEqual([])
  })

  it('keeps the selected chip even when it says the same as all', () => {
    // A selected chip that vanishes leaves the panel with no chip saying
    // what is filtering the rows.
    const visible = visibleSeverityChips(
      SEVERITY_FILTER_CHIPS,
      { info: 3, warn: 3, error: 3 },
      3,
      2,
    )
    expect(visible.map((c) => c.bucket)).toEqual(['warn'])
  })

  it('keeps the selected chip even when it has nothing behind it', () => {
    const visible = visibleSeverityChips(
      SEVERITY_FILTER_CHIPS,
      { info: 3, warn: 0, error: 0 },
      3,
      3,
    )
    expect(visible.map((c) => c.bucket)).toEqual(['error'])
  })
})

describe('showUnknownSeverityChip', () => {
  it('shows it only when there really are unrecognised lines', () => {
    expect(showUnknownSeverityChip(0, 5, false)).toBe(false)
    expect(showUnknownSeverityChip(2, 5, false)).toBe(true)
  })

  it('hides it when its count equals all — same rows as the all chip', () => {
    expect(showUnknownSeverityChip(5, 5, false)).toBe(false)
  })

  it('keeps it while it is selected', () => {
    expect(showUnknownSeverityChip(0, 5, true)).toBe(true)
  })
})

describe('cumulativeSeverityCounts', () => {
  it('counts what each threshold would actually show', () => {
    const cumulative = cumulativeSeverityCounts({
      error: 1, warn: 2, info: 3, debug: 4, unknown: 5,
    })
    expect(cumulative).toEqual({ info: 6, warn: 3, error: 1 })
  })
})
