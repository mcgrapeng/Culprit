/**
 * trace id 的选取 —— 「哪几行属于同一次请求」。
 *
 * **不能取行里的第一个 UUID。**
 *
 * 一行 JSON 里有好几个 UUID：`httpRequestId`（每请求唯一）、`requestId`、
 * `applicationSessionId`（跨行共享）。取第一个意味着：
 *   · 每行的 trace 竖条颜色都不同 —— 而颜色说的是「同一次请求」，
 *     于是「同色 = 同一请求」在屏幕上不成立。
 *   · trace 列表里 500 个「请求」，每个 1 行 —— 而真实的请求跨了 5 行。
 *
 * **判据是「跨行共享」**：一个 UUID 在这批日志里出现得越多次，它越是那个
 * 把行串起来的标识。
 *
 * 退化情形：每行都不同的 UUID（每行唯一）—— 频次都是 1，于是取行内最靠前
 * 的那个，与旧行为一致。
 */

const UUID_RE = /\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b/gi

/** 一行里出现的所有 UUID（按出现顺序，可能有重复）。 */
export function extractUuids(content: string): string[] {
  const out: string[] = []
  UUID_RE.lastIndex = 0
  let m: RegExpExecArray | null
  while ((m = UUID_RE.exec(content)) !== null) out.push(m[1]!.toLowerCase())
  return out
}

export interface TraceIdMap {
  /** 行内容 → 这一行的 trace id（null = 这一行没有 UUID）。 */
  get(content: string): string | null
}

/**
 * 为一批日志行算出 trace id。
 *
 * @param contents 每行的原始文本
 * @param maxRows   只看前多少行来统计频次。缓冲可能有 10k 行，而频次在
 *                  几千行内就已经稳定了 —— 全量统计是白花的 CPU。
 */
export function buildTraceIdMap(contents: readonly string[], maxRows = 2000): TraceIdMap {
  // 频次：UUID（小写）→ 出现次数。
  const freq = new Map<string, number>()
  // 每行的 UUID 列表，按行内容缓存（同一行可能被算两次：统计 + 取用）。
  const perLine = new Map<string, string[]>()

  const limit = Math.min(contents.length, maxRows)
  for (let i = 0; i < limit; i++) {
    const c = contents[i]!
    const uuids = extractUuids(c)
    perLine.set(c, uuids)
    for (const u of uuids) freq.set(u, (freq.get(u) ?? 0) + 1)
  }

  // 最高频次（并列时取最靠前的行内 UUID —— 那也是旧行为）。
  let best = 1
  for (const n of freq.values()) if (n > best) best = n

  return {
    get(content: string): string | null {
      const uuids = perLine.get(content)
      if (!uuids) {
        // 超出统计窗口的行：取行内第一个（退化行为，与旧行为一致）。
        const first = extractUuids(content)
        return first[0] ?? null
      }
      if (uuids.length === 0) return null
      // 频次最高的那一个；并列时取行内最靠前的。
      let chosen: string | null = null
      let chosenFreq = 0
      for (const u of uuids) {
        const f = freq.get(u) ?? 1
        if (f > chosenFreq) {
          chosen = u
          chosenFreq = f
        }
      }
      return chosen ?? uuids[0] ?? null
    },
  }
}
