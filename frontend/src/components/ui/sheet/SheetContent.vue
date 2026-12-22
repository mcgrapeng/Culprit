<script setup lang="ts">
import type { DialogContentEmits, DialogContentProps } from "reka-ui"
import type { HTMLAttributes } from "vue"
import type { SheetVariants } from "."
import { reactiveOmit } from "@vueuse/core"
import { computed } from "vue"
import { X } from "@lucide/vue"
import {
  DialogClose,
  DialogContent,
  DialogOverlay,
  DialogPortal,
  useForwardPropsEmits,
} from "reka-ui"
import { cn } from '@/lib/utils'
import { sheetVariants } from "."

interface SheetContentProps extends DialogContentProps {
  class?: HTMLAttributes["class"]
  side?: SheetVariants["side"]
  /** Docked beside the content instead of floating over it: no scrim. */
  inline?: boolean
  /**
   * 不播放滑入 / 滑出动画。
   *
   * 键盘唤起的面板（⌘J）用它 —— 键盘动作每天要重复上百次，动画让动作显得
   * 慢、跟手断开。鼠标点「问 AI」按钮时照旧滑入（那是偶尔一次的抽屉）。
   */
  instant?: boolean
  /**
   * 关闭按钮的读屏文案。默认英文保持兼容；调用方按当前语言传入
   * （AI 面板可传 `:close-label="t('ai.close')"`）。
   */
  closeLabel?: string
}

defineOptions({
  inheritAttrs: false,
})

const props = withDefaults(defineProps<SheetContentProps>(), { closeLabel: 'Close' })

const emits = defineEmits<DialogContentEmits>()

const delegatedProps = reactiveOmit(props, "class", "side", "inline", "instant", "closeLabel")

const forwarded = useForwardPropsEmits(delegatedProps, emits)

/**
 * 滑入动画只在「浮在内容之上」且不是键盘唤起时播。
 *
 * 不能靠追加 `animate-none` 取消：产物里 `.data-[state=open]:animate-in`
 * 排在 `.data-[state=open]:animate-none` 之后（同优先级），后者永远输
 * （实测 46027 vs 45130）。所以动画类要么全给，要么一个都不给。
 *
 * 动画走 `transition` + `@starting-style`（见 main.css 的「浮层动画」一段），
 * 不再是 keyframes —— 打断时浮层从当前位置继续退场，不跳到完全态。
 */
const animate = computed(() => !props.inline && !props.instant)

const ANIM_CLASS = 'sheet-enter sheet-exit'

/**
 * 停靠时，外部交互不关面板 —— 但只拦**本层**的那一次。
 *
 * **真实集群走查发现的缺陷。** DESIGN.md 写的是「AI 分析停靠在右侧，无遮罩、
 * 非模态 ——『看着日志问问题』不是弹层」。实测面板确实是非模态的（`aria-modal`
 * 为 null、无遮罩、外部未 inert），但在日志区 `pointerdown` 的瞬间它就消失了。
 * 读者点一下日志行准备对照 AI 的说法，面板就没了。
 *
 * ## 拦在 interact-outside 的 emit 链上，而不是 document 捕获上
 *
 * 旧实现在 document 捕获阶段拦 `dismissableLayer.*` 事件并无差别
 * `preventDefault`。但那两个事件是 **每个 DismissableLayer 各派发一个**的
 * （`handleAndDispatchCustomEvent` 把事件派发在被点的元素上），全局监听分不清
 * 哪个事件属于谁 —— 页面上别的浮层（ReasonChip 术语弹层、命令面板、下拉）自己
 * 的「点外面就关」被一起拦掉：停靠面板开着时点弹层外收不掉弹层，只剩 Esc
 * （2026-12-12 八维度审查 01-P1-1）。
 *
 * `interactOutside` 的 emit 链传的是 DismissableLayer 那个 `cancelable: true` 的
 * CustomEvent **本体**（`emits("interactOutside", event)` 一路透传），而 dismiss
 * 的判据就是它：
 *
 *   DismissableLayer: emits("interactOutside", event)
 *                   await nextTick()
 *                   if (!event.defaultPrevented) emits("dismiss")
 *
 * 所以在本层的 emit 处理器里 `preventDefault()` 只压掉**本层**的关闭，别的层的
 * 事件根本走不到这里 —— 逐层拦截天然有归属，全局拦截天然没有。
 * pointer 与 focus 两条路径都会先发 `interactOutside`（各自独立），拦一个就够；
 * Esc 与关闭按钮不走 `interactOutside`，行为不变（面板仍可关）。
 *
 * 为什么不用 `:dismissable="false"`：那会把 Esc 和关闭按钮一起禁掉，面板关不掉了。
 */
function onInteractOutside(e: Event): void {
  if (!props.inline) return
  e.preventDefault()
}
</script>

<template>
  <DialogPortal>
    <DialogOverlay
      v-if="!inline"
      :class="cn(
        // 退场动画期间不吞点击：Presence 在 animationend 前保持挂载，
        // 150ms 里遮罩若仍 pointer-events: auto，Esc 关掉面板后立刻点
        // 日志行会落空一次（02-P2-15）。
        'fixed inset-0 z-50 overlay-scrim data-[state=closed]:pointer-events-none',
        animate && 'overlay-scrim-enter overlay-scrim-exit',
      )"
    />
    <DialogContent
      :class="cn(sheetVariants({ side }), animate && ANIM_CLASS, 'data-[state=closed]:pointer-events-none', props.class)"
      v-bind="{ ...forwarded, ...$attrs }"
      @interact-outside="onInteractOutside"
    >
      <slot />

      <!-- `focus-visible:` 而非 `focus:` —— 鼠标点击关闭按钮不该留下焦点环
           （理由同 DialogContent）。

           **命中区 44×44，图标 16px 不动。** 旧写法只有 `rounded-sm` + 一个
           `w-4 h-4` 的图标，按钮就是图标本身：实测 16×16。390px 触屏上那
           是 2.6 倍小于 WCAG 2.5.8 / Apple HIG 的 44pt 底线，而关面板是读者
           在手机上最常做的动作之一。

           不能用 `.touch-target`：它靠 `position: relative` + `::after` 伪元素
           外扩，而 `relative` 会把这个按钮的 `absolute right-4 top-4` 覆盖掉，
           按钮会跑到面板中间去。直接给 `min-w-11 min-h-11`（44px）加 flex
           居中 —— 面板右上角本来就是空的，多出来的 28px 不可见。 -->
      <DialogClose
        class="absolute right-2 top-2 flex min-h-11 min-w-11 items-center justify-center rounded-sm opacity-70 ring-offset-background transition-opacity ease-app dur-fast hover:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none data-[state=open]:bg-secondary"
      >
        <X class="w-4 h-4 text-muted-foreground" aria-hidden="true" />
        <span class="sr-only">{{ closeLabel }}</span>
      </DialogClose>
    </DialogContent>
  </DialogPortal>
</template>
