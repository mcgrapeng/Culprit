<script setup lang="ts">
/**
 * 资源用量的状态板 —— 三处页面共用。
 *
 * ## 为什么单独一个组件
 *
 * 「读不到」有三种，而它们在页面上必须长得不一样：
 *
 * | 状态 | 含义 | 能不能重试 |
 * |---|---|---|
 * | `unreadable` | metrics API 读不到（没装 metrics-server / 被裁 / 没权限） | 不能 |
 * | `failed` | 请求本身失败（网络断了 / 后端 500） | 能 |
 * | `empty` | API 活着，但没有节点上报用量 | 不能（等它报） |
 *
 * 三处页面各写一遍，迟早有一处把「读不到」画成空图 —— 那会让读者以���
 * 集群没有资源压力。这个组件让三种状态只有一份实现。
 *
 * ## 为什么不是 EmptyState
 *
 * `EmptyState` 说的是「这里没有数据」。而「读不到」是一句**关于权限与
 * 部署的事实**，它需要说清楚「读不到」而不是「没有」。
 *
 * ## 外观
 *
 * 玻璃状态板 —— 与 `EmptyState` / `ErrorState` 同一套外观（同一页上的
 * 表格仍然不透明，见 DESIGN.md 的 Glass Boundary Rule）。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { AlertTriangle } from '@lucide/vue'

const { t } = useI18n()

const props = withDefaults(defineProps<{
  /** metrics API 读不到时的原因。null = 不是这个状态。 */
  unreadableReason?: string | null
  /** 请求失败时的 HTTP 状态码。null = 不是这个状态。 */
  errorStatus?: number | null
  /** 有没有任何可画的点。false = API 活着但没有数据。 */
  hasData?: boolean
  /** 加载中。**加载中不说「没有」** —— 那是一句关于集群的假话。 */
  loading?: boolean
  /** 标题（默认「资源用量」）。 */
  title?: string
  /** 紧凑模式：只给一行，不占整块板。 */
  compact?: boolean
}>(), {
  unreadableReason: null,
  errorStatus: null,
  hasData: true,
  loading: false,
  title: '',
  compact: false,
})

const heading = computed(() => props.title || t('metrics.title'))

/**
 * 三种状态里当前是哪一个。`null` = 有数据。
 *
 * **加载中（`loading`）不算任何一种状态** —— 它不是「没有」，是「还没
 * 读到」。加载中显示「没有节点上报用量」会让读者以为集群是空的。
 */
const state = computed<'unreadable' | 'failed' | 'empty' | null>(() => {
  if (props.loading) return null
  if (props.unreadableReason) return 'unreadable'
  if (props.errorStatus !== null) return 'failed'
  if (!props.hasData) return 'empty'
  return null
})
</script>

<template>
  <div
    v-if="state"
    class="glass-state flex flex-col items-center justify-center rounded-card text-center"
    :class="compact ? 'px-4 py-4' : 'py-8 px-4'"
    role="status"
  >
    <div class="rounded-full bg-muted p-3 mb-3">
      <AlertTriangle :size="compact ? 18 : 24" class="text-muted-foreground" :stroke-width="1.5" />
    </div>
    <h3 class="text-base font-semibold text-foreground mb-1">
      {{ heading }}
    </h3>
    <p class="text-base text-muted-foreground max-w-md">
      <template v-if="state === 'unreadable'">
        {{ t('metrics.unreadableTitle') }}
      </template>
      <template v-else-if="state === 'failed'">
        {{ t('metrics.failedTitle') }} — {{ t('metrics.failedHint', { status: errorStatus }) }}
      </template>
      <template v-else>
        {{ t('metrics.noReporting') }}
      </template>
    </p>
    <p v-if="state === 'unreadable' && unreadableReason" class="text-base text-muted-foreground mt-1 max-w-md">
      {{ t('metrics.unreadableHint', { reason: unreadableReason }) }}
    </p>
    <p v-else-if="state === 'empty'" class="text-base text-muted-foreground mt-1 max-w-md">
      {{ t('metrics.noReportingHint') }}
    </p>
  </div>
</template>
