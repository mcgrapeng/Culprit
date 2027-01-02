/**
 * 历史检索的筛选状态。
 *
 * ## 为什么单独一个文件
 *
 * 实时面板（`LogViewer.vue`）与历史面板（`HistorySearch.vue`）是**两个**
 * 面板，但读者在它们之间来回切换，而「同一个条件下，两个面板命中不同」
 * 是最伤信任的一种不一致 —— 读者只会以为日志有问题。
 *
 * 所以：**芯片的词表、开关的语义、字段条件的形态，全部取同一份**。
 * 这个文件就是那份「同一份」。
 *
 * ## 筛选在**后端**做
 *
 * 历史检索的轴是**整个命名空间**（可能几十万行），而屏幕上的只有一页。
 * 所以筛选必须由后端做 —— 前端只能筛当前页，那会让读者以为「整个范围
 * 就这些」。
 *
 * 于是这里的每一个状态都是**发给后端的一个条件**，不是前端的一个
 * 谓词。芯片只是这些条件的另一种写法。
 */
import { computed, ref, type Ref } from 'vue'

import {
  collectJsonFieldValues,
  fieldValueToString,
  parseJsonLine,
  SUMMARY_SKIP_KEYS,
} from '@/lib/logJson'
import { parseLogQuery } from '@/lib/logQuery'
import {
  cumulativeSeverityCounts,
  showUnknownSeverityChip,
  useLogSeverityCounts,
  visibleSeverityChips,
} from '@/composables/useLogSeverityCounts'
import type { LogLineOut } from '@/api/types'

/**
 * 一枚字段值芯片。
 *
 * `count` 是这个值在这**一页**里出现了多少次 —— 它是这页的事实，不是
 * 整个范围的事实（后端不给总数）。
 */
export interface HistoryFieldValue {
  value: string
  count: number
}

/** 字段统计 —— 芯片上的数字是「值的种类数」，不是「覆盖多少行」。 */
export interface HistoryFieldStat {
  key: string
  rows: number
  distinct: number
}

/** 超过这个种类数就没有值清单可列了（500 行噪声，读者也用不上）。 */
const MAX_FIELD_VALUES = 24

/**
 * 级别芯片的档位 → 后端 `level` 参数的词。
 *
 * 与实时面板的 `SEVERITY_FILTER_CHIPS` **同一个顺序、同一个下限语义**
 * （「≥ 档位」），只是送出去的名字不同 —— 后端认 `err` / `warn` / `info`。
 *
 * 顺序曾是 `error → warn → info`：另两页从轻到重（读者从上往下扫，
 * 越往下越严重），历史页反过来。一页之内读者已经建立的心智模型被推翻，
 * 而两页摆在一起时更明显。
 *
 * `unknown` 不在这份表里：它**不是档位** —— 未识别的行没有级别可比。
 * 它是单独一个筛选（与另两页的「未识别」芯片同一件事），所以它不进
 * `rank` 那套下限语义，走的是后端 `level=unknown`。
 */
export const HISTORY_LEVEL_CHIPS: Array<{
  bucket: 'info' | 'warn' | 'error'
  rank: number
  /** 送给后端 `level` 参数的词。空 = 不限级别。 */
  level: string
}> = [
  { bucket: 'info', rank: 1, level: 'info' },
  { bucket: 'warn', rank: 2, level: 'warn' },
  { bucket: 'error', rank: 3, level: 'err' },
]

/** 送给后端的「只看未识别的行」。后端把它当一等档位（`level=unknown`）。 */
export const HISTORY_UNKNOWN_LEVEL = 'unknown'

export interface UseHistoryLogFilterOptions {
  /** 当前页的行 —— 芯片的计数与字段清单从这里来。 */
  rows: Ref<readonly LogLineOut[]>
}

export function useHistoryLogFilter(opts: UseHistoryLogFilterOptions) {
  // ── 级别下限 ────────────────────────────────────────────────────────
  //
  // `0` = 不限级别（不是「info 档」—— 那是 rank 1）。
  const minSeverity = ref(0)

  // ── 只看未识别的行 ─────────────────────────────────────────────────
  //
  // **不是第四个档位**：未识别的行没有级别可比，所以它不进 `rank` 那套
  // 下限语义。它是单独一个筛选（与另两页的「未识别」芯片同一件事），
  // 送出去的是后端的 `level=unknown`。
  const unknownOnly = ref(false)

  // ── 文本开关 ────────────────────────────────────────────────────────
  //
  // 与实时面板同名同义：`.*` 把裸词当正则，`Aa` 区分大小写。
  //
  // **正则的方言是 RE2**（后端引擎），不是 JS 的 RegExp：反向引用与
  // 环视在 RE2 下编不过。后端会把那样的正则当**字面量**（与实时面板
  // 的回落一致），而这里提前告诉读者「你写的这个表达式这里不支持」，
  // 而不是让他对着一个零行结果猜。
  const regexMode = ref(false)
  const caseSensitive = ref(false)

  // ── JSON 字段条件 ──────────────────────────────────────────────────
  //
  // 芯片点出来的条件写进查询框（`key=value`）—— 与实时面板同一个形态，
  // 后端也认同一门语法。
  const openField = ref<string | null>(null)

  const counts = useLogSeverityCounts(opts.rows)
  const cumulative = computed(() => cumulativeSeverityCounts(counts.value))

  /** 「全部」是几行 —— 三处算的是同一个数，写三遍就会写歪。 */
  const allCount = computed(() => counts.value.info + counts.value.warn
    + counts.value.error + counts.value.debug + counts.value.unknown)

  /**
   * 级别芯片。
   *
   * 与另两页**同一份规则**（`visibleSeverityChips`）：计数为 0 的不渲染
   * （DESIGN.md：它没有行可筛，摆在那里只会让人以为「可筛但没筛」）；
   * 与「全部」同数的不渲染（两枚芯片写着同一个数字却像两个状态，点了
   * 列表一动不动）。选中态照旧保留（选中态不能从面板上消失）。
   */
  const severityChips = computed(() =>
    visibleSeverityChips(
      HISTORY_LEVEL_CHIPS,
      cumulative.value,
      allCount.value,
      minSeverity.value,
    ),
  )

  /** 「未识别」那一枚该不该出现 —— 与另两页同一份规则。 */
  const showUnknownChip = computed(() =>
    showUnknownSeverityChip(counts.value.unknown, allCount.value, unknownOnly.value),
  )

  /** 级别芯片上的计数。 */
  const levelCounts = computed(() => ({
    all: allCount.value,
    ...cumulative.value,
  }))

  // ── JSON 字段芯片 ──────────────────────────────────────────────────

  /**
   * 字段统计。
   *
   * **字段清单取并集，不是第一条 JSON 行的 key** —— 那一批恰好缺一个
   * 字段时整枚芯片就不存在，而屏幕上有 500 行带着那个字段的行。
   *
   * 芯片上的数字是**值的种类数**：读者点开一枚芯片是为了**选一个值**，
   * 他要知道的正是「这个字段有几种值」。结构化日志里每个字段都覆盖全部
   * 行，所以「覆盖行数」永远不动，说了等于没说。
   */
  const fieldStats = computed<HistoryFieldStat[]>(() => {
    const rows = new Map<string, number>()
    const values = new Map<string, Set<string>>()
    for (const l of opts.rows.value) {
      const parsed = parseJsonLine(l.content)
      if (!parsed || Array.isArray(parsed)) continue
      for (const [k, v] of Object.entries(parsed)) {
        rows.set(k, (rows.get(k) ?? 0) + 1)
        let set = values.get(k)
        if (!set) { set = new Set(); values.set(k, set) }
        if (v === null || typeof v === 'object') continue
        set.add(fieldValueToString(v))
      }
    }
    return [...rows.entries()]
      .map(([key, n]) => ({ key, rows: n, distinct: values.get(key)?.size ?? 0 }))
      // 惯例字段不进芯片：timestamp / level 已经在别的列里说过了。
      .filter((f) => !SUMMARY_SKIP_KEYS.has(f.key.toLowerCase()))
      // 能筛的（种类数少）在前 —— 那些是读者真的会用的。
      .sort((a, b) => {
        const aFacet = a.distinct > 0 && a.distinct <= MAX_FIELD_VALUES ? 0 : 1
        const bFacet = b.distinct > 0 && b.distinct <= MAX_FIELD_VALUES ? 0 : 1
        return aFacet - bFacet || a.distinct - b.distinct || a.key.localeCompare(b.key)
      })
  })

  const fieldChips = computed<string[]>(() => fieldStats.value.map((f) => f.key))

  /** 点开一枚字段芯片后列出的取值。 */
  const openFieldValues = computed<HistoryFieldValue[]>(() => {
    const key = openField.value
    if (!key) return []
    const stat = fieldStats.value.find((f) => f.key === key)
    if (!stat || stat.distinct > MAX_FIELD_VALUES) return []
    return collectJsonFieldValues(opts.rows.value.map((l) => l.content), key)
  })

  /** 这个字段是不是「高基数」—— 值清单没有意义的那种。 */
  function isHighCardinality(key: string): boolean {
    const stat = fieldStats.value.find((f) => f.key === key)
    return !!stat && stat.distinct > MAX_FIELD_VALUES
  }

  /**
   * 某个字段值当前是否已经在条件里。
   *
   * 判的是**查询框里那串文本**，不是某个内部状态 —— 条件可能来自查询框
   * （读者手打的），也可能来自芯片（点出来的）。两边都要认。
   */
  function isFieldValueActive(query: string, key: string, value: string): boolean {
    const token = `${key}=${value}`
    return query.trim().split(/\s+/).some((tok) => tok.toLowerCase() === token.toLowerCase())
  }

  return {
    minSeverity,
    unknownOnly,
    regexMode,
    caseSensitive,
    openField,
    counts,
    severityChips,
    showUnknownChip,
    levelCounts,
    fieldStats,
    fieldChips,
    openFieldValues,
    isHighCardinality,
    isFieldValueActive,
  }
}

/**
 * 查询框里有没有**编不过**的正则。
 *
 * 前端的正则引擎是 JS 的 RegExp，而历史面的后端是 RE2 —— 两者不一样。
 * 所以这里按**后端的方言**判（RE2 不支持反向引用与环视），与实时面板
 * 的判法不同：实时面板的判法只保证「浏览器能编过」。
 */
export function hasInvalidHistoryRegex(
  query: string,
  opts: { regex: boolean },
): boolean {
  if (!opts.regex) return false
  const { terms, legacy } = parseLogQuery(query)
  const values = legacy !== null
    ? [legacy]
    : terms.flatMap((t) => (!t.exclude && t.field === 'text' ? [t.value] : []))
  return values.some((v) => !re2Compiles(v))
}

/**
 * 这个正则在 RE2 下能不能编过。
 *
 * RE2 不支持**反向引用**（`\\1`）与**环视**（`(?=)` / `(?<=)`）——
 * JS 的 RegExp 支持，Go 的 `regexp` 不支持。这是两边最常见的不一致。
 */
export function re2Compiles(pattern: string): boolean {
  if (/\\[1-9]|\(\?[=!<]/.test(pattern)) return false
  try {
    new RegExp(pattern)
  } catch {
    return false
  }
  return true
}
