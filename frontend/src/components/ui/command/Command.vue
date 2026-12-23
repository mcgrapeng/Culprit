<script setup lang="ts">
import type { ListboxRootEmits, ListboxRootProps } from "reka-ui"
import type { HTMLAttributes } from "vue"
import { reactiveOmit } from "@vueuse/core"
import { ListboxRoot, useFilter, useForwardPropsEmits } from "reka-ui"
import { nextTick, reactive, ref, watch } from "vue"
import { cn } from '@/lib/utils'
import { fuzzyScore } from '@/lib/fuzzy'
import { provideCommandContext } from "."

const props = withDefaults(defineProps<ListboxRootProps & { class?: HTMLAttributes["class"] }>(), {
  modelValue: "",
  // **鼠标悬停要跟得上高亮。**
  //
  // reka-ui 的 `ListboxRoot` 默认 `highlightOnHover: false` —— 那个开关关着
  // 时，鼠标移到某一项上不会改高亮，于是那一项**什么反应都没有**：没有底
  // 色、没有 `data-highlighted`。而 `CommandItem` 的高亮样式只写了
  // `data-[highlighted]:bg-accent`（键盘高亮态），整个下拉层没有一条
  // `:hover` 规则 —— 于是「鼠标移动没反应」是真的没反应，不是反应太弱。
  //
  // 实测（命名空间下拉，54 个选项）：首项因为键盘高亮落在它上面而带着底色，
  // 其余项底色全透明；把鼠标移到第 3 项上，底色不变、`data-highlighted`
  // 仍是 null。
  //
  // 打开它之后，悬停会改高亮，于是 `data-[highlighted]:bg-accent` 那条
  // 样式自然也就跟着生效了 —— 键盘高亮仍然是同一套样式，两条输入路径
  // 指向同一个视觉结果。
  highlightOnHover: true,
})

const emits = defineEmits<ListboxRootEmits>()

const delegatedProps = reactiveOmit(props, "class")

const forwarded = useForwardPropsEmits(delegatedProps, emits)

const allItems = ref<Map<string, string>>(new Map())
const allGroups = ref<Map<string, Set<string>>>(new Map())

const { contains } = useFilter({ sensitivity: "base" })
const filterState = reactive({
  search: "",
  filtered: {
    /** The count of all visible items. */
    count: 0,
    /** Map from visible item id to its search score. */
    items: new Map() as Map<string, number>,
    /** Set of groups with at least one visible item. */
    groups: new Set() as Set<string>,
  },
})

function filterItems() {
  if (!filterState.search) {
    filterState.filtered.count = allItems.value.size
    // Do nothing, each item will know to show itself because search is empty
    return
  }

  // Reset the groups
  filterState.filtered.groups = new Set()
  let itemCount = 0

  // Check which items should be included
  for (const [id, value] of allItems.value) {
    const score = contains(value, filterState.search) ? 1 : fuzzyScore(value, filterState.search)
    filterState.filtered.items.set(id, score)
    if (score > 0)
      itemCount++
  }

  // Check which groups have at least 1 item shown
  for (const [groupId, group] of allGroups.value) {
    for (const itemId of group) {
      if (filterState.filtered.items.get(itemId)! > 0) {
        filterState.filtered.groups.add(groupId)
        break
      }
    }
  }

  filterState.filtered.count = itemCount
}

watch(() => filterState.search, () => {
  filterItems()
})

/**
 * 条目变了要重算 —— 不只是搜索词变了。
 *
 * 只有 `watch(search)` 那一份的话：先打字、后到的条目（异步拉回来的 Pod）
 * 从未被计分，`filtered.count` 停在 0 → `<CommandEmpty>` 说「没找到」，
 * 而列表里明明列着结果。两句话同时出现在一个面板上。
 *
 * 批量到一个微任务：一次挂载 20 条不该算 20 遍整张表。
 */
let recomputeQueued = false
function recompute() {
  if (recomputeQueued) return
  recomputeQueued = true
  void nextTick(() => {
    recomputeQueued = false
    filterItems()
  })
}

provideCommandContext({
  allItems,
  allGroups,
  recompute,
  filterState,
})
</script>

<template>
  <ListboxRoot
    v-bind="forwarded"
    :class="cn('flex h-full w-full flex-col overflow-hidden rounded-md bg-popover text-popover-foreground', props.class)"
  >
    <slot />
  </ListboxRoot>
</template>
