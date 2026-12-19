<script setup lang="ts">
withDefaults(defineProps<{ size?: number | string }>(), { size: 24 })
</script>

<template>
  <!--
    Brand mark — Culprit. One stroke traces a rounded-square C; its lower arm
    stops short of the right edge, and the last cell — the culprit — sits
    there, detached. Flat fills: no gradients, no glow, no strokes, no plate.

    The C is `currentColor`, so it follows the theme (both call sites wrap it
    in `text-foreground`); the cell is the one vermillion thing in the
    interface, in either theme.

    The geometry is the 256-unit construction in scripts/gen-brand-assets.py
    (MARK_VB / STROKE / EXTENT / INSET / RADIUS / GAP): the path below is that
    script's `track_path()` verbatim, and /public/logo.svg (the favicon) is
    the same mark on a plate.
  -->
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 256 256"
    aria-hidden="true"
    :width="size"
    :height="size"
  >
    <path
      fill="currentColor"
      d="M228 28 H100 A72 72 0 0 0 28 100 V156 A72 72 0 0 0 100 228 H168 V184 H100 A28 28 0 0 1 72 156 V100 A28 28 0 0 1 100 72 H228 Z"
    />
    <rect x="184" y="184" width="44" height="44" fill="#E5482C" />
  </svg>
</template>
