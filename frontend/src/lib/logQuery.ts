/**
 * 日志查询语法 —— 「过滤登峰造极」的地基。
 *
 * 一条条件直达事故现场：`level:err container:app -healthz "connection refused"`。
 * 多词是 AND；`-` 排除；引号给短语。设计上处处向后兼容：解析不出来
 * （悬空引号等）就整串按老的子串匹配 —— 历史记录里的旧搜索词行为不变。
 *
 * 条件语法：
 *   level:err       级别下限（err = 3 及以上）；level:unknown 只看未识别
 *   container:app   容器名精确匹配（忽略大小写）
 *   pod:web-1       副本名精确匹配（忽略大小写；聚合页的行才有 pod 字段）
 *   trace:<uuid>    精确 trace
 *   key=value       JSON 字段的值精确匹配（字段名与值都不区分大小写）
 *   -word           排除（含 -level:… / -container:… / "短语"）
 *   "exact phrase"  短语（含空格；完整包裹引号后不再按字段条件解析）
 *   其余 / 未识别的 key:value 当普通子串（JSON 字段筛选用 `"key":` 短语）
 *
 * 字段条件的 payload 支持成对双引号：`container:"app"` / `pod:"web 1"` /
 * `trace:"<uuid>"` —— 剥掉外层引号后再归一（container/pod 小写、trace 过校验）。
 *
 * 范围声明（`logScope.ts`）里的 `level>=error` / `level=unknown` / `container=app` /
 * `pod=web-1` / `trace=<uuid>` 也按同一份语义解析：读者把筛选范围里的字段 token
 * 粘回搜索框不会静默变成 JSON 字段或 0 行。`search=` / `since=` / `until=` 是
 * 声明层的事实记录，不是行过滤条件。
 *
 * **`key=value` 与 `key:value` 是两件事。** 前者是「这个字段的值等于它」
 * —— 结构化日志里真正要筛的东西（`result=success` / `status=200`）；后者
 * 是「这个键存在」—— 一批 JSON 日志每行都有全部字段，于是那个条件筛完
 * 500 行还是 500 行，是一个死条件。
 */

/** 档位表就是这门语言的 level 词汇（useLogFilters 的过滤也用它）。 */
export const SEVERITY_RANK: Record<string, number> = {
  trace: 0, debug: 0, info: 1, notice: 1,
  warn: 2, warning: 2, error: 3, err: 3,
  critical: 4, fatal: 4, alert: 4, emergency: 4,
  // unknown 归 0（不是 1）：它在「INFO+」这一档里以前算 INFO，于是芯片
  // 写着「INFO+ 513」而真相是 513 行都没被认出来。
  unknown: 0,
}

export type LogTerm =
  | { exclude: boolean; field: 'level'; rank: number; unknownOnly: boolean }
  | { exclude: boolean; field: 'container'; value: string }
  /** 副本名（聚合页的行带 `pod` 字段；单 Pod 页回落文本匹配）。 */
  | { exclude: boolean; field: 'pod'; value: string }
  | { exclude: boolean; field: 'trace'; value: string }
  /** JSON 字段的**值**条件。`key` 保留原样（不归一大小写）—— 只有语义层知道这个 key 是不是真字段。 */
  | { exclude: boolean; field: 'json'; key: string; value: string }
  | { exclude: boolean; field: 'text'; value: string }

export interface ParsedQuery {
  terms: LogTerm[]
  /** 非空 = 整串不构成语法，按老的子串语义处理（**原始大小写**）。 */
  legacy: string | null
}

/** 匹配选项：正则只作用于裸词/短语（text 条件），字段条件语义不变。 */
export interface MatchOptions {
  caseSensitive: boolean
  regex: boolean
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/**
 * 编译一个文本条件的匹配器。**非法正则回落字面量** —— 读者打到一半的
 * 半个括号不该让整个面板筛不出行。
 */
export function compileText(value: string, opts: MatchOptions): RegExp {
  const flags = opts.caseSensitive ? '' : 'i'
  if (opts.regex) {
    try {
      return new RegExp(value, flags)
    } catch {
      /* 回落字面量 */
    }
  }
  return new RegExp(escapeRegExp(value), flags)
}

/** 当前查询里有没有编不出来的正则（给界面一个轻提示的依据）。 */
export function hasInvalidRegex(query: string, opts: MatchOptions): boolean {
  if (!opts.regex) return false
  const { terms, legacy } = parseLogQuery(query)
  const values = legacy !== null
    ? [legacy]
    : terms.flatMap((t) => (!t.exclude && t.field === 'text' ? [t.value] : []))
  return values.some((v) => {
    try {
      new RegExp(v)
      return false
    } catch {
      return true
    }
  })
}

const TRACE_PAYLOAD_RE = /^[0-9a-f-]{8,}$/

/**
 * 字段条件 payload 外层成对双引号的剥离：`container:"app"` / `pod:"web 1"` /
 * `trace:"<uuid>"`。剥完为空不算字段条件（`container:""` 回落子串）—— 返回 null。
 */
function stripPayloadQuotes(payload: string): string | null {
  if (payload.length >= 2 && payload.startsWith('"') && payload.endsWith('"')) {
    const inner = payload.slice(1, -1)
    return inner ? inner : null
  }
  return payload
}

/**
 * JSON 字段名的合法形态。
 *
 * 只收字母、数字、下划线、连字符、点 —— 而不收引号和空格。引号包着的
 * `"key":` 是**存在**语义（老的字段芯片用的就是它），它不归这里管。
 */
const JSON_KEY_RE = /^[A-Za-z_][A-Za-z0-9_.-]*$/

/**
 * 按空白切 token，但引号内的空格不切。
 * 返回 null = 悬空引号（读者还在输入），调用方整串按老语义。
 */
function tokenize(input: string): string[] | null {
  const out: string[] = []
  let cur = ''
  let inQuotes = false
  for (const ch of input) {
    if (ch === '"') {
      inQuotes = !inQuotes
      cur += ch
      continue
    }
    if (/\s/.test(ch) && !inQuotes) {
      if (cur) out.push(cur)
      cur = ''
      continue
    }
    cur += ch
  }
  if (inQuotes) return null
  if (cur) out.push(cur)
  return out
}

function mapLevel(payload: string): { rank: number; unknownOnly: boolean } | null {
  const p = payload.toLowerCase()
  if (p === 'unknown') return { rank: 0, unknownOnly: true }
  const rank = SEVERITY_RANK[p]
  if (rank === undefined) return null
  // 语义与严重度芯片一致：级别下限（err = 及以上）。trace/debug 也记 1 ——
  // 它们是「有级别」的行，未识别行没有级别，谈不上「debug 及以上」。
  return { rank: Math.max(rank, 1), unknownOnly: false }
}

export function parseLogQuery(input: string): ParsedQuery {
  const trimmed = input.trim()
  if (!trimmed) return { terms: [], legacy: null }
  const rawTokens = tokenize(trimmed)
  if (rawTokens === null) {
    // 悬空引号：读者还在输入，这不是语法。整串按老语义，别报错打断他。
    return { terms: [], legacy: trimmed }
  }
  const terms: LogTerm[] = []
  for (const raw of rawTokens) {
    let exclude = false
    let tok = raw
    if (tok.startsWith('-') && tok.length > 1) {
      exclude = true
      tok = tok.slice(1)
    }
    // 引号只有在**完整包裹** token 时才是短语语法。`"level":` 里那对
    // 引号是字面量的一部分（JSON 写作 `"level":`，搜 `level:` 反而匹不上），
    // 所以不包裹就一字不改地当子串。
    const wrapped = tok.length >= 2 && tok.startsWith('"') && tok.endsWith('"')
    const value = wrapped ? tok.slice(1, -1) : tok
    if (!value) continue
    // 完整包裹的引号是字面短语 —— 不再继续拆成字段条件
    // （`"level:error"` 搜的是这串文本，不是级别过滤）。
    if (wrapped) {
      terms.push({ exclude, field: 'text', value })
      continue
    }
    const lower = value.toLowerCase()
    // 范围声明方言：`level>=warn`（查询语法里的 `level:warn` 同义）。
    // 未识别载荷回落成普通子串（与 `level:bogus` 的旧行为一致）。
    const gePrefix = lower.startsWith('level>=')
      ? 'level>='
      : lower.startsWith('severity>=') ? 'severity>=' : ''
    if (gePrefix) {
      const payload = lower.slice(gePrefix.length)
      if (payload) {
        const level = mapLevel(payload)
        if (level) {
          terms.push({ exclude, field: 'level', rank: level.rank, unknownOnly: level.unknownOnly })
          continue
        }
      }
    }
    const colon = lower.indexOf(':')
    const key = colon > 0 ? lower.slice(0, colon) : ''
    const payload = colon > 0 ? lower.slice(colon + 1) : ''
    if ((key === 'level' || key === 'severity') && payload) {
      const level = mapLevel(payload)
      if (level) {
        terms.push({ exclude, field: 'level', rank: level.rank, unknownOnly: level.unknownOnly })
        continue
      }
    } else if (key === 'container' && payload) {
      const v = stripPayloadQuotes(payload)
      if (v) {
        terms.push({ exclude, field: 'container', value: v })
        continue
      }
    } else if (key === 'pod' && payload) {
      const v = stripPayloadQuotes(payload)
      if (v) {
        terms.push({ exclude, field: 'pod', value: v })
        continue
      }
    } else if (key === 'trace' && payload) {
      // 剥引号后才过校验：`trace:"<uuid>"` 也是 trace 条件。
      const v = stripPayloadQuotes(payload)
      if (v && TRACE_PAYLOAD_RE.test(v)) {
        terms.push({ exclude, field: 'trace', value: v })
        continue
      }
    }
    // text 条件保留**原始大小写**：区分大小写开关要拿它比。
    //
    // `key=value` 是 JSON 字段的**值**条件 —— 结构化日志里真正能收窄行数的
    // 那个条件（`result=success` / `status=200`）。
    //
    // 语法层不知道 `a` 是不是 JSON 字段（`a=b` 也可能是 base64 的一段），
    // 所以这里**只把形态像的**（key 是标识符）认成候选，语义层再拿实际字段名
    // 确认；认不出就回落成子串 —— 旧语义一个字都不变。
    const eq = value.indexOf('=')
    if (eq > 0) {
      // 范围声明方言：`container=app` / `pod=web-1` / `trace=<uuid>` /
      // `level=unknown` 与对应的 `:` 条件同义。普通 `key=value` 仍走 JSON 字段条件。
      const scopeKey = value.slice(0, eq).toLowerCase()
      const scopePayload = value.slice(eq + 1)
      if (scopeKey === 'container' && scopePayload) {
        const v = stripPayloadQuotes(scopePayload.toLowerCase())
        if (v) {
          terms.push({ exclude, field: 'container', value: v })
          continue
        }
      } else if (scopeKey === 'pod' && scopePayload) {
        const v = stripPayloadQuotes(scopePayload.toLowerCase())
        if (v) {
          terms.push({ exclude, field: 'pod', value: v })
          continue
        }
      } else if (scopeKey === 'trace' && scopePayload) {
        const v = stripPayloadQuotes(scopePayload.toLowerCase())
        if (v && TRACE_PAYLOAD_RE.test(v)) {
          terms.push({ exclude, field: 'trace', value: v })
          continue
        }
      } else if ((scopeKey === 'level' || scopeKey === 'severity')
        && scopePayload.toLowerCase() === 'unknown') {
        terms.push({ exclude, field: 'level', rank: 0, unknownOnly: true })
        continue
      }
      const k = value.slice(0, eq)
      const v = value.slice(eq + 1)
      if (JSON_KEY_RE.test(k) && v) {
        terms.push({ exclude, field: 'json', key: k, value: v })
        continue
      }
    }
    terms.push({ exclude, field: 'text', value })
  }
  return { terms, legacy: null }
}
