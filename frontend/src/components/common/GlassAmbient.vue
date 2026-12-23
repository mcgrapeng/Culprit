<script setup lang="ts">
/**
 * 外壳 / 登录页的装饰环境层。
 *
 * 一束低饱和冷色光晕（`login` 与 `shell` 各一个位置）加两条 `glass-ribbon`：
 *
 * - **登录页**：两条细长的动线，横向是标志的品牌渐变（朱红 → 品红 → 紫 →
 *   蓝），纵向靠 mask 收成一条中线加柔光，26s / 34s 缓慢漂移。用品牌色而
 *   不是状态色 —— 状态色只表达状态，不当地板装饰（DESIGN.md Signal Rule）。
 *   它们只是背景：卡片 82% 的底，字不会坐在花底上。
 * - **外壳**：同样是两条 `glass-ribbon`，降成顶栏下方内边距带里的 1px 冷灰
 *   细线、静态不漂移，避开标题/按钮带。
 *
 * 整层 pointer-events-none，永不拦截输入；reduced-motion 下动画关掉，线还在。
 */
withDefaults(defineProps<{ variant?: 'login' | 'shell' }>(), { variant: 'login' })
</script>

<template>
  <div
    class="glass-ambient pointer-events-none absolute inset-0"
    :class="`glass-ambient--${variant}`"
    aria-hidden="true"
  >
    <span class="glass-ambient__glow" />
    <span class="glass-ribbon glass-ribbon--one" />
    <span class="glass-ribbon glass-ribbon--two" />
  </div>
</template>
