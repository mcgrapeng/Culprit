/**
 * JSON 日志行的字段读取 —— 「字段=值」筛选与「字段值清单」的地基。
 *
 * 两件事都问同一个问题：**这个字段在这行里的值是什么**。而那个问题不能
 * 在原始文本里用子串回答：
 *
 *   `result=success` 若按子串匹配，`"result":"successful"` 也会命中 ——
 *   一个「精确」的筛选却匹配了更长的值，说谎。
 *
 * 所以这里真的把行解析成对象再取值。
 *
 * **解析失败的行不是「没有这个字段」，而是「这个字段未知」。** 区别很
 * 要紧：一个条件是 AND，读者写 `result=success` 时心里是「成功的结果」，
 * 而解析失败的行可能正是一条成功的结果 —— 只是这份日志不是 JSON。把它
 * 当「字段不存在」筛掉，等于悄悄丢掉读者想看的行。
 */

/** 一行 JSON 的顶层字段值。值是原始类型（字符串 / 数字 / 布尔 / null）。 */
export type JsonFields = Record<string, unknown>

/**
 * 解析一行 JSON。返回 null = 这一行不是 JSON。
 *
 * 只有剥离首尾 ANSI 控制序列后以 `{` 开头的行才试解析 —— 被日志库着色的
 * JSON 行（`\x1b[31m{"level":"ERROR",...}\x1b[0m`）恰恰是最该读的 JSON 行。
 */
const ANSI_SGR_RE = /\x1b\[[0-9;]*m/g

export function parseJsonLine(content: string): JsonFields | null {
  const clean = content.replace(ANSI_SGR_RE, '').trim()
  if (!clean.startsWith('{')) return null
  try {
    const parsed: unknown = JSON.parse(clean)
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) return null
    return parsed as JsonFields
  } catch {
    return null
  }
}

/** 按行对象缓存解析结果（同一行对象只 JSON.parse 一次）。 */
const fieldsCache = new WeakMap<object, JsonFields | null>()

export function parseJsonLineForLine(line: { content: string }): JsonFields | null {
  const hit = fieldsCache.get(line)
  if (hit !== undefined) return hit
  const parsed = parseJsonLine(line.content)
  fieldsCache.set(line, parsed)
  return parsed
}

/**
 * 字段值取成**字符串**，用于比较与展示。
 *
 * 数字 `200` 与字符串 `"200"` 在 JSON 里是两个值，但读者写 `status=200`
 * 时心里是一个东西。所以数字与布尔按字面量转成字符串比较 —— 而
 * `null` 转成空串，因为它表示「这个字段没有值」。
 */
export function fieldValueToString(v: unknown): string {
  if (v === null || v === undefined) return ''
  if (typeof v === 'string') return v
  if (typeof v === 'number' || typeof v === 'boolean' || typeof v === 'bigint') return String(v)
  if (typeof v === 'function' || typeof v === 'symbol') return ''
  // 对象 / 数组：JSON 化回去，让读者看到真实的值而不是 `[object Object]`。
  try {
    const s = JSON.stringify(v)
    return s === undefined ? '' : s
  } catch {
    return String(v)
  }
}

/**
 * 取字段的值。字段名不区分大小写 —— JSON 里的键大小写常常只是
 * 风格差异（`event` / `Event`），而读者记不住。
 *
 * 用 `Object.hasOwn` 而不是 `in`：`constructor` / `toString` 这类原型属性
 * 不是日志字段，撞上时不能让过滤抛 TypeError。
 *
 * 嵌套字段用点号：`a.b`。找不到返回 undefined（= 字段不存在）。
 */
export function readJsonField(fields: JsonFields, key: string): unknown {
  const k = key.toLowerCase()
  // 第一层：直接命中，或大小写变体命中（只看自有属性）。
  if (Object.hasOwn(fields, k)) return fields[k]
  for (const name of Object.keys(fields)) {
    if (name.toLowerCase() === k) return fields[name]
  }
  // 嵌套：点号路径。
  if (k.includes('.')) {
    const parts = k.split('.')
    let cur: unknown = fields
    for (const p of parts) {
      if (cur === null || typeof cur !== 'object') return undefined
      const obj = cur as Record<string, unknown>
      let hit: unknown
      let found = false
      for (const name of Object.keys(obj)) {
        if (name.toLowerCase() === p) { hit = obj[name]; found = true; break }
      }
      if (!found) return undefined
      cur = hit
    }
    return cur
  }
  return undefined
}

/**
 * 这批日志里真实存在的 JSON 顶层字段名（小写）。
 *
 * 它的用途只有一个：**判断 `key=value` 里的 key 是不是一个字段**。
 *
 * 语法层看到 `a=b` 时无法判断那是 JSON 字段还是 base64 的一段；而语义层
 * 知道这批日志有哪些字段 —— `a` 不在里面，那 `a=b` 就不是字段条件，
 * 回落成子串匹配（旧语义，一个字都不变）。
 */
export function collectJsonFieldNames(contents: readonly string[]): Set<string> {
  const names = new Set<string>()
  for (const c of contents) {
    const fields = parseJsonLine(c)
    if (!fields) continue
    for (const k of Object.keys(fields)) names.add(k.toLowerCase())
  }
  return names
}

/** 一行对一个 JSON 字段条件的三种结果。 */
export type JsonFieldMatch = 'match' | 'miss' | 'unknown'

/**
 * 一行是否满足 `key=value` 的判定核心。
 *
 * `unknown` 表示这一行读不出这个字段的结论 —— 它**不是 JSON**，或者它是
 * JSON 但没有这个字段（后端 `log_match.py` 的 `_json_state` 同一口径：
 * 「字段读不出来」= unknown）。正条件保留 unknown（不藏证据），排除条件也
 * 保留 unknown（不因为「读不懂」就把这一行藏掉）。
 *
 * 这里曾经把「JSON 行缺这个字段」判成 `miss`（直接排除）—— 与后端
 * `_json_state` 分叉：同一个 `result=success` 在实时面板与聚合/取证里给出
 * 不同的行集（聚合页的 `total` 还算着那些行，列表里却看不到）。
 * 后端是唯一权威（`docs`/DESIGN.md 的 The Same Language Rule），前端跟它。
 */
export function jsonFieldMatchResult(
  fields: JsonFields | null,
  key: string,
  value: string,
): JsonFieldMatch {
  if (!fields) return 'unknown'
  const actual = readJsonField(fields, key)
  if (actual === undefined) return 'unknown'
  const s = fieldValueToString(actual)
  return s.toLowerCase() === value.toLowerCase() ? 'match' : 'miss'
}

export function jsonFieldMatchForLine(
  line: { content: string },
  key: string,
  value: string,
): JsonFieldMatch {
  return jsonFieldMatchResult(parseJsonLineForLine(line), key, value)
}

/**
 * 一行是否满足 `key=value`。
 *
 * **解析失败返回 true（这条条件对它不成立）。** 理由见文件头：读者写
 * `result=success` 是想看成功的行，而一条非 JSON 行可能是成功的 —— 把它
 * 静默筛掉是在藏证据。
 *
 * 比较不区分大小写（`Result=Success` 命中 `"result":"success"`）—— 与
 * 面板里其它条件（`container:`、级别档位）的口径一致。
 */
export function jsonFieldMatches(content: string, key: string, value: string): boolean {
  return jsonFieldMatchResult(parseJsonLine(content), key, value) !== 'miss'
}

/**
 * 统计一个 JSON 字段在**一批行**里的取值分布。
 *
 * 用于「点开一个字段，列出它有哪些值」—— 结构化日志里真正有用的筛选
 * （`event` 有 4 种、`result` 有 2 种、`status` 有 3 种）。
 *
 * 只统计顶层字段，不递归 —— 嵌套结构在面板上没法一眼扫。
 *
 * **只收字符串 / 数字 / 布尔值。** 对象和数组不是「一个值」，列出来读者
 * 也用不上。
 */
export function collectJsonFieldValues(
  contents: readonly string[],
  key: string,
): Array<{ value: string; count: number }> {
  const counts = new Map<string, number>()
  for (const c of contents) {
    const fields = parseJsonLine(c)
    if (!fields) continue
    const v = readJsonField(fields, key)
    if (v === undefined) continue
    if (v !== null && typeof v === 'object') continue
    const s = fieldValueToString(v)
    if (!s) continue
    counts.set(s, (counts.get(s) ?? 0) + 1)
  }
  return [...counts.entries()]
    .map(([value, count]) => ({ value, count }))
    .sort((a, b) => b.count - a.count || a.value.localeCompare(b.value))
}

// === 紧凑摘要 ============================================================
//
// 一行 JSON 有十几个字段，而其中三四个是 UUID —— 每行都不同，读不出任何
// 东西，却把真正有信号的 `event` / `result` / `status` 挤出视线。
//
// 摘要行只渲染**短值**字段（值不超过 24 字符），长的那些留在 JSON 按钮里。
// 折叠的是**显示**，不是数据 —— 点开 JSON 看到的仍是完整的原始载荷。

/** 摘要里一个值的最大长度。 */
export const SUMMARY_VALUE_MAX = 24

/**
 * 摘要里最多印几个字段。
 *
 * 六个是一屏能扫完的数。再多就不是摘要而是原文了 —— 而原文的入口已经
 * 在旁边（JSON 按钮）。超出的字段收进那个按钮。
 */
export const SUMMARY_MAX_FIELDS = 6

/**
 * 这个值是不是「读不出东西的长标识符」。
 *
 * UUID、hex 串、长数字 —— 它们每行都不同，印在摘要里只是噪声。判断依据
 * 是**形态**而不是「这个值出现过几次」：后者要全量扫描，而形态一眼能认。
 */
export function isOpaqueIdentifier(value: string): boolean {
  if (value.length < 16) return false
  // UUID：8-4-4-4-12
  if (/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)) return true
  // 长 hex 串（sha、trace id、对象 id）
  if (/^[0-9a-f]{16,}$/i.test(value)) return true
  // 长数字串（纳秒时间戳、雪花 id）
  if (/^\d{13,}$/.test(value)) return true
  return false
}

/**
 * 摘要里**不印**的字段名。
 *
 * 它们已经在别的列里说过了，再印一遍是噪声：
 *   timestamp  —— 时间列已经说了（而且精确到毫秒）
 *   level     —— 左侧的严重度列已经说了
 *   time / ts / @timestamp —— 同上
 *
 * 这不是「假定某个 schema」—— 这些名字在结构化日志里是**惯例**，而惯例
 * 字段恰好也是每个应用都有的那几个。
 */
export const SUMMARY_SKIP_KEYS = new Set([
  'timestamp', 'time', 'ts', '@timestamp', 'level', 'severity', 'msg', 'message',
])

export interface SummaryField {
  key: string
  value: string
}

export interface JsonSummary {
  /** 值得印在摘要行上的字段（按原顺序）。 */
  fields: SummaryField[]
  /** 被收进 JSON 按钮里的字段数（短值 + 长标识符）。 */
  hidden: number
}

/**
 * 为一行 JSON 算一条摘要。
 *
 * **只收短值字段**，且排除「读不出东西的长标识符」与惯例字段。剩下的字段
 * 全部收进 JSON 按钮 —— 数据一个不少，只是默认不印。
 *
 * `fields` 可传入已解析结果，避免每次摘要再 `JSON.parse` 一遍。
 *
 * 非 JSON 行没有摘要（null）。
 */
export function buildJsonSummary(
  content: string,
  fields?: JsonFields | null,
): JsonSummary | null {
  const parsed = fields === undefined ? parseJsonLine(content) : fields
  if (!parsed) return null
  const out: SummaryField[] = []
  let hidden = 0
  for (const [k, v] of Object.entries(parsed)) {
    if (SUMMARY_SKIP_KEYS.has(k.toLowerCase())) {
      hidden++
      continue
    }
    if (v === null || typeof v === 'object') {
      hidden++
      continue
    }
    const s = fieldValueToString(v)
    if (!s || s.length > SUMMARY_VALUE_MAX || isOpaqueIdentifier(s)) {
      hidden++
      continue
    }
    // 字段数上限：超出的是「还印得下但已经超出摘要」的部分，同样收进 JSON 按钮。
    if (out.length >= SUMMARY_MAX_FIELDS) {
      hidden++
      continue
    }
    out.push({ key: k, value: s })
  }
  return { fields: out, hidden }
}
