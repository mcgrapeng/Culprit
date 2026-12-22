<script setup lang="ts">
/**
 * 外壳 / 登录页的装饰环境层。
 *
 * 只剩**一束低饱和冷色光晕**（`login` 与 `shell` 各一个位置），不再有
 * info/success/warning 三色光斑和彩带 —— 状态色只表达状态，不当地板装饰
 * （DESIGN.md Signal Rule）。外壳里的两条 `glass-ribbon` 是顶栏下方内边距
 * 里的 1px 冷灰细线，避开标题/按钮带；登录页不再渲染彩带，只留互动网格
 * 作为品牌动态。整层 pointer-events-none，永不拦截输入。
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
    <template v-if="variant === 'shell'">
      <span class="glass-ribbon glass-ribbon--one" />
      <span class="glass-ribbon glass-ribbon--two" />
    </template>
  </div>
</template>
