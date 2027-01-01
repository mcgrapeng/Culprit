<script setup lang="ts">
import type { HTMLAttributes } from "vue"
import { useVModel } from "@vueuse/core"
import { ref } from "vue"
import { cn } from '@/lib/utils'

const props = defineProps<{
  defaultValue?: string | number
  modelValue?: string | number
  class?: HTMLAttributes["class"]
  /**
   * `glass` —— 玻璃输入框。
   *
   * **底色仍然接近实心**（92%），只有边框和内高光是玻璃的。原因：输入框
   * 是读者要往里打字的地方，字必须在框里比框本身更清楚 —— 框底半透明
   * 的话，背后一动，读者读的就是两层内容。
   */
  variant?: 'default' | 'glass'
}>()

const emits = defineEmits<{
  (e: "update:modelValue", payload: string | number): void
}>()

const modelValue = useVModel(props, "modelValue", emits, {
  passive: false,
  defaultValue: props.defaultValue,
})

// The log panel's `/` shortcut focuses the search box through this ref. The
// component instance does not expose the root element's DOM methods, so
// without this the shortcut threw "focus is not a function" instead of
// focusing anything.
const inputEl = ref<HTMLInputElement | null>(null)
function focus() {
  inputEl.value?.focus()
}
function blur() {
  inputEl.value?.blur()
}
/**
 * 底层 `<input>` 元素本身。
 *
 * 查询框的自动补全要读光标位置（`selectionStart`），而组件实例上只有
 * `focus()` / `blur()`。补一个 getter 比让调用方用 `$el.querySelector('input')`
 * 去猜 DOM 结构诚实 —— 那是把组件的内部形状泄露给调用方。
 */
function getElement(): HTMLInputElement | null {
  return inputEl.value
}
defineExpose({ focus, blur, getElement })
</script>

<template>
  <input
    ref="inputEl"
    v-model="modelValue"
    :class="cn(
      'flex h-10 w-full rounded-md border border-input px-3 py-2 text-base ring-offset-background file:border-0 file:bg-transparent file:text-foreground file:text-base file:font-medium placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:cursor-not-allowed disabled:opacity-50',
      props.variant === 'glass' ? 'glass-field' : 'bg-background',
      props.class,
    )"
  >
</template>
