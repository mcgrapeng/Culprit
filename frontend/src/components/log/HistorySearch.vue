<script setup lang="ts">
/**
 * 跨 Pod 的历史日志检索。
 *
 * ## 为什么它是「可选」的
 *
 * 后端没配历史日志后端时，这个面板仍然存在、仍然能用 —— 它会说
 * 「历史检索不可用：没有配置历史日志后端」，而**不是**给一个空列表。
 *
 * 那个区别是本组件存在的全部理由：空列表会被读成「这个命名空间从来没
 * 出过事」，而真相是「我们没有那条通路」。值班的人会据此认定「没问题」。
 *
 * ## 能力是能力，结果是结果
 *
 * `available` 与 `total` 分开报。后端挂了 → `available: false` 且带一句
 * 人话原因；查过了确实没有 → `available: true, total: 0`。
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Search, Loader2, History, AlertTriangle, Bot, ChevronLeft, ChevronRight, Download, X } from '@lucide/vue'

import { logsApi } from '@/api/endpoints'
import type { HistoryHitsOut, HistorySearchOut, LogLineOut } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import AppSelect from '@/components/ui/AppSelect.vue'
import FilterChip from '@/components/ui/FilterChip.vue'
import { isFetchNetworkError, readApiError } from '@/lib/apiError'
import { getAnsiSegmentsFor } from '@/utils/ansiToHtml'
import { severityAcuityClass } from '@/lib/severityAcuity'
import { isUnknownSeverity } from '@/composables/useLogSeverityCounts'
import {
  hasInvalidHistoryRegex,
  HISTORY_LEVEL_CHIPS,
  HISTORY_UNKNOWN_LEVEL,
  useHistoryLogFilter,
} from '@/composables/useHistoryLogFilter'
import { downloadTextFile } from '@/lib/download'
import {
  compileStageHighlight,
  splitHighlightParts,
  textMatchesHighlight,
} from '@/lib/aggregatedStage'
import { useLogKeyboardShortcuts } from '@/composables/useLogKeyboardShortcuts'
import { useLogQueryAutocomplete } from '@/composables/useLogQueryAutocomplete'
import LogQuerySuggestions from '@/components/log/LogQuerySuggestions.vue'
import LogHistogram from '@/components/log/LogHistogram.vue'
import LogPatterns from '@/components/log/LogPatterns.vue'
import { clusterPatterns, patternQueryTokens, type LogPattern } from '@/lib/logPatterns'
import type { TimeHistogram } from '@/lib/logHistogram'
import { collectJsonFieldValues, parseJsonLine } from '@/lib/logJson'
import { buildTraceIdMap } from '@/lib/logTrace'
import { cn } from '@/lib/utils'
import { stripAnsi } from '@/domain/services/logFormat'
import { useAiStore } from '@/stores/ai'
import { attributedEvidenceLine } from '@/domain/services/aiCitations'

const props = withDefaults(defineProps<{
  namespace: string
  /** 预填的 Pod 名（从 Pod 详情页进来时）。空 = 整个命名空间。 */
  pod?: string | null
  /** 预填的容器名。空 = 所有容器。 */
  container?: string | null
}>(), {
  pod: null,
  container: null,
})

const { t } = useI18n()
const ai = useAiStore()

const podInput = ref(props.pod ?? '')
const containerInput = ref(props.container ?? '')
const keywordInput = ref('')
const queryInput = ref('')
// 默认给一个有界窗口（最近 24h）：不带下界的检索等于扫全表，而历史后端的
// 时间窗上限是 30 天；读者要更早的范围自己改。
const sinceInput = ref('24h')
const untilInput = ref('')
// 值班时最想看的是「最近那段」—— 默认倒序（最新在前）。
const sortInput = ref<'asc' | 'desc'>('desc')

/** 排序的两个选项（文字走 i18n，值仍然是后端认的 `asc` / `desc`）。 */
const sortOptions = computed(() => [
  { value: 'desc', label: t('history.sortDesc') },
  { value: 'asc', label: t('history.sortAsc') },
])

const PAGE_SIZE = 500
const offset = ref(0)

const loading = ref(false)
const error = ref('')
const result = ref<HistorySearchOut | null>(null)

const rows = computed<LogLineOut[]>(() => result.value?.items ?? [])

/**
 * 筛选状态（级别 / 正则 / 大小写 / 字段芯片）。
 *
 * 这些**全部是后端条件** —— 历史检索的轴是整个命名空间，而屏幕上的只有
 * 一页。前端筛只能筛这一页，那会让读者以为「整个范围就这些」。
 */
const filter = useHistoryLogFilter({ rows })
const {
  minSeverity, unknownOnly, regexMode, caseSensitive, openField,
  counts, severityChips, showUnknownChip, levelCounts,
  fieldChips, fieldStats, openFieldValues,
  isHighCardinality, isFieldValueActive,
} = filter

/**
 * 这一页的 trace id 表 —— 与另两页同一个口径（`lib/logTrace`：跨行共享的
 * 那个 UUID，不是行里第一个）。
 */
const traceMap = computed(() => buildTraceIdMap(rows.value.map((l) => l.content)))

/**
 * 查询框自动补全 —— 与实时面板、聚合页同一个 composable、同一份候选算法
 * （`lib/logAutocomplete.ts`）。
 *
 * 候选来源是**这一页**：字段名、字段值、容器、Pod、trace id。这一页只有
 * 一页的行（后端不给总数），所以候选也只覆盖这一页 —— 但读者打的还是同一门
 * 查询语法，这门语言在哪里学都一样。
 */
const ac = useLogQueryAutocomplete({
  query: queryInput,
  sources: computed(() => {
    const traces = new Set<string>()
    const fields = new Set<string>()
    const containers = new Set<string>()
    const pods = new Set<string>()
    for (const l of rows.value) {
      if (l.container) containers.add(l.container)
      if (l.pod) pods.add(l.pod)
      const parsed = parseJsonLine(l.content)
      if (parsed) for (const k of Object.keys(parsed)) fields.add(k)
      const id = traceMap.value.get(l.content)
      if (id) traces.add(id)
    }
    return {
      fields: [...fields],
      valuesOfField: (key: string) => collectJsonFieldValues(rows.value.map((l) => l.content), key),
      containers: [...containers],
      pods: [...pods],
      traces: [...traces],
    }
  }),
})


function onQueryInput(): void {
  const el = queryInputEl.value?.getElement?.() ?? null
  ac.inputEl.value = el
  const caret = el && typeof el.selectionStart === 'number'
    ? el.selectionStart
    : queryInput.value.length
  ac.refresh(caret)
}

/**
 * 查询框键盘。候选面板开着时方向键 / Tab / Enter / Esc 归它管（与聚合页
 * 同一个契约）；关着就照旧 Enter 检索。
 */
function onQueryKeydown(e: KeyboardEvent): void {
  if (ac.onKeydown(e)) return
  // 不区分大小写：真实浏览器给 `Enter`，测试驱动的合成事件给 `enter`。
  if (e.key.toLowerCase() !== 'enter' || e.isComposing) return
  e.preventDefault()
  void search()
}

/**
 * 命中高亮 —— 与聚合日志页共用同一份实现（`compileStageHighlight` /
 * `splitHighlightParts`）。
 *
 * 这一页此前**完全没有高亮**：一页 500 行里搜一个词，命中的那几行和别的行
 * 长得一样。读者只能一行行看，而这一页的轴是整个命名空间。
 *
 * 词取自查询语法里的文本条件（`level:err` 这类字段条件不高亮正文）—— 与
 * 实时面板、聚合页同一口径。
 */
const highlightRe = computed(() => compileStageHighlight(queryInput.value, {
  caseSensitive: caseSensitive.value,
  regex: regexMode.value,
}))

/** 每行的 ANSI 分段 + 高亮切分（只在渲染时算，行数=一页 ≤500）。 */
function rowSegments(row: LogLineOut) {
  const re = highlightRe.value
  return getAnsiSegmentsFor(row).map((seg) => ({
    cls: seg.cls,
    parts: re ? splitHighlightParts(seg.text, re) : [{ text: seg.text, hit: false }],
  }))
}

/** 命中的行下标（`n` / `N` 跳转的目标）。 */
const hitTargets = computed<number[]>(() => {
  const re = highlightRe.value
  if (!re) return []
  const out: number[] = []
  for (let i = 0; i < rows.value.length; i++) {
    if (textMatchesHighlight(rows.value[i]!.content, re)) out.push(i)
  }
  return out
})
const hitIndex = ref(-1)
watch([highlightRe, rows], () => { hitIndex.value = -1 })

/** 当前命中行（高亮环）。 */
const activeHitRow = computed(() => (
  hitIndex.value >= 0 && hitIndex.value < hitTargets.value.length
    ? hitTargets.value[hitIndex.value]!
    : -1
))

const listEl = ref<HTMLElement | null>(null)
const queryInputEl = ref<{
  focus: () => void
  blur?: () => void
  /** 底层 `<input>` —— 自动补全要读光标位置（见 `Input.vue` 的注释）。 */
  getElement?: () => HTMLInputElement | null
} | null>(null)

function scrollToRow(i: number): void {
  const el = listEl.value?.querySelector<HTMLElement>(`[data-row="${i}"]`)
  el?.scrollIntoView({ block: 'nearest' })
}

function jumpHit(dir: 1 | -1): void {
  const targets = hitTargets.value
  if (!targets.length) return
  hitIndex.value = (hitIndex.value + dir + targets.length) % targets.length
  void nextTick(() => scrollToRow(targets[hitIndex.value]!))
}

function jumpLine(dir: 1 | -1): void {
  if (!rows.value.length) return
  const cur = activeHitRow.value >= 0 ? activeHitRow.value : 0
  const next = Math.min(Math.max(cur + dir, 0), rows.value.length - 1)
  const at = hitTargets.value.indexOf(next)
  if (at >= 0) hitIndex.value = at
  void nextTick(() => scrollToRow(next))
}

/**
 * 键盘：与实时面板、聚合页**同一组键**（`/` 聚焦查询、`n`/`N` 走命中）。
 * 此前这一页只有 Enter 能检索 —— 读者从别的日志页切过来按 `n`，什么都没
 * 发生，而同一个键在另外两页是有用的。
 */
useLogKeyboardShortcuts({
  focusSearch: () => queryInputEl.value?.focus(),
  blurSearch: () => queryInputEl.value?.blur?.(),
  jumpHit,
  jumpLine,
})


/**
 * 级别下限 → 后端 `level` 参数的词。
 *
 * 与实时面板的芯片**同一个下限语义**（「≥ 档位」），只是一个送名字、
 * 一个送数字。
 *
 * 「未识别」不走这里：它不是档位，是单独一个筛选（后端认 `level=unknown`）。
 */
const selectedLevel = computed<string | null>(() => {
  if (filter.unknownOnly.value) return HISTORY_UNKNOWN_LEVEL
  const chip = HISTORY_LEVEL_CHIPS.find((c) => c.rank === minSeverity.value)
  return chip?.level ?? null
})

/**
 * 读者写的正则后端编不过吗。
 *
 * 后端是 **RE2**（Go 的引擎），不支持反向引用与环视 —— 而前端是 JS 的
 * RegExp，支持。读者在实时面板能用的表达式在这里可能编不过。后端会把
 * 这样的正则当**字面量**（不报错），而这里提前说清楚 —— 否则他看到的
 * 是「零行」，然后以为日志里没有。
 */
const invalidRegex = computed(() =>
  hasInvalidHistoryRegex(queryInput.value, { regex: regexMode.value }),
)

/** 后端此刻通不通。null = 还没查过。 */
const available = computed<boolean | null>(() => result.value?.available ?? null)

/**
 * 这一页后面还有没有 —— 读后端 `has_more`（适配器多要一行换来的事实），
 * 不再用「满页 = 可能还有」去猜：满页而恰好没有更多时下一页按钮会点出一个
 * 空页，而最后一页不满 500 行却可能还有下一页。
 */
const hasMore = computed(() => result.value?.has_more === true)

// PodDetailView is reused across /pods/ns/a -> /pods/ns/b navigation, so the
// props change without remounting. Initializing once left the search pinned
// to the previous pod while the page named the new one.
watch(() => [props.pod, props.container], ([pod, container]) => {
  podInput.value = pod ?? ''
  containerInput.value = container ?? ''
  result.value = null
  offset.value = 0
  error.value = ''
  loading.value = false
  hits.value = null
  ++searchSeq
})

/**
 * 拉整个范围的日志量分布。
 *
 * 条件与 `fetchPage` **逐字相同** —— 不同的条件会让图与列表说的不是同一
 * 批行，那比没有图更糟。所以两处都从同一批输入变量取值（不是各抄一份
 * 常量）。
 *
 * 失败**不写进 `error`**：列表已经拿到了，把整页变成错误页是在用一张图
 * 的失败否掉一次成功的检索。图自己说「读不到」（`hits.available=false`
 * 的说明区）。
 */
async function fetchHits(): Promise<void> {
  const mine = ++hitsSeq
  try {
    const out = await logsApi.historyHits(props.namespace, {
      pod: podInput.value.trim() || null,
      container: containerInput.value.trim() || null,
      keyword: keywordInput.value.trim() || null,
      query: queryInput.value.trim() || null,
      level: selectedLevel.value,
      regex: regexMode.value,
      case_sensitive: caseSensitive.value,
      since: sinceInput.value.trim() || null,
      until: untilInput.value.trim() || null,
    })
    if (mine !== hitsSeq) return
    hits.value = out
  } catch {
    if (mine !== hitsSeq) return
    // 连不上就是「读不到」，不是一个空分布 —— 界面据此说清楚。
    hits.value = {
      backend: '', available: false, unavailable_reason: t('state.networkError'),
      narrowed_from: '', step_ms: 0, window_floor: '', total: 0, buckets: [],
      level_exact: false, level_approximate: false,
    }
  }
}

let hitsSeq = 0

async function fetchPage(nextOffset: number): Promise<void> {
  const mine = ++searchSeq
  loading.value = true
  error.value = ''
  try {
    const out = await logsApi.history(props.namespace, {
      pod: podInput.value.trim() || null,
      container: containerInput.value.trim() || null,
      keyword: keywordInput.value.trim() || null,
      query: queryInput.value.trim() || null,
      // 级别下限 / 正则 / 大小写 —— **后端条件**，不是前端谓词。
      level: selectedLevel.value,
      regex: regexMode.value,
      case_sensitive: caseSensitive.value,
      since: sinceInput.value.trim() || null,
      until: untilInput.value.trim() || null,
      sort: sortInput.value,
      limit: PAGE_SIZE,
      offset: nextOffset,
    })
    if (mine !== searchSeq) return
    result.value = out
    offset.value = nextOffset
    // 直方图只在**条件变了**的时候重拉（`nextOffset === 0` 意味着一次新
    // 检索）。翻页时条件没变，而整个范围的分布是一次重扫描 —— 每翻一页
    // 重算一遍就是在替读者的后端做无用功。
    if (nextOffset === 0) void fetchHits()
  } catch (e) {
    if (mine !== searchSeq) return
    // 网络层失败给一句人话 —— 「Failed to fetch」在中文界面里既不像
    // 错误也不告诉读者查哪一层。
    const { message, status, network } = readApiError(e)
    error.value = message
      ?? (status ? `HTTP ${status}` : (network || isFetchNetworkError(e))
        ? t('state.networkError')
        : t('history.searchFailed'))
    result.value = null
  } finally {
    if (mine === searchSeq) loading.value = false
  }
}

let searchSeq = 0

async function search(): Promise<void> {
  await fetchPage(0)
}

async function nextPage(): Promise<void> {
  await fetchPage(offset.value + PAGE_SIZE)
}

async function prevPage(): Promise<void> {
  await fetchPage(Math.max(0, offset.value - PAGE_SIZE))
}

/** 把这一页结果交给 AI 分析 —— 「分析任意日志片段」的其中一种来源。 */
function analyzeWithAi(): void {
  if (!rows.value.length) return
  // 与另外两个入口同一份契约（`attributedEvidenceLine`）：
  // `<ISO 时间戳> [<LEVEL>] [<container>] <原始内容>`。以前这里发的是
  // `timestamp [LEVEL] [container] content`，LEVEL 大写、括号位置也与后端
  // prompt 描述的形状不一致。
  //
  // **行序必须是时间正序。** prompt 告诉模型 `most recent last`
  // （`templates.py`），而 AI 面板按「最后 N 行」取片段（`slice(-N)`）。
  // 历史检索默认 `sort=desc`（最新在前）—— 按原序发出去，末尾就是**最旧**的
  // 那一行：prompt 的声明与数据相反，模型的因果顺序整体读反；摘录档位取尾部
  // 还会把最新的 N 行丢掉、只留下最旧的 N 行。
  //
  // 同一份契约在 `PodDetailView.vue` 已经写明（「日志数组是最新在前…所以这里
  // 反转成时间正序」）。这里此前漏了。
  const ordered = sortInput.value === 'desc' ? [...rows.value].reverse() : rows.value
  const lines = ordered.map(attributedEvidenceLine)
  ai.openSnippet({
    logContent: lines.join('\n'),
    scope: [
      `source=history namespace=${props.namespace}`,
      podInput.value.trim() ? `pod=${podInput.value.trim()}` : '',
      queryInput.value.trim() ? `search=${queryInput.value.trim()}` : '',
      sinceInput.value.trim() ? `since=${sinceInput.value.trim()}` : '',
      untilInput.value.trim() ? `until=${untilInput.value.trim()}` : '',
      `offset=${offset.value}`,
      `page=${rows.value.length}`,
      `sort=${sortInput.value}`,
    ].filter(Boolean).join(' '),
  })
}

// ── 直方图 / 模式 ─────────────────────────────────────────────────────

/**
 * 时间直方图 —— 现在是**整个范围**的分布，不是这一页的。
 *
 * 上一版是拿 `rows`（一页 ≤500 行）自己数的：那是「这一页怎么分布」，
 * 而读者问的是「这个范围怎么分布」—— 真正的尖峰可能正好落在翻不到的第
 * 7 页上。现在走 `/logs/history/hits`（后端 `/select/logsql/hits`），
 * 条件与列表**同一套**，所以图与列表说的是同一批行。
 *
 * 不可用时**不画图**：`available=false` 的直方图会被读成「这段时间没
 * 有日志」，而真相是链路不通。
 */
const hits = ref<HistoryHitsOut | null>(null)

const histogram = computed<TimeHistogram | null>(() => {
  const h = hits.value
  if (!h || !h.available || !h.buckets.length) return null
  return {
    // 后端给的是毫秒 epoch 的等宽桶；这里翻成前端那一份 `TimeHistogram`
    // 的形状，好让 `LogHistogram` 组件不用改。
    buckets: h.buckets.map((b) => ({
      start: b.start,
      end: b.end,
      count: b.count,
      errors: b.errors,
      // 后端分布没有「第一行在输入数组里的下标」—— 那是页面级直方图才有
      // 的东西（要跳到那一行）。跨页分布点一下只能跳到**这一页**里落在
      // 那一刻的行；没有就跳不了（-1）。
      firstIndex: firstRowIndexIn(b.start, b.end),
    })),
    min: h.buckets[0]?.start ?? 0,
    max: h.buckets[h.buckets.length - 1]?.end ?? 0,
    unparsed: 0,
    // 后端分桶统计**数不出错误数** —— 要按级别分组就得知道级别写在哪个
    // 字段里，而级别字段名没有统一约定。所以这张图不报错误数（报 0 是
    // 说谎：那不是「没有错误」，是「没算」）。
    errorsKnown: false,
  }
})

/** 这一页里有没有一行落在 `[start, end)` 内 —— 点柱子要跳到它。 */
function firstRowIndexIn(start: number, end: number): number {
  for (let i = 0; i < rows.value.length; i++) {
    const t = Date.parse(rows.value[i]!.timestamp)
    if (!Number.isNaN(t) && t >= start && t < end) return i
  }
  return -1
}

/** 点一个时间桶 → 跳到这一页里落在那一刻的第一行（没有就什么也不做）。 */
function onHistogramPick(bucketIndex: number): void {
  const bucket = histogram.value?.buckets[bucketIndex]
  if (!bucket || bucket.firstIndex < 0) return
  void nextTick(() => scrollToRow(bucket.firstIndex))
}

const patternPanelOpen = ref(false)
const patternResult = computed(() => clusterPatterns(rows.value))

/**
 * 「只看这一类 / 排除这一类」。
 *
 * 与聚合页同一条路（`patternQueryTokens`）：把模板的固定片段写成查询条件，
 * 交给**后端**重新查 —— 这一页的筛选是后端条件，所以拼完查询要重查。
 */
function onPatternFilter(template: string, exclude: boolean): void {
  const tokens = patternQueryTokens(template, exclude)
  if (!tokens.length) return
  const q = queryInput.value.trim()
  const existing = q ? q.split(/\s+/) : []
  const add = tokens.filter((tok) => !existing.includes(tok))
  if (!add.length) return
  queryInput.value = q ? `${q} ${add.join(' ')}` : add.join(' ')
  void search()
}

function onPatternPick(p: LogPattern): void {
  if (p.firstIndex < 0) return
  void nextTick(() => scrollToRow(p.firstIndex))
}

// ── 级别芯片 ──────────────────────────────────────────────────────────

/**
 * 切一枚级别芯片 —— 立刻重查。
 *
 * 筛选在**后端**做，所以改了一个筛选条件就必须重新查一次 —— 不重查的话
 * 屏幕上的还是旧条件的结果，而读者会以为那枚芯片是坏的。
 *
 * 点档位会**取消「未识别」**：两者互斥 —— 「≥ INFO」与「只看没有级别的
 * 行」不能同时成立，两枚芯片同时黑着就是在说两句互相打架的话。
 */
function setSeverity(rank: number): void {
  minSeverity.value = minSeverity.value === rank ? 0 : rank
  if (minSeverity.value !== 0) unknownOnly.value = false
  void search()
}

/**
 * 切「未识别」那一枚 —— 立刻重查。
 *
 * 与档位芯片互斥（同上）。选中时清掉档位下限，反之亦然。
 */
function toggleUnknownOnly(): void {
  unknownOnly.value = !unknownOnly.value
  if (unknownOnly.value) minSeverity.value = 0
  void search()
}

/**
 * 切正则 / 大小写开关 —— 立刻重查。
 *
 * 它们不是「显示上的开关」，是**查询怎么解释**的开关：同一个查询在两种
 * 模式下命中的是不同的行。既然行是后端筛的，改了模式就得重新查。
 */
function toggleRegex(): void {
  regexMode.value = !regexMode.value
  void search()
}

function toggleCaseSensitive(): void {
  caseSensitive.value = !caseSensitive.value
  void search()
}

// ── JSON 字段芯片 ────────────────────────────────────────────────────

/**
 * 点一枚字段芯片。
 *
 * **低基数字段**展开取值清单（`result` / `status` —— 那是真正能收窄行数
 * 的选择）；**高基数字段**（每行一个 uuid）没有清单可列，点了就把它写成
 * 一个「存在」条件。
 *
 * 追加而不是覆盖：一个字段条件不该吃掉读者已经写下的其他条件。
 */
function toggleFieldFilter(key: string): void {
  if (isHighCardinality(key)) {
    const token = `"${key}":`
    const q = queryInput.value.trim()
    if (q.split(/\s+/).includes(token)) return
    queryInput.value = q ? `${q} ${token}` : token
    return
  }
  openField.value = openField.value === key ? null : key
}

/** 点一个字段值 —— 写进 `key=value`。 */
function applyFieldValueFilter(key: string, value: string): void {
  const token = `${key}=${value}`
  const q = queryInput.value.trim()
  const tokens = q ? q.split(/\s+/) : []
  if (tokens.some((t) => t.toLowerCase() === token.toLowerCase())) {
    // 再点一次 = 取消这一个条件（其余条件留着）。
    queryInput.value = tokens.filter((t) => t.toLowerCase() !== token.toLowerCase()).join(' ')
  } else {
    queryInput.value = q ? `${q} ${token}` : token
  }
  // 筛选在后端做 → 条件一变就要重查（不重查的话屏幕上是旧条件的结果）。
  void search()
}

/** 摘掉所有字段条件，其余条件原样保留。 */
function clearFieldFilter(): void {
  queryInput.value = queryInput.value
    .split(/\s+/)
    .filter((tok) => tok && !/^"[^"]+":$/.test(tok) && !isJsonValueToken(tok))
    .join(' ')
}

/** 这个 token 是不是 `key=value` 形态的字段条件。 */
function isJsonValueToken(tok: string): boolean {
  const eq = tok.indexOf('=')
  if (eq <= 0) return false
  return /^[A-Za-z_][A-Za-z0-9_.-]*=/.test(tok)
}

/** 当前生效的字段值条件（给「清除」按钮用）。 */
const hasFieldValueFilter = computed(() =>
  queryInput.value.trim().split(/\s+/).some((tok) => isJsonValueToken(tok)),
)

// ── 下载 ──────────────────────────────────────────────────────────────

/**
 * 把这一页结果导出成一个 `.log` 文件。
 *
 * **格式带归属**（时间戳 / Pod / 容器 / 级别）—— 与实时面板的下载不同：
 * 那个面板只有一个 Pod，读者知道自己看的是谁；历史检索是**跨 Pod** 的，
 * 只导出正文的话，读者拿到文件后**不知道哪一行是哪个副本打的** —— 那就
 * 是把检索最有价值的那部分丢掉了。
 *
 * 导的是**当前页**（后端给的是一页，翻页取更多）。文件名说清是第几页。
 */
function downloadLogs(): void {
  if (!rows.value.length) return
  const text = rows.value
    .map((l) => {
      const pod = l.pod ? `[${l.pod}] ` : ''
      const sev = l.severity && l.severity !== 'unknown'
        ? `[${l.severity.toUpperCase()}] ` : ''
      return `${l.timestamp} ${pod}${sev}[${l.container}] ${stripAnsi(l.content)}`
    })
    .join('\n') + '\n'
  const page = Math.floor(offset.value / PAGE_SIZE) + 1
  const name = `culprit-history-${props.namespace}-p${page}.log`
  downloadTextFile(name, text, 'text/plain;charset=utf-8')
}
</script>

<template>
  <div class="flex flex-col gap-3 p-3">
    <!--
      查询条件。

      命名空间是**锁死**的：一次检索扫的是整个命名空间，而「整个集群」不是
      一个人该随手做的事（那是几十万个 Pod 的日志）。
    -->
    <div class="flex flex-wrap items-end gap-2">
      <div class="flex flex-col gap-1">
        <label for="history-ns" class="text-xs text-muted-foreground">
          {{ t('history.namespace') }}
        </label>
        <Input
          id="history-ns"
          :model-value="namespace"
          disabled
          class="w-40 font-mono"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-pod" class="text-xs text-muted-foreground">
          {{ t('history.pod') }}
        </label>
        <Input
          id="history-pod"
          v-model="podInput"
          :placeholder="t('history.podPlaceholder')"
          class="w-40 font-mono"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-container" class="text-xs text-muted-foreground">
          {{ t('history.container') }}
        </label>
        <Input
          id="history-container"
          v-model="containerInput"
          :placeholder="t('history.containerPlaceholder')"
          class="w-32 font-mono"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-keyword" class="text-xs text-muted-foreground">
          {{ t('history.keyword') }}
        </label>
        <Input
          id="history-keyword"
          v-model="keywordInput"
          :placeholder="t('history.keywordPlaceholder')"
          class="w-44"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-since" class="text-xs text-muted-foreground">
          {{ t('history.since') }}
        </label>
        <Input
          id="history-since"
          v-model="sinceInput"
          :placeholder="t('history.sincePlaceholder')"
          class="w-28 font-mono"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-until" class="text-xs text-muted-foreground">
          {{ t('history.until') }}
        </label>
        <Input
          id="history-until"
          v-model="untilInput"
          :placeholder="t('history.untilPlaceholder')"
          class="w-28 font-mono"
        />
      </div>
      <div class="flex flex-col gap-1">
        <label for="history-sort" class="text-xs text-muted-foreground">
          {{ t('history.sort') }}
        </label>
        <!--
          AppSelect 而不是原生 `<select>` —— 全仓只有这一处裸 select，
          它用 `text-base` 也与其余 `text-xs` 不齐（设计审计：掉档的那个控件）。
          选项值仍然是 `asc` / `desc`，所以 `sortInput` 与后端的契约不变。
        -->
        <AppSelect
          id="history-sort"
          :model-value="sortInput"
          :options="sortOptions"
          :aria-label="t('history.sort')"
          size="sm"
          @update:model-value="(v) => (sortInput = v as 'asc' | 'desc')"
        />
      </div>
      <!--
        检索按钮。加 `data-search` 是因为它在测试里靠「第一个 button」定位
        —— 而它前面现在有 AppSelect 的触发按钮（也是 button）。按属性找比
        依赖 DOM 顺序稳：后面再插入控件不会把测试改错。
      -->
      <Button data-search :disabled="loading" @click="search">
        <Loader2 v-if="loading" :size="14" class="animate-spin" aria-hidden="true" />
        <Search v-else :size="14" aria-hidden="true" />
        {{ t('history.search') }}
      </Button>
    </div>

    <!--
      `trace:` 查询走了正文子串回落而不是独立字段的精确匹配 —— 说清这件事，
      否则读者会把「正文里碰巧带这段」当成「所有链路匹配」。
    -->
    <p
      v-if="available === true && result?.trace_match === 'message'"
      class="flex items-start gap-2 rounded-md border border-border bg-muted px-3 py-2 text-xs text-muted-foreground"
      role="status"
    >
      <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
      <span>{{ t('history.traceMessageFallback') }}</span>
    </p>

    <!--
      级别条件在历史后端侧是**近似**（多候选字段 OR + 正文级别词 + OTel
      数值区间），Culprit 的分类器才是权威 —— 所以后端会再筛一遍。
      常驻说明：只在这次真的带了级别条件时出现，说清「读了多少、筛掉多少」。
    -->
    <details
      v-if="available === true && result?.level_exact"
      class="rounded-md border border-border bg-muted px-3 py-2 text-xs text-muted-foreground"
    >
      <summary class="cursor-pointer">
        {{
          t('history.levelExactNote', {
            read: result.level_read ?? 0,
            dropped: result.level_dropped ?? 0,
          })
        }}
      </summary>
      <p class="mt-2">
        {{ t('history.levelExactNoteWhy') }}
      </p>
    </details>

    <!-- 查询语法：与实时日志面板同一门语言 -->
    <div class="flex flex-col gap-1">
      <label for="history-query" class="text-xs text-muted-foreground">
        {{ t('history.query') }}
      </label>
      <div class="flex items-center gap-1">
        <div class="relative min-w-0 flex-1">
          <Input
            ref="queryInputEl"
            id="history-query"
            v-model="queryInput"
            :placeholder="t('history.queryPlaceholder')"
            class="font-mono"
            role="combobox"
            aria-autocomplete="list"
            :aria-expanded="ac.hasItems.value"
            aria-controls="history-query-suggestions"
            @input="onQueryInput"
            @keydown="onQueryKeydown"
            @blur="ac.close()"
          />
          <LogQuerySuggestions
            :items="ac.hasItems.value ? ac.items.value : []"
            :active-index="ac.activeIndex.value"
            list-id="history-query-suggestions"
            @pick="(s) => ac.accept(ac.items.value.indexOf(s))"
            @hover="(i) => { ac.activeIndex.value = i }"
          />
        </div>
        <!--
          正则与大小写两枚开关 —— 与实时面板**同名同义**。

          正则的方言是 **RE2**（后端引擎）：反向引用与环视在 RE2 下编不过。
          后端会把那样的正则当**字面量**（不报错），而这里提前提示 ——
          否则读者看到的只是「零行」，然后以为日志里没有。
        -->
        <Button
          variant="outline"
          size="xs"
          :aria-pressed="regexMode"
          :title="t('history.regexHint')"
          class="font-mono"
          @click="toggleRegex"
        >
          .*
        </Button>
        <Button
          variant="outline"
          size="xs"
          :aria-pressed="caseSensitive"
          :title="t('history.caseSensitiveHint')"
          class="font-mono"
          @click="toggleCaseSensitive"
        >
          Aa
        </Button>
      </div>
      <p
        v-if="invalidRegex"
        class="flex items-start gap-2 text-xs text-warning"
        role="status"
      >
        <AlertTriangle :size="13" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
        <span>{{ t('history.invalidRegex') }}</span>
      </p>
    </div>

    <!--
      级别芯片 —— 与实时面板同一套下限语义（「≥ 档位」）。

      芯片上的数字是**这一页**的计数，不是整个范围 —— 后端不给总数，
      而编一个数就是编一句关于集群的假事实。筛选本身是在整个范围上做的，
      所以行末那句话把两者的范围说清楚（芯片的 title 里也有一份）。
    -->
    <div class="flex flex-wrap items-center gap-1" data-filter="severity">
      <FilterChip
        :pressed="minSeverity === 0 && !unknownOnly"
        :title="t('history.levelChipTitle', { count: levelCounts.all })"
        @click="setSeverity(0)"
      >
        {{ t('history.filterAll') }}
        <span class="tabular-nums">{{ levelCounts.all }}</span>
      </FilterChip>
      <span class="text-muted-foreground/50 mx-0.5">·</span>
      <FilterChip
        v-for="chip in severityChips"
        :key="chip.bucket"
        :pressed="minSeverity === chip.rank"
        :title="t('history.levelChipTitle', { count: levelCounts[chip.bucket] })"
        @click="setSeverity(chip.rank)"
      >
        <span class="uppercase tracking-wider">{{ chip.bucket }}+</span>
        <span class="tabular-nums">{{ levelCounts[chip.bucket] }}</span>
      </FilterChip>
      <!--
        「未识别」是单独一个筛选，不是第四个档位（未识别的行没有级别可比）。
        与实时面板、聚合页是同一枚芯片、同一份规则。
      -->
      <FilterChip
        v-if="showUnknownChip"
        :pressed="unknownOnly"
        :title="t('history.levelChipTitle', { count: counts.unknown })"
        @click="toggleUnknownOnly()"
      >
        <span>{{ t('log.severityUnknown') }}</span>
        <span class="tabular-nums">{{ counts.unknown }}</span>
      </FilterChip>
      <!--
        这一句放在**级别芯片行内**而不是筛选行末尾 —— 字段芯片上的数字是
        「值的种类数」，放到行末会连它一起说错。
      -->
      <span class="text-xs text-muted-foreground/70 ml-1">{{ t('history.levelChipCountScope') }}</span>
    </div>

    <!--
      JSON 字段芯片 —— 与实时面板同一份逻辑（`logJson.ts`）。

      芯片上的数字是**值的种类数**：读者点开它是为了**选一个值**，
      他要知道的正是「这个字段有几种值」。
    -->
    <div
      v-if="fieldChips.length > 0"
      class="flex items-center gap-1 overflow-x-auto shrink-0 whitespace-nowrap"
    >
      <span class="text-xs text-muted-foreground shrink-0 mr-1">{{ t('history.field') }}</span>
      <!--
        `data-field-chip` 挂在组件上：FilterChip 的根就是 `<button>`，
        属性会落到那个元素上（测试与 AI 引用都按它定位）。
      -->
      <FilterChip
        v-for="key in fieldChips"
        :key="key"
        :data-field-chip="key"
        :pressed="openField === key"
        :title="isHighCardinality(key) ? t('history.filterField', { field: key }) : t('history.pickFieldValue', { field: key })"
        @click="toggleFieldFilter(key)"
      >
        {{ key }}
        <span class="tabular-nums font-normal">{{ fieldStats.find((f) => f.key === key)?.distinct }}</span>
      </FilterChip>
      <button
        v-if="hasFieldValueFilter"
        type="button"
        class="inline-flex items-center gap-1 px-2 min-h-6 rounded-md border border-transparent text-xs text-muted-foreground hover:bg-accent hover:text-error hover:border-error/30 transition-colors ease-app dur-fast ml-auto"
        :title="t('history.clearFieldFilter')"
        :aria-label="t('history.clearFieldFilter')"
        @click="clearFieldFilter"
      >
        <X :size="12" :stroke-width="1.75" />
        {{ t('history.clearFieldFilter') }}
      </button>
    </div>

    <!--
      字段值面板：点开一枚低基数字段芯片后展开在这里。

      它是**面板**而不是下拉浮层 —— 筛选器就摆在筛选器下面，读者点开一个
      字段就看到它有哪些值，不需要再点一次。
    -->
    <div
      v-if="openField && openFieldValues.length"
      class="flex flex-wrap items-center gap-1"
    >
      <span class="text-xs text-muted-foreground shrink-0 mr-1">{{ openField }}</span>
      <FilterChip
        v-for="v in openFieldValues"
        :key="v.value"
        :pressed="isFieldValueActive(queryInput, openField!, v.value)"
        :title="t('history.filterByFieldValue', { field: openField!, value: v.value, count: v.count })"
        @click="applyFieldValueFilter(openField!, v.value)"
      >
        <span class="font-mono truncate max-w-[180px]">{{ v.value }}</span>
        <span class="tabular-nums font-normal">{{ v.count }}</span>
      </FilterChip>
    </div>

    <!-- 失败：说清楚是「没查成」，不是「没有」。 -->
    <div
      v-if="error"
      class="flex items-start gap-2 rounded-md border border-warning-border bg-warning-bg px-3 py-2 text-xs text-warning"
      role="alert"
    >
      <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
      <span>{{ error }}</span>
    </div>

    <!--
      没配后端 / 后端连不上。

      这里说「不可用」并给出原因，**不是**一个空表格。空表格会被读成
      「这个命名空间从来没有出过事」。
    -->
    <div
      v-else-if="available === false"
      class="flex items-start gap-2 rounded-md border border-border bg-muted px-3 py-2 text-xs text-muted-foreground"
      role="status"
    >
      <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
      <span>
        {{ t('history.unavailable') }}
        <span v-if="result?.unavailable_reason"> — {{ result.unavailable_reason }}</span>
      </span>
    </div>

    <!-- 时间窗被收窄：不播报，读者会以为「这个范围里没有」。 -->
    <p
      v-if="available === true && result?.narrowed_from"
      class="flex items-start gap-2 rounded-md border border-warning-border bg-warning-bg px-3 py-2 text-xs text-warning"
      role="status"
    >
      <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
      <span>{{ t('history.narrowed', { from: result.narrowed_from }) }}</span>
    </p>

    <!-- 查过了，确实没有。 -->
    <div
      v-if="available === true && rows.length === 0 && offset === 0"
      class="flex items-start gap-2 px-1 py-6 text-base text-muted-foreground"
      role="status"
    >
      <History :size="16" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
      <span>{{ t('history.empty') }}</span>
    </div>

    <!-- 结果。offset > 0 的空页也要保留翻页器，否则翻过最后一页就回不来了。 -->
    <div v-else-if="rows.length || offset > 0" class="min-h-0 overflow-auto">
      <div class="mb-2 flex flex-wrap items-center gap-2">
        <p class="text-xs text-muted-foreground">
          {{ t('history.resultCount', { count: rows.length, backend: result?.backend }) }}
          <span v-if="offset > 0"> · {{ t('history.pageOffset', { offset }) }}</span>
        </p>
        <div class="ml-auto flex items-center gap-1">
          <Button
            variant="outline"
            size="xs"
            :disabled="loading || offset === 0"
            @click="prevPage"
          >
            <template #icon><ChevronLeft :size="13" :stroke-width="1.75" /></template>
            {{ t('history.prevPage') }}
          </Button>
          <Button
            variant="outline"
            size="xs"
            :disabled="loading || !hasMore"
            @click="nextPage"
          >
            {{ t('history.nextPage') }}
            <template #icon><ChevronRight :size="13" :stroke-width="1.75" /></template>
          </Button>
          <Button variant="outline" size="xs" @click="analyzeWithAi">
            <template #icon><Bot :size="13" :stroke-width="1.75" /></template>
            {{ t('history.analyzeWithAi') }}
          </Button>
          <!--
            下载这一页。

            导的是**当前页**（后端给的是一页，翻页取更多）—— 文件名里说清
            是第几页，免得读者以为这是全部。
          -->
          <Button variant="outline" size="xs" @click="downloadLogs">
            <template #icon><Download :size="13" :stroke-width="1.75" /></template>
            {{ t('history.download') }}
          </Button>
        </div>
      </div>
      <!--
        时间直方图 + 模式面板 —— 与聚合页那两件同一套组件。

        **口径**：直方图来自后端的分桶统计 —— 覆盖**整个范围**（不再是这一
        页自己数的）；模式聚类只看得见这一页的行（后端给的就是一页）。两者
        覆盖范围不同，所以 `pageNote` 把这件事说清楚。
      -->
      <div class="mb-2 space-y-2">
        <!--
          读不到分布时说清楚，**不是**让图悄悄消失 —— 一张空图会被读成
          「这段时间没有日志」，而真相是那条链路不通。
        -->
        <p
          v-if="hits && !hits.available"
          class="flex items-start gap-2 rounded-md border border-border bg-muted px-3 py-2 text-xs text-muted-foreground"
          role="status"
        >
          <AlertTriangle :size="14" :stroke-width="1.75" class="mt-px shrink-0" aria-hidden="true" />
          <span>
            {{ t('history.hitsUnavailable') }}
            <span v-if="hits.unavailable_reason"> — {{ hits.unavailable_reason }}</span>
          </span>
        </p>
        <div v-if="histogram" class="flex items-start gap-2">
          <div class="min-w-0 flex-1">
            <LogHistogram :histogram="histogram" @pick="onHistogramPick" />
          </div>
        </div>
        <!--
          级别口径：这张图是**近似**的。

          分布是后端在对齐到等宽时间桶时数出来的 —— 要用 Culprit 的分类器
          精确判定，就得把整个范围读回来逐行分类，那正是「廉价统计整个
          范围」要避免的。所以带级别条件时图按**后端近似**口径统计，与下面
          列表的精确判定可能不一致。

          不说出来的话，读者会拿图上的峰与列表里的行数对账，对不上却不知
          道差在哪 —— 那是「数据有问题」的样子，不是「口径有差别」的
          样子。
        -->
        <p
          v-if="histogram && hits?.level_approximate"
          class="text-xs text-muted-foreground"
          role="status"
        >
          {{ t('history.hitsLevelApproximate') }}
        </p>
        <!--
          模式开关**不挂在直方图下面**：模式聚类看的是这一页的行（`rows`），
          与「整个范围的分布能不能拿到」是两件独立的事 —— 分布读不到时
          模式照样可用。
        -->
        <div class="flex items-center gap-2">
          <Button
            variant="outline"
            size="xs"
            :aria-pressed="patternPanelOpen"
            :aria-expanded="patternPanelOpen"
            aria-controls="history-pattern-panel"
            :disabled="!rows.length"
            :title="rows.length ? undefined : t('history.patternPanelEmpty')"
            @click="patternPanelOpen = !patternPanelOpen"
          >
            {{ t('history.patternPanelTitle') }}
            <span class="tabular-nums">{{ patternResult.total }}</span>
          </Button>
          <span v-if="hits?.available && hits.total > 0" class="text-xs text-muted-foreground">
            {{ t('history.hitsTotal', { total: hits.total }) }}
          </span>
        </div>
        <!-- 没给起点时按 30 天统计 —— 说出去，否则读者以为图上是全部历史。 -->
        <p v-if="hits?.available && hits.window_floor" class="text-xs text-warning">
          {{ t('history.hitsWindowFloor', { from: hits.window_floor }) }}
        </p>
        <p class="text-xs text-muted-foreground">{{ t('history.pageNote') }}</p>
        <div
          v-if="patternPanelOpen"
          id="history-pattern-panel"
          class="max-h-64 overflow-auto rounded-md border border-border bg-background px-3 py-2"
        >
          <LogPatterns
            v-if="patternResult.patterns.length"
            :patterns="patternResult.patterns"
            :total="patternResult.total"
            @pick="onPatternPick"
            @include="(p) => onPatternFilter(p.template, false)"
            @exclude="(p) => onPatternFilter(p.template, true)"
          />
          <p v-else class="py-2 text-xs text-muted-foreground">
            {{ t('history.patternPanelEmpty') }}
          </p>
        </div>
      </div>

      <!--
        `role="log"`：这是一个日志区域 —— 读屏要知道。实时面板与聚合页都有，
        这一页此前没有（三个日志界面唯一的无障碍缺口）。
      -->
      <div
        ref="listEl"
        class="font-mono text-xs leading-relaxed"
        role="log"
        aria-live="off"
      >
        <div
          v-for="(row, i) in rows"
          :key="i"
          :data-row="i"
          class="flex gap-2 border-b border-border/40 py-0.5"
          :class="i === activeHitRow ? 'bg-warning/10' : ''"
        >
          <span class="shrink-0 text-muted-foreground">{{ row.timestamp }}</span>
          <span
            v-if="row.pod"
            class="shrink-0 text-info"
          >{{ row.pod }}</span>
          <span class="shrink-0 text-muted-foreground/70">{{ row.container }}</span>
          <span class="inline-flex shrink-0 items-center gap-1">
            <span class="acuity-cell" :class="severityAcuityClass(row.severity)" aria-hidden="true" />
            <span
              v-if="!isUnknownSeverity(row.severity)"
              class="text-xs font-medium"
              :class="severityAcuityClass(row.severity) === 'bg-error' ? 'text-error'
                : severityAcuityClass(row.severity) === 'bg-warning' ? 'text-warning'
                  : 'text-muted-foreground'"
            >{{ row.severity.toUpperCase() }}</span>
          </span>
          <span class="min-w-0 break-all whitespace-pre-wrap"><span
            v-for="(seg, si) in rowSegments(row)"
            :key="si"
            :class="seg.cls"
          ><template v-for="(part, pi) in seg.parts" :key="pi"><mark v-if="part.hit" class="hit-mark">{{ part.text }}</mark><template v-else>{{ part.text }}</template></template></span></span>
        </div>
      </div>
    </div>
  </div>
</template>
