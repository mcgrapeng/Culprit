<script setup lang="ts">
/**
 * 一份用量的一行摘要 —— 节点卡片与 Pod 详情页用。
 *
 * ## 为什么不是图表
 *
 * 一个节点（或一个容器）的用量是**一个数字加一个比例**。读者要回答的
 * 问题是「它占了自己额度的多少」，而一根横条加两个数字就答完了。
 *
 * 画成图表（uPlot）会带来两个真实的代价：
 *
 * - 节点页是卡片网格，50 个节点 = 50 个 canvas。实测节点页本来就有几十
 *   张卡片，再挂 50 个 canvas 会让首屏变慢，而画出来的信息量没有增加。
 * - 图表要读者去**比刻度**；摘要直接写「1.2 核 / 4 核（30%）」。
 *
 * 需要真的比多个类目时才用图表 —— 那是 Overview 的「各节点用量对比」。
 *
 * ## 颜色：信息蓝，不是状态色
 *
 * **Signal Rule**：状态色只表达状态。CPU 用量高**不是**「坏了」—— 一个
 * CPU 跑满但一切正常的 Pod 不是故障。所以条是信息蓝一族。
 *
 * ## 读不到时
 *
 * 那一栏写「读不到」，不是 0%。0% 是一句关于资源的事实，「读不到」是
 * 关于权限与 metrics-server 存在性的事实。
 *
 * ## role="group" + aria-label
 *
 * 这个用量块是**一组**数字（CPU 一行、内存一行），读屏的人需要知道这一
 * 组是什么。顺带让 e2e 能按名字定位它，而不是靠「第几个『用量』」。
 *
 * **不用 `<dl>` / `<dt>` / `<dd>`。** axe 的 `dlitem` 规则要求 `<dt>` /
 * `<dd>` 必须在 `<dl>` 的直接子级（或者在一个直接子级 `<div>` 里）——
 * 而这里每行还包着别的元素，用 `<dl>` 就会被判成违规（e2e 的
 * `visual-a11y-all.spec.ts` 抓到过 8 条）。这里要的是「一组数字」，
 * 不是「术语表」。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import { formatBytes, formatCores, formatPct } from '@/lib/metricsFormat'

const { t } = useI18n()

const props = defineProps<{
  /** 用量。null = 读不到。 */
  cpu: number | null
  cpuLimit: number | null
  memory: number | null
  memoryLimit: number | null
}>()

/** CPU 一行。读不到时 `value` 与 `pct` 都是 null。 */
const cpuRow = computed(() => ({
  label: t('metrics.cpu'),
  value: props.cpu === null ? null : formatCores(props.cpu),
  limit: props.cpuLimit === null ? null : formatCores(props.cpuLimit),
  pct: props.cpu === null || props.cpuLimit === null || !props.cpuLimit
    ? null
    : Math.round((props.cpu / props.cpuLimit) * 100),
}))

const memoryRow = computed(() => ({
  label: t('metrics.memory'),
  value: props.memory === null ? null : formatBytes(props.memory),
  limit: props.memoryLimit === null ? null : formatBytes(props.memoryLimit),
  pct: props.memory === null || props.memoryLimit === null || !props.memoryLimit
    ? null
    : Math.round((props.memory / props.memoryLimit) * 100),
}))

/** 条的宽度。读不到时 0 —— 条画不出来，但那一行写的是「读不到」。 */
function barWidth(pct: number | null): string {
  if (pct === null) return '0%'
  return `${Math.min(100, Math.max(0, pct))}%`
}
</script>

<template>
  <div
    class="space-y-1.5 text-xs"
    role="group"
    :aria-label="t('metrics.nodeUsage')"
  >
    <div v-for="row in [cpuRow, memoryRow]" :key="row.label" class="flex items-center gap-2">
      <span class="text-muted-foreground w-10 shrink-0">{{ row.label }}</span>
      <span class="flex items-center gap-2 min-w-0 flex-1">
        <template v-if="row.value === null">
          <span class="text-muted-foreground">{{ t('metrics.nodeUsageUnreadable') }}</span>
        </template>
        <template v-else>
          <span class="font-mono tabular-nums whitespace-nowrap">{{ row.value }}</span>
          <span v-if="row.limit" class="text-muted-foreground font-mono tabular-nums whitespace-nowrap">
            / {{ row.limit }}
          </span>
          <span class="text-muted-foreground tabular-nums whitespace-nowrap">
            {{ formatPct(row.pct) }}
          </span>
          <!-- 条是信息蓝 —— 用量是数值，不是状态。 -->
          <span
            v-if="row.pct !== null"
            class="flex-1 h-1 min-w-8 rounded-full bg-muted overflow-hidden"
            aria-hidden="true"
          >
            <span
              class="block h-full rounded-full bg-info"
              :style="{ width: barWidth(row.pct) }"
            ></span>
          </span>
        </template>
      </span>
    </div>
  </div>
</template>
