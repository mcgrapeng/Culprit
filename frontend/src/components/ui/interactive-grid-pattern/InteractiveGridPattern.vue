<script setup lang="ts">
/**
 * Adapted from Inspira UI's InteractiveGridPattern (MIT).
 * https://github.com/unovue/inspira-ui/blob/main/app/components/inspira/ui/interactive-grid-pattern/InteractiveGridPattern.vue
 *
 * 用语义 token 画网格，只在指针悬停的格子上亮起一层极淡的 foreground，
 * 不做常驻循环动画；reduced-motion 下 transition-colors 仍由全局白名单
 * 保留（颜色变化，无位移）。
 */
import { computed, ref } from 'vue'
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
const hoveredSquare = ref<number | null>(null)
const gridWidth = computed(() => props.width * horizontal.value)
const gridHeight = computed(() => props.height * vertical.value)

function getX(index: number) {
  return (index % horizontal.value) * props.width
}

function getY(index: number) {
  return Math.floor(index / horizontal.value) * props.height
}

function rectClass(index: number) {
  return cn(
    'transition-colors duration-150 ease-out',
    hoveredSquare.value === index ? 'fill-foreground/5' : 'fill-transparent',
  )
}
</script>

<template>
  <svg
    :viewBox="`0 0 ${gridWidth} ${gridHeight}`"
    preserveAspectRatio="xMidYMid slice"
    :class="cn('absolute inset-0 h-full w-full stroke-border/70', props.class)"
    aria-hidden="true"
    focusable="false"
  >
    <rect
      v-for="(_, index) in totalSquares"
      :key="index"
      :x="getX(index)"
      :y="getY(index)"
      :width="width"
      :height="height"
      :class="rectClass(index)"
      @mouseenter="hoveredSquare = index"
      @mouseleave="hoveredSquare = null"
    />
  </svg>
</template>
