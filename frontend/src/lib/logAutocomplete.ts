/**
 * 日志查询框的**补全候选** —— 从这次真实的数据里学，不是写死的词表。
 *
 * ## 为什么值得做
 *
 * 查询语法（`level:` / `container:` / `pod:` / `trace:` / `key=value` / `-排除`）
 * 在 placeholder 里写了四个例子，但读者要手打字段名与值。字段名来自这批日志的
 * JSON，值来自当前缓冲 —— 它们本来就在内存里（`jsonFieldStats` /
 * `collectJsonFieldValues`），只是从来不出现在输入框的提示里。
 *
 * ## 三条口径
 *
 * 1. **候选只来自这次真的有的东西**。没有 JSON 字段就不出字段候选；没有匹配
 *    的值就不出值候选 —— 补全不猜。
 * 2. **只补当前那个 token**。光标前的最后一个空白分隔片段是待补全的部分；
 *    补完只改它，前面的条件原样保留（读者写了一半的 `level:err cont` 不该被
 *    整串替换掉）。
 * 3. **不打断输入**。空串不弹、悬空引号不弹、没有候选不弹；Tab / Enter 接受，
 *    Esc 关掉，方向键在候选里走。
 */
import { SEVERITY_RANK } from '@/lib/logQuery'

export type SuggestionKind = 'field' | 'value' | 'level' | 'container' | 'pod' | 'trace'

export interface Suggestion {
  /** 插进输入框的完整 token（含 `key=` 前缀时是整条条件）。 */
  insert: string
  /** 列表里显示的名字。 */
  label: string
  /** 右侧的小字说明（值的行数、字段种类数…）。 */
  hint?: string
  kind: SuggestionKind
}

export interface SuggestionSources {
  /** 这批日志里出现过的 JSON 字段名（与 `jsonFieldStats` 同一份）。 */
  fields?: readonly string[]
  /** 某个字段的值清单（与 `collectJsonFieldValues` 同一份）。 */
  valuesOfField?: (key: string) => ReadonlyArray<{ value: string; count: number }>
  /** 当前 Pod 的容器名。 */
  containers?: readonly string[]
  /** 聚合页的副本名。 */
  pods?: readonly string[]
  /** 当前这批日志里的 trace id（去重后）。 */
  traces?: readonly string[]
}

/** 查询语法里有名字的那几个字段。 */
const KNOWN_FIELDS: ReadonlyArray<{ name: string; hint: string }> = [
  { name: 'level', hint: '级别（error / warn / info / debug / unknown）' },
  { name: 'container', hint: '容器名' },
  { name: 'pod', hint: '副本名' },
  { name: 'trace', hint: 'trace id' },
]

const LEVEL_WORDS = Object.keys(SEVERITY_RANK)

/** 一个值能不能安全地写进 `key=value`（不能带空白/引号）。 */
const SAFE_TOKEN = /^[^\s"]+$/

/**
 * 光标前的那个待补全片段。
 *
 * 返回 null = 不该弹补全（空、只有空白、或光标在引号里）。
 */
export function currentToken(query: string, caret: number): { text: string; start: number } | null {
  const before = query.slice(0, caret)
  // 引号里的内容不补全：`` "connection ref `` 是短语，候选会打断它。
  if ((before.match(/"/g)?.length ?? 0) % 2 === 1) return null
  const m = before.match(/(\S*)$/)
  const text = m ? m[1]! : ''
  if (!text) return null
  return { text, start: caret - text.length }
}

/**
 * 给当前片段算候选。
 *
 * 形状决定候选：
 *   - `key:` → 已知字段名（与前缀匹配的）+ 其它已知字段；
 *   - `level:x` → 级别词；
 *   - `container:x` / `pod:x` → 这一页的实际容器 / 副本；
 *   - `field=x` → 这个字段的实际取值；
 *   - `key`（无冒号等号）→ 已知字段名 + 这批日志的 JSON 字段名；
 *   - 其它 → 无（裸词不猜）。
 */
export function suggestionsFor(
  query: string,
  caret: number,
  sources: SuggestionSources,
): Suggestion[] {
  const tok = currentToken(query, caret)
  if (!tok) return []
  return suggestionsForToken(tok.text, sources)
}

/** 与 `suggestionsFor` 同一套判定，只是不带光标（单测与组件都用这个）。 */
export function suggestionsForToken(rawToken: string, sources: SuggestionSources): Suggestion[] {
  const exclude = rawToken.startsWith('-')
  const token = exclude ? rawToken.slice(1) : rawToken
  if (!token) return []
  const prefix = exclude ? '-' : ''

  // `key:value` / `key=value`：在冒号/等号之后补值。
  const sep = token.search(/[:=]/)
  if (sep > 0) {
    const key = token.slice(0, sep).toLowerCase()
    const value = token.slice(sep + 1)
    const lowerValue = value.toLowerCase()
    const out: Suggestion[] = []
    if (key === 'level' || key === 'severity') {
      for (const w of LEVEL_WORDS) {
        if (w.startsWith(lowerValue)) {
          out.push({ insert: `${prefix}level:${w}`, label: w, kind: 'level' })
        }
      }
      return out
    }
    if (key === 'container') {
      for (const c of sources.containers ?? []) {
        if (c.toLowerCase().startsWith(lowerValue)) {
          out.push({ insert: `${prefix}container:${c}`, label: c, kind: 'container' })
        }
      }
      return out
    }
    if (key === 'pod') {
      for (const p of sources.pods ?? []) {
        if (p.toLowerCase().startsWith(lowerValue)) {
          out.push({ insert: `${prefix}pod:${p}`, label: p, kind: 'pod' })
        }
      }
      return out
    }
    if (key === 'trace') {
      for (const tr of sources.traces ?? []) {
        if (tr.toLowerCase().startsWith(lowerValue)) {
          out.push({ insert: `${prefix}trace:${tr}`, label: tr, kind: 'trace' })
        }
      }
      return out
    }
    // `field=value`：只在真是这批日志字段时给值候选。
    const vals = sources.valuesOfField?.(key) ?? []
    for (const v of vals) {
      if (!v.value.toLowerCase().startsWith(lowerValue)) continue
      if (!SAFE_TOKEN.test(v.value)) continue
      out.push({
        insert: `${prefix}${key}=${v.value}`,
        label: v.value,
        hint: String(v.count),
        kind: 'value',
      })
      if (out.length >= 20) break
    }
    return out
  }

  // 没有分隔符：补字段名（已知语法 + 这批日志的 JSON 字段）。
  const lower = token.toLowerCase()
  const out: Suggestion[] = []
  for (const f of KNOWN_FIELDS) {
    if (f.name.startsWith(lower)) {
      out.push({ insert: `${prefix}${f.name}:`, label: f.name, hint: f.hint, kind: 'field' })
    }
  }
  for (const f of sources.fields ?? []) {
    if (!f.toLowerCase().startsWith(lower)) continue
    if (KNOWN_FIELDS.some((k) => k.name === f.toLowerCase())) continue
    out.push({ insert: `${prefix}${f}=`, label: f, hint: 'JSON 字段', kind: 'field' })
  }
  return out.slice(0, 20)
}

/**
 * 用候选替换光标前的那一个片段，返回新串与新光标位置。
 *
 * 只改那一个 token —— 前面的条件原样保留。
 */
export function applySuggestion(
  query: string,
  caret: number,
  suggestion: Suggestion,
): { query: string; caret: number } {
  const tok = currentToken(query, caret)
  if (!tok) return { query, caret }
  const next = query.slice(0, tok.start) + suggestion.insert + query.slice(caret)
  return { query: next, caret: tok.start + suggestion.insert.length }
}
