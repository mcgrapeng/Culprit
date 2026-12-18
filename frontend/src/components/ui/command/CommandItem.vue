<script setup lang="ts">
import type { ListboxItemEmits, ListboxItemProps } from "reka-ui"
import type { HTMLAttributes } from "vue"
import { reactiveOmit, useCurrentElement } from "@vueuse/core"
import { ListboxItem, useForwardPropsEmits, useId } from "reka-ui"
import { computed, onMounted, onUnmounted, ref } from "vue"
import { cn } from '@/lib/utils'
import { useCommand, useCommandGroup } from "."

const props = defineProps<ListboxItemProps & { class?: HTMLAttributes["class"] }>()
const emits = defineEmits<ListboxItemEmits>()

const delegatedProps = reactiveOmit(props, "class")

const forwarded = useForwardPropsEmits(delegatedProps, emits)

const id = useId()
const { filterState, allItems, allGroups, recompute } = useCommand()
const groupContext = useCommandGroup()

const isRender = computed(() => {
  if (!filterState.search) {
    return true
  }
  else {
    const filteredCurrentItem = filterState.filtered.items.get(id)
    // If the filtered items is undefined means not in the all times map yet
    // Do the first render to add into the map
    if (filteredCurrentItem === undefined) {
      return true
    }

    // Check with filter
    return filteredCurrentItem > 0
  }
})

const itemRef = ref()
const currentElement = useCurrentElement(itemRef)
/**
 * 过滤表里存的是哪串文字。
 *
 * `:value` 优先于 DOM 文本：命令面板的条目把搜索关键词（含中英文双语、
 * 路径、别名）全部放在 `:value` 里，而屏幕上的文字只有一句标签 —— 拿
 * `textContent` 当前者的话，搜「bookmark」或「收藏」一条都搜不到。
 *
 * 两者的差别只在有没有显式 `:value`：AppSelect 的选项把 value 设成
 * 选项值（如 `_all`），而它的标签是该给人看的名字 —— 那里要把两者都算上，
 * 否则搜不出屏上写的那个词。
 */
function filterText(): string {
  const dom = currentElement.value instanceof HTMLElement
    ? (currentElement.value.textContent ?? '')
    : ''
  const value = props.value === undefined || props.value === null ? '' : String(props.value)
  if (!value) return dom
  // 两个都带上：`value` 是搜索索引（可能带关键词），DOM 是读者看的字。
  return value.includes(dom) ? value : `${dom} ${value}`
}

onMounted(() => {
  if (!(currentElement.value instanceof HTMLElement))
    return

  allItems.value.set(id, filterText())

  const groupId = groupContext?.id
  if (groupId) {
    if (!allGroups.value.has(groupId)) {
      allGroups.value.set(groupId, new Set([id]))
    }
    else {
      allGroups.value.get(groupId)?.add(id)
    }
  }
  // 条目是异步长出来的（Pod 结果来自一次请求）：挂载在搜索词之后，
  // 只靠 watch(search) 就永远算不到它。
  recompute()
})
onUnmounted(() => {
  allItems.value.delete(id)
  recompute()
})
</script>

<template>
  <ListboxItem
    v-if="isRender"
    v-bind="forwarded"
    :id="id"
    ref="itemRef"
    :class="cn('relative flex cursor-default gap-2 select-none items-center rounded-sm px-2 py-1.5 text-base outline-none data-[highlighted]:bg-accent data-[highlighted]:text-accent-foreground data-[disabled]:pointer-events-none data-[disabled]:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0', props.class)"
    @select="() => {
      filterState.search = ''
    }"
  >
    <slot />
  </ListboxItem>
</template>
