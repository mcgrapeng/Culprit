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
 *
 * 统计默认覆盖**全部传入行**（缓冲可到 10k）。即使调用方显式传了 `maxRows`
 * 窗口，窗口外的行也用同一张全局频次表选 UUID，而不是退回「行内第一个」——
 * 两种判据并存会让同一行在筛选前后换 trace id。
 */

/**
 * trace id 的三种形态 —— 与后端 `log_match.py` 的 `_TRACE_UUID_RE` /
 * `_TRACE_HEX_RE` 同一份口径：
 *
 * 1. 带连字符的标准 UUID；
 * 2. **32 位无连字符 hex** —— W3C `traceparent` / OpenTelemetry，也是
 *    Tempo / Jaeger UI 里复制出来的那一串；
 * 3. **16 位无连字符 hex** —— Jaeger。
 *
 * 此前只有 (1)，而 `log_query` 放行 `[0-9a-f-]{8,}` —— 于是 (2)(3) 被解析成
 * trace 条件却**永远 0 命中**：读者搜一个标准 trace ID，屏幕返回空。
 *
 * 只认这三种明确形态，不认任意 hex 串（`status=deadbeefcafe` 不是 trace）。
 */
const UUID_RE = /\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b/gi
const TRACE_HEX_RE = /\b([0-9a-f]{32}|[0-9a-f]{16})\b/gi

/** 一行里出现的所有 trace id（按出现顺序，可能有重复）。 */
export function extractUuids(content: string): string[] {
  const out: string[] = []
  // UUID 优先：一行里两者都有时，UUID 是更具体的那个标识。
  // 两种形态不能进同一个正则 —— 交替分支会按位置而不是按具体度挑。
  const seen = new Set<string>()
  for (const re of [UUID_RE, TRACE_HEX_RE]) {
    re.lastIndex = 0
    let m: RegExpExecArray | null
    while ((m = re.exec(content)) !== null) {
      const id = m[1]!.toLowerCase()
      if (!seen.has(id)) {
        seen.add(id)
        out.push(id)
      }
    }
  }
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
 * @param maxRows   统计频次时看前多少行；默认全部（Infinity）。窗口外的行
 *                  仍按同一张频次表选（频次未知的 UUID 记 1），不存在
 *                  「窗口内共享 / 窗口外取第一个」的语义分裂。
 */
export function buildTraceIdMap(
  contents: readonly string[],
  maxRows: number = Number.POSITIVE_INFINITY,
): TraceIdMap {
  // 频次：UUID（小写）→ 出现次数。
  const freq = new Map<string, number>()
  // 每行的 UUID 列表，按行内容缓存（同一行可能被算两次：统计 + 取用）。
  const perLine = new Map<string, string[]>()
  // 已经选好的 trace id，按行内容缓存。
  const chosenByContent = new Map<string, string | null>()

  const limit = Math.min(contents.length, maxRows)
  for (let i = 0; i < limit; i++) {
    const c = contents[i]!
    const uuids = extractUuids(c)
    perLine.set(c, uuids)
    for (const u of uuids) freq.set(u, (freq.get(u) ?? 0) + 1)
  }

  const uuidsOf = (content: string): string[] => {
    let uuids = perLine.get(content)
    if (uuids === undefined) {
      uuids = extractUuids(content)
      perLine.set(content, uuids)
    }
    return uuids
  }

  const choose = (uuids: readonly string[]): string | null => {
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
  }

  return {
    get(content: string): string | null {
      const cached = chosenByContent.get(content)
      if (cached !== undefined) return cached
      const uuids = uuidsOf(content)
      const picked = choose(uuids)
      chosenByContent.set(content, picked)
      return picked
    },
  }
}
