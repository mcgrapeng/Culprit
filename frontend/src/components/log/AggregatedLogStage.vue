<script setup lang="ts">
/**
 * 聚合日志舞台 —— 窗口化渲染（行高跟随根字号）、trace 色轨与列表、严重度实心格、
 * ANSI（无 v-html）、JSON 摘要、多选分析与行详情抽屉。
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ChevronUp, ChevronDown, Layers, X } from '@lucide/vue'
import type { AggregatedLineOut } from '@/api/types'
import { useLogSeverityCounts, isUnknownSeverity } from '@/composables/useLogSeverityCounts'
import { summarizeTraces, traceIdColor } from '@/lib/traceList'
import {
  STAGE_ROW_HEIGHT,
  decorateStageLines,
  orderStageSelection,
  rangeSelectStage,
  stageWindow,
  toggleStageLine,
  type DecoratedStageLine,
} from '@/lib/aggregatedStage'
import { currentLocale, cn, formatNumber } from '@/lib/utils'
import TraceList from './TraceList.vue'
import LogStageDetail from './LogStageDetail.vue'

const props = defineProps<{
  lines: readonly AggregatedLineOut[]
  citedKey: string | null
  /** 每次引用请求递增，保证重挂舞台或 2.6s 内重复点同一行都能重新定位。 */
  citedSeq?: number
  /** 已在搜索框中生效的查询（用来只给 text 条件做简单提示，不强行拼 HTML）。 */
  selectedLines: ReadonlySet<AggregatedLineOut>
}>()

const emit = defineEmits<{
  'update:selectedLines': [value: Set<AggregatedLineOut>]
  filterTrace: [traceId: string]
  filterAttribution: [pod: string, container: string]
  analyzeSelection: [lines: AggregatedLineOut[]]
}>()

const { t } = useI18n()

function attributedLine(l: AggregatedLineOut): string {
  return `[${l.pod}/${l.container}] ${l.content}`
}

const decorated = computed(() => decorateStageLines(props.lines))
const decoratedByLine = computed(() => {
  const m = new Map<AggregatedLineOut, DecoratedStageLine>()
  for (const d of decorated.value) m.set(d.line, d)
  return m
})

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
  stageWindow(decorated.value.length, scrollTop.value, viewportHeight.value, rowHeight.value, 12))

const windowed = computed(() =>
  decorated.value.slice(win.value.start, win.value.end).map((d, offset) => ({
    ...d,
    idx: win.value.start + offset,
  })))

function onScroll(): void {
  scrollTop.value = scroller.value?.scrollTop ?? 0
}

// 切筛选/换目标时，若滚动位置超出新列表长度，夹回合法范围。
watch(() => decorated.value.length, () => {
  void nextTick(() => {
    if (!scroller.value) return
    const maxTop = Math.max(0, decorated.value.length * rowHeight.value - scroller.value.clientHeight)
    if (scroller.value.scrollTop > maxTop) {
      scroller.value.scrollTop = maxTop
      scrollTop.value = maxTop
    }
  })
})

const traces = computed(() => summarizeTraces(
  decorated.value
    .filter((d) => d.traceId !== null)
    .map((d) => ({
      traceId: d.traceId!,
      timestamp: d.line.timestamp,
      isError: (d.line.severity || '').toLowerCase() === 'error'
        || ['fatal', 'critical', 'err'].includes((d.line.severity || '').toLowerCase()),
    })),
  50,
))
const tracePanelOpen = ref(false)

const errorIndices = computed(() => {
  const out: number[] = []
  for (let i = 0; i < decorated.value.length; i++) {
    const s = (decorated.value[i].line.severity || '').toLowerCase()
    if (s === 'error' || s === 'err' || s === 'critical' || s === 'fatal' || s === 'alert' || s === 'emergency') {
      out.push(i)
    }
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

function jumpError(dir: 1 | -1): void {
  const idxs = errorIndices.value
  if (!idxs.length) return
  const curRow = Math.floor(scrollTop.value / rowHeight.value)
  let target = dir === 1 ? idxs[0] : idxs[idxs.length - 1]
  if (dir === 1) {
    for (const i of idxs) {
      if (i > curRow + 1) { target = i; break }
    }
  } else {
    for (let k = idxs.length - 1; k >= 0; k--) {
      if (idxs[k] < curRow - 1) { target = idxs[k]; break }
    }
  }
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

const detailKey = ref<string | null>(null)
const detailItem = computed<DecoratedStageLine | null>(() =>
  decorated.value.find((d) => d.key === detailKey.value) ?? null)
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

function onKeydown(e: KeyboardEvent): void {
  const tag = (e.target as HTMLElement | null)?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || (e.target as HTMLElement | null)?.isContentEditable) return
  if (e.key === 'ArrowDown' || e.key === 'j') {
    e.preventDefault()
    const i = decorated.value.findIndex((d) => d.key === detailKey.value)
    const nextIdx = i < 0 ? 0 : Math.min(decorated.value.length - 1, i + 1)
    detailKey.value = decorated.value[nextIdx]?.key ?? null
    scrollToIndex(nextIdx)
  } else if (e.key === 'ArrowUp' || e.key === 'k') {
    e.preventDefault()
    const i = decorated.value.findIndex((d) => d.key === detailKey.value)
    const nextIdx = i < 0 ? 0 : Math.max(0, i - 1)
    detailKey.value = decorated.value[nextIdx]?.key ?? null
    scrollToIndex(nextIdx)
  } else if (e.key === 'Escape' && detailKey.value) {
    detailKey.value = null
  }
}

function acuityClass(sev: string): string {
  const s = sev.toLowerCase()
  if (s === 'error' || s === 'err' || s === 'critical' || s === 'fatal' || s === 'alert' || s === 'emergency') return 'bg-error'
  if (s === 'warn' || s === 'warning') return 'bg-warning'
  if (isUnknownSeverity(s)) return 'bg-muted-foreground/40'
  return 'bg-success'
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
  if (decorated.value.length < 2) return false
  const first = dayKey(decorated.value[0].line.timestamp)
  const last = dayKey(decorated.value[decorated.value.length - 1].line.timestamp)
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
  const i = decorated.value.findIndex((d) => attributedLine(d.line) === key)
  if (i >= 0) {
    detailKey.value = decorated.value[i].key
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
  const i = decorated.value.findIndex((d) => attributedLine(d.line) === key)
  if (i >= 0) {
    detailKey.value = decorated.value[i].key
    void nextTick(() => scrollToIndex(i))
  }
})
</script>

<template>
  <div
    class="agg-stage rounded-card border border-border bg-card overflow-hidden"
    tabindex="0"
    role="region"
    :aria-label="t('aggregatedLogs.stageRegionLabel')"
    @keydown="onKeydown"
  >
    <!-- 舞台顶栏：trace 面板开关、错误跳转、操作提示 -->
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

    <!-- 数据表面：实心 bg-background，固定表头 + 窗口化 tbody -->
    <div
      ref="scroller"
      class="log-scroll max-h-[68vh] overflow-auto bg-background"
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
            v-for="(d, offset) in windowed"
            :key="d.key"
            :data-cite-key="attributedLine(d.line)"
            :data-line-index="d.idx"
            :class="[
              'h-8 border-t border-border/60 select-none cursor-default align-middle',
              d.key === detailKey ? 'sel-row' : '',
              citedKey === attributedLine(d.line) ? 'cite-row' : '',
              props.selectedLines.has(d.line) && d.key !== detailKey ? 'bg-info/10' : '',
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
              <!-- 灯光光标：当前视图第一个 ERROR -->
              <span
                v-if="d.idx === activeErrorIdx"
                class="next-cursor"
                aria-hidden="true"
              />
              <span class="inline-flex items-center gap-1.5 pl-1 text-muted-foreground tabular-nums">
                <!-- trace 色条：点击只看同一条链路 -->
                <button
                  v-if="d.traceId"
                  type="button"
                  class="inline-flex items-center justify-center w-3 h-5 -my-1 shrink-0 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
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
                <template v-for="(seg, si) in d.segments" :key="si"><span :class="seg.cls">{{ seg.text }}</span></template>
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
      @close="detailKey = null"
      @filter-attribution="(pod, container) => { emit('filterAttribution', pod, container); detailKey = null }"
    />
  </div>
</template>
