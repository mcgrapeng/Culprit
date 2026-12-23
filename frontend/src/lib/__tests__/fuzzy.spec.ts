import { describe, expect, it } from 'vitest'
import { fuzzyScore } from '@/lib/fuzzy'

describe('fuzzyScore', () => {
  it('empty query matches everything', () => {
    expect(fuzzyScore('Aggregated logs', '')).toBeGreaterThan(0)
    expect(fuzzyScore('Aggregated logs', '   ')).toBeGreaterThan(0)
  })

  it('substring hits score higher than scattered subsequences', () => {
    expect(fuzzyScore('Aggregated logs /logs/aggregate', 'agg')).toBeGreaterThan(0)
    expect(fuzzyScore('Aggregated logs', 'agglog')).toBeGreaterThan(0)
    expect(fuzzyScore('Aggregated logs', 'agg')).toBeGreaterThan(
      fuzzyScore('Aggregated logs', 'agglog'),
    )
  })

  it('matches non-contiguous abbreviations across word boundaries', () => {
    expect(fuzzyScore('Aggregated logs', 'alog')).toBeGreaterThan(0)
    expect(fuzzyScore('pod detail logs', 'pdl')).toBeGreaterThan(0)
  })

  it('matches bilingual keywords and paths', () => {
    expect(fuzzyScore('Aggregated logs /logs/aggregate 聚合日志', '聚合')).toBeGreaterThan(0)
    expect(fuzzyScore('Aggregated logs /logs/aggregate', 'logs/agg')).toBeGreaterThan(0)
  })

  it('rejects missing or out-of-order characters', () => {
    expect(fuzzyScore('Aggregated logs', 'zzz')).toBe(0)
    expect(fuzzyScore('Aggregated logs', 'logagg')).toBe(0)
  })
})
