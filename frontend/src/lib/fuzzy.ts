/**
 * Lightweight subsequence fuzzy matcher for the command palette.
 *
 * Why local instead of a dependency: the palette filters a few dozen items per
 * keystroke; exact substring matching already covers most queries, and a full
 * fuzzy library would add bundle weight for a score we do not rank by. This
 * adds non-contiguous matching (`agglog` → `Aggregated logs`) while keeping
 * substring hits first and never matching a query whose characters are missing.
 */
export function fuzzyScore(text: string, query: string): number {
  const q = query.trim().toLowerCase()
  if (!q) return 1
  const haystack = text.toLowerCase()
  const direct = haystack.indexOf(q)
  // Exact substring (or contiguous span) wins over subsequence matches.
  if (direct >= 0) return 1000 - direct

  const tokens = q.split(/\s+/).filter(Boolean)
  let total = 0
  for (const token of tokens) {
    let ti = 0
    let qi = 0
    let streak = 0
    let score = 0
    while (ti < haystack.length && qi < token.length) {
      if (haystack[ti] === token[qi]) {
        const wordStart = ti === 0 || /[^a-z0-9\u4e00-\u9fff]/i.test(haystack[ti - 1] ?? '')
        score += 1 + (wordStart ? 2 : 0) + streak * 2
        streak++
        qi++
      } else {
        streak = 0
      }
      ti++
    }
    // Every character of every token must appear in order.
    if (qi < token.length) return 0
    total += score
  }
  return total
}
