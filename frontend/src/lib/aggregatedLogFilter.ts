/**
 * 聚合日志页的筛选状态与芯片计数。
 *
 * 文字查询（`level:` / `container:` / `trace:` / `key=value` / `-排除` / `"短语"`）
 * 走的是同一个引擎（`useLogFilters`）—— 这一页不另写一套解析。这里只管引擎
 * 不认的两件事：
 *
 * 1. **状态**：读者留下的筛选怎么写进 sessionStorage、怎么读回来（读回来的
 *    每一格都要校验，存储里可能是上一版写的）；
 * 2. **计数**：每枚芯片写着几行 —— 而那个数必须是「点了之后会看到几行」，
 *    不是这个桶自己的行数。写着 2、点下去得到 5 的芯片是在对读者说谎。
 *
 * Pod 与容器这两个维度**不**进查询语法，是独立的选择。写进语法（`pod:web-1`）
 * 就是同一个维度放在两个地方 —— 输入框和芯片行 —— 而它们会互相打架：选中
 * Pod 之后，芯片行该显示什么？
 */
import type { LogLineOut } from '@/api/types'
import { SEVERITY_FILTER_CHIPS } from '@/composables/useLogSeverityCounts'
import { readJson, removeItem, writeJson } from '@/lib/safeStorage'

/** 聚合页拿到的行：普通日志行加上归属的 Pod（`AggregatedLineOut` 的结构）。 */
export type AttributedLine = LogLineOut & { pod: string }

/** 两个「独立于查询语法」的维度。 */
export type AttributionKey = 'pod' | 'container'

export interface AggregatedFilterState {
  /**
   * 已生效的搜索词。
   *
   * 记的是**生效**的那个（防抖之后），不是输入框里的实时内容 —— 界面上的行数
   * 按它算，描述若用输入框的值会自相矛盾。
   */
  search: string
  minSeverity: number
  unknownOnly: boolean
  caseSensitive: boolean
  regexMode: boolean
  pod: string | null
  container: string | null
}

export const DEFAULT_AGGREGATED_FILTER: AggregatedFilterState = {
  search: '',
  minSeverity: 0,
  unknownOnly: false,
  caseSensitive: false,
  regexMode: false,
  pod: null,
  container: null,
}

/**
 * 全是默认值 —— 存它只是让下一次多读一次，键直接删掉。
 */
export function isDefaultFilterState(s: AggregatedFilterState): boolean {
  return s.search === ''
    && s.minSeverity === 0
    && !s.unknownOnly
    && !s.caseSensitive
    && !s.regexMode
    && s.pod === null
    && s.container === null
}

/**
 * 芯片能表达的档位全集：0（全部）加 `SEVERITY_FILTER_CHIPS` 的三个 rank。
 * 超过这个集合的值没有芯片能显示——存了 99 会把整条轴藏光，而没有任何一枚
 * 芯片是选中态，读者看不到是什么在过滤。
 */
const ALLOWED_SEVERITY_RANKS: ReadonlySet<number> = new Set([
  0,
  ...SEVERITY_FILTER_CHIPS.map((c) => c.rank),
])

/**
 * 把存储里读回来的东西收成一份合法的筛选状态。
 *
 * 存储里的值不一定是这一版写的（旧版本、手工改过、被清理了一半）：每一格
 * 单独校验，认不出来的回落默认值。一个坏掉的 `minSeverity: "lots"` 不该让
 * 筛选变成 `NaN` 然后把整页的日志藏光。
 *
 * 两格之间还有一条交叉不变量：`unknownOnly` 与 `minSeverity` 互斥
 * （`useLogFilters` 里 `unknownOnly` 会吞掉阈值；而界面上的芯片按两者各画各的
 * 按下态 —— 两边都为真就会同时亮两枚，同 `useAggregatedLogFilter` 的
 * `setSeverity` / `toggleUnknownOnly` 维持的不变量）。
 */
export function sanitizeFilterState(raw: unknown): AggregatedFilterState {
  const d = DEFAULT_AGGREGATED_FILTER
  if (typeof raw !== 'object' || raw === null) return { ...d }
  const r = raw as Record<string, unknown>
  const unknownOnly = typeof r.unknownOnly === 'boolean' ? r.unknownOnly : d.unknownOnly
  const minSeverity = typeof r.minSeverity === 'number'
    && Number.isInteger(r.minSeverity)
    && ALLOWED_SEVERITY_RANKS.has(r.minSeverity)
    ? r.minSeverity
    : d.minSeverity
  return {
    search: typeof r.search === 'string' ? r.search : d.search,
    minSeverity: unknownOnly ? 0 : minSeverity,
    unknownOnly,
    caseSensitive: typeof r.caseSensitive === 'boolean' ? r.caseSensitive : d.caseSensitive,
    regexMode: typeof r.regexMode === 'boolean' ? r.regexMode : d.regexMode,
    pod: typeof r.pod === 'string' ? r.pod : d.pod,
    container: typeof r.container === 'string' ? r.container : d.container,
  }
}

/** 读一份筛选。没存过 / 读不懂 = 默认值（不报错：存储只是便利层）。 */
export function readFilterState(key: string): AggregatedFilterState {
  return sanitizeFilterState(readJson<unknown>('session', key, null))
}

/** 写一份筛选。全是默认值就删键 —— 「没有筛选」不是一个要记的状态。 */
export function writeFilterState(key: string, state: AggregatedFilterState): void {
  if (isDefaultFilterState(state)) {
    removeItem('session', key)
    return
  }
  writeJson('session', key, state)
}

/**
 * 轴上有哪些取值，排好序。
 *
 * 排序是为了芯片的位置稳定：跟着「最新一行属于谁」重排的话，读者点第二枚
 * 芯片，下一次刷新时它可能已经换到第三枚上了。
 */
export function distinctValues(lines: readonly AttributedLine[], key: AttributionKey): string[] {
  const seen = new Set<string>()
  for (const l of lines) seen.add(l[key])
  return [...seen].sort((a, b) => a.localeCompare(b))
}

export interface ChipCounts {
  /** 点这个维度上的「全部」会看到的行数（另一维的筛选已经生效）。 */
  all: number
  /** 每个取值各有多少行 —— 「点了这枚芯片会看到几行」。 */
  byValue: Record<string, number>
}

/**
 * 某个维度上每枚芯片写着几行。
 *
 * `lines` 必须是**另一维的筛选已经生效**之后的行（镜像日志面板的纪律：
 * 级别芯片在当前容器里数，容器芯片在当前级别里数）。这样每枚芯片上的数字
 * 就等于点下去会看到的行数 —— 而不是一个点完就对不上的数。
 */
export function chipCounts(lines: readonly AttributedLine[], key: AttributionKey): ChipCounts {
  const byValue: Record<string, number> = {}
  for (const l of lines) {
    const v = l[key]
    byValue[v] = (byValue[v] ?? 0) + 1
  }
  return { all: lines.length, byValue }
}

/**
 * 把 Pod / 容器这两个维度套到行上。
 *
 * 返回的是**原来那些对象**（不是拷贝）：调用方要 `pod` 才能把行画到表里。
 */
export function filterByAttribution<T extends AttributedLine>(
  lines: readonly T[],
  pod: string | null,
  container: string | null,
): readonly T[] {
  // 没有归属筛选时返回原数组（只读引用），不做整表 slice 拷贝。
  if (pod === null && container === null) return lines
  return lines.filter((l) => (pod === null || l.pod === pod) && (container === null || l.container === container))
}
