<script setup lang="ts">
/**
 * 聚合日志舞台 —— 窗口化渲染（行高跟随根字号）、trace 色轨与列表、严重度实心格、
 * ANSI（无 v-html）、JSON 摘要、搜索高亮/命中跳转、多选分析与行详情抽屉。
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ChevronUp, ChevronDown, Layers, X } from '@lucide/vue'
import type { AggregatedLineOut } from '@/api/types'
import { isUnknownSeverity } from '@/composables/useLogSeverityCounts'
import { buildTraceIdMap } from '@/lib/logTrace'
import { summarizeTraces, traceIdColor } from '@/lib/traceList'
import { severityAcuityClass } from '@/lib/severityAcuity'
import {
  STAGE_ROW_HEIGHT,
  compileStageHighlight,
  decorateStageLine,
  isErrorSeverity,
  orderStageSelection,
  rangeSelectStage,
  splitHighlightParts,
  stageLineKey,
  stageWindow,
  textMatchesHighlight,
  toggleStageLine,
  type DecoratedStageLine,
  type HighlightPart,
} from '@/lib/aggregatedStage'
import { currentLocale, cn, formatNumber } from '@/lib/utils'
import TraceList from './TraceList.vue'
import LogStageDetail from './LogStageDetail.vue'
import LogPatterns from '@/components/log/LogPatterns.vue'
import { clusterPatterns, type LogPattern } from '@/lib/logPatterns'
import { contextAround, DEFAULT_CONTEXT_RADIUS } from '@/lib/logContext'

const props = defineProps<{
  lines: readonly AggregatedLineOut[]
  citedKey: string | null
  /** 每次引用请求递增，保证重挂舞台或 2.6s 内重复点同一行都能重新定位。 */
  citedSeq?: number
  /** 已在搜索框中生效的查询（用来高亮文本条件并数命中）。 */
  search?: string
  /** 搜索模式（与过滤引擎同一份开关）。 */
  caseSensitive?: boolean
  regexMode?: boolean
  /** 整条轴的 trace id 解析器（单一口径，不能在可见子集上重算）。 */
  traceIdOf?: (line: AggregatedLineOut) => string | null
  selectedLines: ReadonlySet<AggregatedLineOut>
}>()

const emit = defineEmits<{
  'update:selectedLines': [value: Set<AggregatedLineOut>]
  filterTrace: [traceId: string]
  filterAttribution: [pod: string, container: string]
  analyzeSelection: [lines: AggregatedLineOut[]]
  /** 行详情里对某个字段值加 / 排除条件（查询 token 由上层拼）。 */
  filterField: [key: string, value: string, exclude: boolean]
  /** 模式面板：只看这一类 / 排除这一类（查询串由上层拼）。 */
  filterPattern: [template: string, exclude: boolean]
}>()

const { t } = useI18n()

/**
 * 引用角标的行键：**只是定位用的 key，不是发给模型的证据行**。
 *
 * `AggregatedLogsView.vue` 里同名的 `attributedLine` 产出的是**带完整前缀**
 * 的整行（`<ISO> [<LEVEL>] [<pod>/<container>] <content>`），那是发给模型的
 * 格式；这里的 key 只用于 `:data-cite-key` 与 `citedKey` 的相等比较，契约
 * 由 `composables/useLogCitationReveal.ts` 持有 —— 改格式必须两边同步，
 * 否则引用角标跳不到行。名字改成 `stageCiteKey` 正是为了不再和那份证据
 * 行格式共用一个名字。
 */
function stageCiteKey(l: AggregatedLineOut): string {
  return `[${l.pod}/${l.container}] ${l.content}`
}

/** 没注入整轴 traceIdOf（独立使用/单测）时，从这批行自己算一份。 */
const fallbackTraceMap = computed(() =>
  props.traceIdOf ? null : buildTraceIdMap(props.lines.map((l) => l.content)),
)
function resolveTraceId(l: AggregatedLineOut): string | null {
  return props.traceIdOf ? props.traceIdOf(l) : fallbackTraceMap.value!.get(l.content)
}

const scroller = ref<HTMLElement | null>(null)
const scrollTop = ref(0)
const viewportHeight = ref(560)
// h-8 = 2rem，跟随根字号（默认 16px 根字号下是 32px；浏览器字号放大到 20px 时为 40px）。
// 从根字号换算，保证 topPad/bottomPad/scrollToIndex 与实际 CSS 像素行高严格一致。
const rowHeight = ref(STAGE_ROW_HEIGHT)

function syncRowHeight(): void {
  const rootPx = parseFloat(getComputedStyle(document.documentElement).fontSize)
  if (Number.isFinite(rootPx) && rootPx > 0) {
    rowHeight.value = 2 * rootPx
  }
}

let resizeObserver: ResizeObserver | null = null
onMounted(() => {
  syncRowHeight()
  if (!scroller.value) return
  viewportHeight.value = scroller.value.clientHeight || 560
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver((entries) => {
      const h = entries[0]?.contentRect.height
      if (h) viewportHeight.value = h
    })
    resizeObserver.observe(scroller.value)
  }
})
onUnmounted(() => { resizeObserver?.disconnect() })

const win = computed(() =>
  stageWindow(props.lines.length, scrollTop.value, viewportHeight.value, rowHeight.value, 12))

const highlightRe = computed(() => compileStageHighlight(props.search ?? '', {
  caseSensitive: props.caseSensitive ?? false,
  regex: props.regexMode ?? false,
}))

interface SegParts {
  cls: string | null
  parts: HighlightPart[]
}

/**
 * 只装饰窗口内的行（32–44 行，不是全轴 5000 行）。装饰核心按行对象 WeakMap
 * 缓存，滚动回到同一行时不再 JSON.parse / ANSI 分段。
 */
const windowed = computed(() => {
  const start = win.value.start
  const end = win.value.end
  const re = highlightRe.value
  const out: Array<DecoratedStageLine & { idx: number; segParts: SegParts[] }> = []
  for (let i = start; i < end; i++) {
    const l = props.lines[i]!
    const d = decorateStageLine(l, i, resolveTraceId(l))
    const segParts = d.segments.map((seg) => ({
      cls: seg.cls,
      parts: re ? splitHighlightParts(seg.text, re) : [{ text: seg.text, hit: false }],
    }))
    out.push({ ...d, idx: i, segParts })
  }
  return out
})

function onScroll(): void {
  scrollTop.value = scroller.value?.scrollTop ?? 0
}

// 切筛选/换目标时，若滚动位置超出新列表长度，夹回合法范围。
watch(() => props.lines.length, () => {
  void nextTick(() => {
    if (!scroller.value) return
    const maxTop = Math.max(0, props.lines.length * rowHeight.value - scroller.value.clientHeight)
    if (scroller.value.scrollTop > maxTop) {
      scroller.value.scrollTop = maxTop
      scrollTop.value = maxTop
    }
  })
})

// === 搜索命中计数 / 逐命中跳转 ===
const hitTargets = computed<number[]>(() => {
  const re = highlightRe.value
  if (!re) return []
  const out: number[] = []
  for (let i = 0; i < props.lines.length; i++) {
    if (textMatchesHighlight(props.lines[i]!.content, re)) out.push(i)
  }
  return out
})

const hitIndex = ref(-1)
watch(highlightRe, () => { hitIndex.value = -1 })
watch(() => props.lines, () => { hitIndex.value = -1 })

function jumpToHit(dir: 1 | -1): void {
  const targets = hitTargets.value
  if (!targets.length) return
  let idx: number
  if (hitIndex.value >= 0) {
    idx = (hitIndex.value + dir + targets.length) % targets.length
  } else {
    const curRow = Math.floor(scrollTop.value / rowHeight.value)
    idx = -1
    if (dir === 1) {
      for (let i = 0; i < targets.length; i++) {
        if (targets[i]! >= curRow) { idx = i; break }
      }
    } else {
      for (let i = targets.length - 1; i >= 0; i--) {
        if (targets[i]! <= curRow) { idx = i; break }
      }
    }
    if (idx < 0) idx = dir === 1 ? 0 : targets.length - 1
  }
  hitIndex.value = idx
  scrollToIndex(targets[idx]!)
}

const traces = computed(() => {
  const rows: Array<{ traceId: string; timestamp: string; isError: boolean }> = []
  for (const l of props.lines) {
    const tid = resolveTraceId(l)
    if (tid) rows.push({ traceId: tid, timestamp: l.timestamp, isError: isErrorSeverity(l.severity) })
  }
  return summarizeTraces(rows, 50)
})
const tracePanelOpen = ref(false)

/**
 * 模式聚类：把当前可见行压成模板（最多显示 12 条）。
 *
 * 与 trace 面板同一条理由 —— 它答的是另一个问题：trace 说「哪些请求链路有
 * 问题」，模式说「这个工作负载在反复说什么」。
 */
const patternPanelOpen = ref(false)
const patternResult = computed(() =>
  clusterPatterns(props.lines.map((l) => ({
    content: l.content, severity: l.severity, timestamp: l.timestamp,
  })), 12))

/** 跳到这一类的第一行。 */
function pickPattern(p: LogPattern): void {
  if (p.firstIndex >= 0) scrollToLine(p.firstIndex)
}

/** 把模板的固定片段变成一个「只看这一类 / 排除这一类」的查询条件。 */
function filterPattern(p: LogPattern, exclude: boolean): void {
  emit('filterPattern', p.template, exclude)
}

const errorIndices = computed(() => {
  const out: number[] = []
  for (let i = 0; i < props.lines.length; i++) {
    if (isErrorSeverity(props.lines[i]!.severity)) out.push(i)
  }
  return out
})

/** 「下一个」光标：当前激活的错误行（初始为当前视图第一个 ERROR，随跳转移动）。 */
const errorCursor = ref(-1)
const activeErrorIdx = computed(() => (
  errorCursor.value >= 0 && errorIndices.value.includes(errorCursor.value)
    ? errorCursor.value
    : (errorIndices.value[0] ?? -1)
))

/**
 * 下一个/上一个错误：以**当前激活光标**为基准环绕，而不是每次重新用
 * scrollTop 找「大于当前屏第一行」—— 那会让重复按 next 永远停在同一个
 * 错误上（光标在首行且该行仍在视口时滚不动，下一次又选中它）。
 */
function jumpError(dir: 1 | -1): void {
  const idxs = errorIndices.value
  if (!idxs.length) {
    errorCursor.value = -1
    return
  }
  const currentPos = idxs.indexOf(activeErrorIdx.value)
  const base = currentPos >= 0 ? currentPos : (dir === 1 ? -1 : 0)
  const nextPos = (base + dir + idxs.length) % idxs.length
  const target = idxs[nextPos]!
  errorCursor.value = target
  scrollToIndex(target)
}
const errorPositionLabel = computed(() => {
  if (!errorIndices.value.length) return '0/0'
  const p = errorIndices.value.indexOf(activeErrorIdx.value)
  const pos = p >= 0 ? p + 1 : 1
  return `${formatNumber(pos)}/${formatNumber(errorIndices.value.length)}`
})
watch(errorIndices, () => { errorCursor.value = -1 })

function scrollToIndex(index: number): void {
  const el = scroller.value
  if (!el || index < 0) return
  const top = index * rowHeight.value
  const bottom = top + rowHeight.value
  const viewTop = el.scrollTop
  const viewBottom = viewTop + el.clientHeight
  if (top < viewTop + rowHeight.value) {
    el.scrollTop = Math.max(0, top - rowHeight.value)
  } else if (bottom > viewBottom - rowHeight.value) {
    el.scrollTop = bottom - el.clientHeight + rowHeight.value * 2
  }
  scrollTop.value = el.scrollTop
}

/**
 * 直方图点一个时间桶 → 跳到那一桶的第一行。
 *
 * 把目标留在视口**上方留一行**（同 `scrollToIndex`）：贴顶的一行读起来像被
 * 裁掉了上半行，而读者是从图表跳过来的，他需要一眼确认「就是这一段」。
 */
function scrollToLine(index: number): void {
  const el = scroller.value
  if (!el || index < 0) return
  const top = index * rowHeight.value
  el.scrollTop = Math.max(0, top - rowHeight.value)
  scrollTop.value = el.scrollTop
}

const detailKey = ref<string | null>(null)
/** 详情那一行在 `props.lines` 里的下标（-1 = 没有 / 已被筛选挤掉）。 */
const detailIndex = computed(() => {
  const key = detailKey.value
  if (!key) return -1
  for (let i = 0; i < props.lines.length; i++) {
    if (stageLineKey(props.lines[i]!, i) === key) return i
  }
  return -1
})
const detailItem = computed<DecoratedStageLine | null>(() => {
  const i = detailIndex.value
  if (i < 0) return null
  return decorateStageLine(props.lines[i]!, i, resolveTraceId(props.lines[i]!))
})

/**
 * 详情那一行前后的相邻行（同一条轴上，跨副本）。
 *
 * 上下文是「grep -C」那件事：报错行本身不说明谁在连谁，它前后那几行才说明。
 */
const detailContext = computed(() => {
  const i = detailIndex.value
  if (i < 0) return { before: [], after: [], index: -1 }
  return contextAround(props.lines, i, DEFAULT_CONTEXT_RADIUS)
})

const detailBefore = computed(() => detailContext.value.before.map(toContextLine))
const detailAfter = computed(() => detailContext.value.after.map(toContextLine))

function toContextLine(l: AggregatedLineOut) {
  return {
    timestamp: l.timestamp,
    pod: l.pod,
    container: l.container,
    severity: l.severity,
    content: l.content,
  }
}
const anchorLine = ref<AggregatedLineOut | null>(null)

const orderedSelected = computed(() =>
  orderStageSelection(props.lines, props.selectedLines))

function toggleSelect(): void {
  if (!orderedSelected.value.length) return
  emit('analyzeSelection', orderedSelected.value)
}

function clearSelection(): void {
  emit('update:selectedLines', new Set())
  anchorLine.value = null
}

function onRowClick(e: MouseEvent, d: DecoratedStageLine, index: number): void {
  if (e.shiftKey) {
    e.preventDefault()
    const next = rangeSelectStage(
      props.lines, anchorLine.value ?? props.lines[Math.max(0, index - 1)] ?? d.line, d.line)
    emit('update:selectedLines', next)
    return
  }
  if (e.metaKey || e.ctrlKey) {
    e.preventDefault()
    emit('update:selectedLines', toggleStageLine(props.selectedLines, d.line))
    anchorLine.value = d.line
    return
  }
  detailKey.value = detailKey.value === d.key ? null : d.key
}

function moveSelection(dir: 1 | -1): void {
  const len = props.lines.length
  if (!len) {
    detailKey.value = null
    return
  }
  let i = -1
  for (let k = 0; k < len; k++) {
    if (stageLineKey(props.lines[k]!, k) === detailKey.value) { i = k; break }
  }
  const nextIdx = i < 0 ? 0 : Math.max(0, Math.min(len - 1, i + dir))
  detailKey.value = stageLineKey(props.lines[nextIdx]!, nextIdx)
  scrollToIndex(nextIdx)
}

function onKeydown(e: KeyboardEvent): void {
  if (e.defaultPrevented) return
  const tag = (e.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || (e.target as HTMLElement | null)?.isContentEditable) return
  if (e.key === 'ArrowDown' || e.key === 'j') {
    e.preventDefault()
    moveSelection(1)
  } else if (e.key === 'ArrowUp' || e.key === 'k') {
    e.preventDefault()
    moveSelection(-1)
  } else if (e.key === 'Escape' && detailKey.value) {
    detailKey.value = null
  }
}

function acuityClass(sev: string): string {
  return severityAcuityClass(sev)
}

function sevLabel(sev: string): string {
  return isUnknownSeverity(sev) ? '' : sev.toUpperCase()
}

function barClass(sev: string): string {
  const s = sev.toLowerCase()
  if (s === 'error' || s === 'err' || s === 'critical' || s === 'fatal') return 'bg-error'
  if (s === 'warn' || s === 'warning') return 'bg-warning'
  return ''
}

/**
 * 跨午夜 / 跨天的时间显示：轴首尾日期不同或行日期与最新行不同时加 MM-DD，
 * 不把三天前的 03:12:44 伪装成今天的 03:12:44。
 */
const spanDays = computed(() => {
  if (props.lines.length < 2) return false
  const first = dayKey(props.lines[0]!.timestamp)
  const last = dayKey(props.lines[props.lines.length - 1]!.timestamp)
  return first !== last
})
function dayKey(ts: string): string {
  const d = new Date(ts)
  return Number.isNaN(d.getTime()) ? ts.slice(0, 10) : `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`
}
function fmtTime(ts: string): string {
  const d = new Date(ts)
  if (Number.isNaN(d.getTime())) return ts
  const hhmmss = d.toLocaleTimeString(currentLocale(), { hour12: false })
  const showDate = spanDays.value || d.toDateString() !== new Date().toDateString()
  if (!showDate) return hhmmss
  const md = `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  return `${md} ${hhmmss}`
}

// 引用跳转：监听递增序号 + immediate（舞台被筛空卸载后重挂、2.6s 内重复点同一行都能定位）。
watch(() => props.citedSeq, () => {
  const key = props.citedKey
  if (!key) return
  const i = props.lines.findIndex((l) => stageCiteKey(l) === key)
  if (i >= 0) {
    detailKey.value = stageLineKey(props.lines[i]!, i)
    void nextTick(() => {
      scrollToIndex(i)
      // 若目标行原本就在 DOM 中，再用原生 scrollIntoView 精修像素对齐。
      const rowEl = scroller.value?.querySelector(`tr[data-cite-key="${CSS.escape(key)}"]`) as HTMLElement | null
      rowEl?.scrollIntoView?.({ block: 'nearest' })
    })
  }
}, { immediate: true })
watch(() => props.citedKey, (key) => {
  if (!key) return
  const i = props.lines.findIndex((l) => stageCiteKey(l) === key)
  if (i >= 0) {
    detailKey.value = stageLineKey(props.lines[i]!, i)
    void nextTick(() => scrollToIndex(i))
  }
})

defineExpose({ jumpError, jumpToHit, moveSelection, scrollToLine })
</script>

<template>
  <div
    class="agg-stage rounded-card border border-border bg-card overflow-hidden focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    tabindex="0"
    role="region"
    :aria-label="t('aggregatedLogs.stageRegionLabel')"
    @keydown="onKeydown"
  >
    <!-- 舞台顶栏：trace 面板开关、错误跳转、命中跳转、操作提示 -->
    <div class="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-border bg-card text-xs">
      <button
        type="button"
        class="inline-flex items-center gap-1.5 min-h-7 px-2 rounded-md border border-border text-muted-foreground hover:text-foreground hover:bg-state-hover transition-colors ease-app dur-fast focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        :aria-pressed="tracePanelOpen"
        :aria-expanded="tracePanelOpen"
        aria-controls="agg-trace-panel"
        @click="tracePanelOpen = !tracePanelOpen"
      >
        <Layers :size="14" :stroke-width="1.75" aria-hidden="true" />
        <span>{{ t('aggregatedLogs.tracePanelTitle') }}</span>
        <span class="tabular-nums text-foreground">{{ traces.length }}</span>
      </button>

      <button
        type="button"
        class="inline-flex items-center gap-1.5 min-h-7 px-2 rounded-md border border-border text-muted-foreground hover:text-foreground hover:bg-state-hover transition-colors ease-app dur-fast focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        :aria-pressed="patternPanelOpen"
        :aria-expanded="patternPanelOpen"
        aria-controls="agg-pattern-panel"
        @click="patternPanelOpen = !patternPanelOpen"
      >
        <Layers :size="14" :stroke-width="1.75" aria-hidden="true" />
        <span>{{ t('aggregatedLogs.patternPanelTitle') }}</span>
        <span class="tabular-nums text-foreground">{{ patternResult.total }}</span>
      </button>

      <div class="inline-flex items-center rounded-md border border-border" role="group" :aria-label="t('aggregatedLogs.traceJumpGroup')">
        <button
          type="button"
          class="inline-flex items-center justify-center min-h-7 w-8 rounded-l-md text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('aggregatedLogs.jumpPrevError')"
          :title="t('aggregatedLogs.jumpPrevError')"
          :disabled="!errorIndices.length"
          @click="jumpError(-1)"
        >
          <ChevronUp :size="14" :stroke-width="2" aria-hidden="true" />
        </button>
        <span class="px-2 text-xs tabular-nums text-muted-foreground border-x border-border">
          {{ errorPositionLabel }}
        </span>
        <button
          type="button"
          class="inline-flex items-center justify-center min-h-7 w-8 rounded-r-md text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('aggregatedLogs.jumpNextError')"
          :title="t('aggregatedLogs.jumpNextError')"
          :disabled="!errorIndices.length"
          @click="jumpError(1)"
        >
          <ChevronDown :size="14" :stroke-width="2" aria-hidden="true" />
        </button>
      </div>

      <!-- 搜索命中计数 n/N + 逐命中跳转（与日志面板同一套按钮/文案）。 -->
      <div
        v-if="hitTargets.length"
        class="inline-flex items-center gap-0.5 shrink-0"
        role="status"
        :aria-label="t('log.hitCounter', { n: hitIndex >= 0 ? hitIndex + 1 : 0, total: hitTargets.length })"
      >
        <button
          type="button"
          class="inline-flex items-center justify-center min-h-6 min-w-6 rounded-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('log.hitPrev')"
          :title="t('log.hitPrev')"
          @click="jumpToHit(-1)"
        >
          <ChevronUp :size="12" :stroke-width="2" aria-hidden="true" />
        </button>
        <span class="text-xs tabular-nums text-muted-foreground min-w-[2.75rem] text-center">
          {{ hitIndex >= 0 ? hitIndex + 1 : '–' }}/{{ formatNumber(hitTargets.length) }}
        </span>
        <button
          type="button"
          class="inline-flex items-center justify-center min-h-6 min-w-6 rounded-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('log.hitNext')"
          :title="t('log.hitNext')"
          @click="jumpToHit(1)"
        >
          <ChevronDown :size="12" :stroke-width="2" aria-hidden="true" />
        </button>
      </div>

      <span class="text-xs text-muted-foreground hidden xl:inline">{{ t('aggregatedLogs.stageHint') }}</span>

      <div v-if="orderedSelected.length" class="ml-auto flex items-center gap-2">
        <span class="text-xs text-foreground tabular-nums" role="status">
          {{ t('aggregatedLogs.selectedSummary', { n: formatNumber(orderedSelected.length) }) }}
        </span>
        <button
          type="button"
          class="inline-flex items-center min-h-7 px-2.5 rounded-md bg-foreground text-background dark:bg-accent dark:text-accent-foreground text-xs font-medium transition-colors ease-app dur-fast focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          @click="toggleSelect"
        >
          {{ t('aggregatedLogs.aiAnalyzeSelected') }}
        </button>
        <button
          type="button"
          class="inline-flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="t('aggregatedLogs.clearSelection')"
          :title="t('aggregatedLogs.clearSelection')"
          @click="clearSelection"
        >
          <X :size="14" :stroke-width="2" aria-hidden="true" />
        </button>
      </div>
    </div>

    <!-- Trace 抽屉板（按需展开，不挤占常态日志视野） -->
    <div
      v-if="tracePanelOpen"
      id="agg-trace-panel"
      class="border-b border-border bg-background px-3 py-2 max-h-48 overflow-auto"
    >
      <TraceList v-if="traces.length" :traces="traces" @select="(id) => emit('filterTrace', id)" />
      <p v-else class="py-2 text-xs text-muted-foreground">{{ t('aggregatedLogs.tracePanelEmpty') }}</p>
    </div>

    <!-- 模式抽屉板：把当前可见行压成模板（各出现多少次、哪一类在报错）。 -->
    <div
      v-if="patternPanelOpen"
      id="agg-pattern-panel"
      class="border-b border-border bg-background px-3 py-2 max-h-64 overflow-auto"
    >
      <LogPatterns
        v-if="patternResult.patterns.length"
        :patterns="patternResult.patterns"
        :total="patternResult.total"
        @pick="pickPattern"
        @include="(p) => filterPattern(p, false)"
        @exclude="(p) => filterPattern(p, true)"
      />
      <p v-else class="py-2 text-xs text-muted-foreground">{{ t('aggregatedLogs.patternPanelEmpty') }}</p>
    </div>

    <!-- 数据表面：实心 bg-background，固定表头 + 窗口化 tbody -->
    <div
      ref="scroller"
      class="log-scroll max-h-[68dvh] overflow-auto bg-background"
      @scroll.passive="onScroll"
    >
      <table class="w-full border-collapse text-xs font-mono table-fixed">
        <colgroup>
          <col class="w-[10.5rem]" />
          <col class="w-[18rem]" />
          <col />
        </colgroup>
        <thead class="sticky top-0 z-20 bg-muted/95 backdrop-blur-sm border-b border-border text-left text-xs text-muted-foreground font-sans">
          <tr class="h-8">
            <th scope="col" class="px-2 font-medium">{{ t('aggregatedLogs.timeColumn') }}</th>
            <th scope="col" class="px-2 font-medium">{{ t('aggregatedLogs.podLabel') }} / {{ t('log.container') }}</th>
            <th scope="col" class="px-2 font-medium">{{ t('aggregatedLogs.contentColumn') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="win.topPad > 0" aria-hidden="true">
            <td colspan="3" class="p-0" :style="{ height: `${win.topPad}px` }"></td>
          </tr>
          <tr
            v-for="d in windowed"
            :key="d.key"
            :data-cite-key="stageCiteKey(d.line)"
            :data-line-index="d.idx"
            :class="[
              'h-8 border-t border-border/60 select-none cursor-default align-middle',
              d.key === detailKey ? 'sel-row' : '',
              citedKey === stageCiteKey(d.line) ? 'cite-row' : '',
              // 多选中的行走 `.sel-row`，与单 Pod 面板同一枚 token：
              // 裸 `bg-info/10` 不挂 main.css 里那条「亮色行内把状态 / ANSI
              // 变量加深一档」的规则，亮色主题下 warning / error 文字跌破 AA。
              props.selectedLines.has(d.line) && d.key !== detailKey ? 'sel-row' : '',
              d.idx === activeErrorIdx && d.key !== detailKey ? 'lamp-row' : '',
            ]"
            @click="onRowClick($event, d, d.idx)"
          >
            <td class="px-2 py-0 whitespace-nowrap relative">
              <!-- 左侧严重度色轨：3px，编码行严重度 -->
              <span
                v-if="barClass(d.line.severity)"
                class="absolute left-0 top-0 bottom-0 w-[3px]"
                :class="barClass(d.line.severity)"
                aria-hidden="true"
              />
              <!-- 灯光光标：当前错误光标 -->
              <span
                v-if="d.idx === activeErrorIdx"
                class="next-cursor"
                aria-hidden="true"
              />
              <span class="inline-flex items-center gap-1.5 pl-1 text-muted-foreground tabular-nums">
                <!-- trace 色条：点击只看同一条链路（24×24 触控目标） -->
                <button
                  v-if="d.traceId"
                  type="button"
                  class="inline-flex items-center justify-center size-6 shrink-0 rounded-sm hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  :title="t('log.filterTraceTitle', { traceId: d.traceId })"
                  :aria-label="t('log.filterTraceLabel', { traceId: d.traceId })"
                  @click.stop="emit('filterTrace', d.traceId!)"
                >
                  <span
                    class="block w-[3px] h-3.5 rounded-full"
                    :style="{ background: traceIdColor(d.traceId) }"
                    aria-hidden="true"
                  />
                </button>
                <span class="text-muted-foreground">{{ fmtTime(d.line.timestamp) }}</span>
              </span>
            </td>
            <td class="px-2 py-0 whitespace-nowrap overflow-hidden text-ellipsis text-foreground">
              <span class="text-foreground font-medium">{{ d.line.pod }}</span><span class="text-muted-foreground">/{{ d.line.container }}</span>
            </td>
            <td class="px-2 py-0 whitespace-nowrap overflow-hidden text-ellipsis">
              <span class="inline-flex items-center gap-1.5 mr-2 align-middle">
                <span class="acuity-cell" :class="acuityClass(d.line.severity)" aria-hidden="true" />
                <span
                  v-if="sevLabel(d.line.severity)"
                  class="font-sans text-xs font-medium tracking-wide"
                  :class="d.line.severity.toLowerCase().startsWith('err') || ['fatal','critical','alert','emergency'].includes(d.line.severity.toLowerCase()) ? 'text-error' : d.line.severity.toLowerCase().startsWith('warn') ? 'text-warning' : 'text-muted-foreground'"
                >{{ sevLabel(d.line.severity) }}</span>
              </span>
              <span class="text-foreground align-middle">
                <span v-for="(sp, si) in d.segParts" :key="si" :class="sp.cls"><template v-for="(part, pi) in sp.parts" :key="pi"><mark v-if="part.hit" class="hit-mark">{{ part.text }}</mark><template v-else>{{ part.text }}</template></template></span>
              </span>
              <span v-if="d.summary && d.summary.fields.length" class="ml-2 inline-flex items-center gap-1.5 font-sans align-middle">
                <span
                  v-for="f in d.summary.fields"
                  :key="f.key"
                  class="inline-flex items-center rounded-sm bg-muted px-1.5 py-0.5 text-xs text-muted-foreground"
                >
                  <span class="text-info">{{ f.key }}</span><span>=</span><span class="text-foreground">{{ f.value }}</span>
                </span>
              </span>
            </td>
          </tr>
          <tr v-if="win.bottomPad > 0" aria-hidden="true">
            <td colspan="3" class="p-0" :style="{ height: `${win.bottomPad}px` }"></td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 行详情抽屉条：完整原文、复制、按此 Pod/容器过滤 -->
    <LogStageDetail
      v-if="detailItem"
      :timestamp="detailItem.line.timestamp"
      :pod="detailItem.line.pod"
      :container="detailItem.line.container"
      :severity="detailItem.line.severity"
      :content="detailItem.plain"
      :before="detailBefore"
      :after="detailAfter"
      @close="detailKey = null"
      @filter-attribution="(pod, container) => { emit('filterAttribution', pod, container); detailKey = null }"
      @filter-field="(key, value, exclude) => emit('filterField', key, value, exclude)"
    />
  </div>
</template>
