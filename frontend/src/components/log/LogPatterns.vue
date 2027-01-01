<script setup lang="ts">
/**
 * 日志模式面板 —— 把几千行压成十几条模板，每条带次数、错误数与样例。
 *
 * ## 为什么在这里、长什么样
 *
 * 与 trace 面板同一个位置（舞台顶栏一个开关，按需展开，不挤占常态视野）。
 * 它回答的是另一个问题：trace 面板答「哪些请求链路有问题」，模式面板答
 * 「这个工作负载在反复说什么」—— 后者是把 5000 行读成 10 条的唯一办法。
 *
 * ## 每条上的三个动作
 *
 * - **跳到第一条**（点模板行）—— 一次点击从「我看看这一类」到「就在那儿」；
 * - **只看这一类**（`+`）—— 把模板的固定片段写成查询里的一串条件；
 * - **排除这一类**（`−`）—— 同上但取反。
 *
 * 会发出 `pick` / `include` / `exclude` 事件，**查询串由上层拼** —— 拼法属于
 * 查询语法那一层（这里只知道模板长什么样）。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { Plus, Minus } from '@lucide/vue'
import type { LogPattern } from '@/lib/logPatterns'
import { formatNumber } from '@/lib/utils'

const props = defineProps<{
  patterns: readonly LogPattern[]
  /** 模板总数（截断前）—— 用来如实说「共 N 类，显示前 M 类」。 */
  total: number
}>()

const emit = defineEmits<{
  /** 跳到这一类的第一行。 */
  pick: [pattern: LogPattern]
  /** 只看这一类 / 排除这一类。 */
  include: [pattern: LogPattern]
  exclude: [pattern: LogPattern]
}>()

const { t } = useI18n()

const truncated = computed(() => props.total > props.patterns.length)
</script>

<template>
  <div class="space-y-1">
    <p v-if="truncated" class="text-xs text-muted-foreground">
      {{ t('aggregatedLogs.patternTruncated', { total, shown: patterns.length }) }}
    </p>
    <ol class="space-y-1">
      <li
        v-for="p in patterns"
        :key="p.template"
        class="flex items-start gap-2 rounded-sm px-1.5 py-1 hover:bg-state-hover"
      >
        <button
          type="button"
          class="min-w-0 flex-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-sm"
          :title="t('aggregatedLogs.patternJumpTitle')"
          @click="emit('pick', p)"
        >
          <span class="block font-mono text-xs text-foreground break-all">{{ p.template }}</span>
          <span class="block text-xs text-muted-foreground tabular-nums">
            {{ t('aggregatedLogs.patternCount', { count: formatNumber(p.count) }) }}
            <template v-if="p.errors > 0">
              · {{ t('aggregatedLogs.patternErrors', { count: formatNumber(p.errors) }) }}
            </template>
          </span>
        </button>
        <span class="flex items-center gap-0.5 shrink-0">
          <button
            type="button"
            class="inline-flex items-center justify-center size-6 rounded-sm text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            :title="t('aggregatedLogs.patternInclude')"
            :aria-label="t('aggregatedLogs.patternIncludeLabel', { template: p.template })"
            @click="emit('include', p)"
          >
            <Plus :size="12" :stroke-width="2" aria-hidden="true" />
          </button>
          <button
            type="button"
            class="inline-flex items-center justify-center size-6 rounded-sm text-muted-foreground hover:text-foreground hover:bg-state-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            :title="t('aggregatedLogs.patternExclude')"
            :aria-label="t('aggregatedLogs.patternExcludeLabel', { template: p.template })"
            @click="emit('exclude', p)"
          >
            <Minus :size="12" :stroke-width="2" aria-hidden="true" />
          </button>
        </span>
      </li>
    </ol>
  </div>
</template>
