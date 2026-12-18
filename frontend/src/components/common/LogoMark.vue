<script setup lang="ts">
withDefaults(defineProps<{ size?: number | string }>(), { size: 24 })
</script>

<template>
  <!--
    Brand mark — Culprit. A C-shaped ring with one square cell sitting in its
    aperture: the console, and the one object in it that stands out. Flat
    fills — no gradients, no glow, no strokes, no plate.
    The ring is `currentColor`, so it follows the theme (both call sites wrap
    it in `text-foreground`); the cell is the one vermillion thing in the
    interface, in either theme.

    This is the **functional tier** of the mark, and it is flat on purpose:
    the ring is `currentColor`, so it follows the theme for free, and the app
    chrome keeps its hues for status (DESIGN.md's Signal Rule) — a coloured
    ring here would spend them. The **brand tier** — the same C and the same
    cell, painted with the brand sweep — is what the README header and the
    lockup use. It is not a small-size fallback: the sweep reads at 26px
    too. Both tiers come from the 256-unit construction in
    scripts/gen-brand-assets.py (MARK_VB / RING_R / RING_W / CUT_X / CELL):
    the path below is that script's `ring_path()` verbatim, and
    /public/logo.svg (the favicon) is the same flat mark on a plate.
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
      d="M176 26.81 A112 112 0 1 0 176 229.19 L176 181.67 A72 72 0 1 1 176 74.33 Z"
    />
    <rect x="176" y="96" width="64" height="64" fill="#E5482C" />
  </svg>
</template>
