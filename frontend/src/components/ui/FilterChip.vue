<script setup lang="ts">
/**
 * 一枚筛选芯片（可切换按钮）。
 *
 * ## 为什么单独一个组件
 *
 * 三个日志界面（实时面板 / 聚合日志 / 历史检索）各有一整排芯片：级别、容器、
 * Pod、JSON 字段、trace。此前它们各自写一遍同一串 class，全仓 **15 处** ——
 * 差别只在 `gap-1` 与 `gap-1.5`、`px-2 py-0.5` 与 `px-2`、有没有 `font-medium`。
 *
 * 那些细微差别不是设计决定，是抄写误差：同一个控件在两个页面上看着一样、
 * 实际差 2px 的行高。更重要的是每一份都可能漂 —— 改了一处（比如加 `touch-target`）
 * 另外十四处不会跟着改，于是同一个面板里两种按压区尺寸。
 *
 * ## 两态由 `pressed` 决定，不由调用方拼 class
 *
 * 选中态不是装饰：它说的是「这一行现在被这个条件筛过」。所以颜色只有一套
 * （`CHIP_ACTIVE` / `CHIP_IDLE`），调用方只传状态。
 */
import { cn } from '@/lib/utils'

const props = withDefaults(defineProps<{
  /** `aria-pressed` —— 这枚芯片当前生效吗。 */
  pressed?: boolean
  /** `title`：点下去会做什么 / 为什么点不动。 */
  title?: string
  /** 额外的 class（例如 `max-w-[180px] truncate`）。 */
  class?: string
}>(), { pressed: false })

/** 选中态：墨底反白（暗色走 accent）。 */
const CHIP_ACTIVE = 'border-foreground dark:border-accent bg-foreground text-background dark:bg-accent dark:text-accent-foreground'
/** 未选中态：透明边框，悬停才显出来。 */
const CHIP_IDLE = 'border-transparent text-muted-foreground hover:bg-accent hover:text-foreground'
/** 底子：三个日志界面共用的那一份。 */
const CHIP_BASE = 'inline-flex items-center gap-1 px-2 py-0.5 min-h-6 rounded-md border text-xs transition-colors ease-app dur-fast active:bg-state-press touch-target'
</script>

<template>
  <button
    type="button"
    :aria-pressed="props.pressed"
    :title="props.title"
    :class="cn(CHIP_BASE, props.pressed ? CHIP_ACTIVE : CHIP_IDLE, props.class)"
  >
    <slot />
  </button>
</template>
