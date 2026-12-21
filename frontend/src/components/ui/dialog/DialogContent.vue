<script setup lang="ts">
import type { DialogContentEmits, DialogContentProps } from "reka-ui"
import type { HTMLAttributes } from "vue"
import { reactiveOmit } from "@vueuse/core"
import { X } from "@lucide/vue"
import {
  DialogClose,
  DialogContent,
  DialogOverlay,
  DialogPortal,
  useForwardPropsEmits,
} from "reka-ui"
import { cn } from '@/lib/utils'

const props = defineProps<DialogContentProps & {
  class?: HTMLAttributes["class"]
  /**
   * 不播放进场 / 退场动画。
   *
   * 键盘唤起的面板（⌘K 命令面板、`?` 快捷键面板）用它。这类面板每天要开
   * 上百次，动画让动作显得慢、跟手断开 —— Raycast 的命令面板零动画就是这个
   * 原因。
   *
   * **做成 prop 而不是追加一个 `animate-none` 类。** 实测产物里
   * `.data-[state=open]:animate-in` 排在 `.data-[state=open]:animate-none`
   * 之后（46027 vs 45130），同优先级下后者永远输，追加类根本取消不掉。
   * 而且 twMerge 不认为这两个类互斥（实测两个都保留）。
   */
  instant?: boolean
}>()
const emits = defineEmits<DialogContentEmits>()

const delegatedProps = reactiveOmit(props, "class", "instant")

const forwarded = useForwardPropsEmits(delegatedProps, emits)
</script>

<template>
  <DialogPortal>
    <DialogOverlay
      :class="cn(
        // 退场动画期间不吞点击（02-P2-15）：Presence 在 animationend 前
        // 保持挂载，Esc 关掉对话框后立刻点背后的按钮会落空一次。
        'fixed inset-0 z-50 overlay-scrim data-[state=closed]:pointer-events-none',
        !instant && 'data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0',
      )"
    />
    <DialogContent
      v-bind="forwarded"
      :class="
        cn(
          'fixed left-1/2 top-1/2 z-50 grid w-full max-w-lg -translate-x-1/2 -translate-y-1/2 gap-4 border p-6 sm:rounded-card data-[state=closed]:pointer-events-none',
          // 玻璃表面：对话框浮在内容之上，读者能看出自己站在什么上面。
          // 遮罩已经压暗了背后的页面，所以这里的底色比工具栏更实一点 ——
          // 对话框里是要读字的（表单、说明、错误），不是扫一眼就走的。
          'glass-overlay',
          // 居中的模态框保持 `transform-origin: center`：它不锚在某个触发器上。
          !instant && 'duration-200 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95 data-[state=closed]:slide-out-to-left-1/2 data-[state=closed]:slide-out-to-top-[48%] data-[state=open]:slide-in-from-left-1/2 data-[state=open]:slide-in-from-top-[48%] data-[state=closed]:duration-150',
          props.class,
        )"
    >
      <slot />

      <!--
        `focus-visible:` 而不是 `focus:`：后者在**鼠标点击**时也出焦点环
        —— 点一下关闭按钮，环留在那里，而鼠标用户不需要它（他刚点的就是这个）。
        键盘用户照旧拿得到环（Tab 到达时 :focus-visible 成立）。

        **命中区 44×44，图标 16px 不动。** 旧写法只有 `rounded-sm` + 一个
        `w-4 h-4` 的图标，按钮就是图标本身：实测 16×16，390px 触屏上远低于
        WCAG 2.5.8 / Apple HIG 的 44pt 底线。不能用 `.touch-target` ——
        它靠 `position: relative` + `::after` 外扩，而 `relative` 会把这个
        按钮的 `absolute right-4 top-4` 覆盖掉。
      -->
      <DialogClose
        class="absolute right-2 top-2 flex min-h-11 min-w-11 items-center justify-center rounded-sm opacity-70 ring-offset-background transition-opacity ease-app dur-fast hover:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none data-[state=open]:bg-accent data-[state=open]:text-muted-foreground"
      >
        <X class="w-4 h-4" />
        <span class="sr-only">Close</span>
      </DialogClose>
    </DialogContent>
  </DialogPortal>
</template>
