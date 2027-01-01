<script setup lang="ts">
/**
 * 外壳品牌层的**指针环境光** —— 一张跟着指针缓缓移动的低饱和冷光。
 *
 * ## 它是什么，为什么不是别的
 *
 * DESIGN.md 的品牌层放宽只批了这一件事：登录页与外壳可以有一层「背后没有
 * 数据」的装饰动效。登录页已经有两条 SVG 光带 + 指针网格；**外壳**这边
 * 原来只有一条静态 1px 细线加一个不动的光晕 —— 每天八小时盯着的那一屏
 * 反而是最平的。
 *
 * 所以补这一层：指针在视口里移动时，一团很淡的冷光贴着指针走（`transform`
 * 驱动，不触发重排），停下就不动。它不是常驻循环 —— 有输入才动，没输入就
 * 停在那儿，所以它不会变成一屏几百行背后的底噪。
 *
 * ## 边界（与 DESIGN.md 的三条约束对齐）
 *
 * 1. **只在品牌层。** 它挂在外壳的 `<GlassAmbient>` 旁，`z-0`，被所有数据
 *    表面（不透明）盖住；任何表格、日志面板都不会把它透上来。
 * 2. **不做循环。** 没有 `@keyframes infinite`，只有 `transform` 的过渡
 *    （`--dur-base` 级别）。没有指针、触屏、reduced-motion 下完全不渲染。
 * 3. **可访问性不掺和。** 整层 `aria-hidden` + `pointer-events-none`，
 *    指针监听在 window 上，不依赖命中，也永不拦截点击。
 *
 * ## 为什么用 rAF 而不是每个 pointermove 写一次 style
 *
 * `pointermove` 在 120Hz 鼠标上每秒 120 次。直接写 `style.transform` 会在
 * 同一帧里反复触发样式计算。用 rAF 合批：每帧最多写一次，且只在指针位置
 * 真的变了才写。
 */
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useEventListener } from '@vueuse/core'

const props = withDefaults(defineProps<{
  /** 关掉（reduced-motion / 触屏 / 测试里显式关闭）。 */
  enabled?: boolean
}>(), { enabled: true })

const root = ref<HTMLElement | null>(null)
const active = ref(false)

let rafId = 0
let next = { x: 0, y: 0 }
let hasNext = false

function apply() {
  rafId = 0
  if (!hasNext || !root.value) return
  hasNext = false
  // 指针位置直接写进 transform（合成器属性，不触发布局）。
  root.value.style.setProperty('--ambient-x', `${next.x}px`)
  root.value.style.setProperty('--ambient-y', `${next.y}px`)
  active.value = true
}

function onPointerMove(e: PointerEvent) {
  if (!props.enabled) return
  // 触屏按下也会派 pointermove —— 只在「悬停型」指针上点亮。
  if (e.pointerType && e.pointerType !== 'mouse' && e.pointerType !== 'pen') return
  next = { x: e.clientX, y: e.clientY }
  hasNext = true
  if (!rafId) rafId = requestAnimationFrame(apply)
}

function onPointerLeave() {
  active.value = false
}

// 指针一离开视口就熄掉 —— 停在那里的一团光会被读成「这里有什么东西」。
useEventListener(window, 'pointermove', onPointerMove, { passive: true })
useEventListener(document, 'pointerleave', onPointerLeave, { passive: true })

/**
 * 系统要求 reduced-motion，或这是触屏设备：整层不挂载。
 *
 * 与 `LogoMark` 的扫描线同一条把关（`useReducedMotion` + 悬停型指针），
 * 区别是这里连静态层也不渲染 —— 它存在的全部意义就是跟着指针动。
 */
const canRun = ref(false)
onMounted(() => {
  if (!props.enabled) return
  const reduced = typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const fine = typeof window.matchMedia === 'function'
    ? window.matchMedia('(hover: hover) and (pointer: fine)').matches
    : true
  canRun.value = !reduced && fine
})
watch(() => props.enabled, (v) => {
  if (!v) {
    active.value = false
    canRun.value = false
  } else if (typeof window.matchMedia === 'function') {
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const fine = window.matchMedia('(hover: hover) and (pointer: fine)').matches
    canRun.value = !reduced && fine
  }
})

onBeforeUnmount(() => {
  if (rafId) cancelAnimationFrame(rafId)
})
</script>

<template>
  <div
    v-if="canRun"
    ref="root"
    class="shell-pointer-ambient pointer-events-none absolute inset-0 z-0"
    :class="{ 'is-active': active }"
    aria-hidden="true"
  >
    <span class="shell-pointer-ambient__light" />
  </div>
</template>
