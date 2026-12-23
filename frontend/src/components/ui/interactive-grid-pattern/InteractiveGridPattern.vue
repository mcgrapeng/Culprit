<script setup lang="ts">
/**
 * Adapted from Inspira UI's InteractiveGridPattern (MIT).
 * https://github.com/unovue/inspira-ui/blob/main/app/components/inspira/ui/interactive-grid-pattern/InteractiveGridPattern.vue
 *
 * 用语义 token 画网格，指针经过时有一团跟随的光斑，并把指针所在的格子
 * 点亮一档。光斑走 SVG 径向渐变（不模糊、不 blur），只随指针更新一个
 * gradient/circle；格子本身仍是静态的，不引入任何常驻循环动画。
 *
 * **整层是 pointer-events-none。** 指针跟随监听在 window 上（下面
 * useEventListener），不依赖 SVG 命中；而 SVG 铺满整个登录视口，若不关掉
 * 指针事件，它会盖在语言切换、主题切换、输入框上，把点击全部吞掉
 * （1440×900 实测：中文/EN 按钮被 <rect> 100% 遮挡，切不了语言）。
 * 装饰层永远不允许拦截输入。
 */
import { computed, ref, useId } from 'vue'
import { useEventListener } from '@vueuse/core'
import { cn } from '@/lib/utils'

const props = withDefaults(defineProps<{
  width?: number
  height?: number
  squares?: [number, number]
  class?: string
}>(), {
  width: 56,
  height: 56,
  squares: () => [24, 24],
})

const horizontal = computed(() => props.squares[0])
const vertical = computed(() => props.squares[1])
const totalSquares = computed(() => horizontal.value * vertical.value)
const gridWidth = computed(() => props.width * horizontal.value)
const gridHeight = computed(() => props.height * vertical.value)
const glowId = `grid-glow-${useId()}`

const svgEl = ref<SVGSVGElement | null>(null)
const hoveredSquare = ref<number | null>(null)
const pointer = ref({ x: 0, y: 0, active: false })
const GLOW_RADIUS = 260

function getX(index: number) {
  return (index % horizontal.value) * props.width
}

function getY(index: number) {
  return Math.floor(index / horizontal.value) * props.height
}

function updatePointer(event: PointerEvent) {
  const svg = svgEl.value
  if (!svg || typeof svg.createSVGPoint !== 'function') return
  const matrix = svg.getScreenCTM()
  if (!matrix) return
  const point = svg.createSVGPoint()
  point.x = event.clientX
  point.y = event.clientY
  const local = point.matrixTransform(matrix.inverse())
  pointer.value = { x: local.x, y: local.y, active: true }
  const col = Math.floor(local.x / props.width)
  const row = Math.floor(local.y / props.height)
  hoveredSquare.value =
    col >= 0 && col < horizontal.value && row >= 0 && row < vertical.value
      ? row * horizontal.value + col
      : null
}

function clearPointer() {
  hoveredSquare.value = null
  pointer.value = { ...pointer.value, active: false }
}

function rectClass(index: number) {
  return cn(
    'transition-colors duration-200 ease-out',
    hoveredSquare.value === index
      ? 'fill-foreground/10 dark:fill-foreground/20'
      : 'fill-transparent',
  )
}

useEventListener(window, 'pointermove', updatePointer, { passive: true })
useEventListener(document.documentElement, 'pointerleave', clearPointer)
</script>

<template>
  <svg
    ref="svgEl"
    :viewBox="`0 0 ${gridWidth} ${gridHeight}`"
    preserveAspectRatio="xMidYMid slice"
    :class="cn('pointer-events-none absolute inset-0 h-full w-full text-foreground stroke-border/70', props.class)"
    aria-hidden="true"
    focusable="false"
  >
    <defs>
      <radialGradient
        :id="glowId"
        gradientUnits="userSpaceOnUse"
        :cx="pointer.x"
        :cy="pointer.y"
        :r="GLOW_RADIUS"
      >
        <stop offset="0%" stop-color="currentColor" class="grid-glow-stop-strong" />
        <stop offset="40%" stop-color="currentColor" class="grid-glow-stop-mid" />
        <stop offset="100%" stop-color="currentColor" class="grid-glow-stop-end" />
      </radialGradient>
    </defs>
    <circle
      :cx="pointer.x"
      :cy="pointer.y"
      :r="GLOW_RADIUS"
      :fill="`url(#${glowId})`"
      class="pointer-events-none transition-opacity duration-300 ease-out"
      :style="{ opacity: pointer.active ? 1 : 0 }"
    />
    <rect
      v-for="(_, index) in totalSquares"
      :key="index"
      :x="getX(index)"
      :y="getY(index)"
      :width="width"
      :height="height"
      :class="rectClass(index)"
    />
  </svg>
</template>
