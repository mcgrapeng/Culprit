<script setup lang="ts">
/**
 * 日志量随时间的直方图 —— 「尖峰在哪一分钟」。
 *
 * ## 与已有那条「严重度分布条」的分工
 *
 * `LogViewer` 的 `severityStrip` 按**滚动像素**分桶，回答「错误散在屏幕的哪
 * 一段」；这一条按**时间**分桶，回答「错误集中在哪一分钟」。值班时先问的是
 * 后者 —— 所以它摆在日志区上方，点一下柱子就跳到那一刻。
 *
 * ## 为什么用 SVG 而不是一堆 div
 *
 * 一屏 40 根柱子、每根两段（总量 + 其中错误），`div` 方案要在每个桶上挂一个
 * 绝对定位的 span 再写内联高度。SVG 一个 `<rect>` 就是一根柱子，视图层不需要
 * 任何布局计算，且缩放时不抖。它也没有图片、没有外部资源、没有脚本。
 *
 * ## 可访问性
 *
 * 一整排柱子对读屏是噪音，所以只报**一句话**：这一段的量级、尖峰位置、
 * 有没有错误。容器是 `role="img"` + `aria-label`，柱子本身 `aria-hidden`。
 * 点柱子跳转是鼠标操作，键盘用户走日志区自己的 n/N 与错误跳转（同一批入口）。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  bucketHeight,
  errorShare,
  type TimeBucket,
  type TimeHistogram,
} from '@/lib/logHistogram'

const props = withDefaults(defineProps<{
  histogram: TimeHistogram
  /** 当前高亮的桶（跟随滚动位置），-1 = 没有。 */
  activeBucket?: number
  /** 高度（px）。 */
  height?: number
}>(), { activeBucket: -1, height: 44 })

const emit = defineEmits<{
  /** 读者点了第 `index` 个桶，要求跳到那一刻。 */
  pick: [index: number]
}>()

const { t } = useI18n()

const WIDTH = 1000

const maxCount = computed(() =>
  props.histogram.buckets.reduce((m, b) => (b.count > m ? b.count : m), 0))

const errorTotal = computed(() =>
  props.histogram.buckets.reduce((s, b) => s + b.errors, 0))

interface Bar { x: number; w: number; h: number; full: number; errH: number; index: number; count: number }

const bars = computed<Bar[]>(() => {
  const bs = props.histogram.buckets
  const n = bs.length
  if (!n) return []
  const step = WIDTH / n
  // 柱宽留一点缝：相邻三根柱子的高度不同时，无缝隙的一排会被读成一条变形的
  // 折线，而不是「每根柱是一个时间桶」。
  const barW = Math.max(1, step * 0.78)
  const max = maxCount.value
  const out: Bar[] = []
  for (let i = 0; i < n; i++) {
    const b = bs[i]!
    const ratio = bucketHeight(b, max)
    const full = ratio * props.height
    out.push({
      x: i * step + (step - barW) / 2,
      w: barW,
      h: ratio,
      full,
      errH: full * errorShare(b),
      index: i,
      count: b.count,
    })
  }
  return out
})

/** 一句给读屏的摘要：量级、尖峰、错误数。 */
const summary = computed(() => {
  const bs = props.histogram.buckets
  if (!bs.length) return t('log.histogramEmpty')
  const peak = bs.reduce((best, b) => (b.count > best.count ? best : b), bs[0]!)
  // 错误数**不是**每次都有：后端分桶统计数不出它（级别字段名没有统一
  // 约定，按级别分组就得知道写在哪个字段里）。那种情况下一个字都不提 ——
  // 报「错误 0 行」是说谎（那不是「没有错误」，是「没算」）。
  if (!props.histogram.errorsKnown) {
    return t('log.histogramSummaryNoErrors', {
      total: maxCount.value,
      peak: peak.count,
    })
  }
  if (props.histogram.unparsed > 0) {
    return t('log.histogramSummaryUnparsed', {
      total: maxCount.value,
      errors: errorTotal.value,
      peak: peak.count,
      unparsed: props.histogram.unparsed,
    })
  }
  return t('log.histogramSummary', {
    total: maxCount.value,
    errors: errorTotal.value,
    peak: peak.count,
  })
})

function onPick(i: number) {
  emit('pick', i)
}
</script>

<template>
  <div
    class="flex items-stretch gap-2 px-3 py-1.5 border-b border-border bg-background shrink-0"
  >
    <span class="text-xs text-muted-foreground shrink-0 self-center tabular-nums">
      {{ t('log.histogramLabel') }}
    </span>
    <div
      class="relative min-w-0 flex-1"
      :style="{ height: `${height}px` }"
      role="img"
      :aria-label="summary"
    >
      <svg
        class="absolute inset-0 w-full h-full"
        :viewBox="`0 0 ${WIDTH} ${height}`"
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        <g v-for="b in bars" :key="b.index">
          <rect
            :x="b.x"
            :y="height - b.full"
            :width="b.w"
            :height="b.full"
            :class="b.index === activeBucket ? 'fill-foreground' : 'fill-muted-foreground'"
            :data-histogram-bucket="b.index"
            class="cursor-pointer"
            @click="onPick(b.index)"
          />
          <!-- 桶内错误部分：从柱底向上叠一段。总量为零的桶不画。 -->
          <rect
            v-if="b.errH > 0"
            :x="b.x"
            :y="height - b.errH"
            :width="b.w"
            :height="b.errH"
            class="fill-error pointer-events-none"
          />
        </g>
      </svg>
    </div>
  </div>
</template>
