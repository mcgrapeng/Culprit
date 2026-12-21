<script setup lang="ts">
withDefaults(defineProps<{ variant?: 'login' | 'dashboard' | 'shell' }>(), { variant: 'login' })
</script>

<template>
  <div
    class="glass-ambient pointer-events-none absolute inset-0"
    :class="`glass-ambient--${variant}`"
    aria-hidden="true"
  >
    <span class="glass-ambient__blob glass-ambient__blob--info" />
    <span class="glass-ambient__blob glass-ambient__blob--success" />
    <span class="glass-ambient__blob glass-ambient__blob--warm" />
    <span class="glass-ribbon glass-ribbon--one" />
    <span class="glass-ribbon glass-ribbon--two" />
  </div>
</template>
