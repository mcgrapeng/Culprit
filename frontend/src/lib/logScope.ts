/**
 * 把日志面板此刻的过滤状态压成一句「范围声明」。
 *
 * AI 分析发出去的日志是**过滤后**的行；不说清范围，模型会把「只有 error
 * 行」误当成「整个日志只有 error」，根因判断建立在错的前提上（同
 * buildContext 修过的 kube-system 事故）。
 *
 * 这句声明给两处用：面板预览（读者看）和 prompt 头（模型看）。结构化字段
 * token 与日志搜索的查询语法共用同一份语义：`level>=…` / `level=unknown` /
 * `container=…` / `pod=…` / `trace=…` 粘回搜索框也能被 `parseLogQuery` 还原
 * 成同样的条件；`search=` 里包的是原始查询子串，`since=` / `until=` 是时间
 * 窗事实声明（不是行过滤条件）。
 *
 * 一条**组合查询**（`trace:<uuid> timeout -healthz`）压出来的声明是结构化的：
 * 能表达成 `level>=…` / `level=unknown` / `container=…` / `pod=…` / `trace=…`
 * 的条件各归各的 token（多个 trace 就多个 token），剩下表达不了的（裸词、
 * `key=value`、一切排除项）按原语义拼回一个 `search=` token。解析不出来
 * （悬空引号等）就整串按老的 `search=` —— 与查询语法本身的向后兼容同一条线。
 */
import { parseLogQuery, SEVERITY_RANK, type LogTerm } from './logQuery'

export interface LogFilterState {
  /** 已应用的搜索串（可能本身就是 `trace:<uuid>` 查询）。 */
  search: string
  /** 级别下限（SEVERITY_RANK 档位，0 = 不限）。 */
  minSeverity: number
  /** 只看未识别级别（它是过滤器，不是档位）。 */
  unknownOnly: boolean
  /** 容器筛选（单选）。 */
  container: string | null
  /** 时间窗口（`5m` / `1h` 等短格式）：它是证据窗口，也是范围的一部分。 */
  since?: string | null
  /**
   * 同一个窗口的**上界**（ISO 时间戳）；null = 读到最新。
   *
   * 它和 `since` 是一扇窗的两端 —— 后端确实按它裁（`logs.py` 的
   * `until_to_datetime` + `adapter.py` 的逐行时间戳比较），所以屏幕上的行
   * 真的只到那一刻为止。
   *
   * **不声明它就是一句关于证据的假话。** 只报 `since=5m` 时，模型会把
   * 「最近五分钟」当成「到此刻为止的五分钟」—— 而读者要看的其实是
   * 「到三小时前那一刻为止的五分钟」。模型于是会把窗口外的事说成
   * 窗口内的事：它不知道那些行根本不在证据里。
   *
   * 聚合日志页一直有它（`aggregatedLogScope.ts` 的 `until=`），单 Pod
   * 面板缺的那一块就是这里。
   */
  until?: string | null
}

/** 档位 → 档位名（search 里的 level 条件与 state.minSeverity 共用这张表）。 */
const SEVERITY_LABEL: Record<number, string> = {
  1: 'info',
  2: 'warn',
  3: 'error',
  4: 'critical',
}

/** 有空格或引号的值加引号，让 token 边界不歧义。 */
function quoteToken(v: string): string {
  return /[\s"]/.test(v) ? `"${v.replace(/"/g, '\\"')}"` : v
}

function rankLabel(rank: number): string {
  return SEVERITY_LABEL[rank] ?? SEVERITY_LABEL[SEVERITY_RANK.info]
}

/**
 * 没被结构化提取的条件（排除项、text、json）按原语义拼回查询串。
 *
 * 字段条件用 `key:` 语法 —— `level=` / `pod=` 会被解析成 JSON 字段条件，
 * 回写成 `=` 就换了语义。
 */
function renderTerm(t: LogTerm): string {
  const neg = t.exclude ? '-' : ''
  switch (t.field) {
    case 'level':
      // parseLogQuery 已把 trace/debug 归一到档位边界 1，所以 -level:debug
      // 回写成 -level:info —— 同一个下限，语义不变。
      return `${neg}level:${t.unknownOnly ? 'unknown' : rankLabel(t.rank)}`
    case 'container':
      return `${neg}container:${quoteToken(t.value)}`
    case 'pod':
      return `${neg}pod:${quoteToken(t.value)}`
    case 'trace':
      return `${neg}trace:${t.value}`
    case 'json':
      return `${neg}${t.key}=${t.value}`
    default:
      return `${neg}${quoteToken(t.value)}`
  }
}

/** 没有任何过滤时返回空串 —— 「全部」不是一个范围，不用声明。 */
export function buildLogScope(state: LogFilterState): string {
  const tokens: string[] = []
  const { terms, legacy } = parseLogQuery(state.search)
  type LevelTerm = Extract<LogTerm, { field: 'level' }>
  const levelTerms: LevelTerm[] = terms.filter((t): t is LevelTerm => t.field === 'level' && !t.exclude)
  const unknownOnlyTerms = levelTerms.filter((t) => t.unknownOnly)
  const nonUnknownLevelTerms = levelTerms.filter((t) => !t.unknownOnly)
  // unknownOnly 与具体 level 并存时是两层过滤叠加，都要声明。
  const unknownOnlyConflict = levelTerms.length > 0 && state.unknownOnly && nonUnknownLevelTerms.length > 0
  const searchMaxRank = nonUnknownLevelTerms.reduce((mx, t) => Math.max(mx, t.rank), state.minSeverity)
  if (searchMaxRank > 0) {
    tokens.push(`level>=${SEVERITY_LABEL[searchMaxRank] ?? 'info'}`)
  }
  if (state.unknownOnly || unknownOnlyTerms.length > 0) tokens.push('level=unknown')

  if (legacy !== null) {
    // 悬空引号等：整串不构成语法，完全保持旧行为（整串一个 search= token）。
    if (state.container) tokens.push(`container=${quoteToken(state.container)}`)
    if (state.since) tokens.push(`since=${state.since}`)
    if (state.until) tokens.push(`until=${quoteToken(state.until)}`)
    tokens.push(`search=${quoteToken(state.search.trim())}`)
    return tokens.join(' ')
  }

  const containerTokens: string[] = []
  const podTokens: string[] = []
  const traceTokens: string[] = []
  const leftover: string[] = []
  for (const t of terms) {
    if (t.exclude) {
      leftover.push(renderTerm(t))
      continue
    }
    switch (t.field) {
      case 'level':
        if (unknownOnlyConflict && !t.unknownOnly) leftover.push(renderTerm(t))
        break
      case 'container':
        // 与容器芯片重复时跳过；state.container 为 null 时输出 container=<v>。
        if (!(state.container !== null && state.container.toLowerCase() === t.value)) {
          containerTokens.push(`container=${quoteToken(t.value)}`)
        }
        break
      case 'pod':
        podTokens.push(`pod=${quoteToken(t.value)}`)
        break
      case 'trace':
        traceTokens.push(`trace=${t.value}`)
        break
      default:
        leftover.push(renderTerm(t))
    }
  }

  // 顺序：级别 → 容器（芯片先于 search 里的容器条件）→ pod / trace →
  // **窗口（since / until）→ search=（剩余）**。
  //
  // 窗口事实排在 `search=` **前面**，不是为了好看，是为了让它们活得下来：
  // `search=` 是唯一可能很长的一段（裸词 + 排除项 + JSON 字段，长查询能
  // 上百字符），而范围声明整体有 500 字上限，超了是从**尾部**截的。
  //
  // 窗口事实排在尾部时，一条长查询会把它们拦腰截断 ——
  // `until=2026-01-01T00:00:00Z` 被截成 `until=2026-01`。那不是「少了
  // 一个上界」，那是一个**看起来合法的时间戳**：模型会拿它当上界，
  // 于是读到一段根本没被取过的证据。
  //
  // 聚合日志页也是这个优先级（`aggregatedLogScope.ts`：窗口在
  // `pod=` / `search=` 之前，且它自己写了「截尾时不能先丢它」）。
  if (state.container) tokens.push(`container=${quoteToken(state.container)}`)
  tokens.push(...containerTokens, ...podTokens, ...traceTokens)
  if (state.since) tokens.push(`since=${state.since}`)
  if (state.until) tokens.push(`until=${quoteToken(state.until)}`)
  if (leftover.length) tokens.push(`search=${quoteToken(leftover.join(' '))}`)
  return tokens.join(' ')
}
