<script setup lang="ts">
/**
 * 资源用量的条形图。
 *
 * ## 为什么用 uPlot
 *
 * 仓库里有三处**书面理由**拒绝图表库（`TimelineDensityStrip.vue`、
 * `PhaseBar.vue`、`RestartList.vue`）—— 那三处画的都是「一堆矩形 + 语义色」，
 * 读者要比较的是**形状**，而它们要比较的东西恰好是「哪个矩形更高」。
 *
 * 这里不一样：用量是一个**有量纲的连续数值**（0.5 核与 1.2 核的差别是
 * 一个比例，不是两个高度），读者要读的是**刻度**。手绘一根条要给不出刻度。
 * uPlot 给刻度、给轴、给零基线。
 *
 * ## 为什么是横条不是竖柱
 *
 * 类目名是节点名 / 容器名（`node-a`、`istio-proxy`）—— 横条的类目名在
 * 左侧读得出来，竖柱的类目名要斜着看或旋转。
 *
 * ## 颜色：信息蓝，不是状态色
 *
 * **Signal Rule**（DESIGN.md）：状态色只用于表达状态。CPU 用量高**不是**
 * 「坏了」—— 一个 CPU 跑满但一切正常的 Pod 不是故障。所以这里走信息蓝
 * 一族，与 `TimelineDensityStrip` 的选择同源：数值是数据，不是信号。
 *
 * ## 读不到时
 *
 * 组件本身不处理「读不到」—— 那是调用方的事（它知道自己有没有数据）。
 * 数据为空时画一根空的轴，读屏读到的是「没有数据」。
 *
 * ## 无障碍
 *
 * canvas 里的文字读屏读不到 —— 所以容器是 `role="img"` + 概括性的
 * `aria-label`（与 `LogHistogram` / `TimelineDensityStrip` 同一个做法），
 * 图形本身 `aria-hidden`。`aria-label` 里逐类目写出每个维度的值与限额，
 * 所以读屏的人拿到的是**数字**，不是「有一张图」。
 */
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import uPlot from 'uplot'
import 'uplot/dist/uPlot.min.css'

const { t } = useI18n()

export interface UsageSeries {
  /** 系列的键 —— **同时是 scale key 与图例文案**。 */
  key: string
  /** 类目名（节点名 / 容器名）。 */
  label: string
  /** 这个类目在这一系列上的数值。null = 读不到。 */
  value: number | null
  /** 数值上限（限额 / 可分配量）。null = 没有上限或读不到。 */
  limit: number | null
}

const props = withDefaults(defineProps<{
  series: UsageSeries[]
  /** 数值单位的格式化函数（核 / 字节）。接受 null —— 轴上的刻度不会是 null，
   *  但读不到的类目在数据里是 null，格式化器要能接住。 */
  formatValue: (value: number | null | undefined) => string
  /** 读屏用的整体描述。 */
  chartLabel: string
  height?: number
}>(), {
  height: 160,
})

const host = ref<HTMLDivElement | null>(null)
const chart = shallowRef<uPlot | null>(null)

/** 每个系列一行。顺序与 `series` 里的首次出现顺序一致。 */
const seriesKeys = computed(() => Array.from(new Set(props.series.map((s) => s.key))))

/**
 * 类目名（x 轴是类目轴：类目是名字，不是时间）。
 *
 * **读不到的类目在名字后面标出来。** uPlot 对 null 是「不画那根条」——
 * 而「不画」与「画一根 0 高度的条」在视觉上分不出来，读者会以为那个节点
 * 不用 CPU。名字后面加个标记，这一眼就能看出「这一格是没读到的」。
 */
const categoryLabels = computed(() => {
  const seen = new Map<string, string>()
  for (const s of props.series) {
    if (!seen.has(s.label)) seen.set(s.label, s.label)
  }
  return Array.from(seen.values()).map((label) => {
    const hasValue = props.series.some(
      (s) => s.label === label && s.value !== null,
    )
    return hasValue ? label : `${label}（${t('metrics.unreadableShort')}）`
  })
})

/**
 * uPlot 的数据。
 *
 * x 行是**类目的索引**（`AlignedData` 的 xValues 是 number[]）—— 类目名
 * 走 `axes[0].values`，那是 uPlot 给类目轴命名的方式。
 *
 * **读不到的类目是 `null`，不是 0。** 0 会画出一根零高度的条 —— 读者
 * 看到「这个节点 CPU 用了 0」，而真相是「没读到」。
 */
const data = computed<uPlot.AlignedData>(() => {
  const rows: (number | null)[][] = [categoryLabels.value.map((_, i) => i)]
  for (const key of seriesKeys.value) {
    const byLabel = new Map<string, number | null>()
    for (const s of props.series) {
      if (s.key !== key) continue
      if (!byLabel.has(s.label)) byLabel.set(s.label, s.value)
    }
    rows.push(categoryLabels.value.map((label) => byLabel.get(label) ?? null))
  }
  return rows as unknown as uPlot.AlignedData
})

/** CSS 变量 → canvas 能用的颜色。canvas 不认 `var(--x)`。 */
function cssVar(name: string): string {
  if (typeof window === 'undefined') return '#888888'
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || '#888888'
}

/** 给 hex 加 alpha（canvas 不吃 8 位 hex 的渐变叠加）。 */
function withAlpha(color: string, alpha: number): string {
  const m = color.match(/^#?([\da-f]{2})([\da-f]{2})([\da-f]{2})$/i)
  if (!m) return color
  const r = parseInt(m[1], 16)
  const g = parseInt(m[2], 16)
  const b = parseInt(m[3], 16)
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}

/**
 * 轴与刻度的配置。
 *
 * **值轴显式从 0 起**（DESIGN.md 的 The Usage Is Not A Signal Rule）：
 * 从「最小值」起会把 0.5 核画得跟 5 核一样长，而读者要回答的问题是
 * 「它占了自己额度的多少」。显式写出来而不靠 uPlot 的默认值 ——
 * auto range 的行为会随版本变，而这条规则是界面契约的一部分。
 *
 * scale 的 key 按**系列序号**命名（不跟 label 走）：label 是给人看的文案
 * （会随语言变），scale key 是给代码用的。
 */
export const USAGE_SCALES: uPlot.Scales = {
  x: { time: false },
  s0: { range: [0, null] },
  s1: { range: [0, null] },
}

function buildOptions(): uPlot.Options {
  const muted = cssVar('--muted-foreground')
  const grid = cssVar('--border')
  const info = cssVar('--info')
  const keys = seriesKeys.value

  const options: uPlot.Options = {
    width: 320,
    height: props.height,
    // 类目轴：类目是节点名 / 容器名，不是时间。值轴从 0 起 —— 见
    // `USAGE_SCALES`。
    scales: USAGE_SCALES,
    // 只有一个系列时不画 legend —— legend 会占掉一整行高度，
    // 而系列名在标题里已经说了。
    legend: { show: keys.length > 1 },
    cursor: { show: false },
    axes: [
      {
        stroke: muted,
        grid: { show: false },
        ticks: { show: false },
        // 类目名左对齐；左边距要放得下中文类目名，
        // 不够的话会切掉字。
        gap: 8,
        size: 96,
        values: (_u, _splits, _axisIdx) => categoryLabels.value,
      },
      {
        stroke: muted,
        grid: { stroke: grid, width: 1 },
        ticks: { show: false },
        size: 48,
        values: (_u, splits) => splits.map((v) => props.formatValue(v)),
      },
    ],
    series: [
      {},
      ...keys.map((key, i) => ({
        label: key,
        // scale key 按序号命名 —— 见上面 scales 那段的说明。
        scale: `s${i}`,
        stroke: info,
        fill: withAlpha(info, 0.18),
        width: 2,
        paths: uPlot.paths.bars?.({ size: [0.62, 100] }) as uPlot.Series.PathBuilder,
        points: { show: false },
      })),
    ],
  }
  return options
}

/**
 * 这个环境能不能画 canvas。
 *
 * **试画一次，而不是查方法存不存在。** jsdom 里 `HTMLCanvasElement` 有
 * `getContext` 这个方法，但它**返回 null**（没装 canvas 实现）—— 所以
 * 「方法在不在」这个检查放行了 jsdom，uPlot 随后在微任务里
 * `clearRect(null)` 崩掉（vitest 报 uncaught exception，整个 run 失败）。
 *
 * 真浏览器里 `getContext('2d')` 返回一个 context 对象。
 */
function canDrawCanvas(): boolean {
  if (typeof document === 'undefined') return false
  try {
    const probe = document.createElement('canvas')
    return probe.getContext('2d') !== null
  } catch {
    return false
  }
}

function createChart() {
  if (!host.value) return
  if (!canDrawCanvas()) {
    // 退化成「只有 aria 描述」—— 读屏用户拿到的信息一样不少，视觉用户
    // 看到的是一片空白，但那也比整页崩掉好。
    return
  }
  const instance = new uPlot(buildOptions(), data.value, host.value)
  // **第二道防线。** uPlot 拿 context 的方式与上面那次探测一样
  // （`can.getContext("2d")`），所以理论上探测通过了它就拿得到；但它
  // 在构造之后才去画第一笔，那笔在微任务里 —— 真出了意外，错误会变成
  // uncaught exception，把整个 vitest run 判失败。ctx 为空就立刻拆掉。
  if (!instance.ctx) {
    instance.destroy()
    return
  }
  chart.value = instance
  // uPlot 用自己的 px 换算 —— 容器宽度变了要告诉它。
  const ro = new ResizeObserver(() => {
    if (chart.value && host.value) {
      chart.value.setSize({ width: host.value.clientWidth, height: props.height })
    }
  })
  ro.observe(host.value)
  resizeObserver = ro
}

let resizeObserver: ResizeObserver | null = null

onMounted(createChart)

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
  chart.value?.destroy()
  chart.value = null
})

watch(
  () => [props.series, props.height] as const,
  () => {
    if (!chart.value) return
    chart.value.setData(data.value)
    chart.value.setSize({ width: host.value?.clientWidth ?? 320, height: props.height })
  },
  { deep: true },
)

/** 读屏用的逐类目描述 —— canvas 里的字读屏读不到。 */
const spoken = computed(() =>
  props.series
    .map((s) => {
      const value = s.value === null
        ? t('metrics.unreadableShort')
        : props.formatValue(s.value)
      const limit = s.limit === null ? '' : ` / ${props.formatValue(s.limit)}`
      return `${s.key} ${s.label} ${value}${limit}`
    })
    .join('；'),
)
</script>

<template>
  <div class="usage-chart" role="img" :aria-label="`${chartLabel}。${spoken}`">
    <div ref="host" class="usage-chart__canvas" aria-hidden="true"></div>
  </div>
</template>

<style scoped>
.usage-chart__canvas {
  width: 100%;
}
</style>
