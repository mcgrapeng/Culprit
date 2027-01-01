/**
 * 服务端取证行 → 可读的结构（时间戳 / 级别 / 归属 / 正文）。
 *
 * 后端 `ai_retrieval._attributed` 给出的一行是这个形状：
 *
 * ```
 * <ISO-8601 时间戳> [<LEVEL>] [<pod>/<container>] <内容>
 * ```
 *
 * 与 `domain/services/aiCitations.ts` 的 `attributedEvidenceLine` 同一份契约
 * —— 那边拼，这边认。**级别可能缺席**（unknown 不印），所以第一个方括号里
 * 是级别词才算级别，否则那就是归属。归属里带 `/` 才是 `pod/container`。
 *
 * 解析不出来就原样当一个「只有正文」的行 —— 界面照常显示，不丢证据。
 */

/** 级别词表（与后端 `log_classifier` 的级别名同一套）。 */
const LEVEL_WORDS: Record<string, true> = {
  trace: true, debug: true, info: true, notice: true, warn: true,
  warning: true, error: true, critical: true, fatal: true, unknown: true,
}

export interface RetrievalLine {
  timestamp: string
  severity: string
  pod: string
  container: string
  content: string
  /** 原始行 —— 与模型看到的那一行逐字相同（引用角标认的就是它）。 */
  raw: string
}

const HEAD = /^\s*(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)\s+/
const BRACKET = /^\[([^\]\n]*)\]\s*/

export function parseRetrievalLine(raw: string): RetrievalLine {
  const out: RetrievalLine = {
    timestamp: '', severity: '', pod: '', container: '', content: raw, raw,
  }
  let rest = raw
  const t = rest.match(HEAD)
  if (t) {
    out.timestamp = t[1]!
    rest = rest.slice(t[0].length)
  }
  const brackets: string[] = []
  for (let i = 0; i < 2; i++) {
    const m = rest.match(BRACKET)
    if (!m) break
    brackets.push(m[1]!)
    rest = rest.slice(m[0].length)
  }
  let attribution = ''
  if (brackets.length === 2) {
    out.severity = brackets[0]!.toLowerCase()
    attribution = brackets[1]!
  } else if (brackets.length === 1) {
    const first = brackets[0]!
    if (LEVEL_WORDS[first.toLowerCase()]) out.severity = first.toLowerCase()
    else attribution = first
  }
  if (attribution) {
    const slash = attribution.indexOf('/')
    if (slash > 0) {
      out.pod = attribution.slice(0, slash)
      out.container = attribution.slice(slash + 1)
    } else {
      out.container = attribution
    }
  }
  out.content = rest
  return out
}
