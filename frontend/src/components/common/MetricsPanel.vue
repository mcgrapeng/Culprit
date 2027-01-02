<script setup lang="ts">
/**
 * 资源用量面板 —— 三处页面共用（Overview / 节点卡片 / Pod 详情）。
 *
 * ## 它接什么
 *
 * 上层把「读到的数据」与「读不到的原因」交给它，它负责：
 *
 * 1. 判状态（有数据 / 读不到 / 失败 / 没有上报）；
 * 2. 有数据时画图（CPU 与内存两个维度）；
 * 3. 没数据时显示状态板，说明是哪种「没有」。
 *
 * ## 为什么两个维度画在一张图里
 *
 * CPU 与内存的量纲不同（核 / 字节），画在一张图上会有一根永远更长的条
 * —— 读者会以为内存用量总是更大。所以**两个维度画两张图**，各自一条
 * 轴。共用的只有类目（节点名 / 容器名）。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import MetricsStateBoard from '@/components/common/MetricsStateBoard.vue'
import UsageChart, { type UsageSeries } from '@/components/common/UsageChart.vue'
import { formatBytes, formatCores } from '@/lib/metricsFormat'

const { t } = useI18n()

const props = withDefaults(defineProps<{
  /** 每个类目的两个维度。`value` 为 null = 读不到。 */
  rows: {
    label: string
    cpu: number | null
    cpuLimit: number | null
    memory: number | null
    memoryLimit: number | null
  }[]
  /** metrics API 读不到时的原因。 */
  unreadableReason?: string | null
  /** 请求失败时的 HTTP 状态码。 */
  errorStatus?: number | null
  /** 加载中。 */
  loading?: boolean
  /** 标题。 */
  title?: string
  /** 读屏用的整体描述（Overview 传「几个节点上报」）。 */
  ariaLabel?: string
  /** 紧凑模式（节点卡片里用）。 */
  compact?: boolean
}>(), {
  unreadableReason: null,
  errorStatus: null,
  loading: false,
  title: '',
  ariaLabel: '',
  compact: false,
})

/** 有没有任何一个可画的点。 */
const hasData = computed(() =>
  props.rows.some((r) => r.cpu !== null || r.memory !== null),
)

const cpuSeries = computed<UsageSeries[]>(() =>
  props.rows.map((r) => ({ key: t('metrics.cpu'), label: r.label, value: r.cpu, limit: r.cpuLimit })),
)

const memorySeries = computed<UsageSeries[]>(() =>
  props.rows.map((r) => ({ key: t('metrics.memory'), label: r.label, value: r.memory, limit: r.memoryLimit })),
)
</script>

<template>
  <!--
    **加载中什么都不渲染。** 加载中说「资源用量」而下面是空的，看起来像
    坏了 —— 而「还没读到」不是「坏了」。等结果出来再整块出现。
  -->
  <MetricsStateBoard
    v-if="!hasData && !loading"
    :unreadable-reason="unreadableReason"
    :error-status="errorStatus"
    :has-data="hasData"
    :loading="loading"
    :title="title"
    :compact="compact"
  />
  <div v-else-if="hasData" class="metrics-panel" :class="compact ? 'space-y-2' : 'space-y-4'">
    <div class="flex items-baseline justify-between gap-3">
      <h3 class="text-base font-semibold text-foreground">
        {{ title || t('metrics.title') }}
      </h3>
      <!--
        两个维度各一张图，所以图例说的是「这张图是什么」而不是「哪根柱是
        什么」—— 柱子的颜色一律是信息蓝（数值是数据，不是信号）。
      -->
      <span class="text-xs text-muted-foreground">{{ ariaLabel }}</span>
    </div>

    <div :class="compact ? 'space-y-2' : 'space-y-3'">
      <div>
        <p class="text-xs text-muted-foreground mb-1">{{ t('metrics.cpu') }}</p>
        <UsageChart
          :series="cpuSeries"
          :format-value="formatCores"
          :chart-label="`${t('metrics.cpu')} ${ariaLabel}`"
          :height="compact ? 96 : 140"
        />
      </div>
      <div>
        <p class="text-xs text-muted-foreground mb-1">{{ t('metrics.memory') }}</p>
        <UsageChart
          :series="memorySeries"
          :format-value="formatBytes"
          :chart-label="`${t('metrics.memory')} ${ariaLabel}`"
          :height="compact ? 96 : 140"
        />
      </div>
    </div>
  </div>
</template>
