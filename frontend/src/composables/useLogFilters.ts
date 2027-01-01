import { computed, type Ref } from 'vue'
import type { LogLineOut } from '@/api/types'
import { isUnknownSeverity } from '@/composables/useLogSeverityCounts'
import { parseLogQuery, SEVERITY_RANK, compileText, type LogTerm, type MatchOptions } from '@/lib/logQuery'
import { jsonFieldMatchForLine, parseJsonLineForLine } from '@/lib/logJson'
import { extractUuids } from '@/lib/logTrace'
export { SEVERITY_RANK }

// ponytail: WeakMap keyed by LogLineOut — entries GC'd when the line drops out
// of the buffer. Avoids re-running the trace regex per line per filter pass.
const traceIdCache = new WeakMap<LogLineOut, string | null>()
/**
 * 这一行的 trace id —— 与 `lib/logTrace.ts` 的 `extractUuids` 同一份口径
 * （UUID / 32 位 W3C hex / 16 位 Jaeger hex），取行内第一个。
 *
 * 不用本文件自己的正则：两份定义会分叉，而分叉的代价是「面板竖条认这个
 * trace、筛选器不认」—— 点了竖条筛不出那些行。
 */
export function cachedTraceId(line: LogLineOut): string | null {
  let v = traceIdCache.get(line)
  if (v === undefined) {
    v = extractUuids(line.content)[0] ?? null
    traceIdCache.set(line, v)
  }
  return v
}

/** Parse `trace:<uuid>` out of a search string. Returns null if no prefix. */
export function parseTraceQuery(q: string): string | null {
  const trimmed = q.trim().toLowerCase()
  if (!trimmed.startsWith('trace:')) return null
  const rest = trimmed.slice('trace:'.length).trim()
  if (!/^[0-9a-f-]{8,}$/.test(rest)) return null
  return rest
}

// ponytail: WeakMap keyed by the line object — a line's top-level JSON keys
// are stable for that exact object, and the entry is GC'd when the line drops
// out of the buffer. Avoids re-parsing every line's JSON on every search edit.
const jsonKeysCache = new WeakMap<LogLineOut, string[]>()

/**
 * 单行的顶层 JSON 字段名（小写）。
 *
 * 非 JSON 行返回**空列表** —— 与 `collectJsonFieldNames` 跳过非 JSON 行的
 * 语义逐字一致（两者都以 `parseJsonLine` 返回 null 为判准），所以缓存后的
 * 并集与全量收集完全相等（单测钉住了这一点）。
 *
 * 以**行对象引用**为缓存键：`lines` 换成含新字段的新对象时，新对象不在缓存
 * 里 → 重新解析 → 新字段照样认得出。
 */
export function lineJsonFieldNames(line: LogLineOut): string[] {
  let keys = jsonKeysCache.get(line)
  if (keys === undefined) {
    const fields = parseJsonLineForLine(line)
    keys = fields ? Object.keys(fields).map((k) => k.toLowerCase()) : []
    jsonKeysCache.set(line, keys)
  }
  return keys
}

/** 每行的小写缓存（content / container / severity）—— 避免每次过滤都重新分配字符串。 */
interface LowerFields { content: string; container: string; severity: string }
const lowerCache = new WeakMap<LogLineOut, LowerFields>()
function lowerOf(l: LogLineOut): LowerFields {
  let v = lowerCache.get(l)
  if (v === undefined) {
    v = {
      content: l.content.toLowerCase(),
      container: (l.container ?? '').toLowerCase(),
      severity: (l.severity ?? '').toLowerCase(),
    }
    lowerCache.set(l, v)
  }
  return v
}

/**
 * 查询级别条件（`level:debug` 等）用的行侧档位：
 * 已识别级别至少是 1（trace/debug 与 info 同属「有级别」档），未识别是 0。
 *
 * `SEVERITY_RANK` 保持芯片的原始档位（debug/trace=0），所以 `minSeverity`
 * 芯片过滤仍用原始表——那里 0 是「全部」档，不能把 debug 并进 INFO+。
 */
export function rowSeverityRank(severity: string | null | undefined): number {
  if (isUnknownSeverity(severity)) return 0
  return Math.max(SEVERITY_RANK[(severity ?? '').toLowerCase()] ?? 1, 1)
}

/** 裸词/短语的命中判定：content / container / severity 任一命中。 */
function makeTextMatcher(value: string, o: MatchOptions): (l: LogLineOut) => boolean {
  if (o.regex) {
    const re = compileText(value, o)
    return (l) => re.test(l.content) || re.test(l.container) || re.test(l.severity ?? '')
  }
  if (o.caseSensitive) {
    return (l) => l.content.includes(value)
      || l.container.includes(value)
      || (l.severity ?? '').includes(value)
  }
  const needle = value.toLowerCase()
  return (l) => {
    const low = lowerOf(l)
    return low.content.includes(needle)
      || low.container.includes(needle)
      || low.severity.includes(needle)
  }
}

/** JSON key 不是这批日志字段时的回退：只比 content，遵循大小写/正则开关。 */
function makeContentMatcher(value: string, o: MatchOptions): (l: LogLineOut) => boolean {
  if (o.regex) {
    const re = compileText(value, o)
    return (l) => re.test(l.content)
  }
  if (o.caseSensitive) return (l) => l.content.includes(value)
  const needle = value.toLowerCase()
  return (l) => lowerOf(l).content.includes(needle)
}

/** `key=value` 的 key 是不是这批日志的字段（支持 `a.b` 嵌套：看顶层段）。 */
function jsonKeyIsField(fields: ReadonlySet<string>, key: string): boolean {
  const lower = key.toLowerCase()
  if (fields.has(lower)) return true
  const dot = lower.indexOf('.')
  return dot > 0 && fields.has(lower.slice(0, dot))
}

export interface UseLogFiltersOpts<T extends LogLineOut = LogLineOut> {
  lines: Ref<readonly T[]>
  search: Ref<string>
  minSeverity: Ref<number>
  max?: Ref<number>
  /** Show ONLY the lines nobody could classify (a filter, not a rank). */
  unknownOnly?: Ref<boolean>
  /** 区分大小写（只作用于裸词/短语）。 */
  caseSensitive?: Ref<boolean>
  /** 正则模式（只作用于裸词/短语；非法正则回落字面量）。 */
  regexMode?: Ref<boolean>
  /**
   * 这一行的 trace id。
   *
   * **必须与面板画竖条时用的是同一份。** 不一致的后果是读者点了一行左缘的
   * 竖条（那是 `applicationSessionId`），筛出来的却是 `httpRequestId` 那些
   * 行 —— 点了竖条，列表几乎不动。
   *
   * 不传就退回「行里的第一个 UUID」—— 那是旧行为，也是这个选项的默认值。
   */
  traceIdOf?: (line: T) => string | null
}

/**
 * `T` 是行的实际类型，且**原样返回**。
 *
 * 聚合日志页的行带 `pod`（`AggregatedLineOut` 在 `LogLineOut` 之上多这一个
 * 字段），而那一列是那一页的一半意义 —— 过滤器若把行抹成 `LogLineOut`，
 * 调用方只剩一个「再查回去」的选项。泛型让它返回喂进来的那批对象（同一个
 * 引用）：归属还在，且不为了一个类型字段跑一趟拷贝/匹配。
 */
export function useLogFilters<T extends LogLineOut = LogLineOut>(opts: UseLogFiltersOpts<T>) {
  /**
   * 这批日志里真实存在的 JSON 顶层字段名（小写）。
   *
   * 它回答一个问题：**`key=value` 里的 key 是不是一个字段**。
   *
   * 语法层看到 `a=b` 时无从判断那是 JSON 字段还是 base64 的一段；语义层
   * 知道这批日志有哪些字段。`a` 不在里面，`a=b` 就不是字段条件 —— 回落
   * 成子串匹配（旧语义，一个字都不变）。
   */
  const jsonFieldNames = computed(() => {
    const names = new Set<string>()
    for (const l of opts.lines.value) {
      for (const k of lineJsonFieldNames(l)) names.add(k)
    }
    return names
  })

  // The lines the SEARCH kept, before the level filter is applied.
  //
  // The two chip rows are two dimensions of ONE filter, and each row's
  // counts have to answer "how many lines would I get if I clicked this
  // chip" — with the OTHER row's filter already applied. The level chips
  // count within the current container; the container chips count within
  // the current level. That needs the search-only set on its own.
  const searchMatched = computed(() => {
    const { terms, legacy } = parseLogQuery(opts.search.value)
    const o: MatchOptions = {
      caseSensitive: opts.caseSensitive?.value ?? false,
      regex: opts.regexMode?.value ?? false,
    }
    const fields = jsonFieldNames.value
    // 预编译：一个查询编一次谓词，不逐行编正则（10k 行 × 每行编译 = 长任务）。
    const predicates = terms.map((t): ((l: T) => boolean) => {
      switch (t.field) {
        case 'level':
          return t.unknownOnly
            ? (l) => isUnknownSeverity(l.severity)
            : (l) => rowSeverityRank(l.severity) >= t.rank
        case 'container':
          return (l) => lowerOf(l).container === t.value
        case 'pod':
          // **严格等值** —— 与后端 `log_match.py` 同一条线。
          //
          // 这一行没有 `pod` 字段（单 Pod 面板的行就是这种）时，条件
          // **不成立**：这一行没有归属，就是没有归属。此前这里回落成
          // `pod:<value>` 的子串匹配，于是同一个查询在实时面板（回落，
          // 命中若干）与取证（后端严格，不命中）给出不同的行集。
          //
          // 后端严格语义是唯一权威（`log_match.py` 的 POD 分支）：没有归属
          // 字段的行不满足 `pod:` 条件 —— 猜一个会拉进无关的行。
          return (l) => {
            const p = (l as { pod?: unknown }).pod
            return typeof p === 'string' && p.toLowerCase() === t.value
          }
        case 'trace':
          return (l) => (opts.traceIdOf ? opts.traceIdOf(l) : cachedTraceId(l)) === t.value
        case 'json': {
          if (!jsonKeyIsField(fields, t.key)) {
            // 这个 key 不是这批日志的字段 —— `a=b` 可能是 base64 的一段。
            // 回落成子串条件：老语义（但遵循大小写/正则开关）。
            const fallback = makeContentMatcher(`${t.key}=${t.value}`, o)
            return fallback
          }
          // `key=value` —— 字段的**值**精确匹配（不区分大小写）。
          // 非 JSON 行是 unknown：正条件保留（不藏证据），排除条件也保留
          // （不因为读不懂字段就把纯文本行一起藏掉）。
          return t.exclude
            ? (l) => jsonFieldMatchForLine(l, t.key, t.value) === 'match'
            : (l) => jsonFieldMatchForLine(l, t.key, t.value) !== 'miss'
        }
        case 'text':
          return makeTextMatcher(t.value, o)
      }
    })
    const legacyHit = legacy !== null ? compileText(legacy, o) : null

    const out: T[] = []
    // **前端始终自己筛** —— 即使服务端已经按查询筛过。
    //
    // 为什么不省掉这一步：服务端返回的行是**它认为**匹配的。若前端不再
    // 核一遍，那么「服务端返回了不匹配的行」就会被照单全收 —— 没有任何
    // 东西核对它。两条防线比一条强：口径有差异时，**交集**是安全的那一边
    // （少给证据比多给假证据好）。
    //
    // 而服务端那一步不是白做的：它把**读取范围**收窄了（筛选在服务端做，
    // 读回来的就是符合条件的行），前端这一遍是把口径差一线的那部分补上。
    for (const l of opts.lines.value) {
      if (legacyHit !== null) {
        // 整串不构成语法（悬空引号等）：老的子串语义，一个字都不变。
        if (
          !legacyHit.test(l.content)
          && !legacyHit.test(l.container)
          && !legacyHit.test(l.severity ?? '')
        ) continue
      } else {
        // 多条件 AND；-开头的条件取反。
        let ok = true
        for (let i = 0; i < predicates.length; i++) {
          if (predicates[i](l) === terms[i].exclude) {
            ok = false
            break
          }
        }
        if (!ok) continue
      }
      out.push(l)
    }
    return out
  })

  const filtered = computed(() => {
    const minSev = opts.minSeverity.value
    const max = opts.max?.value ?? 50000

    const out: T[] = []
    for (const l of searchMatched.value) {
      if (opts.unknownOnly?.value) {
        if (!isUnknownSeverity(l.severity)) continue
      } else if (minSev > 0 && (SEVERITY_RANK[lowerOf(l).severity] ?? 0) < minSev) {
        continue
      }
      out.push(l)
      if (out.length >= max) break
    }
    return out
  })

  const traceFilterActive = computed(() =>
    parseLogQuery(opts.search.value).terms.some((t) => t.field === 'trace' && !t.exclude),
  )

  return { filtered, searchMatched, traceFilterActive }
}
