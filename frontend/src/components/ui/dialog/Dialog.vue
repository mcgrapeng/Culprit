<script setup lang="ts">
import type { DialogRootEmits, DialogRootProps } from "reka-ui"
import { computed } from "vue"
import { DialogRoot, useForwardPropsEmits } from "reka-ui"

const props = defineProps<DialogRootProps>()
const emits = defineEmits<DialogRootEmits>()

/**
 * `unmountOnHide: false` —— 关闭时**保持挂载**，靠 `display: none` 隐掉。
 *
 * 这是浮层走 `transition` + `@starting-style` 的前提：`@starting-style` 只在
 * 元素**第一次渲染**时生效（浏览器拿它当「上一个计算样式」），而 keyframes
 * 方案不需要这个前提 —— 它每次挂载都重播。
 *
 * 保持挂载还带来第二个好处：退场动画期间元素还在 DOM 里，Presence 不再
 * 立刻卸载它 —— 那正是 DESIGN.md 里「浮层打断的已知代价」的来源。
 *
 * 代价：内容常驻 DOM。浮层内容都很小（一个菜单、一个对话框），
 * 而且关着时是 `display: none`，不参与布局也不渲染。
 *
 * **不能写成 `{ ...props, unmountOnHide: false }`** —— reka 的
 * `useForwardProps` 内部走 `toRefs(props)`，而展开对象会把 ref 解包成普通值，
 * 响应性就断了（`open` 变了但组件不知道，AIPanel 的面板内容永远不出现）。
 * 所以这里用 computed 保持它是 ref。
 */
const forwarded = useForwardPropsEmits(
  computed(() => ({ ...props, unmountOnHide: false })),
  emits,
)
</script>

<template>
  <DialogRoot v-bind="forwarded">
    <slot />
  </DialogRoot>
</template>
