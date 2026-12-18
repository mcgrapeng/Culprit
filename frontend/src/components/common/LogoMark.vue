<script setup lang="ts">
import { useId } from 'vue'

withDefaults(defineProps<{ size?: number | string }>(), { size: 24 })

/**
 * The gradient's id has to be unique per instance.
 *
 * The mark is painted with the brand sweep — four stops — and an SVG
 * gradient is addressed by id. Two `LogoMark`s sharing an id would mean the
 * second one's `url(#...)` resolves to the first one's gradient.
 *
 * Today the header and the login card never coexist (`/login` is a bare
 * route that bypasses `AppLayout`), so nothing collides right now. But the
 * component should not depend on that coincidence: `useId` (Vue 3.5) gives
 * every instance its own id, stable across re-renders.
 */
const gid = `cmark-${useId()}`
</script>

<template>
  <!--
    Brand mark — Culprit. A C-shaped ring with one square cell sitting in its
    aperture: the console, and the one object in it that stands out.

    The ring wears the brand sweep — vermillion at the top, carried on to
    magenta, violet and blue — and the cell is the vermillion the sweep
    starts from. The path below is `ring_path()` from
    scripts/gen-brand-assets.py verbatim, so the app's mark and the README
    header's mark cannot drift apart: same geometry, same paint.

    The sweep is drawn over the ring's own bounding box
    (`objectBoundingBox`), not over the 256-unit viewBox — a user-space
    gradient inside the scaled group would be measured in the group's
    coordinates and the four stops would land in the wrong places.
  -->
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 256 256"
    aria-hidden="true"
    :width="size"
    :height="size"
  >
    <defs>
      <linearGradient :id="gid" x1="0.5" y1="0" x2="0.5" y2="1">
        <stop offset="0" stop-color="#E5482C" />
        <stop offset="0.3333" stop-color="#E0407F" />
        <stop offset="0.6667" stop-color="#9B4DFF" />
        <stop offset="1" stop-color="#3A78FF" />
      </linearGradient>
    </defs>
    <path
      :fill="`url(#${gid})`"
      d="M176 26.81 A112 112 0 1 0 176 229.19 L176 181.67 A72 72 0 1 1 176 74.33 Z"
    />
    <rect x="176" y="96" width="64" height="64" fill="#E5482C" />
  </svg>
</template>
