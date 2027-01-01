<script setup lang="ts">
/**
 * 查询框的候选下拉。
 *
 * 纯展示 —— 状态与判定在 `composables/useLogQueryAutocomplete.ts`，候选算法在
 * `lib/logAutocomplete.ts`。这里只负责把候选列出来、把「点了哪一项」交回去。
 *
 * ## 为什么不是 Popover
 *
 * 它跟着输入框的每一击键出现/消失，用 reka-ui 的 Popover 要处理打断动画与
 * 定位；而输入框就在它上面一个 `relative` 容器里，一个 `absolute` 定位就够。
 * 这里也不做转场动画（`overlayTransition` 的闸门只管四个浮层基座）。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import type { Suggestion } from '@/lib/logAutocomplete'

const props = withDefaults(defineProps<{
  /** 面板开着时才有候选；关着就是空数组（`v-if` 只看长度）。 */
  items: readonly Suggestion[]
  activeIndex: number
  /** 列表的 DOM id —— 输入框的 `aria-controls` 要指向它。 */
  listId?: string
}>(), { listId: 'log-query-suggestions' })

const emit = defineEmits<{
  pick: [item: Suggestion]
  hover: [index: number]
}>()

const { t } = useI18n()


const kindLabel = computed<Record<string, string>>(() => ({
  field: t('log.suggestKindField'),
  value: t('log.suggestKindValue'),
  level: t('log.suggestKindLevel'),
  container: t('log.suggestKindContainer'),
  pod: t('log.suggestKindPod'),
  trace: t('log.suggestKindTrace'),
}))
</script>

<template>
  <ul
    v-if="items.length"
    :id="props.listId"
    role="listbox"
    :aria-label="t('log.suggestListLabel')"
    class="absolute left-0 right-0 top-full z-40 mt-1 max-h-56 overflow-auto rounded-md border border-border bg-popover p-1 text-xs shadow-md"
  >
    <li
      v-for="(s, i) in items"
      :key="s.insert"
      role="option"
      :aria-selected="i === activeIndex"
      :class="[
        'flex items-center justify-between gap-2 rounded-sm px-2 py-1 cursor-pointer',
        i === activeIndex ? 'bg-foreground text-background dark:bg-accent dark:text-accent-foreground' : 'text-foreground hover:bg-state-hover',
      ]"
      @mousedown.prevent="emit('pick', s)"
      @mousemove="emit('hover', i)"
    >
      <span class="font-mono truncate">{{ s.label }}</span>
      <span class="text-xs shrink-0">{{ s.hint ?? kindLabel[s.kind] }}</span>
    </li>
  </ul>
</template>
