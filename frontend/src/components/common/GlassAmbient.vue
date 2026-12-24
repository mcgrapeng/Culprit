<script setup lang="ts">
/**
 * 外壳的环境层。
 *
 * 一束低饱和冷色光晕（`login` 与 `shell` 各一个位置）加两条 `glass-ribbon`：
 *
 * - **登录页**：只有光晕。两条动态光带由 `LoginLightLines` 负责 —— 它们是
 *   SVG 路径 + 流动高光，与这里这套 CSS 盒子的做法不是一回事（那条路走
 *   下去的结果是：彩带被背景网格切碎，而且形状永远不变、只是贴图在滑动）。
 * - **外壳**：两条 `glass-ribbon` 降成顶栏下方内边距带里的 1px 冷灰细线、
 *   静态不漂移，避开标题/按钮带。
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
    <template v-if="variant !== 'login'">
      <span class="glass-ribbon glass-ribbon--one" />
      <span class="glass-ribbon glass-ribbon--two" />
    </template>
  </div>
</template>
