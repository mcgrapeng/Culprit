<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  bucketHeights,
  bucketTimeline,
  type DensityBucket,
  type TimelineKind,
} from '@/domain/services/timelineDensity'
import type { TimelineFactOut } from '@/api/types'
import { formatNumber } from '@/lib/utils'

/**
 * 变更时间线的时间密度条。
 *
 * 手绘而不是图表库：整条东西是「几十根柱子 + 一根刻度轴」，颜色全部来自
 * 与全站同一套语义 token，零依赖。`PhaseBar.vue` 与 `RestartList.vue` 各自
 * 留了一条拒绝图表库的书面理由（后者还记着一次真实教训：bar chart 画完
 * 之后该比较的东西比不出来）—— 这里同属「一堆矩形 + 语义色」那一类。
 *
 * **它回答的是列表答不出的那个问题。** 列表按时间倒序平铺，392 条事实里
 * 「这 30 秒挤了 40 条」和「这 30 分钟只有 1 条」渲染得一样重。密度条把
 * 时间的疏密画出来，读者一眼看到哪一段出过事 —— 然后去列表里读那一段。
 *
 * ## 三类事实分色
 *
 * `event`（事件）/ `rollout`（滚动更新）/ `container_start`（容器启动）
 * 三色分开，因为它们的**含义不同**：事件是「集群报告了什么」，滚动更新是
 * 「谁换掉了谁」，容器启动是「进程起来了」。混在一根柱子里，读者就分不清
 * 「这批 Pod 是同时起的」和「这批 Pod 反复报错」。
 *
 * ## 为什么不用状态色
 *
 * Signal Rule：状态色只用于表达状态。三类事实不是三种状态（红/琥珀/绿那
 * 套是「坏了 / 要看一眼 / 稳」），所以这里走**信息蓝一族**的三个深浅加一
 * 个中性色，而不是借用红绿 —— 借用会把「有一批容器启动了」说成「稳」。
 */
const props = defineProps<{
  facts: readonly TimelineFactOut[]
  /** 已显示条数（用于说明「这是最近 N 条」）。 */
  shown: number
}>()

const { t } = useI18n()

/**
 * 三类事实各自的颜色。
 *
 * **不能是同一个蓝的三个深浅。** 最初用的是 `bg-info` / `bg-info/70` /
 * `bg-muted-foreground/50` —— 事件与发布叠在同一根柱子里，两段之间只差
 * 19/36/62 的 RGB，对比度 1.63:1，肉眼分不出哪段是事件、哪段是发布。
 * 而读者要问的正是「这批 Pod 是**事件**还是**发布**引起的」。
 *
 * 实测过几条路：
 * - **加一个新的语义色（青）** —— 那是**第三族**（既不是石墨中性，也不是
 *   状态信号），而 DESIGN.md 写死了「整个调色板只有两个家族」。
 * - **同族不同明度** —— 事件 100% vs 发布 30% 能拉到 3.4:1，但发布与容器
 *   之间只有 1.5:1（两者都落在低明度那一头）。三个色要**两两**都能分开，
 *   单靠明度做不到。
 *
 * 所以：**两个色相 + 形状。**
 * - **事件** = 信息蓝（`--info`），实心。
 * - **发布** = 中性（`--muted-foreground`），斜纹。
 * - **容器启动** = 中性（更深一档），点纹。
 *
 * 形状是**冗余线索**：读者只靠颜色分不出来时，形状能分开；而图例里每个
 * 记号都配着词，所以色盲读者读的是形状 + 词，不是颜色
 * （DESIGN.md：分段不能只靠色块区分）。
 */
const KIND_COLOR: Record<TimelineKind, string> = {
  event: 'bg-info',
  rollout: 'bg-muted-foreground/70',
  container_start: 'bg-muted-foreground/40',
}

const density = computed(() => bucketTimeline(props.facts))
const buckets = computed(() => density.value?.buckets ?? [])
const heights = computed(() => bucketHeights(buckets.value))
const stepMs = computed(() => density.value?.stepMs ?? 0)

/** 最高的那根桶 —— 图例上标出「峰值 N 条」。 */
const peak = computed(() => buckets.value.reduce((m, b) => Math.max(m, b.total), 0))

/**
 * 轴的两端：**数据的真实起止**，不是桶的起点。
 *
 * 桶是按步长对齐的，所以第一个桶的起点早于最早那条事实、最后一个桶的
 * 起点也早于最晚那条事实。拿桶起点当轴的两端会显示出一个**不存在的
 * 跨度** —— 比如数据从 01:00 到 03:00，而桶对齐到整小时后两端都显示
 * 01:00，读者看到的是「这段时间只有 1 小时」，而实际上有 2 小时。
 *
 * 这不是美观问题：这一页存在的意义就是「什么时候出的事」，报一个错的
 * 时间跨度就是关于集群的假话。
 */
const range = computed(() => {
  const times = props.facts
    .map((f) => Date.parse(f.at))
    .filter((t) => Number.isFinite(t))
  if (times.length === 0) return null
  return {
    from: new Date(Math.min(...times)).toISOString(),
    to: new Date(Math.max(...times)).toISOString(),
  }
})

/**
 * 给读屏的一句话。
 *
 * 不是「图」，是**结论**：这个时间跨度里有多少条事实、峰值多高。
 * 一根柱子对读屏用户等于没有（DESIGN.md：状态不能只靠颜色传达）。
 */
const ariaLabel = computed(() => {
  if (!range.value) return t('timeline.density.empty')
  return t('timeline.density.summary', {
    from: range.value.from,
    to: range.value.to,
    total: formatNumber(props.facts.length),
    peak: formatNumber(peak.value),
    shown: formatNumber(props.shown),
  })
})

/** 单个桶的无障碍文本：这一段有几条。 */
function bucketLabel(b: DensityBucket): string {
  return t('timeline.density.bucket', { count: formatNumber(b.total) })
}

/** 刻度上的时间标签。 */
function bucketTime(b: DensityBucket): string {
  return new Date(b.at).toISOString()
}
</script>

<template>
  <section
    v-if="density && buckets.length"
    class="rounded-md border border-border bg-card p-3"
    role="img"
    :aria-label="ariaLabel"
  >
    <!-- 刻度轴：只标首尾与中间，不标每一根柱子的时间。
         两端是**数据的真实起止**（不是桶起点）—— 桶对齐到步长边界后，
         桶起点可能比真实数据早一整个步长。 -->
    <div class="flex items-baseline justify-between text-xs text-muted-foreground tabular-nums">
      <span>{{ range?.from }}</span>
      <span>{{ t('timeline.density.peak', { count: formatNumber(peak) }) }}</span>
      <span>{{ range?.to }}</span>
    </div>

    <!-- 柱子。每根柱子是三段叠起来的（按来源分），所以一个时间桶里
         「事件 + 滚动更新 + 容器启动」的比例一眼看得见。

         **柱子是槽里的细柱，不是槽本身。** 桶少的时候（3 条事实 → 2 个桶），
         槽很宽 —— 若柱子铺满槽宽，两根 700px 的实心块看着像一条进度条，
         而不像密度图（那一大片颜色在说什么？）。所以柱子居中、限宽，
         槽只负责占位。

         高度按**最大值**归一，不是按总数 —— 密度图看的是「哪一段最挤」，
         绝对值不重要（见 `bucketHeights`）。 -->
    <div class="mt-2 flex h-16 items-end justify-center gap-px">
      <div
        v-for="(b, i) in buckets"
        :key="b.at"
        class="flex h-full min-w-0 flex-1 flex-col items-center justify-end"
        :title="`${bucketTime(b)} · ${bucketLabel(b)}`"
      >
        <div
          class="w-full max-w-[10px] rounded-t-sm"
          :style="{ height: `${Math.max(heights[i]! * 100, b.total > 0 ? 6 : 0)}%` }"
        >
          <div
            v-for="kind in (['event', 'rollout', 'container_start'] as TimelineKind[])"
            :key="kind"
            :class="[KIND_COLOR[kind], `density-seg--${kind}`]"
            :style="{ height: b.byKind[kind] > 0 ? `${(b.byKind[kind] / b.total) * 100}%` : '0' }"
          />
        </div>
      </div>
    </div>

    <!-- 图例：图案 + 词。图案是**颜色之外的冗余线索** —— 事件与发布在同一个
         蓝族里（实测只差 1.63:1），所以图例必须给出能分开它们的形状，
         而色盲读者读的是图案 + 词。DESIGN.md：分段不能只靠色块区分。

         图例的记号用**与柱段同一套图案**（`density-seg--*`），不是字符 ——
         字符在 12px 的小方块里既塞不下也看不清，而图案正是柱子里那一份。 -->
    <div class="mt-2 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
      <span v-for="kind in (['event', 'rollout', 'container_start'] as TimelineKind[])" :key="kind" class="inline-flex items-center gap-1.5">
        <span
          :class="['inline-block size-3 rounded-sm', KIND_COLOR[kind], `density-seg--${kind}`]"
          aria-hidden="true"
        />
        {{ t(`timeline.kinds.${kind}`) }}
      </span>
    </div>
  </section>
</template>
